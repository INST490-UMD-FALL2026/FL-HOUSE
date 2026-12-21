"""Loads and checks the site's main data file (app/data/investigation.json) and the census margin-
of-error file, and serves the main owner routes: start-up data, a filtered and paged list of
owner names, one owner's details, and a CSV download. Also holds shared helpers the other API
files use.
"""

from __future__ import annotations
from collections import defaultdict
import csv
from functools import lru_cache
import hashlib
import io
import json
import math
from pathlib import Path
from typing import Annotated, Any, Literal
from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

PROJECT = Path(__file__).resolve().parents[1]
DATA_PATH = PROJECT / "app/data/investigation.json"
UNCERTAINTY_PATH = PROJECT / "app/data/uncertainty.json"
EXPECTED_DATA_SHA = "21e6f0347f3d85d977c5e23aba77403f0cab96dba0198c6c2371d7393e1bbf90"
EXPECTED_UNCERTAINTY_SHA = "e320f9b39865e902810a71bb9143efb175dea7a4db5fd5884d40d016d2be903e"
EXPECTED_WORKSPACE_SHA = "0fb5d7440f623bcb38d58e7fd3894d330087c6643ba6eb28b375a4a7e901da8e"
County = Literal["duval", "leon"]
Category = Literal["all", "business", "government", "other_organization"]
UseCode = Literal["001", "002", "003", "004", "005", "008"]
COUNT_KEYS = (
    "all_parcels",
    "housing_parcels",
    "nonhousing_parcels",
    "unknown_membership_parcels",
    "housing_units_known_sum",
    "housing_units_missing_parcels",
    "housing_units_zero_parcels",
)
router = APIRouter(prefix="/api/investigation", tags=["Investigation"])


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Counts(Contract):
    all_parcels: int = Field(ge=0)
    housing_parcels: int = Field(ge=0)
    nonhousing_parcels: int = Field(ge=0)
    unknown_membership_parcels: int = Field(ge=0)
    housing_units_known_sum: int = Field(ge=0)
    housing_units_missing_parcels: int = Field(ge=0)
    housing_units_zero_parcels: int = Field(ge=0)


class Scope(Contract):
    county: County
    q: str
    category: Category
    tract_geoid: str | None
    use_code: UseCode | None
    min_parcels: int
    max_parcels: int | None
    min_units: int | None
    max_units: int | None
    size_basis: Literal["after_joint_filters"] = "after_joint_filters"
    acs_context: Literal["unchanged_tract_estimates"] = "unchanged_tract_estimates"


class OwnerGroup(Contract):
    id: str
    name: str
    owner_type: Literal["business", "government", "other_organization"]
    counts: Counts
    counties: dict[County, Counts]
    use_code_counts: dict[str, int]
    rental_statuses: dict[str, int]
    tier_counts: dict[str, int]
    registry_statuses: dict[str, int]
    unmapped_housing_parcels: int
    counts_scope: Literal["both_counties_unfiltered"] = "both_counties_unfiltered"


class OwnerItem(OwnerGroup):
    scoped_counts: Counts
    scopeCount: int


class Holding(Contract):
    group_id: str
    county: County
    tract_geoid: str | None
    counts: Counts


class MatrixColumn(Contract):
    tract_geoid: str
    label: str
    counts: Counts


class MatrixCell(Contract):
    group_id: str
    tract_geoid: str
    counts: Counts


class Matrix(Contract):
    row_scope: Literal["current_page"] = "current_page"
    columns: list[MatrixColumn]
    cells: list[MatrixCell]
    total_tracts: int
    displayed_tracts: int
    omitted_counts: Counts
    unmapped_counts: Counts


class OwnerPage(Contract):
    schema_version: Literal["investigation-api-v1"] = "investigation-api-v1"
    release_id: str
    scope: Scope
    total: int
    page: int
    page_size: int
    total_pages: int
    items: list[OwnerItem]
    matrix: Matrix


class RegistryCandidate(Contract):
    id: str
    registry_number: str
    name: str | None
    status: str | None
    filing_type: str | None
    snapshot_id: str


class Relationship(Contract):
    group_id: str
    candidate_id: str
    match_status: str
    method: str
    rules_version: str
    confidence_label: str
    parcel_count: int
    tier_counts: dict[str, int]
    candidate: RegistryCandidate


class OwnerDetail(Contract):
    schema_version: Literal["investigation-api-v1"] = "investigation-api-v1"
    release_id: str
    scope: Scope
    group: OwnerGroup
    scoped_counts: Counts
    matches_filters: bool
    holdings: list[Holding]
    relationships: list[Relationship]
    relationship_scope: Literal["both_counties_unfiltered"] = "both_counties_unfiltered"


class Tract(Contract):
    tract_geoid: str
    county: County
    context: dict[str, Any]
    historical_uncertainty: dict[str, Any]
    counts: Counts
    owner_types: dict[str, int]
    rental_statuses: dict[str, int]
    use_code_counts: dict[str, int]
    tier_counts: dict[str, int]
    public_group_count: int


class Bootstrap(Contract):
    schema_version: Literal["investigation-api-v1"] = "investigation-api-v1"
    release_id: str
    source_hashes: dict[str, str]
    meta: dict[str, Any]
    counties: list[dict[str, Any]]
    tracts: list[Tract]
    geo: dict[str, Any]
    coverage: dict[str, Any]
    uncertainty: dict[str, Any]


class OwnerQuery(Contract):
    release_id: str = Field(pattern="^[0-9a-f]{64}$")
    county: County = "duval"
    q: str = Field(default="", max_length=200)
    category: Category = "business"
    tract_geoid: str | None = Field(default=None, pattern="^\\d{11}$")
    focus_tract_geoid: str | None = Field(default=None, pattern="^\\d{11}$")
    use_code: UseCode | None = None
    min_parcels: int = Field(default=1, ge=1, le=1000000)
    max_parcels: int | None = Field(default=None, ge=1, le=1000000)
    min_units: int | None = Field(default=None, ge=0, le=10000000)
    max_units: int | None = Field(default=None, ge=0, le=10000000)
    sort: Literal["parcels", "units", "name"] = "parcels"
    page: int = Field(default=1, ge=1, le=100000)
    page_size: int = Field(default=12, ge=1, le=100)
    matrix_columns: int = Field(default=14, ge=1, le=30)

    @model_validator(mode="after")
    def ordered_bounds(self):
        if self.max_parcels is not None and self.max_parcels < self.min_parcels:
            raise ValueError("max_parcels must be at least min_parcels")
        if (
            self.min_units is not None
            and self.max_units is not None
            and (self.max_units < self.min_units)
        ):
            raise ValueError("max_units must be at least min_units")
        return self

    def scope(self) -> dict:
        return {
            key: getattr(self, key)
            for key in Scope.model_fields
            if key not in {"size_basis", "acs_context"}
        }


def zero_counts() -> dict[str, int]:
    return dict.fromkeys(COUNT_KEYS, 0)


def add_counts(target: dict, value: dict) -> None:
    for key in COUNT_KEYS:
        target[key] += value[key]


def decode_table(payload: dict, name: str) -> list[dict]:
    columns, rows = (payload[name]["columns"], payload[name]["rows"])
    count_keys = payload["encoding"]["count_columns"]
    if len(columns) != len(set(columns)) or tuple(count_keys) != COUNT_KEYS:
        raise ValueError("Invalid column encoding")
    out = []
    for values in rows:
        if len(values) != len(columns):
            raise ValueError("Invalid encoded row")
        row = dict(zip(columns, values, strict=True))
        if "counts" in row:
            row["counts"] = dict(zip(count_keys, row["counts"], strict=True))
        if "counties" in row:
            row["counties"] = {
                k: dict(zip(count_keys, v, strict=True)) for k, v in row["counties"].items()
            }
        out.append(row)
    return out


def fingerprint(data_hash: str, uncertainty_hash: str, workspace_hash: str) -> str:
    return hashlib.sha256(
        json.dumps(
            {
                "investigation": data_hash,
                "uncertainty": uncertainty_hash,
                "workspace": workspace_hash,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


class Snapshot:
    def __init__(self, raw: bytes, raw_uncertainty: bytes):
        data_hash = hashlib.sha256(raw).hexdigest()
        uncertainty_hash = hashlib.sha256(raw_uncertainty).hexdigest()
        if data_hash != EXPECTED_DATA_SHA or uncertainty_hash != EXPECTED_UNCERTAINTY_SHA:
            raise ValueError("Source file hash mismatch")
        source, uncertainty = (json.loads(raw), json.loads(raw_uncertainty))
        if (
            source["schema_version"] != "investigation-v1"
            or source["encoding"]["format"] != "column_tables_v1"
            or source["meta"]["workspace_sha256"] != EXPECTED_WORKSPACE_SHA
            or (uncertainty["frozen_workspace_sha256"] != EXPECTED_WORKSPACE_SHA)
        ):
            raise ValueError("Source release mismatch")
        self.release_id = fingerprint(data_hash, uncertainty_hash, EXPECTED_WORKSPACE_SHA)
        self.source_hashes = {
            "investigation": data_hash,
            "uncertainty": uncertainty_hash,
            "workspace": EXPECTED_WORKSPACE_SHA,
        }
        self.groups = {
            g["id"]: OwnerGroup.model_validate(g).model_dump()
            for g in decode_table(source, "groups")
        }
        self.cells = decode_table(source, "group_cells")
        self.by_county: dict[str, list[dict]] = {c: [] for c in ("duval", "leon")}
        self.by_group: dict[str, list[dict]] = defaultdict(list)
        for cell in self.cells:
            self.by_county[cell["county"]].append(cell)
            self.by_group[cell["group_id"]].append(cell)
        self.tracts = {t["tract_geoid"]: t for t in source["tracts"]}
        self.candidates = {
            c["id"]: RegistryCandidate.model_validate(c).model_dump()
            for c in decode_table(source, "registry_candidates")
        }
        self.relationships: dict[str, list[dict]] = defaultdict(list)
        for r in decode_table(source, "relationships"):
            self.relationships[r["group_id"]].append(
                {**r, "candidate": self.candidates[r["candidate_id"]]}
            )
        if len(self.tracts) != 298 or set(self.tracts) != set(uncertainty["tracts"]):
            raise ValueError("Uncertainty coverage mismatch")
        public_tracts = []
        for gid, tract in self.tracts.items():
            context = dict(tract["context"])
            u = uncertainty["tracts"][gid]
            if u["denominator"] != context["b25070_denominator"]:
                raise ValueError("Uncertainty denominator mismatch")
            for metric in ("share30", "share50"):
                a, b = (context[f"{metric}_pct"], u[metric]["estimate_pct"])
                if (a is None) != (b is None) or (
                    a is not None and (not math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-10))
                ):
                    raise ValueError("Uncertainty point mismatch")
            historical = {key: context.pop(key) for key in ("share30_moe_pp", "share50_moe_pp")}
            historical["status"] = "superseded_do_not_use_for_uncertainty_display"
            public_tracts.append(
                {**tract, "context": context, "historical_uncertainty": historical}
            )
        self.bootstrap = Bootstrap.model_validate(
            {
                "release_id": self.release_id,
                "source_hashes": self.source_hashes,
                "meta": source["meta"],
                "counties": source["counties"],
                "tracts": public_tracts,
                "geo": source["geo"],
                "coverage": source["coverage"],
                "uncertainty": uncertainty,
            }
        ).model_dump()
        self.bootstrap_bytes = serialize(self.bootstrap)
        self.meta = source["meta"]

    def validate_query(self, query: OwnerQuery) -> None:
        if query.release_id != self.release_id:
            raise HTTPException(
                409, detail="Site data changed; reload the workspace before continuing"
            )
        for name in ("tract_geoid", "focus_tract_geoid"):
            gid = getattr(query, name)
            if gid and (gid not in self.tracts or self.tracts[gid]["county"] != query.county):
                raise HTTPException(
                    422, detail=f"{name} must identify an included tract in the selected county"
                )

    @staticmethod
    def cell_matches(cell: dict, query: OwnerQuery) -> bool:
        return (
            cell["county"] == query.county
            and (not query.tract_geoid or cell["tract_geoid"] == query.tract_geoid)
            and (not query.use_code or cell["use_code"] == query.use_code)
        )

    def scoped_holdings(self, group_ids: set[str], query: OwnerQuery) -> list[dict]:
        grouped: dict[tuple, dict] = {}
        for gid in group_ids:
            for cell in self.by_group.get(gid, ()):
                if not self.cell_matches(cell, query):
                    continue
                key = (gid, cell["county"], cell["tract_geoid"])
                if key not in grouped:
                    grouped[key] = {
                        "group_id": gid,
                        "county": cell["county"],
                        "tract_geoid": cell["tract_geoid"],
                        "counts": zero_counts(),
                    }
                add_counts(grouped[key]["counts"], cell["counts"])
        return sorted(
            grouped.values(),
            key=lambda h: (
                -h["counts"]["housing_parcels"],
                h["county"],
                h["tract_geoid"] or "",
                h["group_id"],
            ),
        )

    def owner_items(self, query: OwnerQuery) -> list[dict]:
        self.validate_query(query)
        needle = query.q.strip().casefold()
        allowed = {
            gid
            for gid, g in self.groups.items()
            if (query.category == "all" or g["owner_type"] == query.category)
            and needle in g["name"].casefold()
            and (query.county in g["counties"])
        }
        totals: dict[str, dict] = {}
        for cell in self.by_county[query.county]:
            gid = cell["group_id"]
            if gid in allowed and self.cell_matches(cell, query):
                if gid not in totals:
                    totals[gid] = zero_counts()
                add_counts(totals[gid], cell["counts"])
        items = []
        for gid, counts in totals.items():
            if not self.matches_filters(self.groups[gid], counts, query):
                continue
            items.append(
                {
                    **self.groups[gid],
                    "scoped_counts": counts,
                    "scopeCount": counts["housing_parcels"],
                }
            )

        def key(g):
            suffix = (g["name"], g["id"])
            if query.sort == "name":
                return suffix
            metric = "housing_parcels" if query.sort == "parcels" else "housing_units_known_sum"
            return (-g["scoped_counts"][metric], *suffix)

        return sorted(items, key=key)

    @staticmethod
    def matches_filters(group: dict, counts: dict, query: OwnerQuery) -> bool:
        parcels, units = (counts["housing_parcels"], counts["housing_units_known_sum"])
        return (
            (query.category == "all" or group["owner_type"] == query.category)
            and query.q.strip().casefold() in group["name"].casefold()
            and (query.county in group["counties"])
            and (parcels >= query.min_parcels)
            and (query.max_parcels is None or parcels <= query.max_parcels)
            and (query.min_units is None or units >= query.min_units)
            and (query.max_units is None or units <= query.max_units)
        )

    def matrix(self, items: list[dict], query: OwnerQuery) -> dict:
        holdings = self.scoped_holdings({g["id"] for g in items}, query)
        totals: dict[str, dict] = {}
        unmapped = zero_counts()
        for h in holdings:
            gid = h["tract_geoid"]
            if gid not in self.tracts:
                add_counts(unmapped, h["counts"])
                continue
            if gid not in totals:
                totals[gid] = zero_counts()
            add_counts(totals[gid], h["counts"])
        column_ids = sorted(totals, key=lambda gid: (-totals[gid]["housing_parcels"], gid))[
            : query.matrix_columns
        ]
        if items and query.focus_tract_geoid and (query.focus_tract_geoid not in column_ids):
            column_ids = column_ids[: query.matrix_columns - 1] + [query.focus_tract_geoid]
        omitted = zero_counts()
        for h in holdings:
            if h["tract_geoid"] not in column_ids:
                add_counts(omitted, h["counts"])

        def label(gid):
            tract = gid[-6:]
            return str(int(tract[:4])) + ("." + tract[4:] if tract[4:] != "00" else "")

        return {
            "row_scope": "current_page",
            "columns": [
                {"tract_geoid": gid, "label": label(gid), "counts": totals.get(gid, zero_counts())}
                for gid in column_ids
            ],
            "cells": [
                {"group_id": h["group_id"], "tract_geoid": h["tract_geoid"], "counts": h["counts"]}
                for h in holdings
                if h["tract_geoid"] in column_ids
            ],
            "total_tracts": len(totals),
            "displayed_tracts": len(column_ids),
            "omitted_counts": omitted,
            "unmapped_counts": unmapped,
        }

    def page(self, query: OwnerQuery) -> dict:
        all_items = self.owner_items(query)
        start = (query.page - 1) * query.page_size
        items = all_items[start : start + query.page_size]
        return {
            "release_id": self.release_id,
            "scope": query.scope(),
            "total": len(all_items),
            "page": query.page,
            "page_size": query.page_size,
            "total_pages": math.ceil(len(all_items) / query.page_size),
            "items": items,
            "matrix": self.matrix(items, query),
        }

    def detail(self, group_id: str, query: OwnerQuery) -> dict:
        self.validate_query(query)
        group = self.groups.get(group_id)
        if not group:
            raise HTTPException(404, detail="Recorded-name group not found")
        holdings = self.scoped_holdings({group_id}, query)
        counts = zero_counts()
        for h in holdings:
            add_counts(counts, h["counts"])
        return {
            "release_id": self.release_id,
            "scope": query.scope(),
            "group": group,
            "scoped_counts": counts,
            "matches_filters": self.matches_filters(group, counts, query),
            "holdings": holdings,
            "relationships": self.relationships[group_id],
            "relationship_scope": "both_counties_unfiltered",
        }


def serialize(body: dict) -> bytes:
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def json_response(
    request: Request, body: dict | bytes, model: type[BaseModel] | None = None
) -> Response:
    if isinstance(body, bytes):
        raw = body
    else:
        raw = serialize(model.model_validate(body).model_dump() if model else body)
    etag = '"' + hashlib.sha256(raw).hexdigest() + '"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache", "Vary": "Accept-Encoding"}
    candidates = [
        part.strip().removeprefix("W/")
        for part in request.headers.get("if-none-match", "").split(",")
    ]
    if etag in candidates or "*" in candidates:
        return Response(status_code=304, headers=headers)
    return Response(content=raw, media_type="application/json", headers=headers)


@lru_cache(maxsize=1)
def get_snapshot() -> Snapshot:
    try:
        return Snapshot(DATA_PATH.read_bytes(), UNCERTAINTY_PATH.read_bytes())
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(
            503, detail="Investigation data is unavailable or inconsistent"
        ) from None


@router.get("/bootstrap", response_model=Bootstrap)
def bootstrap(request: Request) -> Response:
    return json_response(request, get_snapshot().bootstrap_bytes)


@router.get("/owners", response_model=OwnerPage)
def owners(request: Request, query: Annotated[OwnerQuery, Query()]) -> Response:
    return json_response(request, get_snapshot().page(query), OwnerPage)


@router.get("/owners/{group_id}", response_model=OwnerDetail)
def owner_detail(
    group_id: str, request: Request, query: Annotated[OwnerQuery, Query()]
) -> Response:
    return json_response(request, get_snapshot().detail(group_id, query), OwnerDetail)


def csv_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r", "\n")) else text


@router.get(
    "/exports/owners.csv", response_class=Response, responses={200: {"content": {"text/csv": {}}}}
)
def owner_csv(request: Request, query: Annotated[OwnerQuery, Query()]) -> Response:
    snapshot = get_snapshot()
    items = snapshot.owner_items(query)
    stream = io.StringIO(newline="")
    fields = [
        "release_id",
        "build_id",
        "workspace_sha256",
        "county",
        "tract_geoid",
        "use_code",
        "name_query",
        "category",
        "min_parcels",
        "max_parcels",
        "min_units",
        "max_units",
        "group_id",
        "recorded_name",
        "owner_type",
        "scope_housing_parcels",
        "scope_known_units",
        "scope_parcels_missing_units",
        "both_counties_unfiltered_housing_parcels",
        "identity_status",
        "acs_period",
        "dor_as_of",
        "registry_as_of",
    ]
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    for group in items:
        record = {
            "release_id": snapshot.release_id,
            "build_id": snapshot.meta["build_id"],
            "workspace_sha256": EXPECTED_WORKSPACE_SHA,
            "county": query.county,
            "tract_geoid": query.tract_geoid,
            "use_code": query.use_code,
            "name_query": query.q,
            "category": query.category,
            "min_parcels": query.min_parcels,
            "max_parcels": query.max_parcels,
            "min_units": query.min_units,
            "max_units": query.max_units,
            "group_id": group["id"],
            "recorded_name": group["name"],
            "owner_type": group["owner_type"],
            "scope_housing_parcels": group["scopeCount"],
            "scope_known_units": group["scoped_counts"]["housing_units_known_sum"],
            "scope_parcels_missing_units": group["scoped_counts"]["housing_units_missing_parcels"],
            "both_counties_unfiltered_housing_parcels": group["counts"]["housing_parcels"],
            "identity_status": "normalized_name_group_unvalidated",
            "acs_period": "2020-2024",
            "dor_as_of": "2026-01-01",
            "registry_as_of": "2026-07-10",
        }
        writer.writerow({key: csv_cell(value) for key, value in record.items()})
    raw = stream.getvalue().encode()
    etag = '"' + hashlib.sha256(raw).hexdigest() + '"'
    content_id = hashlib.sha256(raw).hexdigest()[:12]
    headers = {
        "Content-Disposition": f'attachment; filename="flhouse-recorded-holdings-{query.county}-{content_id}.csv"',
        "ETag": etag,
        "Cache-Control": "private, no-cache",
        "X-Investigation-Release": snapshot.release_id,
    }
    candidates = [
        part.strip().removeprefix("W/")
        for part in request.headers.get("if-none-match", "").split(",")
    ]
    if etag in candidates or "*" in candidates:
        return Response(status_code=304, headers=headers)
    return Response(raw, media_type="text/csv", headers=headers)
