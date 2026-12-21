"""Rules that sort each owner name into a type (individual, business, trust or estate, government,
other organization or unknown) and estimate whether a housing property is a rental from its
homestead exemption, unit count, use code and mailing address. It also decides which owner names
the site may show: only business names with a suffix such as LLC or INC.
"""

from __future__ import annotations
import re
from pipeline.normalize.names import basic_norm, match_key

VERSION = "owner-rental-v1"
OWNER_TYPES = {
    "individual",
    "business",
    "trust_estate",
    "government",
    "other_organization",
    "unknown",
}
RENTAL_STATUSES = {
    "likely_owner_occupied",
    "likely_rental",
    "likely_owner_occupied_with_rental_units",
    "possible_rental",
    "unknown",
    "not_housing",
}
BUSINESS_SUFFIX = re.compile("\\b(?:LLC|PLLC|LLLP|LLP|INC|CORP|LP|LTD|LC)\\b")
TRUST = re.compile("\\b(?:TRUST|TRUSTEE|TRUSTEES|TR|TRS|TRTE|ESTATE|EST|ESTATES)\\b")
GOVERNMENT = re.compile(
    "^(?:CITY OF|COUNTY OF|STATE OF|UNITED STATES|US GOVERNMENT|U S GOVERNMENT|DUVAL COUNTY|LEON "
    "COUNTY|SCHOOL BOARD|HOUSING AUTHORITY)\\b"
)
ORGANIZATION = re.compile(
    "\\b(?:CHURCH|MINISTRIES|SYNAGOGUE|MOSQUE|TEMPLE|CHARITY|FOUNDATION|ASSOCIATION|UNIVERSITY|SCHOOL|CONDOMINIUM|HOMEOWNERS)\\b"
)
UNCERTAIN_BUSINESS = re.compile(
    "\\b(?:HOLDINGS?|PROPERTIES|PROPERTY|INVESTMENTS?|CAPITAL|GROUP|PARTNERS|ASSOCIATES|REALTY|MANAGEMENT|ENTERPRISES?|COMPANY|CO)\\b"
)
WITHHELD = re.compile("\\b(?:CONFIDENTIAL|REDACTED|PROTECTED|WITHHELD|UNKNOWN|EXEMPT)\\b")


def owner_type(name: str | None) -> tuple[str, list[str]]:
    key = match_key(name or "")
    if not key or WITHHELD.search(key):
        return ("unknown", ["missing_or_withheld_owner"])
    if GOVERNMENT.search(key):
        return ("government", ["government_name_pattern"])
    if TRUST.search(key):
        return ("trust_estate", ["trust_or_estate_name_pattern"])
    if ORGANIZATION.search(key):
        return ("other_organization", ["organization_name_pattern"])
    if BUSINESS_SUFFIX.search(key):
        return ("business", ["explicit_entity_suffix"])
    if UNCERTAIN_BUSINESS.search(key):
        return ("unknown", ["business_shaped_name_without_entity_suffix"])
    words = key.split()
    if 2 <= len(words) <= 8 and all(re.fullmatch("[A-Z]+", w) for w in words):
        return ("individual", ["person_name_shape_only"])
    return ("unknown", ["unclassified_name"])


def public_owner_name(name: str | None) -> str | None:
    kind, basis = owner_type(name)
    return name if kind == "business" and "explicit_entity_suffix" in basis else None


def _address(value: str | None) -> str | None:
    value = basic_norm(value or "")
    return value or None


def rental_status(
    *,
    housing: str,
    homestead_exemption: float | None,
    units: int | None,
    use_code: str | None,
    mailing_address: str | None,
    situs_address: str | None,
    homestead_just_value: float | None = None,
) -> tuple[str, list[str]]:
    if housing == "no":
        return ("not_housing", ["outside_working_housing_codes"])
    if housing != "yes":
        return ("unknown", ["unknown_housing_membership"])
    if homestead_exemption is None or homestead_exemption < 0:
        return ("unknown", ["missing_homestead_value"])
    if homestead_exemption == 0 and homestead_just_value is not None and (homestead_just_value > 0):
        return (
            "unknown",
            [
                "homestead_exemption_zero",
                "positive_homestead_just_value",
                "conflicting_homestead_fields",
            ],
        )
    if homestead_exemption > 0:
        if units == 1:
            return (
                "likely_owner_occupied",
                ["homestead_exemption_positive", "one_residential_unit"],
            )
        if units is not None and 2 <= units <= 9:
            return (
                "likely_owner_occupied_with_rental_units",
                ["homestead_exemption_positive", "two_to_nine_residential_units"],
            )
        return ("unknown", ["homestead_exemption_positive", "unit_count_missing_or_outside_rule"])
    if use_code in {"003", "008"}:
        return ("likely_rental", ["homestead_exemption_zero", "multifamily_use_code"])
    mailing, situs = (_address(mailing_address), _address(situs_address))
    if not mailing or not situs:
        return ("unknown", ["homestead_exemption_zero", "missing_address_comparison"])
    if mailing == situs:
        return ("possible_rental", ["homestead_exemption_zero", "mailing_matches_situs"])
    return (
        "likely_rental",
        [
            "homestead_exemption_zero",
            "mailing_differs_from_situs",
            "address_comparison_is_heuristic",
        ],
    )
