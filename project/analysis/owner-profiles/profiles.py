"""Picks the 25 recorded organization names with the most housing parcels in each county and builds
a profile for each: parcel and unit counts, ranks, the census tracts they own in, and any
business registry match. Reads app/data/investigation.json and writes profiles.json,
profiles.csv, and manifest.json to a new folder.
"""

from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import io
import json
from pathlib import Path
import re

PROJECT = Path(__file__).resolve().parents[2]
PUBLIC_SHA256 = "a7def252d076be621ed0b505bbb0a6863afb33b01fd7c943298eaac51bcc8786"
COUNTIES = ("duval", "leon")
PUBLIC_TYPES = {"business", "government", "other_organization"}
COUNT_FIELDS = (
    "all_parcels",
    "housing_parcels",
    "nonhousing_parcels",
    "unknown_membership_parcels",
    "housing_units_known_sum",
    "housing_units_missing_parcels",
    "housing_units_zero_parcels",
)
LIMITS = [
    "Ranked only among allowed public recorded-name organization groups, not all owners or "
    "verified corporate families.",
    "Primary rank counts included housing parcels within one county, including unmapped records; "
    "known-unit rank is a separate contrast.",
    "Names are the state (DOR) roll names after standard cleaning. Cut-off names and cleaning can "
    "merge or split owners.",
    "Recorded units are known source counts, not occupied homes, rentals or ACS households; "
    "missing units limit unit comparisons.",
    "Registry matches and wider link counts are unconfirmed leads, not legal identity, control, "
    "local membership or portfolios that can be added together.",
    "Personal, trust or estate, unknown and withheld names are left out of the list but still "
    "count in totals. No additional names are shown.",
    "These profiles don't show control between related companies, purchase history or rental "
    "status.",
]


def _integer(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a nonnegative integer")
    return value


def _counts(raw, columns):
    if isinstance(raw, dict):
        if set(raw) != set(COUNT_FIELDS):
            raise ValueError("Count fields do not match the declared contract")
        result = {k: _integer(raw[k], k) for k in COUNT_FIELDS}
    else:
        if not isinstance(raw, list) or len(raw) != len(columns):
            raise ValueError("Malformed encoded count vector")
        result = {k: _integer(v, k) for k, v in zip(columns, raw)}
    if (
        result["housing_units_missing_parcels"] + result["housing_units_zero_parcels"]
        > result["housing_parcels"]
    ):
        raise ValueError("Unit missingness exceeds housing parcels")
    if result["all_parcels"] != sum(
        result[k] for k in ("housing_parcels", "nonhousing_parcels", "unknown_membership_parcels")
    ):
        raise ValueError("Parcel membership does not partition all parcels")
    return result


def _table(payload, name):
    table = payload[name]
    columns = table["columns"]
    if len(columns) != len(set(columns)):
        raise ValueError(f"Duplicate {name} table columns")
    result = []
    for row in table["rows"]:
        if len(row) != len(columns):
            raise ValueError(f"Malformed {name} table row")
        result.append(dict(zip(columns, row)))
    return result


def _zero():
    return dict.fromkeys(COUNT_FIELDS, 0)


def _add(target, source):
    for field in COUNT_FIELDS:
        target[field] += source[field]


def _ranks(items, metric):
    ordered = sorted(items, key=lambda g: (-g["counts"][metric], g["name"], g["id"]))
    frequencies = Counter(g["counts"][metric] for g in ordered)
    first = {}
    position = 1
    for score in sorted(frequencies, reverse=True):
        first[score] = position
        position += frequencies[score]
    rank = {}
    for ordinal, group in enumerate(ordered, 1):
        value = group["counts"][metric]
        rank[group["id"]] = {
            "ordinal": ordinal,
            "tie_first": first[value],
            "tie_last": first[value] + frequencies[value] - 1,
            "value": value,
            "metric": metric,
            "eligible_groups": len(ordered),
        }
    return (ordered, rank)


def build_profiles(payload: dict, *, source_sha256: str, per_county: int = 25) -> dict:
    if not re.fullmatch("[0-9a-f]{64}", source_sha256):
        raise ValueError("source_sha256 must identify the input bytes")
    if isinstance(per_county, bool) or not isinstance(per_county, int) or per_county < 1:
        raise ValueError("per_county must be a positive integer")
    if payload.get("schema_version") != "investigation-v1":
        raise ValueError("Unsupported public projection schema")
    columns = payload["encoding"]["count_columns"]
    if len(columns) != len(set(columns)) or set(columns) != set(COUNT_FIELDS):
        raise ValueError("Unsupported count encoding")
    meta = payload["meta"]
    snapshots = [
        {
            k: s.get(k)
            for k in (
                "source_id",
                "snapshot_id",
                "archive_sha256",
                "source_as_of_date",
                "retrieved_at",
            )
        }
        for s in meta["source_snapshots"]
    ]
    groups = {}
    for group in _table(payload, "groups"):
        if group["id"] in groups:
            raise ValueError("Duplicate recorded-name group ID")
        if group["owner_type"] not in PUBLIC_TYPES:
            raise ValueError("Nonpublic owner category in named projection")
        if not isinstance(group["name"], str) or not group["name"].strip():
            raise ValueError("Missing public recorded name")
        broad = _counts(group["counts"], columns)
        counties = {}
        for county, raw in group["counties"].items():
            if county not in COUNTIES:
                raise ValueError("Unknown county in recorded-name group")
            counties[county] = _counts(raw, columns)
        combined = _zero()
        for values in counties.values():
            _add(combined, values)
        if combined != broad:
            raise ValueError("Broader group counts disagree with county counts")
        statuses = {
            k: _integer(v, "registry observation count")
            for k, v in group["registry_statuses"].items()
        }
        if (
            set(statuses) - {"unique", "ambiguous", "none", "no_link_observation"}
            or sum(statuses.values()) > broad["housing_parcels"]
        ):
            raise ValueError("Registry observations have invalid scope or accounting")
        missing_observations = broad["housing_parcels"] - sum(
            v for k, v in statuses.items() if k != "no_link_observation"
        )
        if (
            "no_link_observation" in statuses
            and statuses["no_link_observation"] != missing_observations
        ):
            raise ValueError("Explicit no-link observation count disagrees with group scope")
        statuses["no_link_observation"] = missing_observations
        groups[group["id"]] = dict(
            id=group["id"],
            name=group["name"],
            owner_type=group["owner_type"],
            counts=broad,
            counties=counties,
            registry_statuses=statuses,
        )
    totals = defaultdict(_zero)
    tracts = defaultdict(lambda: defaultdict(_zero))
    for cell in _table(payload, "group_cells"):
        gid, county = (cell["group_id"], cell["county"])
        if (
            gid not in groups
            or county not in COUNTIES
            or cell["owner_type"] != groups[gid]["owner_type"]
        ):
            raise ValueError("Group cell identity/category/county mismatch")
        counts = _counts(cell["counts"], columns)
        if counts["all_parcels"] != counts["housing_parcels"]:
            raise ValueError("Public group cells must contain included housing only")
        _add(totals[gid, county], counts)
        _add(tracts[gid, county][cell["tract_geoid"]], counts)
    for gid, group in groups.items():
        for county in COUNTIES:
            if totals[gid, county] != group["counties"].get(county, _zero()):
                raise ValueError("Group cells disagree with declared county totals")
    county_counts = {}
    for county in payload["counties"]:
        if county["county"] in county_counts or county["county"] not in COUNTIES:
            raise ValueError("Duplicate or unknown county totals")
        county_counts[county["county"]] = _counts(county["counts"], columns)
    if set(county_counts) != set(COUNTIES):
        raise ValueError("Both county aggregate records are required")
    candidates = {}
    for candidate in _table(payload, "registry_candidates"):
        if candidate["id"] in candidates:
            raise ValueError("Duplicate registry candidate")
        candidates[candidate["id"]] = {
            k: candidate[k]
            for k in ("id", "name", "registry_number", "status", "filing_type", "snapshot_id")
        }
    relationships = defaultdict(list)
    edge_keys = set()
    for edge in _table(payload, "relationships"):
        key = (edge["group_id"], edge["candidate_id"])
        if (
            key in edge_keys
            or key[0] not in groups
            or key[1] not in candidates
            or (edge["match_status"] != "unique")
        ):
            raise ValueError("Duplicate or invalid candidate relationship")
        edge_keys.add(key)
        relationships[key[0]].append(
            {
                "candidate": candidates[key[1]],
                "parcel_count": _integer(edge["parcel_count"], "edge parcel count"),
                "method": edge["method"],
                "rules_version": edge["rules_version"],
                "scope": "Possible relationship across both counties, unfiltered; which local "
                "parcels belong to it is not listed",
                "identity_status": "unvalidated_registry_candidate",
                "units": None,
                "unit_count_reason": "Candidate relationships contain no known-unit field",
            }
        )
    profiles = []
    summaries = []
    for county in COUNTIES:
        items = [
            {"id": gid, "name": g["name"], "counts": totals[gid, county]}
            for gid, g in groups.items()
            if totals[gid, county]["housing_parcels"] > 0
        ]
        ordered, ranks = _ranks(items, "housing_parcels")
        _, unit_ranks = _ranks(items, "housing_units_known_sum")
        public = _zero()
        for item in items:
            _add(public, item["counts"])
        if any(public[k] > county_counts[county][k] for k in COUNT_FIELDS):
            raise ValueError("Public subset exceeds county aggregate counts")
        selected = ordered[:per_county]
        cutoff = ranks[selected[-1]["id"]] if selected else None
        selected_counts = _zero()
        for item in selected:
            gid = item["id"]
            group = groups[gid]
            counts = dict(item["counts"])
            _add(selected_counts, counts)
            footprint = [
                {"tract_geoid": tract, "counts": dict(values)}
                for tract, values in tracts[gid, county].items()
            ]
            footprint.sort(key=lambda r: (-r["counts"]["housing_parcels"], r["tract_geoid"] or ""))
            observations = dict(group["registry_statuses"])
            provenance = {
                "projection_sha256": source_sha256,
                "build_id": meta["build_id"],
                "capture_snapshot_sha256": meta["capture_snapshot_sha256"],
                "workspace_sha256": meta["workspace_sha256"],
                "classification_version": meta["classification_version"],
                "classification_status": meta["classification_status"],
                "normalization_version": meta["normalization_version"],
                "source_snapshots": snapshots,
                "count_source": "Public group_cells, summed separately and checked against the "
                "county and group totals",
            }
            profiles.append(
                {
                    "profile_id": county + ":" + gid,
                    "county": county,
                    "group_id": gid,
                    "recorded_name": group["name"],
                    "owner_type": group["owner_type"],
                    "identity_status": "normalized_recorded_name_unvalidated",
                    "county_name_enrichment": "not_applied",
                    "selection": {
                        "population": "Public recorded-name organization groups with included "
                        "housing parcels in this county",
                        "allowed_categories": sorted(PUBLIC_TYPES),
                        "primary_rank": ranks[gid],
                        "known_unit_rank": unit_ranks[gid],
                        "requested_profiles": per_county,
                        "selected_profiles": len(selected),
                        "cutoff": cutoff,
                        "tie_break": "Sorted by count, highest first, then by name and stable "
                        "group ID in ascending order; the order does not show "
                        "confidence",
                    },
                    "county_counts": counts,
                    "county_public_subset_counts": dict(public),
                    "county_all_record_counts": dict(county_counts[county]),
                    "own_known_unit_count_incomplete": counts["housing_units_missing_parcels"] > 0,
                    "known_unit_comparison_incomplete": public["housing_units_missing_parcels"] > 0,
                    "unit_rank_definition": "Rank by known unit totals; missing unit counts in any "
                    "eligible group mean this may not reflect total units",
                    "tract_distribution": footprint,
                    "unmapped_housing_parcels": tracts[gid, county].get(None, _zero())[
                        "housing_parcels"
                    ],
                    "broader_group_counts": dict(group["counts"]),
                    "registry_observation_scope": "Unfiltered recorded-name group across both "
                    "counties; not this county's parcel subset",
                    "registry_observations": observations,
                    "candidate_relationships": sorted(
                        relationships[gid], key=lambda e: e["candidate"]["id"]
                    ),
                    "provenance": provenance,
                    "limits": list(LIMITS),
                    "review_status": "Totals with their sources; owners are matched by name",
                }
            )
        summaries.append(
            {
                "county": county,
                "eligible_public_groups": len(items),
                "selected_profiles": len(selected),
                "public_subset_counts": public,
                "all_record_counts": dict(county_counts[county]),
                "selected_counts": selected_counts,
                "cutoff": cutoff,
            }
        )
    return {
        "schema": "owner-profile-candidate-v1",
        "source_sha256": source_sha256,
        "build_id": meta["build_id"],
        "status": "candidate_not_integrated",
        "selection_metric": "county_housing_parcels",
        "secondary_metric": "county_known_recorded_units",
        "counties": summaries,
        "profiles": profiles,
        "limits": list(LIMITS),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=PROJECT / "app/data/investigation.json")
    parser.add_argument("--output", type=Path, default=Path(__file__).parent / "candidate-profiles")
    args = parser.parse_args(argv)
    raw = args.input.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != PUBLIC_SHA256:
        raise ValueError(
            "Input file changed since it was recorded; check it before updating profile inputs"
        )
    result = build_profiles(json.loads(raw), source_sha256=digest)
    if len(result["profiles"]) != 50:
        raise ValueError("Expected 25 profiles in each county")
    output = args.output.resolve()
    owner_root = Path(__file__).parent.resolve()
    if output == owner_root or owner_root not in output.parents or args.output.is_symlink():
        raise ValueError("Output must be a new directory inside analysis/owner-profiles")
    if output.exists():
        raise ValueError("Output directory already exists; choose a new one")
    output.mkdir(parents=True)
    (output / "profiles.json").write_text(
        json.dumps(result, sort_keys=True, indent=2, allow_nan=False) + "\n"
    )
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(
        [
            "county",
            "group_id",
            "recorded_name",
            "owner_type",
            "parcel_rank",
            "parcel_tie_first",
            "parcel_tie_last",
            "housing_parcels",
            "known_units",
            "unit_rank",
            "unit_tie_first",
            "unit_tie_last",
            "missing_unit_parcels",
            "unmapped_housing_parcels",
            "projection_sha256",
            "build_id",
            "identity_status",
            "county_name_enrichment",
            "selection_population",
            "limits",
        ]
    )
    for p in result["profiles"]:
        pr, ur = (p["selection"]["primary_rank"], p["selection"]["known_unit_rank"])
        name = p["recorded_name"]
        if name[:1] in "=+-@\t\r\n":
            name = "'" + name
        writer.writerow(
            [
                p["county"],
                p["group_id"],
                name,
                p["owner_type"],
                pr["ordinal"],
                pr["tie_first"],
                pr["tie_last"],
                p["county_counts"]["housing_parcels"],
                p["county_counts"]["housing_units_known_sum"],
                ur["ordinal"],
                ur["tie_first"],
                ur["tie_last"],
                p["county_counts"]["housing_units_missing_parcels"],
                p["unmapped_housing_parcels"],
                digest,
                p["provenance"]["build_id"],
                p["identity_status"],
                p["county_name_enrichment"],
                p["selection"]["population"],
                " ".join(p["limits"]),
            ]
        )
    (output / "profiles.csv").write_text(stream.getvalue())
    hashes = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in output.iterdir() if p.is_file()
    }
    (output / "manifest.json").write_text(
        json.dumps(
            {
                "status": "candidate_not_integrated",
                "source_sha256": digest,
                "builder_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "files_sha256": hashes,
                "profiles": 50,
                "limits": LIMITS,
            },
            indent=2,
        )
        + "\n"
    )
    print(
        json.dumps(
            {
                "candidate": str(output),
                "profiles": 50,
                "source_sha256": digest,
                "status": "candidate_not_integrated",
            }
        )
    )


if __name__ == "__main__":
    main()
