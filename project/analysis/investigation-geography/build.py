"""Applies the single tract fix in config/geography-corrections.json to the main data file: housing
parcels recorded under a census tract that is not on the site's map are moved into the tract
that contains them. Checks that nothing else changed and writes the new investigation.json to a
new folder.
"""

from collections import Counter
from copy import deepcopy
import argparse, hashlib, importlib.util, json, sys, math, re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts import rebuild_candidate as safe


def encoded(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def atlas():
    path = ROOT / "analysis/investigation-atlas/build.py"
    if sha(path.read_bytes()) != "06ee766f5f798a5348f464e75c06cf72ed29f3bfdc5a2ef36bd6a9f0b2463258":
        raise ValueError("Atlas build script changed since its hash was recorded")
    spec = importlib.util.spec_from_file_location("reviewed_geo_aggregator", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def validate_policy(policy):
    required = {
        "version",
        "input_public_projection_sha256",
        "input_capture_sha256",
        "source_tiger_sha256",
        "source_duval_geometry_sha256",
        "independent_review_script_sha256",
        "rule",
        "corrections",
        "limits",
    }
    if not isinstance(policy, dict) or set(policy) != required:
        raise ValueError("Unsupported correction policy schema")
    for key in required:
        if key.endswith("_sha256") and (
            not isinstance(policy[key], str) or not re.fullmatch("[a-f0-9]{64}", policy[key])
        ):
            raise ValueError("Invalid policy source identity")
    if (
        not isinstance(policy["rule"], str)
        or not policy["rule"].strip()
        or (not isinstance(policy["limits"], list))
        or any(not isinstance(x, str) or not x.strip() for x in policy["limits"])
    ):
        raise ValueError("Policy descriptions require plain text")
    if not isinstance(policy["corrections"], list) or len(policy["corrections"]) != 1:
        raise ValueError("Exactly one tract correction is allowed")
    required_change = {
        "county",
        "recorded_tract",
        "assigned_tract",
        "housing_parcels",
        "known_units",
        "public_named_parcels",
    }
    optional = {"minimum_overlap_share_observed", "minimum_interior_boundary_clearance_m_observed"}
    for item in policy["corrections"]:
        if (
            not isinstance(item, dict)
            or not required_change <= set(item)
            or set(item) - required_change - optional
        ):
            raise ValueError("Unsupported correction fields")
        if item["county"] not in {"duval", "leon"} or any(
            not isinstance(item[k], str) or not re.fullmatch("[0-9]{11}", item[k])
            for k in ["recorded_tract", "assigned_tract"]
        ):
            raise ValueError("Invalid correction geography")
        if (
            any(
                type(item[k]) is not int or item[k] < 0
                for k in ["housing_parcels", "known_units", "public_named_parcels"]
            )
            or not item["housing_parcels"]
        ):
            raise ValueError("Invalid correction counts")
        if any(
            type(item[k]) not in {int, float} or not math.isfinite(item[k]) or item[k] < 0
            for k in optional & set(item)
        ):
            raise ValueError("Invalid geometric diagnostic")


def transform(compact, policy, *, builder_sha, policy_sha):
    validate_policy(policy)
    m = atlas()
    data = m.unpack(deepcopy(compact))
    before = deepcopy(data)
    if (
        policy["version"] != "retained-geometry-fallback-v1"
        or data["meta"]["capture_snapshot_sha256"] != policy["input_capture_sha256"]
    ):
        raise ValueError("Correction source capture changed")
    tracts = {x["tract_geoid"]: x for x in data["tracts"]}
    changes = []
    if len(policy["corrections"]) != 1:
        raise ValueError("Exactly one tract correction is allowed")
    for correction in policy["corrections"]:
        county = correction["county"]
        old = correction["recorded_tract"]
        new = correction["assigned_tract"]
        if old in tracts or new not in tracts or tracts[new]["county"] != county:
            raise ValueError(
                "Fallback needs a missing recorded tract and a released target tract in the same "
                "county"
            )
        selected = [
            x
            for x in data["coverage"]["unmapped"]
            if x["county"] == county and x["tract_geoid"] == old
        ]
        if len(selected) != 1:
            raise ValueError("Expected exactly one unmatched group for this tract")
        source = selected[0]
        counts = source["counts"]
        amount = correction["housing_parcels"]
        if (
            counts["all_parcels"] != amount
            or counts["housing_parcels"] != amount
            or counts["housing_units_known_sum"] != correction["known_units"]
            or counts["housing_units_missing_parcels"]
            or counts["housing_units_zero_parcels"]
            or (correction["public_named_parcels"] != 0)
        ):
            raise ValueError("Saved counts for the corrected parcels changed")
        if any(x["county"] == county and x["tract_geoid"] == old for x in data["holdings"]):
            raise ValueError("Correction not allowed: the tract has public named records")
        target = tracts[new]
        for key, value in counts.items():
            target["counts"][key] += value
        for field in ["owner_types", "rental_statuses", "tier_counts", "use_code_counts"]:
            target[field] = dict(sorted((Counter(target[field]) + Counter(source[field])).items()))
        context = target["context"]
        context["all_parcels"] += amount
        context["housing_parcels"] += amount
        context["housing_units"] += correction["known_units"]
        context["tier_a_parcels"] += source["tier_counts"].get("A", 0)
        for field in ["owner_types", "rental_statuses"]:
            context[field] = dict(target[field])
        data["coverage"]["unmapped"].remove(source)
        data["coverage"]["mapped_housing_parcels"] += amount
        for cell in data["joint_cells"]:
            if cell["county"] == county and cell["tract_geoid"] == old:
                cell["tract_geoid"] = new
        changes.append(
            {
                "county": county,
                "recorded_tract": old,
                "assigned_tract": new,
                "housing_parcels": amount,
                "known_units": correction["known_units"],
                "method": "retained_native_geometry_fallback",
            }
        )
    columns = ["county", "tract_geoid", "owner_type", "rental_status", "use_code", "tier"]
    merged = {}
    for cell in data["joint_cells"]:
        key = tuple(cell[x] for x in columns)
        if key not in merged:
            merged[key] = {
                **{x: cell[x] for x in columns},
                "counts": dict.fromkeys(m.COUNT_KEYS, 0),
            }
        for field, value in cell["counts"].items():
            merged[key]["counts"][field] += value
    data["joint_cells"] = [merged[k] for k in sorted(merged, key=lambda k: encoded(k))]
    for section in [
        "counties",
        "groups",
        "holdings",
        "group_cells",
        "registry_candidates",
        "relationships",
        "geo",
    ]:
        if data[section] != before[section]:
            raise ValueError("Unexpected protected/public/source change")
    for tract in data["tracts"]:
        prior = next(x for x in before["tracts"] if x["tract_geoid"] == tract["tract_geoid"])
        for field, value in tract["context"].items():
            if (
                field
                not in {
                    "all_parcels",
                    "housing_parcels",
                    "housing_units",
                    "tier_a_parcels",
                    "owner_types",
                    "rental_statuses",
                }
                and value != prior["context"][field]
            ):
                raise ValueError("Survey or index changed")
    data["meta"]["geographic_assignment"] = {
        "version": policy["version"],
        "source_public_projection_sha256": policy["input_public_projection_sha256"],
        "policy_sha256": policy_sha,
        "transform_sha256": builder_sha,
        "rule": policy["rule"],
        "changes": changes,
        "source_tiger_sha256": policy["source_tiger_sha256"],
        "source_county_geometry_sha256": policy["source_duval_geometry_sha256"],
        "limits": policy["limits"],
    }
    data["meta"]["transform_sha256"]["analysis/investigation-geography/build.py"] = builder_sha
    m.validate(data)
    return m.pack(data)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--destination", type=Path, required=True)
    p.add_argument("--policy", type=Path, default=ROOT / "config/geography-corrections.json")
    args = p.parse_args()
    with safe.directory(args.input.absolute().parent) as fd:
        raw = safe.read_at(fd, args.input.name)
    with safe.directory(args.policy.absolute().parent) as fd:
        policy_raw = safe.read_at(fd, args.policy.name)
    policy = json.loads(policy_raw)
    if sha(raw) != policy["input_public_projection_sha256"]:
        raise ValueError("Privacy step output changed since its hash was recorded")
    source_sha = sha(Path(__file__).read_bytes())
    candidate = transform(
        json.loads(raw), policy, builder_sha=source_sha, policy_sha=sha(policy_raw)
    )
    result = encoded(candidate) + b"\n"
    destination = args.destination.absolute()
    with safe.directory(destination.parent) as parent:
        __import__("os").mkdir(destination.name, 448, dir_fd=parent)
    with safe.directory(destination) as fd:
        safe.write_at(fd, "investigation.json", result)
        receipt = {
            "status": "Checks passed",
            "input_sha256": sha(raw),
            "output_sha256": sha(result),
            "policy_sha256": sha(policy_raw),
            "builder_sha256": source_sha,
            "changes": candidate["meta"]["geographic_assignment"]["changes"],
            "county_public_membership_and_survey_unchanged": True,
        }
        safe.write_at(fd, "receipt.json", (json.dumps(receipt, indent=2) + "\n").encode())
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
