"""Measures how concentrated housing ownership is in each census tract among recorded organization
names, as lower and upper bounds on the Herfindahl-Hirschman index (HHI), for all organizations
and for businesses only. Also checks that the tract and county parcel counts add up.
"""

from collections import Counter, defaultdict

VERSION = "recorded-name-concentration-v1"
COHORTS = ("all_public_organizations", "business_only")
USE_CODES = ("001", "002", "003", "004", "005", "008")
PUBLIC_TYPES = {"business", "government", "other_organization"}


def integer(value):
    if type(value) is not int or value < 0:
        raise ValueError("A nonnegative integer parcel count is required")
    return value


def summarize(group_counts, all_housing_n):
    all_n = integer(all_housing_n)
    if any(not isinstance(key, str) or not key for key in group_counts):
        raise ValueError("Group reference required")
    known = {key: integer(value) for key, value in group_counts.items()}
    known = {key: value for key, value in known.items() if value > 0}
    public_n = sum(known.values())
    if public_n > all_n:
        raise ValueError("Displayed parcels exceed all housing parcels")
    outside = all_n - public_n
    squares = sum(value * value for value in known.values())
    largest = max(known.values(), default=0)
    ties = sorted(key for key, value in known.items() if value == largest)
    lower = squares + outside if all_n else None
    upper = squares - largest * largest + (largest + outside) ** 2 if all_n else None
    return {
        "status": "no_housing_parcels"
        if not all_n
        else "no_displayed_public_name_groups"
        if not public_n
        else "available",
        "all_housing_n": all_n,
        "public_n": public_n,
        "outside_displayed_n": outside,
        "public_group_count": len(known),
        "public_coverage_pct": 100 * public_n / all_n if all_n else None,
        "public_sum_squared_counts": squares,
        "public_hhi_denominator": public_n * public_n,
        "public_name_hhi_10000": 10000 * squares / (public_n * public_n) if public_n else None,
        "largest_name_parcels": largest,
        "largest_name_share_public_pct": 100 * largest / public_n if public_n else None,
        "largest_name_share_all_housing_pct": 100 * largest / all_n if public_n else None,
        "largest_group_ids": ties,
        "largest_tie_count": len(ties),
        "wider_universe_allocation_bounds": {
            "status": "undefined_no_housing_parcels"
            if not all_n
            else "available_allocation_bounds",
            "lower_sum_squared_counts": lower,
            "upper_sum_squared_counts": upper,
            "denominator": all_n * all_n,
            "lower_hhi_10000": 10000 * lower / (all_n * all_n) if all_n else None,
            "upper_hhi_10000": 10000 * upper / (all_n * all_n) if all_n else None,
        },
    }


def build(groups, cells, tracts, counties, coverage):
    if not isinstance(groups, dict) or not isinstance(tracts, dict):
        raise ValueError("Explicit public maps required")
    by_tract = defaultdict(Counter)
    by_county = defaultdict(Counter)
    unmapped = defaultdict(Counter)
    group_totals = Counter()
    group_unmapped = Counter()
    seen = set()
    for gid, g in groups.items():
        if (
            g["id"] != gid
            or g["owner_type"] not in PUBLIC_TYPES
            or (not isinstance(g["name"], str))
            or (not g["name"])
        ):
            raise ValueError("Invalid public group record")
    for cell in cells:
        gid = cell["group_id"]
        county = cell["county"]
        tract = cell["tract_geoid"]
        if (
            gid not in groups
            or county not in ("duval", "leon")
            or cell["owner_type"] != groups[gid]["owner_type"]
            or (cell["use_code"] not in USE_CODES)
        ):
            raise ValueError("Invalid public cell reference or scope")
        if tract in tracts and tracts[tract]["county"] != county:
            raise ValueError("Cross-county tract")
        key = tuple(
            cell[k]
            for k in (
                "group_id",
                "county",
                "tract_geoid",
                "owner_type",
                "rental_status",
                "tier",
                "use_code",
            )
        )
        if key in seen:
            raise ValueError("Duplicate source public cell")
        seen.add(key)
        n = integer(cell["counts"]["housing_parcels"])
        group_totals[gid] += n
        by_county[county][gid] += n
        if tract in tracts:
            by_tract[tract][gid] += n
        else:
            unmapped[county][gid] += n
            group_unmapped[gid] += n
    for gid, g in groups.items():
        if group_totals[gid] != integer(g["counts"]["housing_parcels"]) or group_unmapped[
            gid
        ] != integer(g["unmapped_housing_parcels"]):
            raise ValueError("Public group totals and unmapped counts do not add up")
        for county, counts in g["counties"].items():
            if by_county[county][gid] != integer(counts["housing_parcels"]):
                raise ValueError("Public county group count mismatch")
    if sum(group_totals.values()) != integer(coverage["public_named_housing_parcels"]):
        raise ValueError("Full public population mismatch")
    county_all = {row["county"]: integer(row["counts"]["housing_parcels"]) for row in counties}
    if set(county_all) != {"duval", "leon"}:
        raise ValueError("County coverage incomplete")
    mapped_all = Counter()
    for tid, t in tracts.items():
        if t["tract_geoid"] != tid or t["county"] not in county_all:
            raise ValueError("Invalid tract list")
        mapped_all[t["county"]] += integer(t["counts"]["housing_parcels"])
    if sum(mapped_all.values()) != integer(coverage["mapped_housing_parcels"]):
        raise ValueError("Mapped all-housing denominator mismatch")
    if sum(county_all.values()) != integer(coverage["counts"]["housing_parcels"]):
        raise ValueError("Full all-housing denominator mismatch")
    result = {
        "version": VERSION,
        "tracts": {},
        "county_coverage": {},
        "source_cell_count": len(cells),
        "source_public_group_count": len(groups),
    }
    for cohort in COHORTS:
        selected = {
            gid
            for gid, g in groups.items()
            if cohort == "all_public_organizations" or g["owner_type"] == "business"
        }
        rows = {}
        for tid, t in sorted(tracts.items()):
            counts = {gid: n for gid, n in by_tract[tid].items() if gid in selected and n > 0}
            rows[tid] = {
                "tract_geoid": tid,
                "county": t["county"],
                "cohort": cohort,
                **summarize(counts, t["counts"]["housing_parcels"]),
                "group_parcel_counts": dict(sorted(counts.items())),
            }
        result["tracts"][cohort] = rows
        ledger = {}
        for county, all_n in sorted(county_all.items()):
            public = sum(n for gid, n in by_county[county].items() if gid in selected)
            unknown_geo = sum(n for gid, n in unmapped[county].items() if gid in selected)
            mapped = sum(row["public_n"] for row in rows.values() if row["county"] == county)
            if mapped + unknown_geo != public or public > all_n or mapped_all[county] > all_n:
                raise ValueError(
                    "County counts for mapped, displayed and all housing parcels do not add up"
                )
            ledger[county] = {
                "all_housing_n": all_n,
                "mapped_all_housing_n": mapped_all[county],
                "unmapped_all_housing_n": all_n - mapped_all[county],
                "public_n": public,
                "mapped_public_n": mapped,
                "unmapped_public_n": unknown_geo,
                "outside_displayed_n": all_n - public,
            }
        result["county_coverage"][cohort] = ledger
    return result
