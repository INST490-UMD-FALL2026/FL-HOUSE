"""Lists the Florida Department of Revenue land use codes we count as housing, and cleans up a raw
use code to decide whether a property is housing (yes, no or unknown).
"""

from __future__ import annotations
from typing import Final

DOR_CODES: Final[dict[str, str]] = {
    "001": "Single family residential",
    "002": "Mobile / manufactured home",
    "003": "Multi-family, 10+ units",
    "004": "Condominium",
    "005": "Cooperative",
    "008": "Multi-family, fewer than 10 units",
}
MISSING_CODE_SENTINELS: Final[frozenset[str]] = frozenset({"000"})


def normalize_dor_code(raw: str | None) -> str | None:
    if raw is None:
        return None
    value = raw.strip()
    if not value:
        return None
    if not value.isdigit():
        return None
    if len(value) > 3:
        value = str(int(value))
        if len(value) > 3:
            return None
    code = value.zfill(3)
    if code in MISSING_CODE_SENTINELS:
        return None
    return code


def is_housing_code(raw: str | None) -> bool | None:
    code = normalize_dor_code(raw)
    if code is None:
        return None
    return code in DOR_CODES


def membership(raw: str | None) -> str:
    flag = is_housing_code(raw)
    if flag is None:
        return "unknown"
    return "yes" if flag else "no"
