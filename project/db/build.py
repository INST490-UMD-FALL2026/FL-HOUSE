"""Loads the Duval and Leon property roll files from the Florida Department of Revenue into the
parcel table, recording each property's housing type, owner type, rental status and starting
confidence tier. Rows with a missing use code, a missing tract or a repeated parcel ID are also
logged in the exception table.
"""

from __future__ import annotations
import argparse
import hashlib
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from config import sources, tiers, use_codes
from pipeline import db as pdb, releases
from pipeline.land import nal
from pipeline.normalize import classifications

PIPELINE_VERSION = "0.1.0"
PARCEL_COLUMNS = [
    "snapshot_id",
    "build_id",
    "county",
    "county_fips",
    "dor_county_code",
    "parcel_id",
    "parcel_id_raw",
    "dor_use_code",
    "dor_uc_mapped",
    "housing_membership",
    "just_value",
    "assessed_value",
    "land_value",
    "assessment_year",
    "year_built",
    "living_area",
    "units",
    "owner_name_raw",
    "owner_mailing_address",
    "homestead_exemption",
    "owner_type",
    "owner_type_basis",
    "rental_status",
    "rental_basis",
    "classification_version",
    "owner_mailing_city",
    "owner_mailing_state",
    "owner_mailing_zip",
    "situs_address",
    "tract_geoid",
    "tier",
    "tier_reasons",
    "source_row_locator",
    "retrieved_at",
    "source_as_of_date",
    "pipeline_version",
]
EXCEPTION_CATEGORIES = {
    "missing_use_code": "DOR use code blank or unparseable; housing membership unknown",
    "duplicate_parcel": "same normalized parcel id appeared more than once in one source",
    "missing_tract": "census block missing or too short to derive a tract GEOID",
}


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_version(conn, version: str, note: str | None = None) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO pipeline_version (version, note) VALUES (%s, %s) ON CONFLICT (version) DO "
            "NOTHING",
            (version, note),
        )


def _assert_snapshot_bytes(cur, snapshot_id: str, archive_sha: str) -> None:
    cur.execute("SELECT archive_sha256 FROM snapshot WHERE snapshot_id = %s", (snapshot_id,))
    row = cur.fetchone()
    if row and row[0] != archive_sha:
        raise ValueError(
            f"{snapshot_id}: raw bytes changed since the snapshot was recorded (stored {row[0][:16]}..., now {archive_sha[:16]}...); use a new build date"
        )


def load_nal_source(conn, source: sources.Source, build_id: str, retrieved_at, as_of) -> dict:
    releases.assert_mutable(conn, build_id)
    snapshot_id = f"{build_id}--{source.id}"
    path = sources.resolve_local(source)
    if not path.exists():
        raise FileNotFoundError(f"{source.id}: raw file missing at {path}")
    archive_sha = sha256_of(path)
    with conn.cursor() as cur:
        cur.execute(
            "\n            INSERT INTO snapshot\n                (snapshot_id, build_id, "
            "source_id, source_url, source_as_of_date,\n                 archive_sha256, bytes, "
            "retrieved_at, pipeline_version, note)\n            VALUES (%s, %s, %s, %s, %s, %s, "
            "%s, %s, %s, %s)\n            ON CONFLICT (snapshot_id) DO NOTHING\n            ",
            (
                snapshot_id,
                build_id,
                source.id,
                source.url,
                as_of,
                archive_sha,
                path.stat().st_size,
                retrieved_at,
                PIPELINE_VERSION,
                source.as_of_label,
            ),
        )
        _assert_snapshot_bytes(cur, snapshot_id, archive_sha)
        cur.execute(
            "DELETE FROM parcel WHERE snapshot_id = %s AND county = %s",
            (snapshot_id, source.county),
        )
        cur.execute(
            "DELETE FROM exception WHERE snapshot_id = %s AND source_id = %s",
            (snapshot_id, source.id),
        )
    seen: set[str] = set()
    exceptions: list[tuple] = []
    stats = {
        "rows": 0,
        "housing_yes": 0,
        "housing_no": 0,
        "housing_unknown": 0,
        "missing_use_code": 0,
        "missing_tract": 0,
        "duplicate_parcel": 0,
        "tiers": {"A": 0, "B": 0, "C": 0, "D": 0},
    }

    def rows():
        for row, raw_use in nal.iter_nal_rows(path, source.county):
            stats["rows"] += 1
            use_code = use_codes.normalize_dor_code(row.dor_use_code)
            membership = use_codes.membership(row.dor_use_code)
            parcel_id = nal.normalize_parcel_id(row.parcel_id_raw, source.county)
            tract = nal.tract_geoid_from_census_block(row.census_block)
            if membership == "yes":
                stats["housing_yes"] += 1
            elif membership == "no":
                stats["housing_no"] += 1
            else:
                stats["housing_unknown"] += 1
                stats["missing_use_code"] += 1
                exceptions.append(
                    (
                        snapshot_id,
                        "missing_use_code",
                        source.county,
                        parcel_id,
                        source.id,
                        row.source_row_locator,
                        json.dumps({"raw_use_code": raw_use}),
                    )
                )
            if tract is None:
                stats["missing_tract"] += 1
                exceptions.append(
                    (
                        snapshot_id,
                        "missing_tract",
                        source.county,
                        parcel_id,
                        source.id,
                        row.source_row_locator,
                        json.dumps({"census_block": row.census_block}),
                    )
                )
            if parcel_id in seen:
                stats["duplicate_parcel"] += 1
                exceptions.append(
                    (
                        snapshot_id,
                        "duplicate_parcel",
                        source.county,
                        parcel_id,
                        source.id,
                        row.source_row_locator,
                        json.dumps({"parcel_id_raw": row.parcel_id_raw}),
                    )
                )
            else:
                seen.add(parcel_id)
            tier, reasons = tiers.assign_tier(
                dor_code=use_code, owner_name=row.owner_name_raw, join_ok=tract is not None
            )
            stats["tiers"][tier] += 1
            owner_kind, owner_basis = classifications.owner_type(row.owner_name_raw)
            rental, rental_basis = classifications.rental_status(
                housing=membership,
                homestead_exemption=row.homestead_exemption,
                units=row.units,
                use_code=use_code,
                mailing_address=row.owner_mailing_address,
                situs_address=row.situs_address,
                homestead_just_value=row.homestead_just_value,
            )
            yield (
                snapshot_id,
                build_id,
                source.county,
                source.fips,
                source.dor_county_code,
                parcel_id,
                row.parcel_id_raw,
                use_code,
                use_code if use_code in use_codes.DOR_CODES else None,
                membership,
                row.just_value,
                row.assessed_value,
                row.land_value,
                row.assessment_year,
                row.year_built,
                row.living_area,
                row.units,
                row.owner_name_raw,
                row.owner_mailing_address,
                row.homestead_exemption,
                owner_kind,
                owner_basis,
                rental,
                rental_basis,
                classifications.VERSION,
                row.owner_mailing_city,
                row.owner_mailing_state,
                row.owner_mailing_zip,
                row.situs_address,
                tract,
                tier,
                reasons,
                row.source_row_locator,
                retrieved_at,
                as_of,
                PIPELINE_VERSION,
            )

    loaded = pdb.copy_rows(conn, "parcel", PARCEL_COLUMNS, rows())
    if exceptions:
        pdb.copy_rows(
            conn,
            "exception",
            (
                "snapshot_id",
                "category",
                "county",
                "parcel_id",
                "source_id",
                "row_locator",
                "details",
            ),
            exceptions,
        )
    stats["exceptions"] = len(exceptions)
    stats["archive_sha256"] = archive_sha
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build FL-HOUSE tables from saved raw snapshots.")
    parser.add_argument("--source", action="append", default=[], help="source id (repeatable)")
    parser.add_argument("--snapshot", default=None, help="snapshot id (default: <today>-dor-2026p)")
    parser.add_argument("--apply-schema", action="store_true", help="apply db/schema.sql first")
    parser.add_argument("--dsn", default=None)
    args = parser.parse_args(argv)
    source_ids = args.source or ["dor-nal-duval", "dor-nal-leon"]
    build_id = args.snapshot or f"{date.today().isoformat()}-dor-2026p"
    retrieved_at = datetime.now(timezone.utc)
    as_of = date(2026, 1, 1)
    conn = pdb.connect(args.dsn)
    try:
        if args.apply_schema:
            pdb.apply_schema(conn)
        ensure_version(conn, PIPELINE_VERSION, "initial data load")
        with conn.cursor() as cur:
            cur.execute(
                "\n                INSERT INTO pipeline_run (pipeline_version, command, "
                "started_at)\n                VALUES (%s, %s, %s) RETURNING run_id\n               "
                " ",
                (PIPELINE_VERSION, " ".join(sys.argv), datetime.now(timezone.utc)),
            )
            run_id = cur.fetchone()[0]
        counts: dict[str, dict] = {}
        try:
            for source_id in source_ids:
                source = sources.get(source_id)
                if source.kind != "nal":
                    print(f"skip {source_id}: loader for kind={source.kind} not implemented yet")
                    continue
                stats = load_nal_source(conn, source, build_id, retrieved_at, as_of)
                counts[source_id] = stats
                print(
                    f"{source_id}: rows={stats['rows']} housing_yes={stats['housing_yes']} unknown={stats['housing_unknown']} tiers={stats['tiers']} exceptions={stats['exceptions']}"
                )
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE pipeline_run SET finished_at = %s, status = 'ok', counts = %s WHERE "
                    "run_id = %s",
                    (datetime.now(timezone.utc), json.dumps(counts), run_id),
                )
            conn.commit()
        except Exception as exc:
            conn.rollback()
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE pipeline_run SET finished_at = %s, status = 'failed', error = %s WHERE "
                    "run_id = %s",
                    (datetime.now(timezone.utc), str(exc)[:4000], run_id),
                )
            conn.commit()
            raise
    finally:
        conn.close()
    print(f"build={build_id} pipeline_version={PIPELINE_VERSION}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
