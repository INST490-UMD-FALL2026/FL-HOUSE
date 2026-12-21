"""Holds the rule for tier C: an owner with a business-like name and no single company match goes
in tier C only if they also own more than one property or have an out-of-state mailing address.
"""

from __future__ import annotations

RULES_VERSION = "tier-c-v1"
MULTI_PARCEL_MIN = 2
HOME_STATE = "FL"
REASON_BUSINESS = "business_name"
REASON_MULTI_PARCEL = "multi_parcel"
REASON_OUT_OF_STATE = "out_of_state_mailing"


def tier_c_reasons(
    *,
    owner_name: str | None,
    mailing_state: str | None,
    parcel_count: int,
    unique_match: bool,
    business_like: bool,
) -> list[str]:
    if not business_like or unique_match:
        return []
    reasons = [REASON_BUSINESS]
    if parcel_count >= MULTI_PARCEL_MIN:
        reasons.append(REASON_MULTI_PARCEL)
    state = (mailing_state or "").strip().upper()
    if state and state != HOME_STATE:
        reasons.append(REASON_OUT_OF_STATE)
    if len(reasons) == 1:
        return []
    return reasons
