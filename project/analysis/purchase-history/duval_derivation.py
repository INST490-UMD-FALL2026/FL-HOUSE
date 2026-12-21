"""Duval sales records do not name the buyer, so this estimates the buyer type of each sale from
the seller named on the parcel's next sale. It lists every reason an estimate can't be used
(date conflicts, protected records, non-deed sales, parcel changes) and totals the results by
owner type.
"""

from __future__ import annotations
from collections import Counter
from datetime import date
from typing import Iterable

VERSION = "next-recorded-seller-sensitivity-v2"
CATEGORIES = {
    "individual",
    "business",
    "trust_estate",
    "government",
    "other_organization",
    "unknown",
}
STATES = {"protected", "unassessed", "cleared_under_dated_mask"}
LINEAGE = {"known_change", "unassessed", "no_change_observed"}
CHRONOLOGY = {
    "complete_retained_attributable_sale_rows",
    "incomplete_retained_attributable_sale_rows",
    "unassessed",
}


def iso(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Expected an ISO date (YYYY-MM-DD)")
    return value


def validate(event):
    required = {
        "key",
        "date",
        "date_conflict",
        "deed_candidate",
        "field_conflict",
        "seller",
        "protection",
        "protection_basis",
        "lineage",
        "lineage_basis",
    }
    if not isinstance(event, dict) or set(event) != required:
        raise ValueError("Unsupported event envelope")
    if not isinstance(event["key"], str) or not event["key"]:
        raise ValueError("Missing event identity")
    if event["date"] is not None:
        iso(event["date"])
    for name in ("date_conflict", "deed_candidate", "field_conflict"):
        if type(event[name]) is not bool:
            raise ValueError("Invalid event decision")
    if event["protection"] not in STATES or event["lineage"] not in LINEAGE:
        raise ValueError("Unknown evidence state")
    for state, unknown, basis in (
        ("protection", "unassessed", "protection_basis"),
        ("lineage", "unassessed", "lineage_basis"),
    ):
        if event[state] != unknown and (
            not isinstance(event[basis], str) or not event[basis].strip()
        ):
            raise ValueError("Assessed evidence requires a basis")
    seller = event["seller"]
    if seller is not None:
        if not isinstance(seller, dict) or set(seller) != {
            "opaque_key",
            "category",
            "grain",
            "classifier_version",
        }:
            raise ValueError("Unsupported party field")
        if seller["category"] not in CATEGORIES or seller["grain"] != "recorded_field":
            raise ValueError("Only classified recorded fields are supported")
        if not all(
            isinstance(seller[k], str) and seller[k] for k in ("opaque_key", "classifier_version")
        ):
            raise ValueError("Missing party provenance")
        if event["protection"] != "cleared_under_dated_mask":
            raise ValueError("Protected or unassessed party payload is forbidden")


def evaluate_parcel(
    events: Iterable[dict],
    *,
    cutoff: str,
    assume_unchanged_parcel: bool = False,
    chronology_state: str = "unassessed",
    chronology_basis: str | None = None,
):
    iso(cutoff)
    if type(assume_unchanged_parcel) is not bool:
        raise ValueError("Scenario must be explicit")
    if chronology_state not in CHRONOLOGY:
        raise ValueError("Unknown source chronology coverage state")
    if chronology_state != "unassessed" and (
        not isinstance(chronology_basis, str) or not chronology_basis.strip()
    ):
        raise ValueError("Assessed chronology requires a source coverage basis")
    events = list(events)
    for event in events:
        validate(event)
    if len({e["key"] for e in events}) != len(events):
        raise ValueError("Duplicate event identity")
    unorderable = any(e["date"] is None or e["date_conflict"] for e in events)
    ordered = sorted(events, key=lambda e: (e["date"] or "", e["key"]))
    dates = Counter(e["date"] for e in ordered)
    output = []
    for i, event in enumerate(ordered):
        next_event = ordered[i + 1] if i + 1 < len(ordered) else None
        reasons = []
        if chronology_state != "complete_retained_attributable_sale_rows":
            reasons.append(
                "source_parcel_chronology_"
                + ("incomplete" if chronology_state.startswith("incomplete") else "unassessed")
            )
        if event["date"] is not None and event["date"] > cutoff:
            reasons.append("target_after_analytical_cutoff")
        if unorderable:
            reasons.append("parcel_chronology_unorderable")
        if event["date"] is not None and dates[event["date"]] > 1:
            reasons.append("target_same_day_collision")
        if not event["deed_candidate"]:
            reasons.append("target_not_documented_deed_candidate")
        if event["protection"] != "cleared_under_dated_mask":
            reasons.append("target_" + event["protection"])
        if next_event is None:
            reasons.append("no_immediate_successor")
        else:
            if next_event["date"] is not None and next_event["date"] > cutoff:
                reasons.append("successor_after_analytical_cutoff")
            if next_event["date"] is not None and dates[next_event["date"]] > 1:
                reasons.append("successor_same_day_collision")
            if not next_event["deed_candidate"]:
                reasons.append("immediate_successor_not_documented_deed_candidate")
            if next_event["protection"] != "cleared_under_dated_mask":
                reasons.append("successor_" + next_event["protection"])
            if next_event["field_conflict"]:
                reasons.append("successor_recorded_field_conflict")
            if next_event["seller"] is None:
                reasons.append("successor_recorded_field_unavailable")
        if event["lineage"] == "known_change":
            reasons.append("known_parcel_change")
        elif event["lineage"] == "unassessed" and (not assume_unchanged_parcel):
            reasons.append("parcel_lineage_unassessed")
        usable = not reasons
        output.append(
            {
                "event_key": event["key"],
                "successor_key": next_event["key"] if next_event else None,
                "status": "conditional_recorded_field"
                if usable and event["lineage"] == "unassessed"
                else "evidence_screened_recorded_field"
                if usable
                else "blocked",
                "category": next_event["seller"]["category"] if usable else "unknown",
                "lineage_assumed": usable and event["lineage"] == "unassessed",
                "reasons": reasons,
                "verified_buyer": False,
            }
        )
    return output


def summarize(decisions):
    decisions = list(decisions)
    categories = Counter(d["category"] for d in decisions)
    all_count = len(decisions)
    without_unknown = all_count - categories["unknown"]
    return {
        "all": all_count,
        "without_unknown": without_unknown,
        "categories": {c: categories[c] for c in sorted(CATEGORIES)},
        "usable_recorded_fields": sum(d["status"] != "blocked" for d in decisions),
        "assumption_based_fields": sum(d["lineage_assumed"] for d in decisions),
        "verified_buyers": 0,
        "business_share_all": 100 * categories["business"] / all_count if all_count else None,
        "business_share_without_unknown": 100 * categories["business"] / without_unknown
        if without_unknown
        else None,
        "stop_reasons_overlapping": dict(
            sorted(Counter(r for d in decisions for r in d["reasons"]).items())
        ),
    }
