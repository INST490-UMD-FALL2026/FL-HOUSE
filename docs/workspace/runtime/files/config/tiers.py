"""Defines the four confidence tiers (A to D) for property ownership and the rule that gives each
property its first tier, including the reasons a property is put in tier D.
"""

from __future__ import annotations
from typing import Final, Iterable

TIER_ORDER: Final[tuple[str, ...]] = ("A", "B", "C", "D")
TIER_LABELS: Final[dict[str, str]] = {
    "A": "Recorded owner field",
    "B": "Unique registry-name candidate",
    "C": "Heuristic signal",
    "D": "Unresolved evidence",
}
REASON_MISSING_USE_CODE: Final = "missing_use_code"
REASON_PROTECTED: Final = "protected_parcel"
REASON_AMBIGUOUS_MATCH: Final = "ambiguous_match"
REASON_JOIN_FAILED: Final = "join_failed"
REASON_NO_OWNER_FIELD: Final = "no_owner_field"
D_REASONS: Final[tuple[str, ...]] = (
    REASON_MISSING_USE_CODE,
    REASON_PROTECTED,
    REASON_AMBIGUOUS_MATCH,
    REASON_JOIN_FAILED,
    REASON_NO_OWNER_FIELD,
)


def assign_tier(
    *,
    dor_code: str | None,
    owner_name: str | None,
    join_ok: bool = True,
    entity_candidates: int = 0,
    heuristics: Iterable[str] = (),
) -> tuple[str, list[str]]:
    reasons: list[str] = []
    if dor_code is None:
        reasons.append(REASON_MISSING_USE_CODE)
    if not join_ok:
        reasons.append(REASON_JOIN_FAILED)
    if not owner_name or not owner_name.strip():
        reasons.append(REASON_NO_OWNER_FIELD)
    if reasons:
        return ("D", reasons)
    if entity_candidates == 1:
        return ("B", [])
    if entity_candidates > 1:
        return ("D", [REASON_AMBIGUOUS_MATCH])
    heuristic_list = list(heuristics)
    if heuristic_list:
        return ("C", heuristic_list)
    return ("A", [])
