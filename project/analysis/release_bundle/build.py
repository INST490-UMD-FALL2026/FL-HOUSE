"""Collects the files the site serves (main data file, census margins, owner research files, parcel
database, owner-name population summary, Duval sales summary) into one new folder with a
manifest of file hashes. Files that pointed to the previous main data file are updated to point
to the new one after checking nothing else in them changed.
"""

from collections import Counter
from copy import deepcopy
from pathlib import Path
import argparse, hashlib, importlib.util, json, os, sqlite3, sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts import rebuild_candidate as safe
from analysis.rebuild import database
from analysis.release_bundle import population

C_SHA = "a7def252d076be621ed0b505bbb0a6863afb33b01fd7c943298eaac51bcc8786"
D_SHA = "21e6f0347f3d85d977c5e23aba77403f0cab96dba0198c6c2371d7393e1bbf90"
UNC_SHA = "e320f9b39865e902810a71bb9143efb175dea7a4db5fd5884d40d016d2be903e"
WORK_SHA = "0fb5d7440f623bcb38d58e7fd3894d330087c6643ba6eb28b375a4a7e901da8e"
RESEARCH_SHA = "470c8b4f7c18818e8eeb730b818b107f49c03853aa520af1fc43bc6123464bb0"
PARCEL_ID = "ec9a7d33b4b41b64df27c070993221d95210946ed4f164c33953e36ef6141b50"
PARCEL_DB = "5c921a19855e92197db283ce707d4d7fcf8ac025fe3eeff7a7246189e3103756"
DERIV_SHA = "b554c1c17768ebd622b880d5dc9a35b7d3a46506323f967b5f00bac894e5790c"
GEO_CODE = "a2495faa028ce65a05a19b79cb29068d167e5cfb6138c6dc4b15d5a3cfa84c94"
GEO_POLICY = "a277250386f7ed031dc6d53f71fa3c0778d5c09ce3b716dc19f69ffede16c7c7"
NEIGHBORHOOD_SHA = "473392f780c9ce152906002d625a86a9ec3b7ff2357cf5b1ee53ff9bccd04f32"
CODE_PATHS = (
    "analysis/release_bundle/build.py",
    "analysis/release_bundle/verify.py",
    "analysis/release_bundle/population.py",
    "analysis/owner-profiles/population_summary.py",
    "api/main.py",
    "api/investigation.py",
    "api/neighborhood.py",
    "api/research.py",
    "api/parcels.py",
    "api/population.py",
    "api/derivation.py",
    "config/tiers.py",
    "config/use_codes.py",
    "config/sources.py",
    "pipeline/normalize/names.py",
    "pipeline/normalize/classifications.py",
    "scripts/rebuild_candidate.py",
    "analysis/rebuild/database.py",
    "analysis/investigation-atlas/build.py",
    "analysis/investigation-geography/build.py",
    "config/geography-corrections.json",
)


def encoded(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path, expected=None):
    path = Path(path).absolute()
    with safe.directory(path.parent) as fd:
        raw = safe.read_at(fd, path.name)
    if expected is not None and sha(raw) != expected:
        raise ValueError("Bundle source files changed since they were recorded")
    return raw


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def snapshots(c_raw, d_raw, unc_raw):
    cmod = module(ROOT / "api/investigation.py", "api._bundle_main_C")
    dmod = module(ROOT / "api/investigation.py", "api._bundle_main_D")
    cmod.EXPECTED_DATA_SHA = C_SHA
    dmod.EXPECTED_DATA_SHA = D_SHA
    return (cmod.Snapshot(c_raw, unc_raw), dmod.Snapshot(d_raw, unc_raw))


def research_store(raw_manifest, raw_files, snapshot, label):
    m = module(ROOT / "api/research.py", "api._bundle_research_" + label)
    m.RELEASE = snapshot.release_id
    m.get_snapshot = lambda: snapshot
    store = m.ResearchStore(raw_manifest, raw_files, expected_sha=sha(raw_manifest))
    store.checked(snapshot.release_id)
    return store


def rebind_profiles(value, old_sha, new_sha):
    result = deepcopy(value)
    for profile in result["profiles"]:
        if profile["provenance"]["projection_sha256"] != old_sha:
            raise ValueError("Mixed profile projection identity")
        profile["provenance"]["projection_sha256"] = new_sha
    check = deepcopy(result)
    for profile in check["profiles"]:
        profile["provenance"]["projection_sha256"] = old_sha
    if check != value:
        raise ValueError("Profile content changed while updating its release link")
    return result


def rebind_identity(value, id_field, release_id, main_sha):
    result = deepcopy(value)
    result.pop(id_field)
    result["release_id"] = release_id
    result["source_public_projection_sha256"] = main_sha
    result[id_field] = sha(encoded(result))
    return result


def neighborhood_binding(raw, c_snapshot, d_snapshot):
    if sha(raw) != NEIGHBORHOOD_SHA:
        raise ValueError("Neighborhood geometry changed since it was recorded")
    m = module(ROOT / "api/neighborhood.py", "api._bundle_neighborhood")
    if m.RELEASE not in {c_snapshot.release_id, d_snapshot.release_id}:
        raise ValueError(
            "Neighborhood release ID matches neither the previous nor the current release"
        )
    m.RELEASE = c_snapshot.release_id
    original = m.build_neighborhood(raw, c_snapshot)
    m.RELEASE = d_snapshot.release_id
    rebound = m.build_neighborhood(raw, d_snapshot)
    before = {k: v for k, v in original.items() if k != "release_id"}
    after = {k: v for k, v in rebound.items() if k != "release_id"}
    if before != after:
        raise ValueError("Neighborhood data changed while linking it to the release")
    return {
        "tract_geoid": m.TRACT,
        "geometry_sha256": NEIGHBORHOOD_SHA,
        "feature_count": len(rebound["geo"]["features"]),
        "counts": rebound["counts"],
        "all_semantics_except_release_unchanged": True,
        "runtime_release_pin_requires_explicit_rebinding": True,
    }


def copy_database(source, root_fd, relative):
    path = Path(source).absolute()
    parts = safe.parts(relative)
    parent = safe.mkdir_at(root_fd, str(Path(*parts[:-1])))
    try:
        target = os.open(
            parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 256, dir_fd=parent
        )
        with (
            safe.directory(path.parent) as source_fd,
            database.file_at(source_fd, path.name) as source_file,
            os.fdopen(target, "wb") as output,
        ):
            digest = hashlib.sha256()
            for chunk in iter(lambda: source_file.read(1048576), b""):
                output.write(chunk)
                digest.update(chunk)
    finally:
        os.close(parent)
    return digest.hexdigest()


def validate_parcels(conn, d_data, manifest):
    from api.parcels import COLUMNS, GEOMETRY_COLUMNS, TRANSFER_COLUMNS

    if (
        tuple(r[1] for r in conn.execute("PRAGMA table_info(public_parcel)")) != COLUMNS
        or tuple(r[1] for r in conn.execute("PRAGMA table_info(parcel_geometry)"))
        != GEOMETRY_COLUMNS
        or tuple(r[1] for r in conn.execute("PRAGMA table_info(parcel_transfer)"))
        != TRANSFER_COLUMNS
    ):
        raise ValueError("Public parcel schema changed")
    if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise ValueError("Parcel artifact integrity failed")
    expected = {
        (r["county"], r["group_id"], r["tract_geoid"]): (
            r["counts"]["housing_parcels"],
            r["counts"]["housing_units_known_sum"],
        )
        for r in d_data["holdings"]
    }
    actual = {
        (c, g, t): (n, u)
        for c, g, t, n, u in conn.execute(
            "SELECT county,group_id,tract_geoid,count(*),coalesce(sum(units),0)FROM public_parcel "
            "GROUP BY county,group_id,tract_geoid"
        )
    }
    if expected != actual:
        raise ValueError(
            "Group holdings in the current release differ from the public parcel table"
        )
    if (
        conn.execute("SELECT count(*)FROM public_parcel").fetchone()[0] != 39596
        or conn.execute("SELECT count(*)FROM parcel_geometry").fetchone()[0] != 39562
    ):
        raise ValueError("Parcel or geometry counts changed")
    if (
        conn.execute(
            "SELECT count(*)FROM parcel_geometry g LEFT JOIN public_parcel p "
            "USING(county,parcel_id)WHERE p.parcel_id IS NULL"
        ).fetchone()[0]
        or conn.execute(
            "SELECT count(*)FROM parcel_transfer t LEFT JOIN public_parcel p "
            "USING(county,parcel_id)WHERE p.parcel_id IS NULL"
        ).fetchone()[0]
    ):
        raise ValueError("Orphan public side-table key")
    transfer = [
        {"county": c, "period": p, "cohort": h, "parcels": n, "event_keys": events}
        for c, p, h, n, events in conn.execute(
            "SELECT county,period,cohort,count(*),sum(event_count)FROM parcel_transfer GROUP BY "
            "county,period,cohort ORDER BY county,period,cohort"
        )
    ]
    if len(transfer) != 12:
        raise ValueError("Complete transfer scope ledger missing")
    for row in transfer:
        expected = next(
            r
            for r in manifest["transfers"]["counties"][row["county"]]["public_period_counts"]
            if (r["period"], r["cohort"]) == (row["period"], row["cohort"])
        )
        if (row["parcels"], row["event_keys"]) != (
            expected["distinct_current_public_parcels"],
            expected["retained_event_keys"],
        ):
            raise ValueError("Transfer memberships changed since they were recorded")
    return {
        "public_keys": 39596,
        "checked_geometry_keys": 39562,
        "missing_geometry_keys": 34,
        "exact_group_tract_cells": len(actual),
        "transfer_scopes": transfer,
        "all_side_table_keys_public": True,
    }


def build(destination, main_projection, parcel_manifest, *, companion_source=ROOT):
    destination = Path(destination).absolute()
    companion_source = Path(companion_source).absolute()
    if destination == ROOT or ROOT in destination.parents:
        raise ValueError("Release bundle must go in a new folder outside the project")
    original = {}
    code_paths = CODE_PATHS
    code_hashes = {name: population.digest(ROOT / name) for name in code_paths}
    if (
        code_hashes["analysis/investigation-geography/build.py"] != GEO_CODE
        or code_hashes["config/geography-corrections.json"] != GEO_POLICY
    ):
        raise ValueError("Geography code changed since it was recorded")
    c_raw = read(ROOT / "analysis/rebuild/reference/investigation-c.json", C_SHA)
    d_raw = read(main_projection, D_SHA)
    unc_raw = read(ROOT / "app/data/uncertainty.json", UNC_SHA)
    work_raw = read(ROOT / "dist/flhouse-workspace.json", WORK_SHA)
    c_snapshot, d_snapshot = snapshots(c_raw, d_raw, unc_raw)
    neighborhood_raw = read(
        companion_source / "api/data/leon-12073002008-parcels.geojson", NEIGHBORHOOD_SHA
    )
    neighborhood_checks = neighborhood_binding(neighborhood_raw, c_snapshot, d_snapshot)
    atlas = module(ROOT / "analysis/investigation-atlas/build.py", "bundle_accepted_atlas")
    c_data = atlas.unpack(json.loads(c_raw))
    d_data = atlas.unpack(json.loads(d_raw))
    atlas.validate(c_data)
    atlas.validate(d_data)
    unchanged = [
        "counties",
        "groups",
        "holdings",
        "group_cells",
        "registry_candidates",
        "relationships",
        "geo",
    ]
    if any(c_data[k] != d_data[k] for k in unchanged):
        raise ValueError(
            "Current release changed owner groups or holdings that must match the previous release"
        )
    c_manifest_raw = read(companion_source / "api/data/research/manifest.json", RESEARCH_SHA)
    c_manifest = json.loads(c_manifest_raw)
    research_raw = {
        name: read(companion_source / "api/data/research" / name, digest)
        for name, digest in c_manifest["files_sha256"].items()
    }
    c_store = research_store(c_manifest_raw, research_raw, c_snapshot, "C")
    profiles = rebind_profiles(json.loads(research_raw["profiles.json"]), C_SHA, D_SHA)
    new_research_raw = {**research_raw, "profiles.json": encoded(profiles) + b"\n"}
    new_manifest = deepcopy(c_manifest)
    new_manifest.update(
        release_id=d_snapshot.release_id,
        main_source_hashes=d_snapshot.source_hashes,
        files_sha256={k: sha(v) for k, v in new_research_raw.items()},
    )
    new_manifest["source_hashes"].update(
        release_binding_transform=code_hashes["analysis/release_bundle/build.py"],
        main_geography_transform=GEO_CODE,
        main_geography_policy=GEO_POLICY,
    )
    new_manifest["relationship_seed_alignment"] = (
        "All 50 profiles' county and group IDs, public names, counties and ranks, the graph's "
        "links, evidence and paths, and the sales rows are unchanged; the geometry-based tract "
        "fallback affects no public group."
    )
    new_manifest_raw = encoded(new_manifest) + b"\n"
    d_store = research_store(new_manifest_raw, new_research_raw, d_snapshot, "D")
    deriv_raw = read(companion_source / "api/data/derivation/duval.json", DERIV_SHA)
    deriv = json.loads(deriv_raw)
    if (
        deriv["derivation_id"]
        != sha(encoded({k: v for k, v in deriv.items() if k != "derivation_id"}))
        or len(deriv["rows"]) != 40
    ):
        raise ValueError("Derivation file or schema changed since it was recorded")
    rebound_deriv = rebind_identity(deriv, "derivation_id", d_snapshot.release_id, D_SHA)
    if {
        k: v
        for k, v in deriv.items()
        if k not in {"release_id", "source_public_projection_sha256", "derivation_id"}
    } != {
        k: v
        for k, v in rebound_deriv.items()
        if k not in {"release_id", "source_public_projection_sha256", "derivation_id"}
    }:
        raise ValueError("Derivation data rows changed")
    from api.research import privacy_check

    privacy_check(rebound_deriv)
    pm_raw = read(parcel_manifest)
    pm = json.loads(pm_raw)
    if (
        pm["parcel_release_id"] != PARCEL_ID
        or sha(encoded({k: v for k, v in pm.items() if k != "parcel_release_id"})) != PARCEL_ID
        or pm["database_sha256"] != PARCEL_DB
        or (pm["release_id"] != c_snapshot.release_id)
    ):
        raise ValueError("Previous parcel release changed")
    parcel_database = Path(parcel_manifest).with_name("parcels.sqlite")
    if population.digest(parcel_database) != PARCEL_DB:
        raise ValueError("Parcel database changed since it was recorded")
    with sqlite3.connect(f"file:{parcel_database}?mode=ro&immutable=1", uri=True) as conn:
        parcel_checks = validate_parcels(conn, d_data, pm)
    new_pm = deepcopy(pm)
    new_pm.pop("parcel_release_id")
    new_pm["release_id"] = d_snapshot.release_id
    new_pm["source_hashes"].update(
        main_payload=D_SHA,
        main_geography_transform=GEO_CODE,
        main_geography_policy=GEO_POLICY,
        release_binding_transform=code_hashes["analysis/release_bundle/build.py"],
    )
    new_pm["parcel_release_id"] = sha(encoded(new_pm))
    c_population_raw = read(
        companion_source / "api/data/population/population.json", population.C_POPULATION_SHA
    )
    c_population = json.loads(c_population_raw)
    if set(c_population) != population.POPULATION_FIELDS or c_population["population_id"] != sha(
        encoded({k: v for k, v in c_population.items() if k != "population_id"})
    ):
        raise ValueError("Previous population release changed")
    with safe.directory(destination.parent) as parent:
        os.mkdir(destination.name, 448, dir_fd=parent)
        fd = os.open(destination.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    receipt = {
        "status": "failed",
        "main_release_id": d_snapshot.release_id,
        "activated": False,
        "canonical_files_written": False,
    }
    try:
        body, population_receipt = population.build(
            c_data, d_data, c_population, d_snapshot.release_id, D_SHA
        )
        files = {
            "app/data/investigation.json": d_raw,
            "app/data/uncertainty.json": unc_raw,
            "dist/flhouse-workspace.json": work_raw,
            "api/data/leon-12073002008-parcels.geojson": neighborhood_raw,
            "api/data/research/manifest.json": new_manifest_raw,
            "api/data/derivation/duval.json": encoded(rebound_deriv) + b"\n",
            "api/data/parcels/manifest.json": encoded(new_pm) + b"\n",
            "api/data/population/population.json": (
                json.dumps(body, indent=2, sort_keys=True) + "\n"
            ).encode(),
            **{"api/data/research/" + k: v for k, v in new_research_raw.items()},
        }
        for path, raw in files.items():
            safe.write_at(fd, path, raw)
        if copy_database(parcel_database, fd, "api/data/parcels/parcels.sqlite") != PARCEL_DB:
            raise ValueError("Parcel database copy is not byte-identical")
        file_records = {
            name: {"sha256": sha(raw), "bytes": len(raw)} for name, raw in files.items()
        }
        file_records["api/data/parcels/parcels.sqlite"] = {
            "sha256": PARCEL_DB,
            "bytes": parcel_database.stat().st_size,
        }
        source_inputs = {
            "C_projection": C_SHA,
            "D2_projection": D_SHA,
            "uncertainty": UNC_SHA,
            "workspace": WORK_SHA,
            "C_neighborhood_geometry": NEIGHBORHOOD_SHA,
            "C_research_manifest": RESEARCH_SHA,
            "C_parcel_release": PARCEL_ID,
            "C_parcel_database": PARCEL_DB,
            "C_population": population.C_POPULATION_SHA,
            "C_derivation": DERIV_SHA,
        }
        manifest = {
            "schema_version": "reviewed-release-bundle-v1",
            "release_id": d_snapshot.release_id,
            "main_source_hashes": d_snapshot.source_hashes,
            "files": file_records,
            "artifact_ids": {
                "research": sha(new_manifest_raw),
                "parcels": new_pm["parcel_release_id"],
                "population": body["population_id"],
                "derivation": rebound_deriv["derivation_id"],
            },
            "source_inputs": source_inputs,
            "code_hashes": code_hashes,
            "activation": "candidate_only_no_promotion",
        }
        receipt.update(
            status="Bundle checks passed",
            artifact_ids=manifest["artifact_ids"],
            source_inputs=source_inputs,
            code_hashes=code_hashes,
            unchanged_main_sections=unchanged,
            unchanged_research_bytes=["graph.json", "paths.json", "sales.json"],
            profile_changes="Only the 50 provenance.projection_sha256 values were updated; all "
            "other profile fields are unchanged",
            research_counts=new_manifest["counts"],
            parcel_checks=parcel_checks,
            parcel_database_byte_identical=True,
            derivation_rows_unchanged=40,
            derivation_replay_performed=False,
            derivation_meaning="Earlier summary rows are linked to the unchanged current housing "
            "data; buyer counts were not recomputed from the source",
            population_replay=population_receipt,
        )
        receipt["neighborhood_binding"] = neighborhood_checks
        for name, expected in code_hashes.items():
            if population.digest(ROOT / name) != expected:
                raise ValueError("Bundle implementation changed during build")
        if (
            read(ROOT / "analysis/rebuild/reference/investigation-c.json", C_SHA) != c_raw
            or read(main_projection, D_SHA) != d_raw
            or read(ROOT / "app/data/uncertainty.json", UNC_SHA) != unc_raw
            or (read(ROOT / "dist/flhouse-workspace.json", WORK_SHA) != work_raw)
        ):
            raise ValueError("Bundle inputs changed")
        if (
            read(companion_source / "api/data/research/manifest.json", RESEARCH_SHA)
            != c_manifest_raw
            or read(
                companion_source / "api/data/population/population.json",
                population.C_POPULATION_SHA,
            )
            != c_population_raw
            or read(companion_source / "api/data/derivation/duval.json", DERIV_SHA) != deriv_raw
            or (read(parcel_manifest) != pm_raw)
            or (population.digest(parcel_database) != PARCEL_DB)
        ):
            raise ValueError("Companion source identity changed")
        for name, raw in research_raw.items():
            if (
                read(
                    companion_source / "api/data/research" / name, c_manifest["files_sha256"][name]
                )
                != raw
            ):
                raise ValueError("Research source changed")
        if (
            read(companion_source / "api/data/leon-12073002008-parcels.geojson", NEIGHBORHOOD_SHA)
            != neighborhood_raw
        ):
            raise ValueError("Neighborhood source changed")
        compatibility_raw = (json.dumps(receipt, indent=2) + "\n").encode()
        file_records["compatibility.json"] = {
            "sha256": sha(compatibility_raw),
            "bytes": len(compatibility_raw),
        }
        manifest["bundle_id"] = sha(encoded(manifest))
        safe.write_at(fd, "compatibility.json", compatibility_raw)
        safe.write_at(fd, "bundle-manifest.json", encoded(manifest) + b"\n")
    except Exception as exc:
        receipt.update(status="failed", error_type=type(exc).__name__)
        safe.write_at(fd, "failed-bundle.json", (json.dumps(receipt, indent=2) + "\n").encode())
        raise
    finally:
        os.close(fd)
    return (manifest, receipt)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--destination", type=Path, required=True)
    p.add_argument("--main-projection", type=Path, required=True)
    p.add_argument("--parcel-manifest", type=Path, required=True)
    p.add_argument(
        "--companion-source",
        type=Path,
        default=ROOT,
        help="Folder with the previous release files; once the newer release is in use, point this "
        "at a saved copy of the previous release",
    )
    a = p.parse_args()
    manifest, receipt = build(
        a.destination, a.main_projection, a.parcel_manifest, companion_source=a.companion_source
    )
    print(
        json.dumps(
            {
                "status": receipt["status"],
                "release_id": manifest["release_id"],
                "bundle_id": manifest["bundle_id"],
                "artifact_ids": manifest["artifact_ids"],
            },
            indent=2,
        )
    )
