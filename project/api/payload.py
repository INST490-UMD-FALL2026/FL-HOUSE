"""Database queries behind the older /api routes in main.py: build info, county and tract
summaries, tract details, methodology, and map shapes. When a saved release is active it returns
the saved copy instead of querying the tables.
"""

from __future__ import annotations
from typing import Any
from psycopg.rows import dict_row
from pipeline.normalize import classifications
from pipeline import releases

API_VERSION = "0.1.0"
FORMULA_VERSION = "rent-burden-v1"


def _one(conn, sql: str, params: tuple = ()) -> dict:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def _all(conn, sql: str, params: tuple = ()) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def current_build(conn) -> str:
    return releases.current_build(conn)


def meta(conn) -> dict:
    frozen = releases.active_payload(conn)
    if frozen is not None:
        return frozen["meta"]
    build_id = current_build(conn)
    parcels = _one(
        conn,
        "SELECT count(*) AS parcels, count(*) FILTER (WHERE housing_membership='yes') AS housing, "
        "count(*) FILTER (WHERE housing_membership='unknown') AS unknown_use_code, count(*) FILTER "
        "(WHERE tier='A') AS tier_a FROM parcel WHERE build_id=%s",
        (build_id,),
    )
    tracts = _one(
        conn,
        "SELECT count(*) AS tracts, count(*) FILTER (WHERE index_two_part IS NOT NULL) AS ranked, "
        "count(*) FILTER (WHERE flag_cv_grapi) AS flagged_cv, count(*) FILTER (WHERE "
        "flag_student25) AS flagged_student FROM tract_burden",
    )
    snapshots = _all(
        conn,
        "SELECT snapshot_id, source_id, source_as_of_date, archive_sha256, retrieved_at FROM "
        "snapshot WHERE build_id=%s OR snapshot_id IN (SELECT snapshot_id FROM tract_acs UNION "
        "SELECT snapshot_id FROM owner_link WHERE build_id=%s) ORDER BY source_id",
        (build_id, build_id),
    )
    return {
        "api_version": API_VERSION,
        "formula_version": FORMULA_VERSION,
        "parcel_build_id": build_id,
        "snapshots": snapshots,
        "counts": {**parcels, **tracts},
        "generated_at": max(s["retrieved_at"] for s in snapshots).isoformat()
        if snapshots
        else None,
        "classification_status": "heuristic_unvalidated",
        "classification_unknowns": _one(
            conn,
            "SELECT count(*) FILTER(WHERE owner_type IS NULL OR owner_type='unknown') AS "
            "owner_type_unknown, count(*) FILTER(WHERE rental_status IS NULL OR "
            "rental_status='unknown') AS rental_status_unknown, count(*) FILTER(WHERE "
            "homestead_exemption IS NULL) AS homestead_missing FROM parcel WHERE build_id=%s AND "
            "housing_membership='yes'",
            (build_id,),
        ),
    }


def counties(conn) -> dict:
    frozen = releases.active_payload(conn)
    if frozen is not None:
        return frozen["counties"]
    build_id = current_build(conn)
    rows = _all(
        conn,
        "\n        WITH p AS (\n            SELECT county,\n                   count(*) AS "
        "parcels,\n                   count(*) FILTER (WHERE housing_membership='yes') AS "
        "housing_parcels,\n                   count(*) FILTER (WHERE housing_membership='unknown') "
        "AS unknown_use_code,\n                   count(*) FILTER (WHERE tier='A') AS tier_a,\n    "
        "               coalesce(sum(units) FILTER (WHERE housing_membership='yes'), 0) AS "
        "housing_units\n            FROM parcel WHERE build_id=%s GROUP BY county\n        ), t AS "
        "(\n            SELECT a.county,\n                   count(*) AS tracts,\n                 "
        "  count(*) FILTER (WHERE b.index_two_part IS NOT NULL) AS ranked_tracts,\n                "
        "   percentile_cont(0.5) WITHIN GROUP (ORDER BY b.index_two_part) AS median_index\n        "
        "    FROM tract_acs a JOIN tract_burden b USING (tract_geoid)\n            GROUP BY "
        "a.county\n        )\n        SELECT p.*, t.tracts, t.ranked_tracts, t.median_index\n      "
        "  FROM p JOIN t USING (county) ORDER BY county\n        ",
        (build_id,),
    )
    distributions = classification_counts(conn, by="county")
    for row in rows:
        row.update(distributions.get(row["county"], {}))
    return {"counties": rows}


def classification_counts(conn, by: str = "tract_geoid") -> dict:
    if by not in {"tract_geoid", "county"}:
        raise ValueError("unsupported classification aggregation")
    rows = _all(
        conn,
        f"SELECT {by} AS area, owner_type, rental_status, count(*) AS n FROM parcel WHERE build_id=%s AND housing_membership='yes' GROUP BY 1,2,3",
        (current_build(conn),),
    )
    result = {}
    for row in rows:
        area = result.setdefault(
            row["area"],
            {
                "owner_types": {},
                "rental_statuses": {},
                "classification_status": "heuristic_unvalidated",
            },
        )
        for field, key in (("owner_types", "owner_type"), ("rental_statuses", "rental_status")):
            label = row[key] or "unknown"
            area[field][label] = area[field].get(label, 0) + row["n"]
    return result


def tier_counts_by_tract(conn) -> dict[str, dict[str, int]]:
    build_id = current_build(conn)
    rows = _all(
        conn,
        "\n        SELECT tract_geoid, tier, count(*) AS parcels\n        FROM parcel\n        "
        "WHERE build_id=%s AND housing_membership IN ('yes', 'unknown')\n          AND tract_geoid "
        "IS NOT NULL\n        GROUP BY tract_geoid, tier\n        ",
        (build_id,),
    )
    out: dict[str, dict[str, int]] = {}
    for row in rows:
        out.setdefault(row["tract_geoid"], {})[row["tier"]] = row["parcels"]
    return out


def tracts(conn, county: str | None = None, ranked: bool = False, limit: int = 500) -> dict:
    frozen = releases.active_payload(conn)
    if frozen is not None:
        rows = frozen["tracts"]["tracts"]
        if county:
            rows = [row for row in rows if row["county"] == county.lower()]
        if ranked:
            rows = [row for row in rows if row["index_two_part"] is not None]
        rows = rows[: min(max(limit, 1), 500)]
        return {"count": len(rows), "tracts": rows}
    where = ["1=1"]
    params: list[Any] = []
    if county:
        where.append("a.county = %s")
        params.append(county.lower())
    if ranked:
        where.append("b.index_two_part IS NOT NULL")
    params.append(min(max(limit, 1), 500))
    rows = _all(
        conn,
        f"\n        SELECT a.tract_geoid, a.county, a.renter_units, a.population,\n               b.index_two_part, b.share30_pct, b.share50_pct,\n               b.rank_grapi, b.rank_share30,\n               b.flag_cv_grapi, b.flag_cv_share30, b.flag_student25, b.flag_low_renter_units,\n               b.housing_parcels, b.housing_units, b.tier_a_parcels\n        FROM tract_acs a JOIN tract_burden b USING (tract_geoid)\n        WHERE {' AND '.join(where)}\n        ORDER BY b.index_two_part DESC NULLS LAST, a.tract_geoid\n        LIMIT %s\n        ",
        tuple(params),
    )
    tiers = tier_counts_by_tract(conn)
    distributions = classification_counts(conn)
    for row in rows:
        counts = tiers.get(row["tract_geoid"], {})
        row["tier_parcels"] = {k: counts.get(k, 0) for k in ("A", "B", "C", "D")}
        row["candidate_parcels"] = sum(row["tier_parcels"].values())
        row.update(
            distributions.get(
                row["tract_geoid"],
                {
                    "owner_types": {},
                    "rental_statuses": {},
                    "classification_status": "heuristic_unvalidated",
                },
            )
        )
    return {"count": len(rows), "tracts": rows}


def tract_detail(conn, geoid: str) -> dict | None:
    frozen = releases.active_payload(conn)
    if frozen is not None:
        detail = frozen["tract_details"].get(geoid)
        if detail:
            detail = {**detail, "tract": dict(detail["tract"])}
            overview = next(
                (t for t in frozen["tracts"]["tracts"] if t["tract_geoid"] == geoid), {}
            )
            for key in ("owner_types", "rental_statuses", "classification_status"):
                if key in overview:
                    detail["tract"][key] = overview[key]
        return detail
    row = _one(
        conn,
        "\n        SELECT a.tract_geoid, a.county, a.acs_vintage, a.population, "
        "a.occupied_units,\n               a.renter_units, a.median_grapi, a.median_grapi_moe, "
        "a.grapi_topcoded,\n               a.grapi_suppressed, a.median_gross_rent, "
        "a.renter_median_income,\n               a.b25070_denominator, a.college_enrolled,\n       "
        "        b.formula_version, b.index_two_part, b.share30_pct, b.share30_moe_pp,\n           "
        "    b.share50_pct, b.share50_moe_pp, b.cv_grapi, b.cv_share30,\n               "
        "b.rank_grapi, b.rank_share30,\n               b.flag_cv_grapi, b.flag_cv_share30, "
        "b.flag_student25, b.flag_low_renter_units,\n               b.housing_parcels, "
        "b.housing_units, b.tier_a_parcels, b.all_parcels\n        FROM tract_acs a JOIN "
        "tract_burden b USING (tract_geoid)\n        WHERE a.tract_geoid = %s\n        ",
        (geoid,),
    )
    if row is None:
        return None
    breakdown = _all(
        conn,
        "\n        SELECT dor_use_code, count(*) AS parcels\n        FROM parcel\n        WHERE "
        "tract_geoid=%s AND build_id=%s AND housing_membership='yes'\n        GROUP BY "
        "dor_use_code ORDER BY parcels DESC\n        ",
        (geoid, current_build(conn)),
    )
    return {"tract": row, "use_code_breakdown": breakdown}


def methodology(conn) -> dict:
    frozen = releases.active_payload(conn)
    if frozen is not None:
        return frozen["methodology"]
    snapshots = _all(
        conn,
        "SELECT snapshot_id, source_id, source_as_of_date, archive_sha256 FROM snapshot WHERE "
        "build_id=%s OR snapshot_id IN (SELECT snapshot_id FROM tract_acs UNION SELECT snapshot_id "
        "FROM owner_link WHERE build_id=%s) ORDER BY source_id",
        (current_build(conn), current_build(conn)),
    )
    return {
        "formula_version": FORMULA_VERSION,
        "index_definition": "Mean of two percentile ranks computed across the pooled Duval+Leon "
        "tracts: (1) median gross rent as a percentage of household income "
        "among renter households (ACS B25071 median GRAPI; not a ratio of "
        "medians), (2) share of renter households paying >=30% of income on "
        "rent (B25070_007..010 / (B25070_001 - B25070_011)).",
        "severe_burden": "Share paying >=50% is reported as context and is not part of the index.",
        "source_tables": {
            "rent_burden": "ACS 2020-2024 5-year, tables B25071, B25070, B25003, B25064, B25119, "
            "B14007, B01003",
            "parcels": "Florida DOR NAL, Duval (26) and Leon (47); exact source snapshots are "
            "listed below",
        },
        "classification_version": classifications.VERSION,
        "classification_status": "heuristic_unvalidated",
        "rental_definition": "Rules of thumb using EXMPT_01 homestead, unit count, multifamily "
        "use, and mailing versus situs address. Labels are inferred, not "
        "observed tenancy; possible rental is separate from likely rental.",
        "owner_definition": "Cautious name-pattern inference with the basis recorded; individual, "
        "business, trust_estate, government, other_organization, or unknown. "
        "Accuracy has not been checked.",
        "caveats": [
            "Rent burden is measured for the tract, not for individual parcels.",
            "The six DOR housing codes are a working definition of housing, not a final one.",
            "Suppressed and topcoded ACS values are flagged, never imputed or dropped.",
            "Purchase-period filtering (2012-2019 / 2020-2022 / 2023-2026) is not available until "
            "a deed records source is added.",
            "Parcels in tracts without ACS coverage are recorded as exceptions.",
        ],
        "snapshots": snapshots,
    }


def geometry(conn) -> dict:
    frozen = releases.active_payload(conn)
    if frozen is not None:
        return frozen["geo"]
    import json
    from pathlib import Path

    return json.loads(
        (Path(__file__).resolve().parents[1] / "data/build/tracts.geo.json").read_text()
    )


def parcel_lookup(conn, county: str, parcel_id: str) -> dict | None:
    build_id = current_build(conn)
    row = _one(
        conn,
        "\n        SELECT p.county, p.parcel_id, p.parcel_id_raw, p.situs_address,\n               "
        "p.owner_name_raw, p.owner_mailing_city, p.owner_mailing_state,\n               "
        "p.owner_mailing_zip, p.housing_membership, p.tier, p.tier_reasons,\n               "
        "p.units, p.year_built, p.just_value, p.tract_geoid,\n               "
        "to_jsonb(p)->>'owner_type' AS owner_type,\n               to_jsonb(p)->'owner_type_basis' "
        "AS owner_type_basis,\n               to_jsonb(p)->>'rental_status' AS rental_status,\n    "
        "           to_jsonb(p)->'rental_basis' AS rental_basis,\n               "
        "to_jsonb(p)->>'classification_version' AS classification_version,\n               "
        "b.index_two_part, b.share30_pct, b.share50_pct,\n               (SELECT "
        "coalesce(json_agg(json_build_object(\n                           'match_status', "
        "l.match_status, 'match_key', l.match_key,\n                           'candidate_id', "
        "l.candidate_id, 'cor_name', e.cor_name,\n                           'cor_number', "
        "e.cor_number, 'status', e.status,\n                           'filing_type', "
        "e.filing_type) ORDER BY l.match_status), '[]'::json)\n                  FROM owner_link "
        "l\n                  LEFT JOIN entity_candidate e ON e.candidate_id = l.candidate_id\n    "
        "             WHERE l.build_id = p.build_id AND l.county = p.county\n                   "
        "AND l.parcel_id = p.parcel_id) AS links\n          FROM parcel p\n          LEFT JOIN "
        "tract_burden b ON b.tract_geoid = p.tract_geoid\n         WHERE p.build_id = %s AND "
        "p.county = %s AND p.parcel_id = %s\n         LIMIT 1\n        ",
        (build_id, county.lower(), parcel_id),
    )
    if row:
        frozen = releases.active_payload(conn)
        if frozen is not None:
            tract = frozen["tract_details"].get(row["tract_geoid"], {}).get("tract", {})
            for key in ("index_two_part", "share30_pct", "share50_pct"):
                row[key] = tract.get(key)
        row["build_id"] = build_id
    return shareable_parcel(row) if row else None


def shareable_parcel(row: dict) -> dict:
    row = dict(row)
    raw = row.get("owner_name_raw")
    inferred_type, inferred_basis = classifications.owner_type(raw)
    row["owner_type"] = row.get("owner_type") or inferred_type
    row["owner_type_basis"] = row.get("owner_type_basis") or inferred_basis
    row["rental_status"] = row.get("rental_status") or "unknown"
    row["rental_basis"] = row.get("rental_basis") or ["classification_not_built"]
    row["classification_version"] = row.get("classification_version") or classifications.VERSION
    row["classification_status"] = "heuristic_unvalidated"
    public_name = classifications.public_owner_name(raw)
    row["owner_name_raw"] = row["owner_name_public"] = public_name
    row["owner_name_withheld"] = public_name is None
    if public_name is None:
        for key in (
            "owner_mailing_address",
            "owner_mailing_city",
            "owner_mailing_state",
            "owner_mailing_zip",
        ):
            row.pop(key, None)
        row["links"] = []
    else:
        row["links"] = [
            {
                key: classifications.public_owner_name(value) if key == "cor_name" else value
                for key, value in link.items()
                if key != "match_key"
            }
            for link in row.get("links", [])
        ]
    return row


def owner_group(conn, candidate_id: int, limit: int = 100, offset: int = 0) -> dict | None:
    candidate = _one(
        conn,
        "SELECT candidate_id, match_key, cor_number, cor_name, status, filing_type, snapshot_id "
        "FROM entity_candidate WHERE candidate_id = %s",
        (candidate_id,),
    )
    if candidate is None:
        return None
    candidate = dict(candidate)
    candidate["cor_name"] = classifications.public_owner_name(candidate.get("cor_name"))
    candidate.pop("match_key", None)
    limit, offset = (min(max(int(limit), 1), 250), max(int(offset), 0))
    build_id = current_build(conn)
    total = _one(
        conn,
        "SELECT count(*) AS n FROM owner_link WHERE candidate_id=%s AND build_id=%s",
        (candidate_id, build_id),
    )["n"]
    parcels = _all(
        conn,
        "\n        SELECT p.county, p.parcel_id, p.situs_address, p.owner_name_raw, p.tier,\n      "
        "         p.housing_membership, p.units, p.year_built, p.tract_geoid,\n               "
        "b.index_two_part\n          FROM owner_link l\n          JOIN parcel p ON p.build_id = "
        "l.build_id AND p.county = l.county\n                       AND p.parcel_id = "
        "l.parcel_id\n          LEFT JOIN tract_burden b ON b.tract_geoid = p.tract_geoid\n        "
        " WHERE l.candidate_id = %s AND l.build_id = %s\n         ORDER BY p.county, p.parcel_id\n "
        "        LIMIT %s OFFSET %s\n        ",
        (candidate_id, build_id, limit, offset),
    )
    frozen = releases.active_payload(conn)
    if frozen is not None:
        for parcel in parcels:
            parcel["index_two_part"] = (
                frozen["tract_details"]
                .get(parcel["tract_geoid"], {})
                .get("tract", {})
                .get("index_two_part")
            )
    return {
        "build_id": build_id,
        "candidate": candidate,
        "parcels": [shareable_parcel(p) for p in parcels],
        "count": len(parcels),
        "total_count": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(parcels) < total,
    }
