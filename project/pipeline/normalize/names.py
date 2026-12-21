"""Cleans up owner and company names so they can be compared: uppercase, no punctuation, and
endings like 'Limited Liability Company' shortened to 'LLC'. It also checks whether a name looks
like a business.
"""

from __future__ import annotations
import re
import unicodedata

RULES_VERSION = "names-v1"
SUFFIX_RULES_V1 = [
    ("\\bLIMITED LIABILITY (COMPANY|CO)\\b", "LLC"),
    ("\\bLTD LIABILITY (COMPANY|CO)\\b", "LLC"),
    ("\\bL L C\\b", "LLC"),
    ("\\bP L L C\\b", "PLLC"),
    ("\\bL L L P\\b", "LLLP"),
    ("\\bLIMITED PARTNERSHIP\\b", "LP"),
    ("\\bLTD PARTNERSHIP\\b", "LP"),
    ("\\bL P\\b", "LP"),
    ("\\bINCORPORATED\\b", "INC"),
    ("\\bCORPORATION\\b", "CORP"),
    ("\\bCOMPANY\\b", "CO"),
    ("\\bLIMITED\\b", "LTD"),
    ("\\bP A\\b", "PA"),
]
_SUFFIX_RULES = [(re.compile(p), r) for p, r in SUFFIX_RULES_V1]
ENTITY_SUFFIXES = {"LLC", "INC", "CORP", "CO", "LP", "LTD", "LLLP", "PLLC", "PA", "LC"}
ENTITY_TOKEN_RE = re.compile(
    "\\b(LLC|L\\s?L\\s?C|L\\.L\\.C\\.?|INC|INCORPORATED|CORP|CORPORATION|LP|L\\s?P|L\\.P\\.?|LLLP|TRUST|TRUSTEE|HOLDINGS?|PROPERTIES|PROPERTY|INVESTMENTS?|CAPITAL|GROUP|PARTNERS|ASSOCIATES|REALTY|MANAGEMENT|ENTERPRISES?)\\b",
    re.IGNORECASE,
)


def basic_norm(value: str) -> str:
    v = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    v = v.upper().replace("&", " AND ")
    v = re.sub("[.'`]", "", v)
    v = re.sub("[^A-Z0-9]+", " ", v)
    return re.sub(" +", " ", v).strip()


def match_key(value: str) -> str:
    v = basic_norm(value)
    for pat, rep in _SUFFIX_RULES:
        v = pat.sub(rep, v)
    v = re.sub("^THE ", "", v)
    return re.sub(" +", " ", v).strip()


def core_key(value: str) -> str:
    toks = match_key(value).split()
    while toks and toks[-1] in ENTITY_SUFFIXES:
        toks.pop()
    return " ".join(toks)


def is_business_like(value: str | None) -> bool:
    if not value:
        return False
    return bool(ENTITY_TOKEN_RE.search(value))
