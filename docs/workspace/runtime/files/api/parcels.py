"""API routes under /api/investigation/parcels for housing parcels owned by named organizations: a
filtered and paged list, single-parcel lookup, CSV download, and parcel outlines, all read from
the saved parcels.sqlite file. Filters include county, owner, tract, evidence tier, match
status, use code, map area, and sale period.
"""

from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
import csv, hashlib, io, json, math, os, sqlite3, stat
from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from api.investigation import get_snapshot, json_response, csv_cell
from scripts import rebuild_candidate as safe
from config.tiers import TIER_LABELS

router = APIRouter(prefix="/api/investigation/parcels", tags=["Public parcels"])
COLUMNS = (
    "county",
    "parcel_id",
    "group_id",
    "tract_geoid",
    "use_code",
    "units",
    "tier",
    "match_status",
    "geometry_status",
)
County = Literal["duval", "leon"]
Tier = Literal["A", "B", "C", "D"]
Match = Literal["unique", "ambiguous", "none", "not_observed", "conflicting"]
EXPECTED_PARCEL_RELEASE = "8c593abd7c8d4866e025733bee61e618b38c43289f93606310a382561ae45402"
MANIFEST_FIELDS = {
    "schema_version",
    "release_id",
    "scope_kind",
    "database_file",
    "database_sha256",
    "parcel_release_id",
    "counties",
    "source_hashes",
    "protection",
    "dates",
    "limitations",
    "columns",
}
GEOMETRY_COLUMNS = ("county", "parcel_id", "min_lon", "min_lat", "max_lon", "max_lat", "geometry")
TRANSFER_COLUMNS = ("county", "parcel_id", "period", "cohort", "event_count")
TransferPeriod = Literal["2012-2019", "2020-2022", "2023-2026 partial"]
TransferCohort = Literal["all_recorded", "county_deed_candidates"]


class ParcelQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    release_id: str = Field(pattern="^[a-f0-9]{64}$")
    parcel_release_id: str = Field(pattern="^[a-f0-9]{64}$")
    county: County | None = None
    group_id: str | None = Field(default=None, pattern="^name_[a-f0-9]{24}$")
    tract_geoid: str | None = Field(default=None, pattern="^\\d{11}$")
    tier: list[Tier] = Field(default_factory=list, max_length=4)
    match_status: list[Match] = Field(default_factory=list, max_length=5)
    use_code: Literal["001", "002", "003", "004", "005", "008"] | None = None
    bbox: str | None = Field(default=None, max_length=120)
    transfer_period: TransferPeriod | None = None
    transfer_cohort: TransferCohort = "all_recorded"
    page: int = Field(default=1, ge=1, le=100000)
    page_size: int = Field(default=50, ge=1, le=100)

    @model_validator(mode="after")
    def validate_scope(self):
        if self.county is None and self.group_id is None:
            raise ValueError("County is required unless a recorded-name group is selected")
        self.tier = sorted(set(self.tier))
        self.match_status = sorted(set(self.match_status))
        bbox_values(self.bbox)
        if self.transfer_period is None and self.transfer_cohort != "all_recorded":
            raise ValueError("transfer_cohort requires transfer_period")
        return self

    def scope(self):
        return self.model_dump(
            exclude={"release_id", "parcel_release_id", "page", "page_size", "bbox"}
        ) | {
            "bbox": bbox_values(self.bbox),
            "bbox_basis": "checked_geometry_bounds_intersection" if self.bbox is not None else None,
            "scope_kind": "public_named_housing_only",
            "order": ["county", "parcel_id"],
            "group_cohort_filters_applied": False,
            "tract_basis": "record_assigned_tract" if self.tract_geoid else None,
            "transfer_basis": "current_public_parcel_had_retained_transfer_not_current_owner_purchase"
            if self.transfer_period is not None
            else None,
        }


class LookupQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    release_id: str = Field(pattern="^[a-f0-9]{64}$")
    parcel_release_id: str = Field(pattern="^[a-f0-9]{64}$")
    county: County
    parcel_id: str = Field(min_length=1, max_length=80, pattern="^[A-Za-z0-9 ._/-]+$")


def bbox_values(raw):
    if raw is None:
        return None
    try:
        values = [float(x) for x in raw.split(",")]
    except (ValueError, AttributeError):
        raise ValueError("Bounding box requires four finite coordinates") from None
    if len(values) != 4 or not all(math.isfinite(x) for x in values):
        raise ValueError("Bounding box requires four finite coordinates")
    west, south, east, north = values
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("Bounding box coordinates are out of order or range")
    return values


def file_signature(fd):
    st = os.fstat(fd)
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


@lru_cache(maxsize=32)
def verified_file(fd, signature, expected):
    if file_signature(fd) != signature:
        raise ValueError("Artifact changed before verification")
    os.lseek(fd, 0, os.SEEK_SET)
    h = hashlib.sha256()
    while chunk := os.read(fd, 1048576):
        h.update(chunk)
    if h.hexdigest() != expected or file_signature(fd) != signature:
        raise ValueError("Artifact changed or hash mismatched")
    return True


def encoded(body):
    return json.dumps(
        body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode()


def unavailable():
    return HTTPException(503, "Parcel data is unavailable or inconsistent")


@contextmanager
def projection(release_id, parcel_release_id=None):
    snapshot = get_snapshot()
    if release_id != snapshot.release_id:
        raise HTTPException(409, "Release mismatch; reload the workspace")
    location = Path(
        os.environ.get(
            "FLHOUSE_PARCEL_PROJECTION", Path(__file__).parent / "data/parcels/manifest.json"
        )
    ).absolute()
    fd = None
    conn = None
    try:
        with safe.directory(location.parent) as parent:
            raw = safe.read_at(parent, location.name)
            m = json.loads(raw)
            expected = m["parcel_release_id"]
            unsigned = {k: v for k, v in m.items() if k != "parcel_release_id"}
            selected_pin = os.environ.get("FLHOUSE_PARCEL_RELEASE_ID", EXPECTED_PARCEL_RELEASE)
            if (
                not selected_pin
                or selected_pin != expected
                or (not MANIFEST_FIELDS <= set(m))
                or set(m) - MANIFEST_FIELDS - {"geometry", "transfers"}
            ):
                raise ValueError("Parcel projection is not explicitly pinned")
            if (
                hashlib.sha256(encoded(unsigned)).hexdigest() != expected
                or m["database_file"] != "parcels.sqlite"
                or m["schema_version"] != "public-parcels-v1"
                or (m["scope_kind"] != "public_named_housing_only")
                or (tuple(m["columns"]) != COLUMNS)
            ):
                raise ValueError("Manifest invalid")
            if m["release_id"] != snapshot.release_id:
                raise ValueError("Parcel data was built for a different main release")
            if parcel_release_id is not None and parcel_release_id != expected:
                raise HTTPException(409, "Parcel release mismatch; reload the parcel register")
            fd = os.open(
                "parcels.sqlite", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent
            )
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("Only regular artifact files are accepted")
            signature = file_signature(fd)
            verified_file(fd, signature, m["database_sha256"])
            conn = sqlite3.connect(
                (
                    f"file:/proc/self/fd/{fd}"
                    if os.path.exists(f"/proc/self/fd/{fd}")
                    else "file:" + str(location.parent / "parcels.sqlite")
                )
                + "?mode=ro&immutable=1",
                uri=True,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=ON")
            cols = tuple(x["name"] for x in conn.execute("PRAGMA table_info(public_parcel)"))
            if cols != COLUMNS:
                raise ValueError("Schema mismatch")
            yield (conn, m, snapshot)
            if file_signature(fd) != signature:
                raise ValueError("Artifact changed during query")
    except HTTPException:
        raise
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        raise unavailable() from None
    finally:
        if conn is not None:
            conn.close()
        if fd is not None:
            os.close(fd)


def where(query, snapshot):
    if query.group_id and query.group_id not in snapshot.groups:
        raise HTTPException(404, "Record not available")
    if query.tract_geoid:
        tract = snapshot.tracts.get(query.tract_geoid)
        if not tract or (query.county and tract["county"] != query.county):
            raise HTTPException(422, "Tract and county scope are inconsistent")
    clauses = []
    params = []
    for key in ("county", "group_id", "tract_geoid", "use_code"):
        value = getattr(query, key)
        if value is not None:
            clauses.append(key + "=?")
            params.append(value)
    for key in ("tier", "match_status"):
        values = getattr(query, key)
        if values:
            clauses.append(key + " IN (" + ",".join("?" for _ in values) + ")")
            params.extend(values)
    bbox = bbox_values(query.bbox)
    if bbox is not None:
        west, south, east, north = bbox
        clauses.append(
            "EXISTS(SELECT 1 FROM parcel_geometry g WHERE g.county=public_parcel.county AND "
            "g.parcel_id=public_parcel.parcel_id AND g.max_lon>=? AND g.min_lon<=? AND "
            "g.max_lat>=? AND g.min_lat<=?)"
        )
        params.extend([west, east, south, north])
    if query.transfer_period is not None:
        clauses.append(
            "EXISTS(SELECT 1 FROM parcel_transfer t WHERE t.county=public_parcel.county AND "
            "t.parcel_id=public_parcel.parcel_id AND t.period=? AND t.cohort=?)"
        )
        params.extend([query.transfer_period, query.transfer_cohort])
    return (" WHERE " + " AND ".join(clauses), params)


def require_geometry(conn, manifest):
    if (
        not isinstance(manifest.get("geometry"), dict)
        or manifest["geometry"].get("status") != "automated_source_geometry_checked"
    ):
        raise HTTPException(503, "Parcel geometry is unavailable")
    columns = tuple(x["name"] for x in conn.execute("PRAGMA table_info(parcel_geometry)"))
    if columns != GEOMETRY_COLUMNS:
        raise unavailable()


def require_transfers(conn, manifest):
    if (
        not isinstance(manifest.get("transfers"), dict)
        or manifest["transfers"].get("version") != "public-parcel-transfer-membership-v1"
    ):
        raise HTTPException(503, "Parcel transfer data is unavailable")
    columns = tuple(x["name"] for x in conn.execute("PRAGMA table_info(parcel_transfer)"))
    if columns != TRANSFER_COLUMNS:
        raise unavailable()


def require_selection(conn, m, query):
    if query.bbox is not None:
        require_geometry(conn, m)
    if query.transfer_period is not None:
        require_transfers(conn, m)


def transfer_counts(conn, query, sql, params):
    if query.transfer_period is None:
        return {}
    rows = conn.execute(
        "SELECT county,parcel_id,event_count FROM parcel_transfer WHERE period=? AND cohort=? "
        "AND(county,parcel_id)IN(SELECT county,parcel_id FROM public_parcel" + sql + ")",
        [query.transfer_period, query.transfer_cohort, *params],
    )
    return {(r["county"], r["parcel_id"]): r["event_count"] for r in rows}


def transfer_evidence(conn, m, snapshot, query, sql, params):
    if query.transfer_period is None:
        return None
    baseline = query.model_copy(update={"transfer_period": None, "transfer_cohort": "all_recorded"})
    base_sql, base_params = where(baseline, snapshot)
    before = counts(conn, base_sql, base_params)["parcels"]
    events = transfer_counts(conn, query, sql, params)
    return {
        "period": query.transfer_period,
        "cohort": query.transfer_cohort,
        "current_public_parcels_before_period_filter": before,
        "current_public_parcels_with_matching_event": len(events),
        "parcels_without_matching_retained_event_in_selected_period_and_cohort": before
        - len(events),
        "retained_event_keys": sum(events.values()),
        "basis": m["transfers"]["basis"],
        "limitations": m["transfers"]["limitations"],
    }


def counts(conn, sql, params):
    row = conn.execute(
        "SELECT count(*) AS parcels,coalesce(sum(units),0) AS known_units,sum(units IS NULL) AS "
        "missing_unit_parcels,count(DISTINCT group_id) AS groups FROM public_parcel" + sql,
        params,
    ).fetchone()
    return {
        "parcels": row["parcels"],
        "known_units": row["known_units"],
        "missing_unit_parcels": row["missing_unit_parcels"] or 0,
        "groups": row["groups"],
    }


@router.get("/meta")
def metadata(request: Request, release_id: str):
    with projection(release_id) as (_, m, _snapshot):
        public = {k: v for k, v in m.items() if k not in {"database_file"}}
        public.update(
            evidence_tier_labels=TIER_LABELS,
            human_review_status="unvalidated",
            registry_match_status_is_not_accuracy=True,
        )
        return json_response(request, public)


@router.get("/lookup")
def lookup(request: Request, query: Annotated[LookupQuery, Query()]):
    with projection(query.release_id, query.parcel_release_id) as (conn, m, _):
        key = query.parcel_id.strip().upper()
        if query.county == "duval":
            key = key.replace(" ", "")
        row = conn.execute(
            "SELECT * FROM public_parcel WHERE county=? AND parcel_id=?", (query.county, key)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Record not available")
        return json_response(
            request,
            {
                "release_id": m["release_id"],
                "parcel_release_id": m["parcel_release_id"],
                "scope_kind": m["scope_kind"],
                "item": dict(row),
            },
        )


@router.get("/export.csv")
def export_csv(request: Request, query: Annotated[ParcelQuery, Query()]):
    with projection(query.release_id, query.parcel_release_id) as (conn, m, snapshot):
        require_selection(conn, m, query)
        sql, params = where(query, snapshot)
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        events = transfer_counts(conn, query, sql, params)
        extra = (
            ("transfer_period", "transfer_cohort", "retained_event_count")
            if query.transfer_period is not None
            else ()
        )
        writer.writerow(COLUMNS + extra)
        for r in conn.execute(
            "SELECT * FROM public_parcel" + sql + " ORDER BY county,parcel_id", params
        ):
            values = list(r)
            if extra:
                values.extend(
                    [
                        query.transfer_period,
                        query.transfer_cohort,
                        events[r["county"], r["parcel_id"]],
                    ]
                )
            writer.writerow(csv_cell(v) for v in values)
        raw = stream.getvalue().encode()
        digest = hashlib.sha256(raw).hexdigest()
        etag = '"' + digest + '"'
        headers = {
            "ETag": etag,
            "Cache-Control": "private, no-cache",
            "X-Investigation-Release": m["release_id"],
            "X-Parcel-Release": m["parcel_release_id"],
            "X-Parcel-Scope": encoded(query.scope()).decode(),
            "Content-Disposition": f'attachment; filename="flhouse-public-parcels-{digest[:12]}.csv"',
        }
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=headers)
        return Response(raw, media_type="text/csv", headers=headers)


@router.get("/geometry")
def geometry(request: Request, query: Annotated[ParcelQuery, Query()]):
    with projection(query.release_id, query.parcel_release_id) as (conn, m, snapshot):
        require_geometry(conn, m)
        require_selection(conn, m, query)
        sql, params = where(query, snapshot)
        summary = counts(conn, sql, params)
        status = {
            r[0]: r[1]
            for r in conn.execute(
                "SELECT geometry_status,count(*) FROM public_parcel"
                + sql
                + " GROUP BY geometry_status",
                params,
            )
        }
        total = status.get("reviewed", 0)
        pages = math.ceil(total / query.page_size)
        rows = conn.execute(
            "SELECT * FROM public_parcel"
            + sql
            + " AND geometry_status='reviewed' ORDER BY county,parcel_id LIMIT ? OFFSET ?",
            [*params, query.page_size, (query.page - 1) * query.page_size],
        ).fetchall()
        features = []
        for row in rows:
            item = dict(row)
            g = conn.execute(
                "SELECT geometry FROM parcel_geometry WHERE county=? AND parcel_id=?",
                (row["county"], row["parcel_id"]),
            ).fetchone()
            if g is None:
                raise unavailable()
            shape = json.loads(g["geometry"])
            if set(shape) != {"type", "coordinates"} or shape["type"] not in {
                "Polygon",
                "MultiPolygon",
            }:
                raise unavailable()
            features.append(
                {
                    "type": "Feature",
                    "id": row["county"] + ":" + row["parcel_id"],
                    "properties": item,
                    "geometry": shape,
                }
            )
        return json_response(
            request,
            {
                "schema_version": "public-parcel-geometry-v1",
                "release_id": m["release_id"],
                "parcel_release_id": m["parcel_release_id"],
                "scope": query.scope(),
                "total": total,
                "page": query.page,
                "page_size": query.page_size,
                "total_pages": pages,
                "has_more": query.page < pages,
                "counts": summary,
                "geometry_coverage": {
                    "eligible_parcels": summary["parcels"],
                    "checked_polygons": total,
                    "not_shown_without_checked_geometry": summary["parcels"] - total,
                    "states": status,
                    "page_features": len(features),
                },
                "transfer_evidence": transfer_evidence(conn, m, snapshot, query, sql, params),
                "dates": m["dates"],
                "geo": {"type": "FeatureCollection", "features": features},
                "limitations": m["geometry"]["limitations"],
            },
        )


@router.get("")
def parcels(request: Request, query: Annotated[ParcelQuery, Query()]):
    with projection(query.release_id, query.parcel_release_id) as (conn, m, snapshot):
        require_selection(conn, m, query)
        sql, params = where(query, snapshot)
        summary = counts(conn, sql, params)
        total = summary["parcels"]
        pages = math.ceil(total / query.page_size)
        rows = conn.execute(
            "SELECT * FROM public_parcel" + sql + " ORDER BY county,parcel_id LIMIT ? OFFSET ?",
            [*params, query.page_size, (query.page - 1) * query.page_size],
        ).fetchall()
        return json_response(
            request,
            {
                "schema_version": m["schema_version"],
                "release_id": m["release_id"],
                "parcel_release_id": m["parcel_release_id"],
                "scope": query.scope(),
                "total": total,
                "page": query.page,
                "page_size": query.page_size,
                "total_pages": pages,
                "has_more": query.page < pages,
                "counts": summary,
                "transfer_evidence": transfer_evidence(conn, m, snapshot, query, sql, params),
                "items": [dict(r) for r in rows],
            },
        )
