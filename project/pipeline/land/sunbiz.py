"""Reads the fixed-width company records in the Sunbiz quarterly corporation file (cordata.zip),
pulling out each company's registry number, name, status, filing type, main address and filing
date. Lines with the wrong length are skipped and counted.
"""

from __future__ import annotations
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

RECORD_LENGTH = 1440
COR_FIELDS = [
    ("cor_number", 1, 12),
    ("cor_name", 13, 192),
    ("status", 205, 1),
    ("filing_type", 206, 15),
    ("prin_city", 305, 28),
    ("prin_state", 333, 2),
    ("prin_zip", 335, 10),
    ("file_date", 473, 8),
]
_SLICES = [(n, s - 1, s - 1 + l) for n, s, l in COR_FIELDS]
STATUS_LABELS = {"A": "active", "I": "inactive"}


@dataclass(frozen=True)
class CorRecord:
    cor_number: str
    cor_name: str
    status: str
    filing_type: str
    prin_city: str
    prin_state: str
    prin_zip: str
    file_date: str


def parse_cor(line: str) -> CorRecord:
    if len(line) != RECORD_LENGTH:
        raise ValueError(f"record length {len(line)} != {RECORD_LENGTH}")
    values = {n: line[a:b].strip() for n, a, b in _SLICES}
    return CorRecord(**values)


def iter_cor(
    zip_path: Path, limit: int | None = None, stats: dict | None = None
) -> Iterator[CorRecord]:
    count = 0
    with zipfile.ZipFile(zip_path) as archive:
        members = sorted(
            n for n in archive.namelist() if n.startswith("cordata") and n.endswith(".txt")
        )
        if not members:
            raise ValueError(f"no cordata*.txt members in {zip_path}")
        for member in members:
            with archive.open(member) as fh:
                for raw in fh:
                    line = raw.decode("cp1252", "replace").rstrip("\r\n")
                    if len(line) != RECORD_LENGTH:
                        if stats is not None:
                            stats["skipped_misaligned"] = stats.get("skipped_misaligned", 0) + 1
                        continue
                    yield parse_cor(line)
                    count += 1
                    if limit is not None and count >= limit:
                        return
