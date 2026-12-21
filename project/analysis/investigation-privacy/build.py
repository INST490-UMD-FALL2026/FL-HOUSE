"""Remakes the site's main data file from the saved snapshot with owner names and their registry
matches hidden for parcels on the county protected-records lists, while still counting those
parcels in all totals. Writes investigation.json and a summary of the changes to a new folder
outside the project.
"""

from collections import Counter
from pathlib import Path
import argparse, copy, csv, hashlib, importlib.util, io, json, os, sys, zipfile

ROOT = Path(__file__).resolve().parents[2]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))
from scripts import rebuild_candidate as safe

VERSION = "retained-protection-union-v1"
BASELINE_SHA = "4642c0e987aa04a7455a9cb315e95b63a5ad06dea9d3788e4376bc83d69a1a04"
PINS = {
    "project/analysis/investigation-atlas/snapshot.jsonl.gz": "42cdb73ab2442eb9ac9eaf6780aa74514b76ba4f60cac0468d25ec5fbb2ffaa2",
    "project/analysis/investigation-atlas/snapshot-manifest.json": "f26898c122b02c18a5732df47c53b72b03d30b1c888b21d6fa01f2a2d1b09e4f",
    "project/analysis/investigation-atlas/build.py": "06ee766f5f798a5348f464e75c06cf72ed29f3bfdc5a2ef36bd6a9f0b2463258",
    "project/analysis/investigation-atlas/contract.json": "94f58a9fbb0764b634a7a9449e3386c7df185efc0277756a8c8e6b1a142f413e",
    "project/analysis/investigation-atlas/decode.js": "bfd760a2d144dedfd0ff8696e1cdeee76f84ddf03a050c749c0edb614dbb28a8",
    "project/pipeline/normalize/names.py": "c7edcff0fdb09413f484cb777395c42688c7bd156e462dd76ec3c52b12cb30d7",
    "project/pipeline/normalize/classifications.py": "1e4580d3a21446735621a33922a840768e9a725320fe55f0c947b48b18af83ac",
    "project/dist/flhouse-workspace.json": "0fb5d7440f623bcb38d58e7fd3894d330087c6643ba6eb28b375a4a7e901da8e",
    "project/data/raw/duval-county-2026-09/duval-real-estate-uncertified-2026-09-01.zip": "723357d2dc34d97dbd68612e23a9fec196cb0f279cc0f3e564dbea645b1fc628",
    "project/data/raw/leon-county-2026-09-28/tlcgis_parnal_attributes.csv": "a501bfbaaad977334134616335407c6707e268872c754ef8601be2be8077944b",
    "project/data/raw/county-checks-2026-09-30/leon/protected-ids.json": "b28bb26bf1185f46032d9aa31206ba18ea8a551a480f479c9f25077705a61a7e",
    "project/data/raw/leon-protected-2026-11-12/leon-current-secure-taxids.json": "524529336e34d351b09e0bad257698ec7d43f2d5dfc92760726f45d185b5e89f",
}


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def atlas_module():
    path = ROOT / "analysis/investigation-atlas/build.py"
    if digest(path) != PINS["project/analysis/investigation-atlas/build.py"]:
        raise ValueError("Atlas transform changed")
    spec = importlib.util.spec_from_file_location("privacy_atlas", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def key(county, raw):
    if county not in {"duval", "leon"} or not isinstance(raw, str) or (not raw.strip()):
        raise ValueError("Invalid county/parcel key; no raw identity emitted")
    value = raw.strip().upper()
    return value.replace(" ", "") if county == "duval" else value


def load_masks():
    masks = {"duval": set(), "leon": set()}
    duval = REPO / next(p for p in PINS if p.endswith("2026-09-01.zip"))
    with zipfile.ZipFile(duval) as z:
        members = [n for n in z.namelist() if not n.endswith("/")]
        if len(members) != 1:
            raise ValueError("Unexpected county archive members")
        with z.open(members[0]) as f:
            for line in io.TextIOWrapper(f, encoding="utf-8-sig"):
                parts = line.rstrip("\r\n").split("|")
                if len(parts) > 3 and parts[0] == "00003" and ("CONFIDENTIAL" in parts[3].upper()):
                    masks["duval"].add(key("duval", parts[1]))
    for suffix in ["protected-ids.json", "leon-current-secure-taxids.json"]:
        path = REPO / next(p for p in PINS if p.endswith(suffix))
        body = json.loads(path.read_text())
        if body.get("exceededTransferLimit"):
            raise ValueError("Incomplete retained mask")
        masks["leon"].update(key("leon", f["attributes"]["TAXID"]) for f in body["features"])
    leon = REPO / next(p for p in PINS if p.endswith("tlcgis_parnal_attributes.csv"))
    with leon.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if (
                row.get("SECURE", "").strip().upper() == "S"
                or "FS#119" in row.get("OWNER1", "").upper()
            ):
                masks["leon"].add(key("leon", row["TAXID"]))
    if {c: len(s) for c, s in masks.items()} != {"duval": 1399, "leon": 1739}:
        raise ValueError("Protected-record list sizes changed")
    return masks


def suppress(records, masks, stats):
    for original in records:
        kind = original.get("kind")
        if kind not in {"parcel", "link", "candidate"}:
            raise ValueError("Unknown capture record kind")
        if kind in {"parcel", "link"}:
            county = original["county"]
            masked = key(county, original["parcel_id"]) in masks[county]
            if masked and kind == "link":
                stats["suppressed_link_rows"] += 1
                continue
            if masked and kind == "parcel":
                stats["masked_parcel_rows"] += 1
                if original.get("public_name"):
                    stats["suppressed_public_name_rows"] += 1
                yield {**original, "public_name": None}
                continue
        yield original


def compare(baseline, candidate):
    for section in ["schema_version", "counties", "geo", "joint_cells"]:
        if baseline[section] != candidate[section]:
            raise ValueError("Non-name aggregate changed: " + section)
    tract_changes = 0
    for before, after in zip(baseline["tracts"], candidate["tracts"], strict=True):
        if {k: v for k, v in before.items() if k != "public_group_count"} != {
            k: v for k, v in after.items() if k != "public_group_count"
        }:
            raise ValueError("Tract evidence changed")
        if after["public_group_count"] > before["public_group_count"]:
            raise ValueError("Public tract group count increased")
        tract_changes += before["public_group_count"] != after["public_group_count"]
    bg = {g["id"]: g for g in baseline["groups"]}
    ag = {g["id"]: g for g in candidate["groups"]}
    removed = set(bg) - set(ag)
    if set(ag) - set(bg) or any(bg[g] != ag[g] for g in ag):
        raise ValueError("Unexpected surviving group change")
    if len(removed) != 1:
        raise ValueError("Expected exactly one removed named group")
    removed_group = bg[next(iter(removed))]
    if (
        removed_group["counts"]["housing_parcels"] != 1
        or removed_group["counts"]["housing_units_known_sum"] != 1
    ):
        raise ValueError("Unexpected removed named counts")
    for section in ["holdings", "group_cells", "relationships"]:
        expected = [r for r in baseline[section] if r["group_id"] not in removed]
        if expected != candidate[section]:
            raise ValueError("Unexpected named partition change: " + section)
    referenced = {r["candidate_id"] for r in candidate["relationships"]}
    if candidate["registry_candidates"] != [
        r for r in baseline["registry_candidates"] if r["id"] in referenced
    ]:
        raise ValueError("Unexpected registry pruning")
    expected = copy.deepcopy(baseline["coverage"])
    expected["public_group_count"] -= 1
    expected["public_named_housing_parcels"] -= 1
    expected["housing_parcels_without_public_group"] += 1
    if expected != candidate["coverage"]:
        raise ValueError("Unexpected coverage change")
    return {
        "named_groups_removed": 1,
        "named_housing_parcels_removed": 1,
        "named_known_units_removed": 1,
        "tract_public_group_counts_changed": tract_changes,
        "relationship_rows_removed": len(baseline["relationships"])
        - len(candidate["relationships"]),
        "registry_candidates_removed": len(baseline["registry_candidates"])
        - len(candidate["registry_candidates"]),
        "all_county_tract_type_unit_joint_geometry_aggregates_preserved": True,
        "surviving_named_groups_identical": True,
    }


def load_baseline(path):
    with safe.directory(Path(path).absolute().parent) as parent:
        raw = safe.read_at(parent, Path(path).name)
    if hashlib.sha256(raw).hexdigest() != BASELINE_SHA:
        raise ValueError("Original baseline hash mismatch")
    return raw


def build(destination, baseline=None):
    destination = Path(destination).absolute()
    if destination == ROOT or ROOT in destination.parents:
        raise ValueError("Output folder must be outside the project")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Use a new destination")
    for p, h in PINS.items():
        if digest(REPO / p) != h:
            raise ValueError("Pinned source changed: " + p)
    baseline_path = Path(baseline) if baseline is not None else ROOT / "app/data/investigation.json"
    baseline_raw = load_baseline(baseline_path)
    source_hash = digest(Path(__file__))
    atlas = atlas_module()
    masks = load_masks()
    frozen = atlas.workspace()
    old = atlas.unpack(json.loads(baseline_raw))
    baseline = atlas.aggregate(atlas.read_input(), frozen)
    if atlas.encoded(baseline) != atlas.encoded({k: v for k, v in old.items() if k != "meta"}):
        raise ValueError("Original capture no longer rebuilds the published public data")
    stats = Counter()
    candidate = atlas.aggregate(suppress(atlas.read_input(), masks, stats), frozen)
    changes = compare(baseline, candidate)
    if stats["suppressed_public_name_rows"] != 1:
        raise ValueError("Unexpected named suppression count")
    policy = {
        "version": VERSION,
        "method": "Hide owner names and parcel-linked registry records before totaling when the "
        "parcel is on a county protected-records list; keep the parcel in all totals.",
        "historical_union_is_not_current_status": True,
        "duval_as_of": "2026-09-01; records protected after this date are not known",
        "leon_mask_dates": ["2026-09-30", "2026-11-12T04:40:13Z"],
        "mask_counts": {c: len(v) for c, v in masks.items()},
        "mask_source_sha256": {
            label: PINS[path]
            for label, path in [
                ("duval_county_20260901", next(p for p in PINS if p.endswith("2026-09-01.zip"))),
                (
                    "leon_county_20260928",
                    next(p for p in PINS if p.endswith("tlcgis_parnal_attributes.csv")),
                ),
                (
                    "leon_protected_20260930",
                    next(p for p in PINS if p.endswith("protected-ids.json")),
                ),
                (
                    "leon_protected_20261112",
                    next(p for p in PINS if p.endswith("leon-current-secure-taxids.json")),
                ),
            ]
        },
        "privacy_transform_sha256": source_hash,
        "original_public_projection_sha256": BASELINE_SHA,
        "original_baseline_transform_sha256": copy.deepcopy(old["meta"]["transform_sha256"]),
    }
    candidate["meta"] = copy.deepcopy(old["meta"])
    candidate["meta"]["privacy_projection"] = policy
    candidate["meta"]["transform_sha256"]["analysis/investigation-privacy/build.py"] = source_hash
    candidate["meta"]["transform_sha256"]["analysis/investigation-atlas/build.py"] = PINS[
        "project/analysis/investigation-atlas/build.py"
    ]
    candidate["meta"]["definitions"]["public_name_policy"] += (
        " Records on a county protected-records list are always withheld; withheld records still "
        "count in the totals."
    )
    atlas.validate(candidate)
    packed = atlas.pack(candidate)
    if atlas.encoded(atlas.unpack(packed)) != atlas.encoded(candidate):
        raise ValueError("Compact roundtrip failed")
    raw = atlas.encoded(packed) + b"\n"
    if (
        any(digest(REPO / p) != h for p, h in PINS.items())
        or digest(Path(__file__)) != source_hash
        or load_baseline(baseline_path) != baseline_raw
    ):
        raise ValueError("Source changed during build")
    receipt = {
        "status": "Built and checked",
        "payload_sha256": hashlib.sha256(raw).hexdigest(),
        "payload_bytes": len(raw),
        "source_sha256": PINS,
        "original_baseline_sha256": BASELINE_SHA,
        "privacy_transform_sha256": source_hash,
        "changes": changes,
        "suppression_counts": dict(stats),
        "original_inputs_unchanged": True,
        "capture_unchanged": True,
        "registry_pruning": "The atlas build keeps only registry candidates still linked by a "
        "remaining relationship",
        "limits": [
            "The API and the published site files are unchanged.",
            "The original capture is kept privately and must not be published.",
            "The protected-record lists are dated; they do not show which records are protected "
            "today.",
        ],
    }
    with safe.directory(destination.parent) as parent:
        fd = safe.mkdir_at(parent, destination.name)
        try:
            safe.write_at(fd, "investigation.json", raw)
            safe.write_at(fd, "receipt.json", atlas.encoded(receipt) + b"\n")
            observed = os.stat(destination.name, dir_fd=parent, follow_symlinks=False)
            anchor = os.fstat(fd)
            if (observed.st_dev, observed.st_ino) != (anchor.st_dev, anchor.st_ino):
                raise RuntimeError("Output folder changed during build")
        finally:
            os.close(fd)
    return receipt


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--destination", required=True, type=Path)
    p.add_argument(
        "--baseline",
        type=Path,
        help="Original payload with a recorded hash, kept privately after the public version is "
        "published",
    )
    args = p.parse_args()
    print(json.dumps(build(args.destination, args.baseline)))
