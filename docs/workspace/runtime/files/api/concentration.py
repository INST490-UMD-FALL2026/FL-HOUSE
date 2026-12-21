"""API routes under /api/research/name-concentration that show how concentrated housing ownership
is in each census tract among recorded organization names, as lower and upper HHI bounds. The
math is in analysis/owner-profiles/name_concentration.py.
"""

from __future__ import annotations
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import importlib.util
import json
import math
from pathlib import Path
from typing import Annotated, Callable, Literal
from fastapi import APIRouter, HTTPException, Path as PathParameter, Query, Request
from pydantic import Field, field_validator
from api import investigation
from api.investigation import Contract, decode_table, get_snapshot, json_response
from api.research import privacy_check
from scripts import rebuild_candidate as safe

ROOT = Path(__file__).resolve().parents[1]
KERNEL_PATH = ROOT / "analysis/owner-profiles/name_concentration.py"
KERNEL_SHA = hashlib.sha256(KERNEL_PATH.read_bytes()).hexdigest()
API_SHA = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
spec = importlib.util.spec_from_file_location("flhouse_name_concentration", KERNEL_PATH)
kernel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kernel)
MAIN_SHA = "21e6f0347f3d85d977c5e23aba77403f0cab96dba0198c6c2371d7393e1bbf90"
RELEASE = "63c9321af154d849b227634727cf1304d4d5ce5dff63296b6619894bc7adc945"
EXPECTED_HASHES = {
    "investigation": MAIN_SHA,
    "uncertainty": "e320f9b39865e902810a71bb9143efb175dea7a4db5fd5884d40d016d2be903e",
    "workspace": "0fb5d7440f623bcb38d58e7fd3894d330087c6643ba6eb28b375a4a7e901da8e",
}
PREFIX = "/api/research/name-concentration"
Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
GroupID = Annotated[str, Field(pattern="^name_[a-f0-9]{24}$")]
Count = Annotated[int, Field(ge=0, strict=True)]
Percent = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]
HHI = Annotated[float, Field(ge=0, le=10000, allow_inf_nan=False)]
County = Literal["duval", "leon"]
Cohort = Literal["all_public_organizations", "business_only"]


class MainHashes(Contract):
    investigation: Digest
    uncertainty: Digest
    workspace: Digest


class Envelope(Contract):
    schema_version: Literal["recorded-name-concentration-api-v1"] = (
        "recorded-name-concentration-api-v1"
    )
    release_id: Digest
    concentration_id: Digest
    source_hashes: MainHashes
    method_version: Literal["recorded-name-concentration-v1"] = "recorded-name-concentration-v1"


class AllocationBounds(Contract):
    status: Literal["undefined_no_housing_parcels", "available_allocation_bounds"]
    lower_sum_squared_counts: Count | None
    upper_sum_squared_counts: Count | None
    denominator: Count
    lower_hhi_10000: HHI | None
    upper_hhi_10000: HHI | None


class TractSummary(Contract):
    tract_geoid: Annotated[str, Field(pattern="^\\d{11}$")]
    county: County
    cohort: Cohort
    status: Literal["no_housing_parcels", "no_displayed_public_name_groups", "available"]
    all_housing_n: Count
    public_n: Count
    outside_displayed_n: Count
    public_group_count: Count
    public_coverage_pct: Percent | None
    public_sum_squared_counts: Count
    public_hhi_denominator: Count
    public_name_hhi_10000: HHI | None
    largest_name_parcels: Count
    largest_name_share_public_pct: Percent | None
    largest_name_share_all_housing_pct: Percent | None
    largest_group_ids: list[GroupID]
    largest_tie_count: Count
    wider_universe_allocation_bounds: AllocationBounds


class CountyCoverage(Contract):
    all_housing_n: Count
    mapped_all_housing_n: Count
    unmapped_all_housing_n: Count
    public_n: Count
    mapped_public_n: Count
    unmapped_public_n: Count
    outside_displayed_n: Count


class CohortCoverage(Contract):
    all_public_organizations: dict[County, CountyCoverage]
    business_only: dict[County, CountyCoverage]


class Method(Contract):
    observation: str
    housing_scope: str
    supported_use_codes: list[str]
    cohorts: list[Cohort]
    public_hhi: str
    largest_share: str
    coverage: str
    allocation_bounds: str
    zero_and_missing: str
    legal_thresholds_applied: Literal[False] = False


class SourceDate(Contract):
    source_id: str
    source_as_of_date: str


class ManifestResponse(Envelope):
    kernel_sha256: Digest
    api_sha256: Digest
    tract_count: Literal[298] = 298
    source_public_group_count: Count
    source_public_cell_count: Count
    source_dates: list[SourceDate]
    county_coverage: CohortCoverage
    method: Method
    limits: list[str]


class Pagination(Contract):
    page: int = Field(ge=1, le=100000)
    page_size: int = Field(ge=1, le=50)
    total: Count
    total_pages: Count
    has_more: bool


class TractsResponse(Envelope):
    cohort: Cohort
    county: County | None
    pagination: Pagination
    items: list[TractSummary]


class NameCount(Contract):
    group_id: GroupID
    approved_recorded_name: str
    owner_type: Literal["business", "government", "other_organization"]
    parcels: Count
    share_public_pct: Percent
    share_all_housing_pct: Percent
    tied_for_largest: bool


class TractResponse(Envelope):
    summary: TractSummary
    pagination: Pagination
    groups: list[NameCount]
    group_order: str


class ReleaseQuery(Contract):
    release_id: Digest


class IdentityQuery(ReleaseQuery):
    concentration_id: Digest


class PageQuery(IdentityQuery):
    cohort: Cohort = "all_public_organizations"
    page: int = Field(default=1, ge=1, le=100000)
    page_size: int = Field(default=25, ge=1, le=50)

    @field_validator("page", "page_size", mode="before")
    @classmethod
    def unsigned_integer(cls, value):
        if type(value) is int:
            return value
        if not isinstance(value, str) or not value.isascii() or (not value.isdecimal()):
            raise ValueError("Unsigned decimal integer required")
        return int(value)


class TractsQuery(PageQuery):
    county: County | None = None


@dataclass(frozen=True)
class ConcentrationConfig:
    main_path: Path
    uncertainty_path: Path
    main_sha256: str = MAIN_SHA
    release_id: str = RELEASE
    approved: bool = False


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def unavailable():
    return HTTPException(503, "Name-distribution data is unavailable or inconsistent")


def pinned(path, expected):
    path = Path(path)
    with safe.directory(path.parent) as fd:
        raw = safe.read_at(fd, path.name)
    if sha(raw) != expected:
        raise ValueError("Pinned source changed")
    return raw


class ConcentrationStore:
    def __init__(self, config, snapshot):
        if config.approved is not True or (config.main_sha256, config.release_id) != (
            MAIN_SHA,
            RELEASE,
        ):
            raise ValueError("Unsupported source configuration")
        self.config = config
        self._source_hashes = dict(snapshot.source_hashes)
        if snapshot.release_id != RELEASE or snapshot.source_hashes != EXPECTED_HASHES:
            raise ValueError("Snapshot identity mismatch")
        source = json.loads(pinned(config.main_path, MAIN_SHA))
        pinned(config.uncertainty_path, snapshot.source_hashes["uncertainty"])
        source_groups = {row["id"]: row for row in decode_table(source, "groups")}
        loaded = {
            gid: {key: value for key, value in group.items() if key != "counts_scope"}
            for gid, group in snapshot.groups.items()
        }
        if (
            loaded != source_groups
            or snapshot.cells != decode_table(source, "group_cells")
            or snapshot.tracts != {t["tract_geoid"]: t for t in source["tracts"]}
        ):
            raise ValueError("Loaded public data differs from the recorded source")
        self._groups = deepcopy(snapshot.groups)
        self._data = kernel.build(
            snapshot.groups, snapshot.cells, snapshot.tracts, source["counties"], source["coverage"]
        )
        if len(snapshot.tracts) != 298:
            raise ValueError("Unexpected tract count")
        self._id = sha(
            canonical(
                {
                    "release_id": RELEASE,
                    "source_hashes": self._source_hashes,
                    "method_version": kernel.VERSION,
                    "kernel_sha256": KERNEL_SHA,
                    "api_sha256": API_SHA,
                }
            )
        )
        self._base = {
            "release_id": RELEASE,
            "concentration_id": self._id,
            "source_hashes": self._source_hashes,
            "method_version": kernel.VERSION,
        }
        self._source_dates = [
            {key: s[key] for key in ("source_id", "source_as_of_date")}
            for s in source["meta"]["source_snapshots"]
            if s["source_id"] in ("dor-nal-duval", "dor-nal-leon")
        ]
        ManifestResponse.model_validate(self.manifest())
        for cohort in kernel.COHORTS:
            for tid in snapshot.tracts:
                TractSummary.model_validate(self.summary(tid, cohort))

    def checked(self, snapshot, query):
        if (
            query.release_id != RELEASE
            or snapshot.release_id != RELEASE
            or snapshot.source_hashes != self._source_hashes
        ):
            raise HTTPException(
                409, "Main release changed; reload the workspace and name-distribution manifest"
            )
        if isinstance(query, IdentityQuery) and query.concentration_id != self._id:
            raise HTTPException(409, "Name-distribution method changed; reload its manifest")
        pinned(self.config.main_path, MAIN_SHA)
        pinned(self.config.uncertainty_path, self._source_hashes["uncertainty"])
        if (
            sha(KERNEL_PATH.read_bytes()) != KERNEL_SHA
            or sha(Path(__file__).read_bytes()) != API_SHA
        ):
            raise ValueError("Method source changed after import")
        return self

    def base(self):
        return deepcopy(self._base)

    def manifest(self):
        return self.base() | {
            "kernel_sha256": KERNEL_SHA,
            "api_sha256": API_SHA,
            "tract_count": 298,
            "source_public_group_count": self._data["source_public_group_count"],
            "source_public_cell_count": self._data["source_cell_count"],
            "source_dates": deepcopy(self._source_dates),
            "county_coverage": deepcopy(self._data["county_coverage"]),
            "method": {
                "observation": "Housing parcel counts for each public recorded-name group, using "
                "the names as already cleaned; no further name cleaning, identity "
                "matching or merging into parent owners.",
                "housing_scope": "Housing means the six DOR use codes used in the main analysis, "
                "not every official residential use or all rental housing. Counts "
                "are parcels, not units, tenants or households.",
                "supported_use_codes": list(kernel.USE_CODES),
                "cohorts": list(kernel.COHORTS),
                "public_hhi": "10000 * sum(n_i squared) / public_n squared, using only the "
                "selected set of named organizations.",
                "largest_share": "100 * maximum n_i / public_n, with every equal largest group "
                "retained. All-housing share is only that disclosed group count "
                "divided by all_housing_n.",
                "coverage": "public_n + outside_displayed_n = all_housing_n. Outside includes "
                "every name or owner type not in the selected set, not only unknown "
                "owner type. Both cohort options use the same all-housing denominator.",
                "allocation_bounds": "For all N housing parcels and U outside the displayed set: "
                "lower=(sum n_i squared+U)/N squared; upper=(sum n_i "
                "squared-max(n_i) squared+(max(n_i)+U) squared)/N squared, "
                "both scaled10000. With no displayed groups and N>0, "
                "lower=10000/N and upper=10000. Each outside parcel may go to "
                "any known or new name, ignoring what is known about excluded "
                "names and owner types. The bounds are tight for that "
                "simplified case only; they are not estimates or statistical "
                "intervals.",
                "zero_and_missing": "With no housing parcels (N=0), all ratios and allocation "
                "bounds are undefined (null), not zero. With housing but "
                "public_n=0, the public HHI and largest shares are undefined, "
                "coverage is 0%, and the allocation bounds over all N parcels "
                "are still given. Missing or non-integer counts are rejected; "
                "groups with a zero count are left out.",
                "legal_thresholds_applied": False,
            },
            "limits": [
                "This shows how parcels are spread across recorded owner names. It does not show "
                "who controls the property, market concentration, competition or effects on "
                "renters.",
                "Cleaned names can split one owner into several groups or combine unrelated "
                "owners. No group identity or legal owner is verified here.",
                "The HHI for named organizations can mislead when most housing lies outside that "
                "set; always show coverage next to it.",
                "Tracts are the 298 included source tracts, not economic markets. Unmapped source "
                "counts stay separate; no tract is filled in.",
                "These are recorded housing parcels under the six-code policy, not rental units or "
                "verified tenants. No legal concentration thresholds apply.",
                "Allocation bounds show what happens if the undisplayed parcels are regrouped in "
                "extreme ways; they are not a likely scenario, a confidence band or a picture of "
                "real ownership.",
            ],
        }

    @staticmethod
    def pagination(total, page, size):
        if (
            type(page) is not int
            or type(size) is not int
            or (not 1 <= page <= 100000)
            or (not 1 <= size <= 50)
        ):
            raise ValueError("Invalid page")
        return {
            "page": page,
            "page_size": size,
            "total": total,
            "total_pages": math.ceil(total / size),
            "has_more": page * size < total,
        }

    def summary(self, tid, cohort):
        if cohort not in kernel.COHORTS:
            raise ValueError("Unsupported cohort")
        if tid not in self._data["tracts"][cohort]:
            raise HTTPException(404, "Included tract not available")
        return {
            key: deepcopy(value)
            for key, value in self._data["tracts"][cohort][tid].items()
            if key != "group_parcel_counts"
        }

    def tracts(self, cohort, county, page, size):
        if cohort not in kernel.COHORTS or county not in (None, "duval", "leon"):
            raise ValueError("Unsupported scope")
        rows = [
            self.summary(tid, cohort)
            for tid, row in self._data["tracts"][cohort].items()
            if county is None or row["county"] == county
        ]
        pagination = self.pagination(len(rows), page, size)
        start = (page - 1) * size
        return self.base() | {
            "cohort": cohort,
            "county": county,
            "pagination": pagination,
            "items": rows[start : start + size],
        }

    def detail(self, tid, cohort, page, size):
        summary = self.summary(tid, cohort)
        counts = self._data["tracts"][cohort][tid]["group_parcel_counts"]
        ordered = sorted(counts, key=lambda gid: (-counts[gid], gid))
        pagination = self.pagination(len(ordered), page, size)
        start = (page - 1) * size
        rows = [
            {
                "group_id": gid,
                "approved_recorded_name": self._groups[gid]["name"],
                "owner_type": self._groups[gid]["owner_type"],
                "parcels": counts[gid],
                "share_public_pct": 100 * counts[gid] / summary["public_n"],
                "share_all_housing_pct": 100 * counts[gid] / summary["all_housing_n"],
                "tied_for_largest": counts[gid] == summary["largest_name_parcels"],
            }
            for gid in ordered[start : start + size]
        ]
        return self.base() | {
            "summary": summary,
            "pagination": pagination,
            "groups": rows,
            "group_order": "Highest parcel count first, then by public group ID. All groups tied "
            "for the largest count are shown; no single largest owner is picked.",
        }


def default_config():
    return ConcentrationConfig(
        investigation.DATA_PATH, investigation.UNCERTAINTY_PATH, approved=False
    )


def create_router(
    *,
    config: ConcentrationConfig | None = None,
    snapshot_getter: Callable = get_snapshot,
    store_getter: Callable | None = None,
):
    selected = config if config is not None else default_config()
    load = store_getter or lru_cache(maxsize=1)(
        lambda: ConcentrationStore(selected, snapshot_getter())
    )
    routes = APIRouter(prefix=PREFIX, tags=["Recorded-name distribution"])

    def respond(request, query, model, callback):
        if any(len(request.query_params.getlist(key)) != 1 for key in request.query_params):
            raise HTTPException(422, "Duplicate query parameters are not allowed")
        try:
            store = load().checked(snapshot_getter(), query)
            body = callback(store)
            privacy_check(body)
            return json_response(request, body, model)
        except HTTPException:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            raise unavailable() from None

    @routes.get("/manifest", response_model=ManifestResponse)
    def manifest(request: Request, query: Annotated[ReleaseQuery, Query()]):
        return respond(request, query, ManifestResponse, lambda s: s.manifest())

    @routes.get("/tracts", response_model=TractsResponse)
    def tracts(request: Request, query: Annotated[TractsQuery, Query()]):
        return respond(
            request,
            query,
            TractsResponse,
            lambda s: s.tracts(query.cohort, query.county, query.page, query.page_size),
        )

    @routes.get("/tracts/{tract_geoid}", response_model=TractResponse)
    def tract(
        request: Request,
        tract_geoid: Annotated[str, PathParameter(pattern="^\\d{11}$")],
        query: Annotated[PageQuery, Query()],
    ):
        return respond(
            request,
            query,
            TractResponse,
            lambda s: s.detail(tract_geoid, query.cohort, query.page, query.page_size),
        )

    return routes


router = create_router()
