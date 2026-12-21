"""Computes margins of error for each census tract's share of renter households paying 30% or more,
and 50% or more, of their income on rent, using Census ACS table B25070 and its 80 replicate
estimates. Writes app/data/uncertainty.json.
"""

from __future__ import annotations
from collections import Counter
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import zipfile

PROJECT = Path(__file__).resolve().parents[2]
ROOT = PROJECT.parent
CENSUS_RAW = ROOT / "project/data/raw/census-2026-09-28"
WORKSPACE = PROJECT / "dist/flhouse-workspace.json"
EXTRACT = CENSUS_RAW / "summary_file/tracts_12031_12073/B25070.csv"
VRT = CENSUS_RAW / "vrt/B25070_12.csv.zip"
DOC = (
    ROOT
    / "project/data/raw/census-2026-09-28/docs/2020-2024_Variance_Replicate_Table_Documentation.pdf"
)
OUTPUT = PROJECT / "app/data/uncertainty.json"
EXPECTED_WORKSPACE_SHA256 = "0fb5d7440f623bcb38d58e7fd3894d330087c6643ba6eb28b375a4a7e901da8e"
METHOD_VERSION = "acs-b25070-sdr-uncertainty-v1"
REPLICATES = 80
Z90 = 1.645


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def finite(value) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("Nonfinite source value")
    return result


def derive_share(
    estimates: dict[int, float], replicates: dict[int, list[float]], bins: tuple[int, ...]
) -> dict:
    needed = set(bins) | {1, 11}
    if not needed <= set(estimates) or not needed <= set(replicates):
        raise ValueError("Missing required B25070 line")
    est = {i: finite(estimates[i]) for i in needed}
    rep = {i: [finite(x) for x in replicates[i]] for i in needed}
    if any(len(values) != REPLICATES for values in rep.values()):
        raise ValueError("Exactly 80 aligned replicates are required")
    if any(x < 0 for x in est.values()):
        raise ValueError("Invalid or suppressed published count")
    denominator = est[1] - est[11]
    numerator = sum(est[i] for i in bins)
    if denominator < 0 or numerator > denominator:
        raise ValueError("Published numerator/denominator outside a proportion")
    point = 100 * numerator / denominator if denominator else None
    zero_reps = [j + 1 for j in range(REPLICATES) if rep[1][j] - rep[11][j] == 0]
    result = {
        "numerator": numerator,
        "estimate_pct": point,
        "se_pp": None,
        "moe90_pp": None,
        "cv_pct": None,
        "cv_over_30": None,
        "method": None,
        "availability": "unavailable",
        "reason": None,
        "replicate_count": REPLICATES,
        "zero_denominator_replicates": zero_reps,
    }
    if point is None:
        result["reason"] = "zero_denominator"
        return result
    if point in (0, 100):
        result["reason"] = "boundary_percentage_requires_special_model"
        return result
    ratios = []
    for j in range(REPLICATES):
        den = rep[1][j] - rep[11][j]
        ratios.append(100 * sum(rep[i][j] for i in bins) / den if den else 0.0)
    se = math.sqrt(4 / REPLICATES * sum((x - point) ** 2 for x in ratios))
    if not math.isfinite(se):
        raise ValueError("Nonfinite derived variance")
    if se == 0:
        result["reason"] = "noncontrolled_zero_variance_requires_special_model"
        return result
    result.update(
        se_pp=se,
        moe90_pp=Z90 * se,
        cv_pct=100 * se / point,
        cv_over_30=100 * se / point > 30,
        method="successive_differences_replication",
        availability="available",
        reason=None,
    )
    return result


def read_summary(path: Path) -> dict:
    with path.open(newline="", encoding="utf-8-sig") as stream:
        result = {}
        for row in csv.DictReader(stream):
            gid = row["GEO_ID"][-11:]
            if gid in result:
                raise ValueError("Duplicate summary-file tract")
            result[gid] = row
    return result


def read_vrt(path: Path, geoids: set[str]) -> dict:
    result = {}
    with zipfile.ZipFile(path) as archive:
        members = [n for n in archive.namelist() if n.endswith(".csv")]
        if len(members) != 1:
            raise ValueError("Expected one VRT CSV member")
        with archive.open(members[0]) as stream:
            for row in csv.DictReader(io.TextIOWrapper(stream, encoding="latin1")):
                raw_geoid = row["GEOID"]
                if not raw_geoid.startswith("1400000US"):
                    continue
                gid = raw_geoid[9:]
                if gid not in geoids:
                    continue
                order = int(row["ORDER"])
                if order in result.setdefault(gid, {}):
                    raise ValueError("Duplicate VRT tract/line")
                result[gid][order] = row
    return result


def build_records(frozen: dict, summary: dict, vrt: dict) -> dict:
    if set(frozen) != set(summary) or set(frozen) != set(vrt):
        raise ValueError("Saved workspace, Summary File and VRT tract coverage must match exactly")
    result = {}
    for gid, tract in sorted(frozen.items()):
        if set(vrt[gid]) != set(range(1, 12)):
            raise ValueError(f"Incomplete B25070 lines: {gid}")
        estimates, replicates = ({}, {})
        for line, row in vrt[gid].items():
            estimate = finite(row["ESTIMATE"])
            if estimate != finite(summary[gid][f"B25070_E{line:03}"]):
                raise ValueError(f"VRT/Summary estimate mismatch: {gid}/{line}")
            if finite(row["MOE"]) != finite(summary[gid][f"B25070_M{line:03}"]):
                raise ValueError(f"VRT/Summary published MOE mismatch: {gid}/{line}")
            estimates[line] = estimate
            replicates[line] = [finite(row[f"Var_Rep{i}"]) for i in range(1, 81)]
        den = estimates[1] - estimates[11]
        if den != tract["b25070_denominator"]:
            raise ValueError(f"Saved denominator mismatch: {gid}")
        record = {
            "denominator": den,
            "share30": derive_share(estimates, replicates, (7, 8, 9, 10)),
            "share50": derive_share(estimates, replicates, (10,)),
        }
        for field in ("share30", "share50"):
            source_point, frozen_point = (record[field]["estimate_pct"], tract[f"{field}_pct"])
            if source_point is None or frozen_point is None:
                matched = source_point is None and frozen_point is None
            else:
                matched = math.isclose(source_point, frozen_point, abs_tol=1e-10, rel_tol=1e-12)
            if not matched:
                raise ValueError(f"Saved {field} point estimate mismatch: {gid}")
        result[gid] = record
    return result


def build_artifact() -> dict:
    source_hash = sha256(WORKSPACE)
    if source_hash != EXPECTED_WORKSPACE_SHA256:
        raise ValueError(
            "Saved workspace changed; check it and update its recorded hash before rebuilding"
        )
    payload = json.loads(WORKSPACE.read_bytes())
    frozen = {gid: value["tract"] for gid, value in payload["details"].items()}
    if len(frozen) != 298:
        raise ValueError("Expected all 298 study tracts")
    tracts = build_records(frozen, read_summary(EXTRACT), read_vrt(VRT, set(frozen)))
    sources = [
        {
            "role": "published_counts_and_moes",
            "path": str(EXTRACT.relative_to(ROOT)),
            "sha256": sha256(EXTRACT),
            "url": "https://www2.census.gov/programs-surveys/acs/summary_file/2024/table-based-SF/data/5YRData/acsdt5y2024-b25070.dat",
            "note": "Saved 298-tract extract; checked against the raw national Census file.",
        },
        {
            "role": "variance_replicates",
            "path": str(VRT.relative_to(ROOT)),
            "sha256": sha256(VRT),
            "url": "https://www2.census.gov/programs-surveys/acs/replicate_estimates/2024/data/5-year/140/B25070_12.csv.zip",
        },
        {
            "role": "official_method",
            "path": str(DOC.relative_to(ROOT)),
            "sha256": sha256(DOC),
            "url": "https://www2.census.gov/programs-surveys/acs/replicate_estimates/2024/documentation/5-year/2020-2024_Variance_Replicate_Table_Documentation.pdf",
        },
    ]
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "frozen_workspace_sha256": source_hash,
        "frozen_workspace_generated_at": payload["meta"]["generated_at"],
        "acs_snapshot_id": next(
            s["snapshot_id"]
            for s in payload["meta"]["snapshots"]
            if s["source_id"] == "acs-2024-5yr-tracts"
        ),
        "sources": sources,
        "builder_sha256": sha256(Path(__file__)),
        "method": {
            "id": METHOD_VERSION,
            "confidence_level": 0.9,
            "z": Z90,
            "replicates": REPLICATES,
            "variance_formula_pp": "(4/80) * sum((replicate_percentage - estimate_percentage)^2)",
            "denominator": "B25070_001 - B25070_011",
            "share30_numerator": "B25070_007 + B25070_008 + B25070_009 + B25070_010",
            "share50_numerator": "B25070_010",
            "zero_denominator_replicates": "Substitute ratio zero per Census VRT documentation "
            "p13.",
            "special_cases": "0 or 100 percent estimate, or zero SDR variance on an uncontrolled "
            "estimate: no uncertainty shown until the Census special-case model "
            "parameters are confirmed.",
            "units": "estimate_pct in percent; se_pp and moe90_pp in percentage points; cv_pct = "
            "100*SE/estimate.",
            "supersedes": "For this data build, use these uncertainty fields instead of the older "
            "share30_moe_pp/share50_moe_pp. Point estimates and index ranks are "
            "unchanged.",
            "limits": "Sampling uncertainty only. It does not check parcel classifications, "
            "causes, uncertainty in index ranks, or total survey error. The CV threshold "
            "is a project flag, not an accuracy guarantee.",
        },
        "coverage": {
            name: dict(
                Counter(
                    r[name]["availability"]
                    if r[name]["availability"] == "available"
                    else r[name]["reason"]
                    for r in tracts.values()
                )
            )
            for name in ("share30", "share50")
        },
        "tracts": tracts,
    }


def main():
    artifact = build_artifact()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(artifact, indent=2, allow_nan=False) + "\n")
    print(
        json.dumps(
            {
                "path": str(OUTPUT.relative_to(PROJECT)),
                "sha256": sha256(OUTPUT),
                "coverage": artifact["coverage"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
