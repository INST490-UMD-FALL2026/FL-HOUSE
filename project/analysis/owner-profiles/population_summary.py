"""Groups housing parcels in each county by cleaned owner name and owner type, then counts the
parcels and units held by owners with at least 5, 10, 25, 50, or 100 parcels and ranks the top
25. Runs with the six main housing use codes and again with codes 006 and 007 added; protected
and withheld names count in the totals but are never ranked.
"""

from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
import re
from pipeline.normalize import classifications, names

VERSION = "recorded-name-population-sensitivity-v1"
BASELINE_CODES = frozenset({"001", "002", "003", "004", "005", "008"})
EXPANDED_CODES = BASELINE_CODES | {"006", "007"}
PUBLIC_TYPES = {"business", "government", "other_organization"}
COUNT_FIELDS = (
    "parcels",
    "known_units",
    "missing_units_parcels",
    "zero_units_parcels",
    "unmapped_parcels",
)
PLACEHOLDER = re.compile("FS\\s*#?\\s*119", re.I)


def counts():
    return dict.fromkeys(COUNT_FIELDS, 0)


def units(value):
    if value is None or isinstance(value, bool) or (not str(value).strip()):
        return None
    try:
        n = Decimal(str(value))
    except InvalidOperation:
        return None
    return int(n) if n.is_finite() and n >= 0 and (n == n.to_integral_value()) else None


def add(total, value, mapped):
    total["parcels"] += 1
    total["unmapped_parcels"] += not mapped
    if value is None:
        total["missing_units_parcels"] += 1
    else:
        total["known_units"] += value
        total["zero_units_parcels"] += value == 0


def summed(values):
    result = counts()
    for value in values:
        for field in COUNT_FIELDS:
            result[field] += value[field]
    return result


def percentage(numerator, denominator):
    return 100 * numerator / denominator if denominator else None


def permitted_key(raw, protected, kind):
    if protected:
        return (None, "protected_under_retained_union")
    if raw is None or not isinstance(raw, str) or (not raw.strip()):
        return (None, "missing_recorded_name")
    text = raw.strip().upper()
    if PLACEHOLDER.search(text) or text in {
        "SECURE",
        "SECURE RECORD",
        "SECURE OWNER",
        "SECURE RECORD OWNER",
    }:
        return (None, "withheld_placeholder")
    key = names.match_key(raw)
    if not key:
        return (None, "normalized_empty_name")
    if classifications.WITHHELD.search(key):
        return (None, "withheld_placeholder")
    return ((kind, key), None)


def public_keys(groups):
    result = {}
    basis = {
        "business": "explicit_entity_suffix",
        "government": "government_name_pattern",
        "other_organization": "organization_name_pattern",
    }
    for group in groups:
        kind = group["owner_type"]
        value = group["name"]
        gid = group["id"]
        if (
            kind not in PUBLIC_TYPES
            or not isinstance(value, str)
            or (not re.fullmatch("name_[a-f0-9]{24}", gid))
        ):
            raise ValueError("Only public organization groups may be supplied")
        actual, reasons = classifications.owner_type(value)
        if actual != kind or basis[kind] not in reasons:
            raise ValueError("Public name policy mismatch")
        key = (kind, names.match_key(value))
        if key in result and result[key] != gid:
            raise ValueError("Ambiguous public group key")
        result[key] = gid
    return result


def rank_summary(groups, public, metric, top):
    ordered = sorted(groups, key=lambda k: (-groups[k][metric], k[1], k[0]))
    frequencies = Counter(groups[k][metric] for k in ordered)
    lower = {}
    total = 0
    for value in sorted(frequencies, reverse=True):
        lower[value] = total + 1
        total += frequencies[value]
    items = []
    for ordinal, key in enumerate(ordered[:top], 1):
        value = groups[key][metric]
        first = lower[value]
        items.append(
            {
                "ordinal_rank": ordinal,
                "competition_rank": first,
                "tie_first": first,
                "tie_last": first + frequencies[value] - 1,
                "owner_type": key[0],
                "public_group_id": public.get(key),
                "name_display": "existing_public_organization"
                if key in public
                else "name_omitted_under_display_policy",
                "counts": dict(groups[key]),
            }
        )
    cutoff = groups[ordered[min(top, len(ordered)) - 1]][metric] if ordered else None
    return {
        "metric": metric,
        "eligible_recorded_name_groups": len(groups),
        "requested_fixed_count": top,
        "selected_count": len(items),
        "cutoff": cutoff,
        "cutoff_tie_first": lower[cutoff] if cutoff is not None else None,
        "cutoff_tie_last": lower[cutoff] + frequencies[cutoff] - 1 if cutoff is not None else None,
        "tie_inclusive_selected_count": sum(groups[k][metric] >= cutoff for k in ordered)
        if cutoff is not None
        else 0,
        "items": items,
        "selected_totals": summed(groups[k] for k in ordered[:top]),
        "rank_basis": "Observed normalized recorded-name group; not verified owner or operation",
        "unit_limit": "Known recorded unit sums only; missing units may change complete-unit "
        "ranking",
    }


def scenario(groups, all_types, all_counts, unrankable, public, thresholds, top):
    known_groups = {k: v for k, v in groups.items() if k[0] != "unknown"}
    public_groups = {k: v for k, v in groups.items() if k in public}
    unknown = all_types["unknown"]["parcels"]
    known_denominator = all_counts["parcels"] - unknown
    business = all_types["business"]["parcels"]
    unknown_units = all_types["unknown"]["known_units"]
    known_type_units = all_counts["known_units"] - unknown_units
    business_units = all_types["business"]["known_units"]
    group_totals = summed(groups.values())
    assert all(group_totals[k] + unrankable[k] == all_counts[k] for k in COUNT_FIELDS)
    bands = []
    edges = [1, *thresholds]
    for i, low in enumerate(edges):
        high = edges[i + 1] if i + 1 < len(edges) else None
        selected = {
            k: v
            for k, v in groups.items()
            if v["parcels"] >= low and (high is None or v["parcels"] < high)
        }
        bands.append(
            {
                "minimum_parcels_inclusive": low,
                "maximum_parcels_exclusive": high,
                "recorded_name_groups": len(selected),
                "all_grouped_counts": summed(selected.values()),
                "business_grouped_counts": summed(
                    v for k, v in selected.items() if k[0] == "business"
                ),
                "unknown_owner_type_grouped_counts": summed(
                    v for k, v in selected.items() if k[0] == "unknown"
                ),
            }
        )
    sensitivities = []
    for threshold in thresholds:
        selected = {k: v for k, v in groups.items() if v["parcels"] >= threshold}
        all_selected = summed(selected.values())
        business_selected = summed(v for k, v in selected.items() if k[0] == "business")
        known_selected = summed(v for k, v in selected.items() if k[0] != "unknown")
        sensitivities.append(
            {
                "minimum_group_parcels": threshold,
                "recorded_name_groups": len(selected),
                "business_counts": business_selected,
                "all_grouped_counts": all_selected,
                "without_unknown_grouped_counts": known_selected,
                "business_parcel_share_all_included_pct": percentage(
                    business_selected["parcels"], all_counts["parcels"]
                ),
                "business_parcel_share_without_unknown_type_pct": percentage(
                    business_selected["parcels"], known_denominator
                ),
            }
        )
    return {
        "all_included_counts": dict(all_counts),
        "owner_type_counts": {k: dict(v) for k, v in sorted(all_types.items())},
        "rankable_group_totals": group_totals,
        "unrankable_grouping_counts": dict(unrankable),
        "denominators": {
            "all_included_housing_parcels": all_counts["parcels"],
            "unknown_owner_type_parcels": unknown,
            "without_unknown_owner_type_parcels": known_denominator,
            "business_owner_type_parcels": business,
            "business_parcel_share_all_pct": percentage(business, all_counts["parcels"]),
            "business_parcel_share_without_unknown_type_pct": percentage(
                business, known_denominator
            ),
            "all_included_known_units": all_counts["known_units"],
            "unknown_owner_type_known_units": unknown_units,
            "without_unknown_owner_type_known_units": known_type_units,
            "business_owner_type_known_units": business_units,
            "business_known_unit_share_all_pct": percentage(
                business_units, all_counts["known_units"]
            ),
            "business_known_unit_share_without_unknown_type_pct": percentage(
                business_units, known_type_units
            ),
            "meaning": "Unknown owner type only; not unknown rental status, unconfirmed registry "
            "matches, or all names that are not shown",
        },
        "rankings": {
            metric: {
                "all_rankable_recorded_names": rank_summary(groups, public, metric, top),
                "without_unknown_owner_type": rank_summary(known_groups, public, metric, top),
                "reviewed_public_group_subset": rank_summary(public_groups, public, metric, top),
            }
            for metric in ["parcels", "known_units"]
        },
        "size_bands": bands,
        "threshold_sensitivity": sensitivities,
        "size_meaning": "Size bands based on the parcels recorded under each name; not a measure "
        "of organization type or confirmed operations",
    }


def summarize(rows, reviewed_public_groups, *, thresholds=(5, 10, 25, 50, 100), top=25):
    if type(top) is not int or not 1 <= top <= 100:
        raise ValueError("Invalid requested fixed rank count")
    if (
        not thresholds
        or any(type(n) is not int or n <= 1 for n in thresholds)
        or list(thresholds) != sorted(set(thresholds))
    ):
        raise ValueError("Thresholds must be unique increasing integers greater than 1")
    public = public_keys(reviewed_public_groups)
    grouped = {}
    total = {}
    types = {}
    unrankable = {}
    reasons = {}
    seen = set()
    extra_codes = {
        county: {
            code: {
                "all": counts(),
                "protected": counts(),
                "public_group_eligible": counts(),
                "county_key_present": counts(),
            }
            for code in ["006", "007"]
        }
        for county in ["duval", "leon"]
    }
    for county in ["duval", "leon"]:
        for scope in ["baseline_six_codes", "expanded_eight_codes"]:
            key = (county, scope)
            grouped[key] = {}
            total[key] = counts()
            types[key] = {kind: counts() for kind in classifications.OWNER_TYPES}
            unrankable[key] = counts()
            reasons[key] = Counter()
    for row in rows:
        county = row["county"]
        pid = row["parcel_id"]
        kind = row["owner_type"]
        protected = row["protected"]
        if (
            county not in {"duval", "leon"}
            or not isinstance(pid, str)
            or (not pid.strip())
            or (kind not in classifications.OWNER_TYPES)
            or (type(protected) is not bool)
        ):
            raise ValueError("Invalid source record contract")
        if type(row.get("mapped_tract")) is not bool or (
            "county_key_present" in row and type(row["county_key_present"]) is not bool
        ):
            raise ValueError("Source coverage states require explicit booleans")
        if (county, pid) in seen:
            raise ValueError("Duplicate county-qualified parcel key; summary stopped")
        seen.add((county, pid))
        code = row["use_code"]
        value = units(row.get("units"))
        mapped = bool(row["mapped_tract"])
        if code not in EXPANDED_CODES:
            continue
        private_key, reason = permitted_key(
            None if protected else row.get("recorded_name"), protected, kind
        )
        if code in {"006", "007"}:
            detail = extra_codes[county][code]
            add(detail["all"], value, mapped)
            if protected:
                add(detail["protected"], value, mapped)
            if private_key in public:
                add(detail["public_group_eligible"], value, mapped)
            if row.get("county_key_present"):
                add(detail["county_key_present"], value, mapped)
        for scope in ["baseline_six_codes", "expanded_eight_codes"]:
            if scope == "baseline_six_codes" and code not in BASELINE_CODES:
                continue
            key = (county, scope)
            add(total[key], value, mapped)
            add(types[key][kind], value, mapped)
            if reason:
                add(unrankable[key], value, mapped)
                reasons[key][reason] += 1
            else:
                add(grouped[key].setdefault(private_key, counts()), value, mapped)
    result = {
        "schema_version": VERSION,
        "normalization_version": names.RULES_VERSION,
        "classification_version": classifications.VERSION,
        "grouping": "Grouped within each county by owner_type and cleaned DOR name; different "
        "names and related companies are not merged",
        "rank_tie_break": "Sorted by the measure, highest first, then by cleaned private name and "
        "owner type in ascending order. Private values are not published, and "
        "the rank number is not a lasting ID.",
        "scopes": {
            "baseline_six_codes": sorted(BASELINE_CODES),
            "expanded_eight_codes": sorted(EXPANDED_CODES),
        },
        "additional_residential_code_review": extra_codes,
        "counties": {},
        "public_exportable": "needs a separate privacy check first",
        "limits": [
            "Recorded-name groups are not verified owners or operations; truncation and "
            "normalization can merge/split identities.",
            "Groups whose names are not public appear only as counts and ranks, with no name or "
            "identifier.",
            "Protected/blank/withheld records remain in population totals but cannot be assigned a "
            "recorded-name size or rank.",
            "Unknown owner-type sensitivity is different from missing rental evidence and "
            "registry-match uncertainty.",
            "The eight-code version is a sensitivity check; the released data still uses the "
            "six-code definition.",
            "Counts and ranks may be indirectly identifying; omission is not a formal anonymity "
            "guarantee.",
        ],
    }
    for county in ["duval", "leon"]:
        result["counties"][county] = {}
        for scope in result["scopes"]:
            key = (county, scope)
            s = scenario(
                grouped[key], types[key], total[key], unrankable[key], public, thresholds, top
            )
            s["unrankable_reason_counts"] = dict(sorted(reasons[key].items()))
            result["counties"][county][scope] = s
        baseline = total[county, "baseline_six_codes"]
        expanded = total[county, "expanded_eight_codes"]
        added = summed(detail["all"] for detail in extra_codes[county].values())
        assert all(expanded[field] - baseline[field] == added[field] for field in COUNT_FIELDS)
    return result
