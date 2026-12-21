"""API routes under /api/investigation/parcel-metadata that look up one parcel by county and parcel
ID in the saved lookup.sqlite file and return its use codes, unit counts, and owner name when
the owner is a named organization.
"""

from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal
import hashlib
import json
import os
import re
import sqlite3
import stat
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from api.investigation import get_snapshot, json_response
from api.parcels import file_signature, verified_file
from scripts import rebuild_candidate as safe

County = Literal["duval", "leon"]
Digest = str
COLUMNS = (
    "county",
    "parcel_id",
    "source_presence",
    "housing_membership",
    "nal_use_code",
    "nal_use_state",
    "nal_units",
    "nal_unit_state",
    "county_use_code",
    "county_crosswalk_code",
    "county_use_state",
    "county_unit_proxy",
    "county_unit_state",
    "source_code_relation",
    "public_group_id",
    "public_name",
    "public_owner_type",
    "public_tract_geoid",
)
SCHEMA = "exact-parcel-metadata-v1"
SCOPE = "retained_nonwithheld_exact_metadata"


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ParcelMetadata(Closed):
    county: County
    parcel_id: str = Field(min_length=1, max_length=80, pattern="^[A-Z0-9 ._/-]+$")
    source_presence: Literal["both", "nal_only", "county_only"]
    housing_membership: Literal["yes", "no", "unknown"]
    nal_use_code: str | None = Field(pattern="^\\d{3}$")
    nal_use_state: Literal[
        "three_digit_000_099",
        "blank",
        "invalid_non_numeric",
        "invalid_numeric_width",
        "outside_documented_000_099",
        "not_in_source",
    ]
    nal_units: int | None = Field(ge=0)
    nal_unit_state: Literal["positive", "zero", "missing", "invalid", "not_in_source"]
    county_use_code: str | None = Field(pattern="^\\d{4}$")
    county_crosswalk_code: str | None = Field(pattern="^\\d{3}$")
    county_use_state: Literal["four_digit_local", "blank", "invalid_format", "not_in_source"]
    county_unit_proxy: int | None = Field(ge=0)
    county_unit_state: Literal[
        "positive",
        "zero",
        "unavailable_no_RM_observation",
        "ambiguous_multiple_RM_per_building",
        "invalid_RM_value",
        "incomplete_blank_RM_value",
        "unavailable_in_retained_county_fieldset",
        "not_in_source",
    ]
    source_code_relation: Literal["same_code", "different_code", "unavailable_comparison"]
    public_group_id: str | None = Field(pattern="^name_[a-f0-9]{24}$")
    public_name: str | None = Field(min_length=1, max_length=500)
    public_owner_type: Literal["business", "government", "other_organization"] | None
    public_tract_geoid: str | None = Field(pattern="^\\d{11}$")

    @model_validator(mode="after")
    def consistency(self):
        for value, state in [
            (self.nal_units, self.nal_unit_state),
            (self.county_unit_proxy, self.county_unit_state),
        ]:
            if state == "positive" and (value is None or value <= 0):
                raise ValueError("Inconsistent positive count")
            if state == "zero" and value != 0:
                raise ValueError("Inconsistent zero count")
            if state not in {"positive", "zero"} and value is not None:
                raise ValueError("Unavailable count has a value")
        if (self.public_group_id is None) != (self.public_name is None) or (
            self.public_group_id is None
        ) != (self.public_owner_type is None):
            raise ValueError("Incomplete public identity")
        if self.public_group_id is None and self.public_tract_geoid is not None:
            raise ValueError("Private record has public geometry linkage")
        if self.source_presence == "county_only" and (
            self.housing_membership != "unknown"
            or self.nal_use_state != "not_in_source"
            or self.nal_unit_state != "not_in_source"
            or (self.public_group_id is not None)
        ):
            raise ValueError("County-only record has NAL or public owner values")
        if self.source_presence == "nal_only" and self.county_use_state != "not_in_source":
            raise ValueError("Absent county observation has a value")
        if self.county == "leon" and self.county_unit_proxy is not None:
            raise ValueError("Leon county unit proxy is unavailable")
        return self


class SourceDates(Closed):
    nal_product: Literal["Retained 2026 FINAL NAL"] = "Retained 2026 FINAL NAL"
    assessment_basis: Literal["2026 assessment roll; January 1 valuation basis"] = (
        "2026 assessment roll; January 1 valuation basis"
    )
    duval_county_label: Literal["2026-09-01 extract label"] = "2026-09-01 extract label"
    leon_county_retained: Literal["2026-09-28 retained county attributes"] = (
        "2026-09-28 retained county attributes"
    )
    protection_observations: Literal[
        "Duval 2026-09-01; Leon 2026-09-28, 2026-09-30 and 2026-11-12 retained checks"
    ] = "Duval 2026-09-01; Leon 2026-09-28, 2026-09-30 and 2026-11-12 retained checks"
    field_effective_dates: Literal[
        "Unknown; retrieval, upload and edit dates are not field-effective dates"
    ] = "Unknown; retrieval, upload and edit dates are not field-effective dates"


class LookupManifest(Closed):
    schema_version: Literal["exact-parcel-metadata-v1"]
    scope_kind: Literal["retained_nonwithheld_exact_metadata"]
    withholding_rule_version: Literal["source-field-withholding-v1", "source-field-withholding-v2"]
    lookup_release_id: str = Field(pattern="^[a-f0-9]{64}$")
    release_id: str = Field(pattern="^[a-f0-9]{64}$")
    main_source_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    named_parcel_release_id: str = Field(pattern="^[a-f0-9]{64}$")
    database_file: Literal["lookup.sqlite"]
    database_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    columns: list[str]
    source_hashes: dict[str, str]
    row_counts: dict[str, int]
    dates: SourceDates
    limitations: list[str]


@dataclass(frozen=True)
class LookupConfig:
    manifest_path: Path
    expected_lookup_release_id: str


def encoded(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode()


def normalize(county, value):
    if county not in {"duval", "leon"} or not isinstance(value, str):
        raise ValueError("Invalid lookup input")
    value = value.strip().upper()
    if not value or len(value) > 80 or (not re.fullmatch("[A-Z0-9 ._/-]+", value)):
        raise ValueError("Invalid lookup input")
    return value.replace(" ", "") if county == "duval" else value


def unavailable():
    return HTTPException(503, "Parcel metadata is unavailable or inconsistent")


@contextmanager
def projection(config, snapshot, requested_lookup=None):
    fd = None
    conn = None
    try:
        location = Path(config.manifest_path).absolute()
        with safe.directory(location.parent) as parent:
            raw = safe.read_at(parent, location.name)
            m = LookupManifest.model_validate_json(raw)
            unsigned = m.model_dump(exclude={"lookup_release_id"})
            if (
                not config.expected_lookup_release_id
                or m.lookup_release_id != config.expected_lookup_release_id
                or hashlib.sha256(encoded(unsigned)).hexdigest() != m.lookup_release_id
                or (tuple(m.columns) != COLUMNS)
                or (m.release_id != snapshot.release_id)
                or (m.main_source_sha256 != snapshot.source_hashes["investigation"])
            ):
                raise ValueError("Unpinned or incompatible artifact")
            if requested_lookup is not None and requested_lookup != m.lookup_release_id:
                raise HTTPException(
                    409, "Parcel metadata changed; reload before looking up a record"
                )
            fd = os.open(
                m.database_file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent
            )
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("Regular artifact required")
            signature = file_signature(fd)
            verified_file(fd, signature, m.database_sha256)
            conn = sqlite3.connect(
                (
                    f"file:/proc/self/fd/{fd}"
                    if os.path.exists(f"/proc/self/fd/{fd}")
                    else "file:" + str(location.parent / m.database_file)
                )
                + "?mode=ro&immutable=1",
                uri=True,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=ON")
            if tuple(
                r["name"] for r in conn.execute("PRAGMA table_info(parcel_metadata)")
            ) != COLUMNS or {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            } != {"parcel_metadata"}:
                raise ValueError("Unexpected metadata schema")
            yield (conn, m)
            if file_signature(fd) != signature:
                raise ValueError("Artifact changed during lookup")
    except HTTPException:
        raise
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        raise unavailable() from None
    finally:
        if conn is not None:
            conn.close()
        if fd is not None:
            os.close(fd)


def create_router(config: LookupConfig | None = None, snapshot_getter: Callable = get_snapshot):
    selected = config or LookupConfig(
        Path(__file__).parent / "data/parcel_lookup/manifest.json", ""
    )
    router = APIRouter(prefix="/api/investigation/parcel-metadata", tags=["Exact parcel metadata"])

    def query(request, lookup=False):
        allowed = (
            {"release_id", "lookup_release_id", "county", "parcel_id"} if lookup else {"release_id"}
        )
        q = request.query_params
        if set(q) != allowed or any(len(q.getlist(k)) != 1 for k in q):
            raise HTTPException(422, "Invalid parcel metadata query")
        if any(not re.fullmatch("[a-f0-9]{64}", q[k]) for k in allowed if k.endswith("release_id")):
            raise HTTPException(422, "Invalid parcel metadata query")
        if lookup:
            try:
                normalize(q["county"], q["parcel_id"])
            except ValueError:
                raise HTTPException(422, "Invalid parcel metadata query") from None
        try:
            snapshot = snapshot_getter()
        except (OSError, ValueError, KeyError, TypeError):
            raise unavailable() from None
        if q["release_id"] != snapshot.release_id:
            raise HTTPException(409, "Release changed; reload before looking up a record")
        return (q, snapshot)

    @router.get("/meta")
    def metadata(request: Request):
        q, snapshot = query(request)
        with projection(selected, snapshot) as (_, m):
            return json_response(
                request,
                {
                    "schema_version": SCHEMA,
                    "scope_kind": SCOPE,
                    "release_id": m.release_id,
                    "lookup_release_id": m.lookup_release_id,
                    "main_source_sha256": m.main_source_sha256,
                    "named_parcel_release_id": m.named_parcel_release_id,
                    "withholding_rule_version": m.withholding_rule_version,
                    "dates": m.dates.model_dump(),
                    "limitations": m.limitations,
                    "lookup_mode": "county_and_exact_identifier_only",
                    "identity_scope": "Only organization names already on the public housing owner "
                    "list are shown; no other names appear",
                },
            )

    @router.get("/lookup")
    def lookup(request: Request):
        q, snapshot = query(request, True)
        with projection(selected, snapshot, q["lookup_release_id"]) as (conn, m):
            row = conn.execute(
                "SELECT * FROM parcel_metadata WHERE county=? AND parcel_id=?",
                (q["county"], normalize(q["county"], q["parcel_id"])),
            ).fetchone()
            if row is None:
                raise HTTPException(404, "Record not available")
            try:
                item = ParcelMetadata.model_validate(dict(row)).model_dump()
                if item["public_group_id"] is not None:
                    group = snapshot.groups.get(item["public_group_id"])
                    if (
                        group is None
                        or group["name"] != item["public_name"]
                        or group["owner_type"] != item["public_owner_type"]
                    ):
                        raise ValueError("Public owner list changed")
                    tract = item["public_tract_geoid"]
                    if tract is not None and (
                        tract not in snapshot.tracts
                        or snapshot.tracts[tract]["county"] != item["county"]
                    ):
                        raise ValueError("Public tract list changed")
            except (ValidationError, ValueError):
                raise unavailable() from None
            return json_response(
                request,
                {
                    "schema_version": SCHEMA,
                    "scope_kind": SCOPE,
                    "release_id": m.release_id,
                    "lookup_release_id": m.lookup_release_id,
                    "named_parcel_release_id": m.named_parcel_release_id,
                    "withholding_rule_version": m.withholding_rule_version,
                    "item": item,
                    "dates": m.dates.model_dump(),
                    "limitations": m.limitations,
                },
            )

    return router


router = create_router()
