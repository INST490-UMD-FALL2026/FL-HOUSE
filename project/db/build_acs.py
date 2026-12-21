"""Loads the Census American Community Survey tract tables into the tract_acs table, then works out
each tract's rent-burden figures, ranks and warning flags for the tract_burden table. It also
counts the housing parcels in each tract and logs tracts that have parcels but no Census data.
"""

from __future__ import annotations
import argparse
import hashlib
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from config import sources
from pipeline import db as pdb
from pipeline.analyze import burden
from pipeline.land import vrt
from pipeline.land import acs

PIPELINE_VERSION = "0.1.0"
TRACT_ACS_COLUMNS = [
    "tract_geoid",
    "county",
    "county_fips",
    "tract_name",
    "acs_vintage",
    "occupied_units",
    "renter_units",
    "population",
    "median_grapi",
    "median_grapi_moe",
    "grapi_topcoded",
    "grapi_suppressed",
    "median_gross_rent",
    "renter_median_income",
    "b25070_total",
    "b25070_not_computed",
    "b25070_denominator",
    "b25070_30_34",
    "b25070_35_39",
    "b25070_40_49",
    "b25070_50plus",
    "college_enrolled",
    "snapshot_id",
    "source_row_locator",
    "retrieved_at",
    "source_as_of_date",
    "pipeline_version",
]
TRACT_BURDEN_COLUMNS = [
    "tract_geoid",
    "formula_version",
    "share30_pct",
    "share30_moe_pp",
    "share50_pct",
    "share50_moe_pp",
    "cv_grapi",
    "cv_share30",
    "rank_grapi",
    "rank_share30",
    "index_two_part",
    "flag_cv_grapi",
    "flag_cv_share30",
    "flag_student25",
    "flag_low_renter_units",
    "housing_parcels",
    "housing_units",
    "tier_a_parcels",
    "all_parcels",
    "snapshot_id",
]
ACS_VINTAGE = "2020-2024"
AS_OF = date(2024, 12, 31)


def combined_sha(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.name.encode())
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


def latest_parcel_build(conn) -> str | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT p.build_id FROM parcel p JOIN snapshot s USING (snapshot_id) GROUP BY "
            "p.build_id ORDER BY max(s.retrieved_at) DESC, p.build_id DESC LIMIT 1"
        )
        row = cur.fetchone()
        return row[0] if row else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build ACS tract tables + burden index.")
    parser.add_argument("--apply-schema", action="store_true")
    parser.add_argument(
        "--snapshot", default=None, help="build id (default: <today>-acs-2020-2024)"
    )
    parser.add_argument(
        "--parcel-build", default=None, help="explicit parcel build used for the tract aggregates"
    )
    parser.add_argument("--dsn", default=None)
    args = parser.parse_args(argv)
    build_id = args.snapshot or f"{date.today().isoformat()}-acs-2020-2024"
    snapshot_id = f"{build_id}--acs-2024-5yr-tracts"
    retrieved_at = datetime.now(timezone.utc)
    source = sources.get("acs-2024-5yr-tracts")
    base = Path(sources.resolve_local(source))
    conn = pdb.connect(args.dsn)
    try:
        if args.apply_schema:
            pdb.apply_schema(conn)
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO pipeline_version (version, note) VALUES (%s, %s) ON CONFLICT "
                "(version) DO NOTHING",
                (PIPELINE_VERSION, "rent burden index"),
            )
            cur.execute(
                "\n                INSERT INTO snapshot\n                    (snapshot_id, "
                "build_id, source_id, source_url, source_as_of_date,\n                     "
                "archive_sha256, bytes, retrieved_at, pipeline_version, note)\n                "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)\n                ON CONFLICT "
                "(snapshot_id) DO NOTHING\n                ",
                (
                    snapshot_id,
                    build_id,
                    source.id,
                    source.url,
                    AS_OF,
                    combined_sha(sorted(base.glob("*.csv"))),
                    sum(p.stat().st_size for p in base.glob("*.csv")),
                    retrieved_at,
                    PIPELINE_VERSION,
                    source.as_of_label,
                ),
            )
            cur.execute(
                "INSERT INTO pipeline_run (pipeline_version, command, started_at) VALUES (%s, %s, "
                "%s) RETURNING run_id",
                (PIPELINE_VERSION, " ".join(sys.argv), datetime.now(timezone.utc)),
            )
            run_id = cur.fetchone()[0]
        tracts = acs.load_tracts(base)
        metrics = burden.compute(tracts, vrt.share30_replicates())
        parcel_build = args.parcel_build or latest_parcel_build(conn)
        housing_counts: dict[str, tuple] = {}
        if parcel_build:
            with conn.cursor() as cur:
                cur.execute(
                    "\n                    SELECT tract_geoid,\n                           "
                    "count(*) FILTER (WHERE housing_membership = 'yes'),\n                         "
                    "  coalesce(sum(units) FILTER (WHERE housing_membership = 'yes'), 0),\n        "
                    "                   count(*) FILTER (WHERE tier = 'A'),\n                      "
                    "     count(*)\n                    FROM parcel\n                    WHERE "
                    "build_id = %s AND tract_geoid IS NOT NULL\n                    GROUP BY "
                    "tract_geoid\n                    ",
                    (parcel_build,),
                )
                housing_counts = {r[0]: r[1:] for r in cur.fetchall()}
        missing_tracts = sorted(t for t in housing_counts if t not in tracts)
        exceptions = []
        if missing_tracts:
            with conn.cursor() as cur:
                cur.execute(
                    "\n                    SELECT tract_geoid, county, count(*), min(parcel_id)\n  "
                    "                  FROM parcel\n                    WHERE build_id = %s AND "
                    "tract_geoid = ANY(%s)\n                    GROUP BY tract_geoid, county\n     "
                    "               ",
                    (parcel_build, missing_tracts),
                )
                for tract_geoid, county, n, sample in cur.fetchall():
                    exceptions.append(
                        (
                            snapshot_id,
                            "tract_not_in_acs",
                            county,
                            None,
                            "acs-2024-5yr-tracts",
                            f"geo:{tract_geoid}",
                            json.dumps({"parcels": n, "sample_parcel_id": sample}),
                        )
                    )
        with conn.cursor() as cur:
            cur.execute("DELETE FROM exception WHERE source_id = %s", ("acs-2024-5yr-tracts",))
            cur.execute("DELETE FROM tract_burden")
            cur.execute("DELETE FROM tract_acs")
        acs_rows = [
            (
                t.tract_geoid,
                t.county,
                t.county_fips,
                None,
                ACS_VINTAGE,
                t.occupied_units,
                t.renter_units,
                t.population,
                t.median_grapi,
                t.median_grapi_moe,
                t.grapi_topcoded,
                t.grapi_suppressed,
                t.median_gross_rent,
                t.renter_median_income,
                t.b25070_total,
                t.b25070_not_computed,
                t.b25070_denominator,
                t.b25070_30_34,
                t.b25070_35_39,
                t.b25070_40_49,
                t.b25070_50plus,
                t.college_enrolled,
                snapshot_id,
                f"geo:{t.tract_geoid}",
                retrieved_at,
                AS_OF,
                PIPELINE_VERSION,
            )
            for t in tracts.values()
        ]
        pdb.copy_rows(conn, "tract_acs", TRACT_ACS_COLUMNS, acs_rows)
        burden_rows = []
        for geoid, m in metrics.items():
            counts = housing_counts.get(geoid, (0, 0, 0, 0))
            burden_rows.append(
                (
                    geoid,
                    burden.FORMULA_VERSION,
                    m.share30_pct,
                    m.share30_moe_pp,
                    m.share50_pct,
                    m.share50_moe_pp,
                    m.cv_grapi,
                    m.cv_share30,
                    m.rank_grapi,
                    m.rank_share30,
                    m.index_two_part,
                    m.flag_cv_grapi,
                    m.flag_cv_share30,
                    m.flag_student25,
                    m.flag_low_renter_units,
                    counts[0],
                    counts[1],
                    counts[2],
                    counts[3],
                    snapshot_id,
                )
            )
        pdb.copy_rows(conn, "tract_burden", TRACT_BURDEN_COLUMNS, burden_rows)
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
        counts = {
            "tracts": len(tracts),
            "burden_rows": len(burden_rows),
            "with_index": sum(1 for m in metrics.values() if m.index_two_part is not None),
            "parcel_build": parcel_build,
            "tracts_not_in_acs": len(missing_tracts),
            "exception_rows": len(exceptions),
            "formula_version": burden.FORMULA_VERSION,
        }
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE pipeline_run SET finished_at = %s, status = 'ok', counts = %s WHERE run_id "
                "= %s",
                (datetime.now(timezone.utc), json.dumps(counts), run_id),
            )
        conn.commit()
        print(f"acs: {counts}")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
