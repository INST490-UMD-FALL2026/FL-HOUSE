"""Calculates each tract's rent-burden figures from the Census data: the share of renters paying
30% or more and 50% or more of their income on rent, with margins of error, percentile ranks and
a combined index. It also flags tracts with unreliable estimates, many college students or few
renters.
"""

from __future__ import annotations
import math
from dataclasses import dataclass
from typing import Iterable
from pipeline.land.acs import TractAcs

FORMULA_VERSION = "rent-burden-v1"
Z_90 = 1.645
CV_FLAG_THRESHOLD = 30.0
STUDENT_FLAG_THRESHOLD = 25.0
LOW_RENTER_UNITS = 100


def cv(estimate: float | None, moe: float | None) -> float | None:
    if estimate is None or moe is None or estimate == 0:
        return None
    return moe / Z_90 / estimate * 100.0


def proportion(
    x: float | None, mx: float | None, y: float | None, my: float | None
) -> tuple[float | None, float | None]:
    if x is None or y is None or y <= 0:
        return (None, None)
    p = x / y
    mx = mx or 0.0
    my = my or 0.0
    inner = mx * mx - p * p * my * my
    if inner < 0:
        inner = mx * mx + p * p * my * my
    return (p, inner**0.5 / y)


def sum_moe(moes: Iterable[float | None]) -> float:
    return sum((m or 0.0) ** 2 for m in moes) ** 0.5


def percentile_rank(values: dict[str, float]) -> dict[str, float]:
    items = sorted(values.items(), key=lambda kv: kv[1])
    n = len(items)
    if n == 0:
        return {}
    ranks: dict[str, float] = {}
    i = 0
    while i < n:
        j = i
        while j + 1 < n and items[j + 1][1] == items[i][1]:
            j += 1
        average_rank = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[items[k][0]] = average_rank / n * 100.0
        i = j + 1
    return ranks


@dataclass
class BurdenRow:
    tract_geoid: str
    share30_pct: float | None
    share30_moe_pp: float | None
    share50_pct: float | None
    share50_moe_pp: float | None
    cv_grapi: float | None
    cv_share30: float | None
    rank_grapi: float | None
    rank_share30: float | None
    index_two_part: float | None
    flag_cv_grapi: bool
    flag_cv_share30: bool
    flag_student25: bool
    flag_low_renter_units: bool


def compute(
    tracts: dict[str, TractAcs], share30_replicates: dict[str, list[float]] | None = None
) -> dict[str, BurdenRow]:
    partial: dict[str, dict] = {}
    for geoid, t in tracts.items():
        if t.b25070_denominator and t.b25070_denominator > 0:
            parts30 = (t.b25070_30_34, t.b25070_35_39, t.b25070_40_49, t.b25070_50plus)
            num30 = sum(parts30) if all(v is not None for v in parts30) else None
            num30_moe = sum_moe(
                [t.b25070_30_34_moe, t.b25070_35_39_moe, t.b25070_40_49_moe, t.b25070_50plus_moe]
            )
            share30, share30_moe = proportion(num30, num30_moe, t.b25070_denominator, None)
            share50, share50_moe = proportion(
                t.b25070_50plus, t.b25070_50plus_moe, t.b25070_denominator, None
            )
        else:
            share30 = share30_moe = share50 = share50_moe = None
        replicate_cv = None
        if share30 and share30_replicates:
            reps = share30_replicates.get(geoid)
            if reps:
                fractions = [r / 100.0 for r in reps]
                variance = 4.0 / len(fractions) * sum((r - share30) ** 2 for r in fractions)
                replicate_cv = math.sqrt(max(variance, 0.0)) / share30 * 100.0
        student_share = (
            t.college_enrolled / t.population * 100.0
            if t.college_enrolled is not None and t.population
            else None
        )
        partial[geoid] = {
            "share30": share30 * 100.0 if share30 is not None else None,
            "share30_moe": share30_moe * 100.0 if share30_moe is not None else None,
            "share50": share50 * 100.0 if share50 is not None else None,
            "share50_moe": share50_moe * 100.0 if share50_moe is not None else None,
            "cv_grapi": cv(t.median_grapi, t.median_grapi_moe),
            "cv_share30": replicate_cv if replicate_cv is not None else cv(share30, share30_moe),
            "student_share": student_share,
        }
    both = {
        geoid: p
        for geoid, p in partial.items()
        if p["share30"] is not None and tracts[geoid].median_grapi is not None
    }
    rank_grapi = percentile_rank({g: tracts[g].median_grapi for g in both})
    rank_share30 = percentile_rank({g: round(both[g]["share30"], 2) for g in both})
    out: dict[str, BurdenRow] = {}
    for geoid, p in partial.items():
        rg = rank_grapi.get(geoid)
        rs = rank_share30.get(geoid)
        index = (rg + rs) / 2.0 if rg is not None and rs is not None else None
        out[geoid] = BurdenRow(
            tract_geoid=geoid,
            share30_pct=p["share30"],
            share30_moe_pp=p["share30_moe"],
            share50_pct=p["share50"],
            share50_moe_pp=p["share50_moe"],
            cv_grapi=p["cv_grapi"],
            cv_share30=p["cv_share30"],
            rank_grapi=rg,
            rank_share30=rs,
            index_two_part=index,
            flag_cv_grapi=p["cv_grapi"] is not None
            and p["cv_grapi"] > CV_FLAG_THRESHOLD
            or tracts[geoid].grapi_topcoded
            or tracts[geoid].grapi_suppressed,
            flag_cv_share30=p["cv_share30"] is not None and p["cv_share30"] > CV_FLAG_THRESHOLD,
            flag_student25=p["student_share"] is not None
            and p["student_share"] >= STUDENT_FLAG_THRESHOLD,
            flag_low_renter_units=tracts[geoid].renter_units is not None
            and tracts[geoid].renter_units < LOW_RENTER_UNITS,
        )
    return out
