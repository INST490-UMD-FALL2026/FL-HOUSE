"""API routes under /api/research/population for the owner-name population summary in each county:
how parcels and units are spread across owners of different sizes, counts by housing type, and a
CSV download of the top-owner rankings.
"""

from functools import lru_cache
from copy import deepcopy
from pathlib import Path
from typing import Annotated, Literal
import csv, hashlib, io, json
from fastapi import APIRouter, HTTPException, Query, Request, Response
from api.investigation import get_snapshot, json_response, csv_cell, decode_table
from scripts import rebuild_candidate as safe

router = APIRouter(prefix="/api/research/population", tags=["Recorded-name population"])
DATA = Path(__file__).parent / "data/population"
ARTIFACT_SHA = "c2d3f3014aa36080973878b76716c4fdd5d125b9710fd331eb477d83e09d40c4"
POPULATION_ID = "ad335e8fc226e852f41205f91754c02645e4c4b0d58c1697d2c5f73b82bcec3d"
Fingerprint = Annotated[str, Query(pattern="^[a-f0-9]{64}$")]
County = Literal["duval", "leon"]
HousingScope = Literal["baseline_six_codes", "expanded_eight_codes"]
Metric = Literal["parcels", "known_units"]
RankingPopulation = Literal[
    "all_rankable_recorded_names", "without_unknown_owner_type", "reviewed_public_group_subset"
]


def encoded(body):
    return json.dumps(
        body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode()


@lru_cache(maxsize=1)
def artifact():
    try:
        with safe.directory(DATA) as fd:
            raw = safe.read_at(fd, "population.json")
        if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA:
            raise ValueError("Population file hash mismatch")
        body = json.loads(raw)
        if (
            body["schema_version"] != "owner-population-projection-v1"
            or body["population_id"] != POPULATION_ID
            or hashlib.sha256(
                encoded({k: v for k, v in body.items() if k != "population_id"})
            ).hexdigest()
            != POPULATION_ID
        ):
            raise ValueError("Unexpected population schema or ID")
        return body
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, "Population data is unavailable or inconsistent") from None


def checked(release_id, population_id=None):
    source = artifact()
    snapshot = get_snapshot()
    if release_id != snapshot.release_id or source["release_id"] != snapshot.release_id:
        raise HTTPException(409, "Main release changed; reload the workspace")
    if source["source_public_projection_sha256"] != snapshot.source_hashes["investigation"]:
        raise HTTPException(503, "Population projection does not match the main data")
    if population_id is not None and population_id != source["population_id"]:
        raise HTTPException(409, "Population release changed; reload the population view")
    return (source, snapshot)


def envelope(source):
    return {
        "schema_version": "population-api-v1",
        "release_id": source["release_id"],
        "population_id": source["population_id"],
    }


def display_summary(source, snapshot, county, housing_scope):
    summary = deepcopy(source["population"]["counties"][county][housing_scope])
    for populations in summary["rankings"].values():
        for ranking in populations.values():
            for row in ranking["items"]:
                gid = row["public_group_id"]
                group = snapshot.groups.get(gid) if gid else None
                if gid and (group is None or group["owner_type"] != row["owner_type"]):
                    raise HTTPException(503, "Population public reference is inconsistent")
                row["recorded_public_name"] = group["name"] if group else None
    return summary


@lru_cache(maxsize=4)
def housing_types(main_sha, county, housing_scope):
    from api import investigation
    from config.use_codes import DOR_CODES

    try:
        path = investigation.DATA_PATH
        with safe.directory(path.parent) as fd:
            raw = safe.read_at(fd, path.name)
        if hashlib.sha256(raw).hexdigest() != main_sha:
            raise ValueError("Main source changed")
        data = json.loads(raw)
        source = artifact()
        tracts = {t["tract_geoid"] for t in data["tracts"]}
        names = DOR_CODES | {
            "006": "Retirement homes not eligible for exemption",
            "007": "Miscellaneous residential",
        }
        result = {
            code: {
                "use_code": code,
                "label": names[code],
                "counts": dict.fromkeys(
                    [
                        "parcels",
                        "known_units",
                        "missing_units_parcels",
                        "zero_units_parcels",
                        "unmapped_parcels",
                    ],
                    0,
                ),
            }
            for code in source["population"]["scopes"][housing_scope]
        }
        for cell in decode_table(data, "joint_cells"):
            if cell["county"] != county:
                continue
            totals = result[cell["use_code"]]["counts"]
            counts = cell["counts"]
            totals["parcels"] += counts["housing_parcels"]
            totals["known_units"] += counts["housing_units_known_sum"]
            totals["missing_units_parcels"] += counts["housing_units_missing_parcels"]
            totals["zero_units_parcels"] += counts["housing_units_zero_parcels"]
            if cell["tract_geoid"] not in tracts:
                totals["unmapped_parcels"] += counts["housing_parcels"]
        if housing_scope == "expanded_eight_codes":
            for code in ["006", "007"]:
                result[code]["counts"] = source["population"]["additional_residential_code_review"][
                    county
                ][code]["all"]
        return list(result.values())
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, "Housing-type counts are unavailable or inconsistent") from None


@router.get("/manifest")
def manifest(request: Request, release_id: Fingerprint):
    source, _ = checked(release_id)
    return json_response(
        request,
        {
            **envelope(source),
            "source_public_projection_sha256": source["source_public_projection_sha256"],
            "source_archive_sha256": source["source_archive_sha256"],
            "source_periods": source["source_periods"],
            "scopes": source["population"]["scopes"],
            "grouping": source["population"]["grouping"],
            "limits": source["population"]["limits"],
            "official_code_definitions": source["official_code_definitions"],
            "scope_kind": "county_recorded_name_population_not_current_register_filters",
            "rank_populations": [
                "all_rankable_recorded_names",
                "without_unknown_owner_type",
                "reviewed_public_group_subset",
            ],
        },
    )


@router.get("/county")
def county(
    request: Request,
    release_id: Fingerprint,
    population_id: Fingerprint,
    county: County,
    housing_scope: HousingScope = "baseline_six_codes",
):
    source, snapshot = checked(release_id, population_id)
    p = source["population"]
    return json_response(
        request,
        {
            **envelope(source),
            "county": county,
            "housing_scope": housing_scope,
            "included_use_codes": p["scopes"][housing_scope],
            "source_periods": source["source_periods"],
            "scope_kind": "county_recorded_name_population_not_current_register_filters",
            "summary": display_summary(source, snapshot, county, housing_scope),
            "housing_type_counts": housing_types(
                snapshot.source_hashes["investigation"], county, housing_scope
            ),
            "additional_residential_code_review": p["additional_residential_code_review"][county],
            "limits": p["limits"],
        },
    )


@router.get("/rankings.csv")
def rankings_csv(
    release_id: Fingerprint,
    population_id: Fingerprint,
    county: County,
    housing_scope: HousingScope = "baseline_six_codes",
    metric: Metric = "parcels",
    ranking_population: RankingPopulation = "all_rankable_recorded_names",
):
    source, snapshot = checked(release_id, population_id)
    population = source["population"]
    summary = population["counties"][county][housing_scope]
    ranking = summary["rankings"][metric][ranking_population]
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    columns = [
        "release_id",
        "population_id",
        "county",
        "housing_scope",
        "included_use_codes",
        "metric",
        "ranking_population",
        "ordinal_rank",
        "competition_rank",
        "tie_first",
        "tie_last",
        "eligible_recorded_name_groups",
        "cutoff_tie_first",
        "cutoff_tie_last",
        "tie_inclusive_selected_count",
        "public_group_id",
        "recorded_public_name",
        "name_display",
        "owner_type",
        "parcels",
        "known_units",
        "missing_units_parcels",
        "zero_units_parcels",
        "unmapped_parcels",
        "all_county_housing_parcels",
        "all_county_known_units",
        "without_unknown_type_parcels",
        "without_unknown_type_known_units",
        "assessment_date",
        "grouping_meaning",
        "unit_limit",
    ]
    writer.writerow(columns)
    for row in ranking["items"]:
        gid = row["public_group_id"]
        group = snapshot.groups.get(gid) if gid else None
        if gid and (group is None or group["owner_type"] != row["owner_type"]):
            raise HTTPException(503, "Population public reference is inconsistent")
        values = {
            "release_id": source["release_id"],
            "population_id": source["population_id"],
            "county": county,
            "housing_scope": housing_scope,
            "included_use_codes": "|".join(population["scopes"][housing_scope]),
            "metric": metric,
            "ranking_population": ranking_population,
            **{
                k: row[k]
                for k in [
                    "ordinal_rank",
                    "competition_rank",
                    "tie_first",
                    "tie_last",
                    "public_group_id",
                    "name_display",
                    "owner_type",
                ]
            },
            **{
                k: ranking[k]
                for k in [
                    "eligible_recorded_name_groups",
                    "cutoff_tie_first",
                    "cutoff_tie_last",
                    "tie_inclusive_selected_count",
                ]
            },
            "recorded_public_name": group["name"] if group else None,
            **row["counts"],
            "all_county_housing_parcels": summary["all_included_counts"]["parcels"],
            "all_county_known_units": summary["all_included_counts"]["known_units"],
            "without_unknown_type_parcels": summary["denominators"][
                "without_unknown_owner_type_parcels"
            ],
            "without_unknown_type_known_units": summary["denominators"][
                "without_unknown_owner_type_known_units"
            ],
            "assessment_date": source["source_periods"]["assessment"],
            "grouping_meaning": ranking["rank_basis"],
            "unit_limit": ranking["unit_limit"],
        }
        writer.writerow([csv_cell(values[k]) for k in columns])
    return Response(
        output.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="flhouse-{county}-{housing_scope}-{metric}-{ranking_population}.csv"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
