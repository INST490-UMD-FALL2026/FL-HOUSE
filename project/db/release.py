"""Checks that a database build is complete (both counties loaded, every property classified, owner
matching done and Census figures built from the same parcels), saves the summary data the site
needs, and marks that build as the one the site uses. Run it with migrate, check, prepare or
activate.
"""

from __future__ import annotations
import argparse
from datetime import date, datetime
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
from api import payload
from pipeline import db as pdb, releases


def json_value(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"unsupported release value {type(value).__name__}")


def assert_complete(checks: dict) -> None:
    required = {
        "counties",
        "parcels",
        "links",
        "classified",
        "bad_provenance",
        "bad_classifications",
        "acs_matches_build",
        "tracts",
        "ranked",
        "bad_tract_counts",
    }
    if not required <= checks.keys():
        raise ValueError("incomplete release checks")
    failures = []
    if checks["counties"] != ["duval", "leon"]:
        failures.append("both counties required")
    if checks["parcels"] <= 0:
        failures.append("no parcels")
    if checks["links"] <= 0:
        failures.append("ownership pass missing")
    if checks["classified"] != checks["parcels"] or checks["bad_classifications"]:
        failures.append("classification pass incomplete")
    if checks["bad_provenance"]:
        failures.append("missing source provenance")
    if not checks["acs_matches_build"]:
        failures.append("ACS was not built against this parcel build")
    if checks["tracts"] <= 0 or checks["ranked"] <= 0:
        failures.append("ACS burden missing")
    if checks["bad_tract_counts"]:
        failures.append("tract counts do not match parcel build")
    if failures:
        raise ValueError("refusing incomplete product release: " + "; ".join(failures))


def checks_for(conn, build: str) -> dict:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT array_agg(DISTINCT county ORDER BY county), count(*),\n            count(*) "
            "FILTER(WHERE classification_version IS NOT NULL),\n            count(*) FILTER(WHERE "
            "source_row_locator IS NULL OR snapshot_id IS NULL OR source_as_of_date IS NULL),\n    "
            "        count(*) FILTER(WHERE owner_type NOT IN "
            "('individual','business','trust_estate','government','other_organization','unknown') "
            "OR owner_type IS NULL OR rental_status NOT IN "
            "('likely_owner_occupied','likely_rental','likely_owner_occupied_with_rental_units','possible_rental','unknown','not_housing') OR rental_status IS NULL OR coalesce(cardinality(owner_type_basis),0)=0 OR coalesce(cardinality(rental_basis),0)=0)\n            FROM parcel WHERE build_id=%s",
            (build,),
        )
        counties, parcels, classified, bad_provenance, bad_classifications = cur.fetchone()
        cur.execute("SELECT count(*) FROM owner_link WHERE build_id=%s", (build,))
        links = cur.fetchone()[0]
        cur.execute(
            "SELECT counts->>'parcel_build' FROM pipeline_run WHERE status='ok' AND counts ? "
            "'parcel_build' ORDER BY finished_at DESC LIMIT 1"
        )
        row = cur.fetchone()
        acs_matches = bool(row and row[0] == build)
        cur.execute(
            "SELECT count(*),count(*) FILTER(WHERE index_two_part IS NOT NULL) FROM tract_burden"
        )
        tracts, ranked = cur.fetchone()
        cur.execute(
            "WITH p AS (SELECT tract_geoid,count(*) AS n,count(*) FILTER(WHERE "
            "housing_membership='yes') AS h FROM parcel WHERE build_id=%s GROUP BY tract_geoid)\n  "
            "          SELECT count(*) FROM tract_burden b LEFT JOIN p USING (tract_geoid)\n       "
            "     WHERE b.all_parcels<>coalesce(p.n,0) OR b.housing_parcels<>coalesce(p.h,0)",
            (build,),
        )
        bad_tract_counts = cur.fetchone()[0]
    return dict(
        counties=counties or [],
        parcels=parcels,
        classified=classified,
        links=links,
        bad_provenance=bad_provenance,
        bad_classifications=bad_classifications,
        acs_matches_build=acs_matches,
        tracts=tracts,
        ranked=ranked,
        bad_tract_counts=bad_tract_counts,
    )


def prepare(conn, build: str) -> dict:
    releases.assert_mutable(conn, build)
    checks = checks_for(conn, build)
    assert_complete(checks)
    previous = os.environ.get("FLHOUSE_BUILD_ID")
    os.environ["FLHOUSE_BUILD_ID"] = build
    try:
        data = dict(
            meta=payload.meta(conn),
            counties=payload.counties(conn),
            tracts=payload.tracts(conn),
            methodology=payload.methodology(conn),
            geo=payload.geometry(conn),
        )
        data["tract_details"] = {
            t["tract_geoid"]: payload.tract_detail(conn, t["tract_geoid"])
            for t in data["tracts"]["tracts"]
        }
    finally:
        if previous is None:
            os.environ.pop("FLHOUSE_BUILD_ID", None)
        else:
            os.environ["FLHOUSE_BUILD_ID"] = previous
    geoids = {
        str(
            f["properties"].get(
                "GEOID", f["properties"].get("geoid", f["properties"].get("tract_geoid", ""))
            )
        )
        for f in data["geo"]["features"]
    }
    if not set(data["tract_details"]) <= geoids:
        raise ValueError("release geometry does not cover every tract")
    encoded = json.dumps(data, default=json_value, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(encoded.encode()).hexdigest()
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO product_release(build_id,checks,payload,payload_sha256) "
            "VALUES(%s,%s::jsonb,%s::jsonb,%s)",
            (build, json.dumps(checks), encoded, digest),
        )
    return {"build_id": build, "prepared": True, "payload_sha256": digest, "checks": checks}


def activate(conn, build: str) -> dict:
    with conn.cursor() as cur:
        cur.execute("SELECT checks FROM product_release WHERE build_id=%s FOR UPDATE", (build,))
        row = cur.fetchone()
        if row is None:
            raise ValueError("build has no prepared release; activation refused")
        assert_complete(row[0])
        cur.execute(
            "INSERT INTO product_active(singleton,build_id) VALUES(true,%s) ON CONFLICT(singleton) "
            "DO UPDATE SET build_id=excluded.build_id",
            (build,),
        )
        cur.execute("UPDATE product_release SET activated_at=now() WHERE build_id=%s", (build,))
    return {"build_id": build, "activated": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "prepare", "activate", "migrate"])
    parser.add_argument("--build")
    parser.add_argument("--dsn")
    args = parser.parse_args(argv)
    with pdb.connect(args.dsn) as conn:
        if args.action == "migrate":
            with conn.cursor() as cur:
                for path in sorted((Path(__file__).parent / "migrations").glob("*.sql")):
                    cur.execute(path.read_text())
            result = {"migrations": "applied"}
        else:
            if not args.build:
                parser.error("--build is required")
            if args.action == "check":
                conn.read_only = True
                result = checks_for(conn, args.build)
                assert_complete(result)
            else:
                result = (
                    prepare(conn, args.build)
                    if args.action == "prepare"
                    else activate(conn, args.build)
                )
        print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
