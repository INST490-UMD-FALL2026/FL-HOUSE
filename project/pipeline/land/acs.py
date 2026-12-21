"""Reads the Census American Community Survey table extracts for Duval and Leon (rent burden, rent,
renter income, renters and owners, college enrollment and population) into one record per tract.
Census codes for missing or top-coded values become blanks or flags.
"""

from __future__ import annotations
import csv
from dataclasses import dataclass, field
from pathlib import Path
from config import sources

SPECIAL_CODES = frozenset({-666666666, -999999999, -888888888, -222222222, -333333333, -555555555})
TABLES = ("B25071", "B25070", "B25003", "B25064", "B25119", "B14007", "B01003")


@dataclass
class TractAcs:
    tract_geoid: str
    county: str
    county_fips: str
    occupied_units: float | None = None
    renter_units: float | None = None
    population: float | None = None
    median_grapi: float | None = None
    median_grapi_moe: float | None = None
    grapi_topcoded: bool = False
    grapi_suppressed: bool = False
    median_gross_rent: float | None = None
    renter_median_income: float | None = None
    b25070_total: float | None = None
    b25070_not_computed: float | None = None
    b25070_denominator: float | None = None
    b25070_30_34: float | None = None
    b25070_35_39: float | None = None
    b25070_40_49: float | None = None
    b25070_50plus: float | None = None
    b25070_30_34_moe: float | None = None
    b25070_35_39_moe: float | None = None
    b25070_40_49_moe: float | None = None
    b25070_50plus_moe: float | None = None
    college_enrolled: float | None = None
    source_row_locator: str | None = None
    extras: dict = field(default_factory=dict)


def _num(raw: str | None) -> tuple[float | None, bool]:
    if raw is None:
        return (None, False)
    value = raw.strip()
    if not value:
        return (None, False)
    try:
        number = float(value)
    except ValueError:
        return (None, False)
    if int(number) in SPECIAL_CODES:
        return (None, True)
    return (number, False)


def pair_sum(a: float | None, b: float | None) -> float | None:
    if a is None or b is None:
        return None
    return a + b


def _table_path(base: Path, table: str) -> Path:
    path = base / f"{table}.csv"
    if not path.exists():
        raise FileNotFoundError(f"ACS extract missing: {path}")
    return path


def load_tracts(base: Path | None = None) -> dict[str, TractAcs]:
    run = sources.get("acs-2024-5yr-tracts")
    base = base or Path(run.local_path)
    rows: dict[str, dict] = {}
    for table in TABLES:
        with _table_path(base, table).open(newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                geoid = row["GEO_ID"][-11:]
                rows.setdefault(geoid, {})[table] = row
    out: dict[str, TractAcs] = {}
    for geoid, by_table in rows.items():
        county_fips = geoid[:5]
        county = "duval" if county_fips == "12031" else "leon" if county_fips == "12073" else None
        tract = TractAcs(tract_geoid=geoid, county=county or "unknown", county_fips=county_fips)
        t = by_table["B25071"]
        tract.median_grapi, tract.grapi_suppressed = _num(t.get("B25071_E001"))
        moe_raw = (t.get("B25071_M001") or "").strip()
        tract.median_grapi_moe, _ = _num(moe_raw)
        try:
            moe_code = int(float(moe_raw))
        except (TypeError, ValueError):
            moe_code = None
        if moe_code == -333333333:
            tract.grapi_topcoded = True
        t = by_table["B25003"]
        tract.occupied_units, _ = _num(t.get("B25003_E001"))
        tract.renter_units, _ = _num(t.get("B25003_E003"))
        t = by_table["B25064"]
        tract.median_gross_rent, _ = _num(t.get("B25064_E001"))
        t = by_table["B25119"]
        tract.renter_median_income, _ = _num(t.get("B25119_E003"))
        t = by_table["B25070"]
        tract.b25070_total, _ = _num(t.get("B25070_E001"))
        tract.b25070_not_computed, _ = _num(t.get("B25070_E011"))
        tract.b25070_30_34, _ = _num(t.get("B25070_E007"))
        tract.b25070_35_39, _ = _num(t.get("B25070_E008"))
        tract.b25070_40_49, _ = _num(t.get("B25070_E009"))
        tract.b25070_50plus, _ = _num(t.get("B25070_E010"))
        tract.b25070_30_34_moe, _ = _num(t.get("B25070_M007"))
        tract.b25070_35_39_moe, _ = _num(t.get("B25070_M008"))
        tract.b25070_40_49_moe, _ = _num(t.get("B25070_M009"))
        tract.b25070_50plus_moe, _ = _num(t.get("B25070_M010"))
        if tract.b25070_total is not None and tract.b25070_not_computed is not None:
            tract.b25070_denominator = tract.b25070_total - tract.b25070_not_computed
        t = by_table["B14007"]
        enrolled_17, _ = _num(t.get("B14007_E017"))
        enrolled_18, _ = _num(t.get("B14007_E018"))
        tract.college_enrolled = pair_sum(enrolled_17, enrolled_18)
        t = by_table["B01003"]
        tract.population, _ = _num(t.get("B01003_E001"))
        out[geoid] = tract
    return out
