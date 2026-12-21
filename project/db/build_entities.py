"""Matches business owner names in the parcel table to company names in the Sunbiz corporation
file, and saves the possible matches and each property's result (one match, several or none). It
then moves properties with exactly one match to tier B and those with several to tier D, and
writes match rates by county to data/build/entity_match_report.json.
"""

from __future__ import annotations
import argparse
import hashlib
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from config import sources
from pipeline import db as pdb, releases
from pipeline.land import sunbiz
from pipeline.normalize import names
from pipeline.resolve import entities

PIPELINE_VERSION = "0.1.0"
SUNBIZ_AS_OF = date(2026, 7, 10)
CANDIDATE_COLUMNS = ["match_key", "cor_number", "cor_name", "status", "filing_type", "snapshot_id"]
LINK_COLUMNS = [
    "snapshot_id",
    "build_id",
    "county",
    "parcel_id",
    "name_raw",
    "match_key",
    "match_status",
    "candidate_id",
    "rules_version",
]


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def latest_build(conn) -> str:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT p.build_id FROM parcel p JOIN snapshot s USING (snapshot_id) GROUP BY "
            "p.build_id ORDER BY max(s.retrieved_at) DESC, p.build_id DESC LIMIT 1"
        )
        row = cur.fetchone()
    if row is None:
        raise SystemExit("no parcel build found; run db.build first")
    return row[0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Sunbiz entity candidates and owner links.")
    parser.add_argument("--build", default=None, help="parcel build id (default: newest)")
    parser.add_argument("--snapshot", default=None)
    parser.add_argument("--zip", default=None, help="override cordata.zip path")
    parser.add_argument("--limit", type=int, default=None, help="bounded record count (dev)")
    parser.add_argument("--apply-schema", action="store_true")
    parser.add_argument(
        "--retier-only",
        action="store_true",
        help="reapply parcel tiers from existing owner_link rows (no Sunbiz stream)",
    )
    parser.add_argument("--dsn", default=None)
    args = parser.parse_args(argv)
    build_id = args.build
    snapshot_id = args.snapshot
    source = sources.get("sunbiz-corp")
    zip_path = Path(args.zip) if args.zip else Path(source.local_path)
    if not zip_path.exists():
        raise SystemExit(f"Sunbiz archive not found: {zip_path}")
    conn = pdb.connect(args.dsn)
    try:
        if args.apply_schema:
            pdb.apply_schema(conn)
        build_id = build_id or latest_build(conn)
        releases.assert_mutable(conn, build_id)
        snapshot_id = snapshot_id or f"{build_id}-sunbiz-quarterly"
        if args.retier_only:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE parcel SET tier='D', tier_reasons=ARRAY['missing_use_code'] WHERE "
                    "build_id=%s AND housing_membership='unknown'",
                    (build_id,),
                )
                cur.execute(
                    "UPDATE parcel p SET tier='A', tier_reasons='{}' WHERE p.build_id=%s AND "
                    "p.tier IN ('A','B')",
                    (build_id,),
                )
                cur.execute(
                    "UPDATE parcel p SET tier='B', tier_reasons='{}' FROM owner_link l WHERE "
                    "l.build_id=p.build_id AND l.county=p.county AND l.parcel_id=p.parcel_id AND "
                    "l.match_status='unique' AND p.build_id=%s AND p.tier='A'",
                    (build_id,),
                )
                cur.execute(
                    "UPDATE parcel p SET tier='D', tier_reasons=ARRAY['ambiguous_match'] FROM "
                    "owner_link l WHERE l.build_id=p.build_id AND l.county=p.county AND "
                    "l.parcel_id=p.parcel_id AND l.match_status='ambiguous' AND p.build_id=%s AND "
                    "p.tier IN ('A','B')",
                    (build_id,),
                )
            conn.commit()
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT county, tier, count(*) FROM parcel WHERE build_id=%s GROUP BY 1,2 "
                    "ORDER BY 1,2",
                    (build_id,),
                )
                for row in cur.fetchall():
                    print(row)
            print("[entities] retier complete")
            return 0
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO pipeline_version (version, note) VALUES (%s, %s) ON CONFLICT "
                "(version) DO NOTHING",
                (PIPELINE_VERSION, "entity resolution"),
            )
            cur.execute(
                "\n                INSERT INTO snapshot (snapshot_id, build_id, source_id, "
                "source_url, source_as_of_date,\n                                      "
                "archive_sha256, bytes, retrieved_at, pipeline_version, note)\n                "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)\n                ON CONFLICT "
                "(snapshot_id) DO NOTHING\n                ",
                (
                    snapshot_id,
                    snapshot_id,
                    source.id,
                    source.url,
                    SUNBIZ_AS_OF,
                    sha256_of(zip_path),
                    zip_path.stat().st_size,
                    datetime.now(timezone.utc),
                    PIPELINE_VERSION,
                    "quarterly corporate data",
                ),
            )
            cur.execute(
                "INSERT INTO pipeline_run (pipeline_version, command, started_at) VALUES (%s, %s, "
                "%s) RETURNING run_id",
                (PIPELINE_VERSION, " ".join(sys.argv), datetime.now(timezone.utc)),
            )
            run_id = cur.fetchone()[0]
        with conn.cursor() as cur:
            cur.execute(
                "SELECT county, parcel_id, owner_name_raw FROM parcel WHERE build_id=%s AND "
                "owner_name_raw IS NOT NULL AND owner_name_raw <> ''",
                (build_id,),
            )
            parcel_rows = cur.fetchall()
        wanted: dict[str, dict] = {}
        parcels_with_business = []
        for county, parcel_id, owner_raw in parcel_rows:
            if not names.is_business_like(owner_raw):
                continue
            key = names.match_key(owner_raw)
            if not key:
                continue
            parcels_with_business.append((county, parcel_id, owner_raw, key))
            entry = wanted.setdefault(key, {"parcels": 0, "counties": set()})
            entry["parcels"] += 1
            entry["counties"].add(county)
        print(
            f"[entities] build={build_id} parcels={len(parcel_rows)} business parcels={len(parcels_with_business)} distinct keys={len(wanted)}"
        )
        sunbiz_stats: dict = {}
        index = entities.build_index(zip_path, set(wanted), limit=args.limit, stats=sunbiz_stats)
        skipped = sunbiz_stats.get("skipped_misaligned", 0)
        print(
            f"[entities] sunbiz keys matched with candidates: {len(index)}; skipped misaligned rows: {skipped}"
        )
        candidate_rows = []
        for key, cands in index.items():
            for c in cands:
                candidate_rows.append(
                    (key, c.cor_number, c.cor_name, c.status, c.filing_type, snapshot_id)
                )
        with conn.cursor() as cur:
            cur.execute(
                "SELECT DISTINCT build_id FROM owner_link WHERE snapshot_id=%s AND build_id<>%s "
                "ORDER BY build_id",
                (snapshot_id, build_id),
            )
            for (linked_build,) in cur.fetchall():
                releases.assert_mutable(conn, linked_build)
            cur.execute("DELETE FROM owner_link WHERE snapshot_id=%s", (snapshot_id,))
            cur.execute("DELETE FROM entity_candidate WHERE snapshot_id=%s", (snapshot_id,))
        if candidate_rows:
            pdb.copy_rows(conn, "entity_candidate", CANDIDATE_COLUMNS, candidate_rows)
        candidate_id: dict[str, int] = {}
        with conn.cursor() as cur:
            cur.execute(
                "SELECT match_key, candidate_id FROM entity_candidate WHERE snapshot_id=%s",
                (snapshot_id,),
            )
            for key, cid in cur.fetchall():
                candidate_id[key] = cid
        link_rows = []
        status_counts = {"unique": 0, "ambiguous": 0, "none": 0}
        per_county: dict[str, dict[str, int]] = {}
        for county, parcel_id, owner_raw, key in parcels_with_business:
            status, chosen = entities.classify(index.get(key, []))
            status_counts[status] += 1
            county_stats = per_county.setdefault(
                county, {"business_parcels": 0, "unique": 0, "ambiguous": 0, "none": 0}
            )
            county_stats["business_parcels"] += 1
            county_stats[status] += 1
            link_rows.append(
                (
                    snapshot_id,
                    build_id,
                    county,
                    parcel_id,
                    owner_raw,
                    key,
                    status,
                    candidate_id.get(key) if status == "unique" else None,
                    names.RULES_VERSION,
                )
            )
        if link_rows:
            pdb.copy_rows(conn, "owner_link", LINK_COLUMNS, link_rows)
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE parcel p SET tier='B', tier_reasons='{}' FROM owner_link l WHERE "
                "l.build_id=p.build_id AND l.county=p.county AND l.parcel_id=p.parcel_id AND "
                "l.match_status='unique' AND p.build_id=%s AND p.tier='A'",
                (build_id,),
            )
            cur.execute(
                "UPDATE parcel p SET tier='D', tier_reasons=ARRAY['ambiguous_match'] FROM "
                "owner_link l WHERE l.build_id=p.build_id AND l.county=p.county AND "
                "l.parcel_id=p.parcel_id AND l.match_status='ambiguous' AND p.build_id=%s AND "
                "p.tier IN ('A','B')",
                (build_id,),
            )
        key_counties: dict[str, set] = {k: v["counties"] for k, v in wanted.items()}
        report = {
            "build_id": build_id,
            "snapshot_id": snapshot_id,
            "rules_version": names.RULES_VERSION,
            "sunbiz_zip": str(zip_path),
            "sunbiz_records_limited_to": args.limit,
            "parcels_total": len(parcel_rows),
            "business_parcels": len(parcels_with_business),
            "distinct_business_keys": len(wanted),
            "link_status_counts": status_counts,
            "per_county_parcels": per_county,
            "rates_by_county": {},
            "prior_research_smoke_500_duval": {
                "exact_unique": 0.808,
                "exact_multiple": 0.042,
                "exact_none": 0.15,
            },
        }
        for county in ("duval", "leon"):
            keys = [k for k, cs in key_counties.items() if county in cs]
            uniq = sum(1 for k in keys if len(index.get(k, [])) == 1)
            amb = sum(1 for k in keys if len(index.get(k, [])) > 1)
            none = len(keys) - uniq - amb
            if keys:
                report["rates_by_county"][county] = {
                    "distinct_business_names": len(keys),
                    "unique": uniq,
                    "ambiguous": amb,
                    "none": none,
                    "unique_rate": round(uniq / len(keys), 4),
                    "ambiguous_rate": round(amb / len(keys), 4),
                    "none_rate": round(none / len(keys), 4),
                }
        out = Path("data/build/entity_match_report.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE pipeline_run SET finished_at=%s, status='ok', counts=%s WHERE run_id=%s",
                (datetime.now(timezone.utc), json.dumps(report["rates_by_county"]), run_id),
            )
        conn.commit()
        print(json.dumps(report["rates_by_county"], indent=1))
        print(f"[entities] report -> {out}")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
