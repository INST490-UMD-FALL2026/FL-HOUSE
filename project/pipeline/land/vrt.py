"""Reads the Census variance replicate file for table B25070 and works out, for each tract, the 80
replicate values of the share of renters paying 30% or more of their income on rent. The rent-
burden code in burden.py uses them to measure how reliable that share is.
"""

from __future__ import annotations
import csv
import io
import zipfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = PROJECT / "data" / "raw" / "census-2026-09-28" / "vrt" / "B25070_12.csv.zip"
REPLICATES = 80
NUMERATOR_ORDERS = ("7", "8", "9", "10")
DENOMINATOR_TOTAL = "1"
DENOMINATOR_NOT_COMPUTED = "11"


def _tract_geoid(raw: str) -> str:
    return raw.rsplit("US", 1)[-1][-11:]


def share30_replicates(path: Path | None = None) -> dict[str, list[float]]:
    path = path or DEFAULT_PATH
    if not path.exists():
        return {}
    rows: dict[str, dict[str, list[float]]] = {}
    with zipfile.ZipFile(path) as archive:
        name = next((n for n in archive.namelist() if n.endswith(".csv")), None)
        if name is None:
            return {}
        with archive.open(name) as raw:
            reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8", errors="replace"))
            for row in reader:
                geoid = (row.get("GEOID") or "").strip()
                order = (row.get("ORDER") or "").strip()
                if not geoid or not order:
                    continue
                values = []
                for i in range(1, REPLICATES + 1):
                    text = (row.get(f"Var_Rep{i}") or "").strip()
                    try:
                        values.append(float(text))
                    except ValueError:
                        values.append(float("nan"))
                rows.setdefault(_tract_geoid(geoid), {})[order] = values
    out: dict[str, list[float]] = {}
    for geoid, orders in rows.items():
        total = orders.get(DENOMINATOR_TOTAL)
        not_computed = orders.get(DENOMINATOR_NOT_COMPUTED)
        parts = [orders.get(o) for o in NUMERATOR_ORDERS]
        if not total or not not_computed or any(p is None for p in parts):
            continue
        shares: list[float] = []
        for i in range(REPLICATES):
            denominator = total[i] - not_computed[i]
            if denominator <= 0:
                shares.append(float("nan"))
                continue
            shares.append(100.0 * sum(p[i] for p in parts) / denominator)
        if all(value == value for value in shares):
            out[geoid] = shares
    return out
