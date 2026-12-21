"""Finds possible Sunbiz company matches for owner names by comparing cleaned names, and labels
each name's result as one match, several matches or no match.
"""

from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
from pipeline.land.sunbiz import iter_cor
from pipeline.normalize.names import match_key


@dataclass
class Candidate:
    cor_number: str
    cor_name: str
    status: str
    filing_type: str
    match_key_: str


def collect_owner_names(rows) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for county, parcel_id, owner_raw, *_ in rows:
        key = match_key(owner_raw)
        if not key:
            continue
        entry = out.setdefault(key, {"raw": owner_raw, "parcels": 0, "counties": set()})
        entry["parcels"] += 1
        entry["counties"].add(county)
    return out


def build_index(
    zip_path, wanted: set[str], limit: int | None = None, stats: dict | None = None
) -> dict[str, list[Candidate]]:
    index: dict[str, list[Candidate]] = defaultdict(list)
    for record in iter_cor(zip_path, limit=limit, stats=stats):
        key = match_key(record.cor_name)
        if key in wanted:
            index[key].append(
                Candidate(
                    cor_number=record.cor_number,
                    cor_name=record.cor_name,
                    status=record.status,
                    filing_type=record.filing_type,
                    match_key_=key,
                )
            )
    return dict(index)


def classify(candidates: list[Candidate]) -> tuple[str, Candidate | None]:
    if not candidates:
        return ("none", None)
    if len(candidates) == 1:
        return ("unique", candidates[0])
    return ("ambiguous", None)
