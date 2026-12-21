"""Puts properties into tier C (heuristic signal) when the owner has a business-like name with no
company match but also owns more than one property under that name or mails from outside
Florida. It writes a summary of the results to data/intermediate/tier-c-report-2026-11-09.json.
"""

from __future__ import annotations
import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from pipeline import db as pdb, releases
from pipeline.analyze import heuristics
from pipeline.normalize import names

PIPELINE_VERSION = "0.1.0"


def latest_build(conn) -> str:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT p.build_id FROM parcel p JOIN snapshot s USING (snapshot_id) GROUP BY "
            "p.build_id ORDER BY max(s.retrieved_at) DESC, p.build_id DESC LIMIT 1"
        )
        row = cur.fetchone()
    if row is None:
        raise SystemExit("no parcel build found")
    return row[0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply tier C heuristics.")
    parser.add_argument("--build", default=None)
    parser.add_argument("--apply-schema", action="store_true")
    parser.add_argument("--dsn", default=None)
    args = parser.parse_args(argv)
    conn = pdb.connect(args.dsn)
    try:
        if args.apply_schema:
            pdb.apply_schema(conn)
        build_id = args.build or latest_build(conn)
        releases.assert_mutable(conn, build_id)
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO pipeline_run (pipeline_version, command, started_at) VALUES (%s, %s, "
                "%s) RETURNING run_id",
                (PIPELINE_VERSION, " ".join(sys.argv), datetime.now(timezone.utc)),
            )
            run_id = cur.fetchone()[0]
            cur.execute(
                "UPDATE parcel SET tier='A', tier_reasons='{}' WHERE build_id=%s AND tier='C'",
                (build_id,),
            )
            cur.execute(
                "\n                WITH key_counts AS (\n                    SELECT build_id, "
                "match_key, count(*) AS n\n                    FROM owner_link GROUP BY build_id, "
                "match_key\n                )\n                SELECT l.county, l.parcel_id, "
                "l.name_raw, l.match_key, l.match_status,\n                       "
                "p.owner_mailing_state, k.n AS key_parcels\n                FROM owner_link l\n    "
                "            JOIN parcel p ON p.build_id=l.build_id AND p.county=l.county AND "
                "p.parcel_id=l.parcel_id\n                JOIN key_counts k ON "
                "k.build_id=l.build_id AND k.match_key=l.match_key\n                WHERE "
                "l.build_id=%s AND l.match_status IN ('unique','none')\n                ",
                (build_id,),
            )
            rows = cur.fetchall()
        updates = []
        reason_counts: Counter = Counter()
        per_county: dict[str, Counter] = {}
        for county, parcel_id, owner_raw, key, status, mailing_state, key_parcels in rows:
            reasons = heuristics.tier_c_reasons(
                owner_name=owner_raw,
                mailing_state=mailing_state,
                parcel_count=key_parcels,
                unique_match=status == "unique",
                business_like=names.is_business_like(owner_raw),
            )
            if not reasons:
                continue
            updates.append((reasons, build_id, county, parcel_id))
            for reason in reasons:
                reason_counts[reason] += 1
            stats = per_county.setdefault(county, Counter())
            stats["parcels"] += 1
            for reason in reasons:
                stats[reason] += 1
        if updates:
            with conn.cursor() as cur:
                cur.execute(
                    "CREATE TEMP TABLE tier_c_update (reasons text[], build_id text, county text, "
                    "parcel_id text) ON COMMIT DROP"
                )
            pdb.copy_rows(
                conn, "tier_c_update", ("reasons", "build_id", "county", "parcel_id"), updates
            )
            with conn.cursor() as cur:
                cur.execute(
                    "\n                    UPDATE parcel p SET tier='C', tier_reasons=u.reasons\n  "
                    "                  FROM tier_c_update u\n                    WHERE "
                    "p.build_id=u.build_id AND p.county=u.county\n                      AND "
                    "p.parcel_id=u.parcel_id AND p.tier='A'\n                    "
                )
        with conn.cursor() as cur:
            cur.execute(
                "SELECT county, tier, count(*) FROM parcel WHERE build_id=%s GROUP BY 1,2 ORDER BY "
                "1,2",
                (build_id,),
            )
            distribution: dict[str, dict[str, int]] = {}
            for county, tier, count in cur.fetchall():
                distribution.setdefault(county, {})[tier] = count
        report = {
            "build_id": build_id,
            "rules_version": heuristics.RULES_VERSION,
            "multi_parcel_min": heuristics.MULTI_PARCEL_MIN,
            "home_state": heuristics.HOME_STATE,
            "rationale": "business-shaped name alone does not change a tier; it needs a structural "
            "signal",
            "c_parcels": len(updates),
            "reason_counts": dict(reason_counts),
            "per_county": {k: dict(v) for k, v in per_county.items()},
            "tier_distribution": distribution,
        }
        out = Path("data/build/tier-c-report.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE pipeline_run SET finished_at=%s, status='ok', counts=%s WHERE run_id=%s",
                (datetime.now(timezone.utc), json.dumps(report["per_county"]), run_id),
            )
        conn.commit()
        print(
            json.dumps(
                {
                    "c_parcels": len(updates),
                    "reasons": dict(reason_counts),
                    "tier_distribution": distribution,
                },
                indent=1,
            )
        )
        print(f"[tier-c] report -> {out}")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
