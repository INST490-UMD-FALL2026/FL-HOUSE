"""Adds the parcel search, company association, close-name match, and concentration data files, a
copy of the API code, and optionally the built website files to a bundle made by build.py. Its
verify command loads the API from the bundle and calls each route to check the answers.
"""

from __future__ import annotations
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
import argparse
import hashlib
import importlib.metadata
import json
import os
import re
import sqlite3
import stat
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts import rebuild_candidate as safe
from analysis.rebuild import database
from analysis.release_bundle import build as legacy, verify as old, population

BASE_ID = "9ee9524db4954e5b87a57520561d824901346fd32450dbf0e2d2f1672167f673"
BASE_MANIFEST_SHA = "44e93f1c9cfb95a96ae2b7614ee5bd3baa85a9e0e52008fb903299741c40df5c"
LOOKUP_ID = "6d3b068fae8e12b2726bb478e8274b10781d0d945cde5a56d66e7bd154c4fb55"
ASSOCIATION_ID = "1c28ab1a65cb7462aad2730a54be2bec70e6981665c36469d55ef4c871b3624d"
CLOSE_ID = "b9e1d467d92cd44408159aaa263540fd5cd4949b2b8e95628527e6a3a0cace4c"
CONCENTRATION_ID = "56324699446f45c0d5d704fd47d169b41b8070af43afc743bc80c0598cedab83"
ADDITIONS = {
    "api/data/parcel_lookup/manifest.json": "05a7bf81f2700349b98d5469abcc5bd7d4e9c93bc62ccdfb3e35f36c1eb57016",
    "api/data/parcel_lookup/lookup.sqlite": "947bea475fb6a7ce38d3fae73af0b78ae1bd9a48650aaf0a81d378de79bab7a1",
    "api/data/associations/candidate.json": "34fbea9f2a25d0cc9f9d11e4ae75ab890fb1c475ef8089a5d092cf43123966d7",
    "api/data/close-names/candidates.json": CLOSE_ID,
    "api/data/close-names/source-verification.json": "eb32a02bbae3dc82edb71a7d1aac36e7b9dda3721ec77255be298247538eaba5",
    "analysis/rebuild/reference/investigation-c.json": legacy.C_SHA,
}
RUNTIME_CODE = tuple(
    sorted(
        {
            "api/main.py",
            "api/payload.py",
            "api/investigation.py",
            "api/neighborhood.py",
            "api/research.py",
            "api/parcels.py",
            "api/population.py",
            "api/derivation.py",
            "api/parcel_lookup.py",
            "api/associations.py",
            "api/association_query.py",
            "api/close_names.py",
            "api/concentration.py",
            "analysis/owner-profiles/name_concentration.py",
            "pipeline/__init__.py",
            "pipeline/db.py",
            "pipeline/releases.py",
            "pipeline/normalize/names.py",
            "pipeline/normalize/classifications.py",
            "config/__init__.py",
            "config/tiers.py",
            "config/use_codes.py",
            "config/sources.py",
            "config/geography-corrections.json",
            "scripts/rebuild_candidate.py",
            "analysis/rebuild/database.py",
            "analysis/release_bundle/application.py",
            "analysis/release_bundle/build.py",
            "analysis/release_bundle/verify.py",
            "analysis/release_bundle/population.py",
            "analysis/owner-profiles/population_summary.py",
            "analysis/investigation-atlas/build.py",
            "analysis/investigation-geography/build.py",
            "pyproject.toml",
            "uv.lock",
        }
    )
)
PACKAGES = ("fastapi", "starlette", "pydantic", "anyio", "httpx", "psycopg", "uvicorn")
FIELDS = {
    "schema_version",
    "application_id",
    "scientific_base",
    "files",
    "runtime_code",
    "runtime_environment",
    "additions",
    "frontend",
    "activation",
    "limits",
}
LIMITS = [
    "The data release files and their IDs are unchanged; the application ID is computed separately "
    "over the added files.",
    "bundle_id identifies one build run, including its compatibility record; it is not a "
    "reproducible ID for the data itself.",
    "The copied runtime code records what was run; it is not a complete install and does not "
    "record every installed package.",
    "This checks the ten API routers against the bundle files only; it does not test api.main, a "
    "clean install, a browser or the running site.",
    "Old static app/assets, database-backed routes, documents and coursework are not part of this "
    "application bundle.",
    "The optional frontend records a supplied build and selected source and package files; it does "
    "not show how the build was made or how well it works in a browser.",
    "This does not check source accuracy, legal identity or control, or whether the sources are "
    "current.",
]


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path):
    path = Path(path).absolute()
    with safe.directory(path.parent) as fd:
        return safe.read_at(fd, path.name)


def identity(path):
    path = Path(path).absolute()
    with safe.directory(path.parent) as fd:
        digest, size = database.hash_at(fd, path.name)
    return {"sha256": digest, "bytes": size}


def tree(root):
    root = Path(root).absolute()
    with safe.directory(root):
        pass
    result = {}
    for directory, dirs, names in os.walk(root, followlinks=False):
        for name in dirs + names:
            path = Path(directory) / name
            if path.is_symlink():
                raise ValueError("Symlinks are not allowed in bundle folders")
        for name in names:
            path = Path(directory) / name
            if not stat.S_ISREG(path.stat(follow_symlinks=False).st_mode):
                raise ValueError("Bundle entries must be regular files")
            result[str(path.relative_to(root))] = identity(path)
    return result


def environment():
    return {
        "python": sys.version.split()[0],
        "packages": {name: importlib.metadata.version(name) for name in PACKAGES},
        "boundary": "Version strings plus uv.lock/pyproject pins; not a hash of every installed "
        "package/native library or a hermetic environment.",
    }


def strict_json(raw):

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate JSON key in application manifest")
            result[key] = value
        return result

    def constant(_value):
        raise ValueError("Nonfinite JSON value in application manifest")

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)


def base_check(root):
    manifest = old.verify_manifest(root)
    if (
        manifest["bundle_id"] != BASE_ID
        or sha(read(Path(root) / "bundle-manifest.json")) != BASE_MANIFEST_SHA
    ):
        raise ValueError("Release bundle does not match the expected version")
    return manifest


def frontend_plan(build, source):
    if build is None and source is None:
        return (None, {})
    if build is None or source is None:
        raise ValueError("Explicit frontend build AND corresponding source directories required")
    build = Path(build).absolute()
    source = Path(source).absolute()
    built = tree(build)
    if "index.html" not in built or any(
        name != "index.html" and (not name.startswith(("static/", "models/"))) for name in built
    ):
        raise ValueError("Frontend must contain index.html and only static/models asset trees")
    selected = {}
    for name in (
        "package.json",
        "package-lock.json",
        "vite.config.ts",
        "tsconfig.json",
        "index.html",
    ):
        selected[name] = identity(source / name)
    for directory in ("src", "public"):
        for name, record in tree(source / directory).items():
            selected[directory + "/" + name] = record
    mapping = {
        **{"frontend/dist/" + name: build / name for name in built},
        **{"frontend/source/" + name: source / name for name in selected},
    }
    return (
        {
            "build_files": built,
            "source_pins": selected,
            "claim": "Records the build and source files only; does not show how the build was "
            "made or test it in a browser.",
        },
        mapping,
    )


def copy_file(source, root_fd, name, expected):
    safe.parts(name)
    parts = Path(name).parts
    parent = safe.mkdir_at(root_fd, str(Path(*parts[:-1]))) if len(parts) > 1 else os.dup(root_fd)
    try:
        output_fd = os.open(
            parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 256, dir_fd=parent
        )
        with (
            safe.directory(Path(source).absolute().parent) as src,
            database.file_at(src, Path(source).name) as inp,
            os.fdopen(output_fd, "wb") as output,
        ):
            before = os.fstat(inp.fileno())
            digest = hashlib.sha256()
            size = 0
            while chunk := inp.read(1024 * 1024):
                digest.update(chunk)
                size += len(chunk)
                output.write(chunk)
            after = os.fstat(inp.fileno())
            signature = lambda item: (
                item.st_dev,
                item.st_ino,
                item.st_size,
                item.st_mtime_ns,
                item.st_ctime_ns,
            )
            if {"sha256": digest.hexdigest(), "bytes": size} != expected or signature(
                before
            ) != signature(after):
                raise ValueError("Source changed while copying")
    finally:
        os.close(parent)


def build(base, destination, *, project=ROOT, frontend_build=None, frontend_source=None):
    base = Path(base).absolute()
    project = Path(project).absolute()
    destination = Path(destination).absolute()
    scientific = base_check(base)
    frontend, mapping = frontend_plan(frontend_build, frontend_source)
    sources = {name: base / name for name in old.FILES | {"bundle-manifest.json"}}
    sources.update({name: project / name for name in ADDITIONS})
    sources.update({"runtime/" + name: project / name for name in RUNTIME_CODE})
    sources.update(mapping)
    before = {name: identity(path) for name, path in sources.items()}
    for name, expected in ADDITIONS.items():
        if before[name]["sha256"] != expected:
            raise ValueError("Added data file does not match its recorded hash: " + name)
    drift = {
        name: {"historical": expected, "current": identity(project / name)["sha256"]}
        for name, expected in scientific["code_hashes"].items()
        if identity(project / name)["sha256"] != expected
    }
    if set(drift) - {"api/main.py"}:
        raise ValueError("Data code changed in files other than api/main.py")
    with safe.directory(destination.parent) as parent:
        os.mkdir(destination.name, 448, dir_fd=parent)
    with safe.directory(destination) as fd:
        for name, path in sorted(sources.items()):
            copy_file(path, fd, name, before[name])
        if before != {name: identity(path) for name, path in sources.items()}:
            raise ValueError("Source files changed during application build")
        if frontend is not None and frontend_plan(frontend_build, frontend_source)[0] != frontend:
            raise ValueError("Frontend files changed during application build")
        if base_check(base) != scientific:
            raise ValueError("Release bundle changed during build")
        manifest = {
            "schema_version": "reviewed-application-closure-v1",
            "scientific_base": {
                "bundle_id": BASE_ID,
                "bundle_manifest_sha256": BASE_MANIFEST_SHA,
                "scientific_file_count": 14,
                "artifact_ids": scientific["artifact_ids"],
                "historical_full_code_matches_current": not bool(drift),
                "historical_code_drift": drift,
            },
            "files": before,
            "runtime_code": {name: before["runtime/" + name]["sha256"] for name in RUNTIME_CODE},
            "runtime_environment": environment(),
            "additions": {
                "lookup": LOOKUP_ID,
                "association": ASSOCIATION_ID,
                "close_names": CLOSE_ID,
                "concentration": CONCENTRATION_ID,
            },
            "frontend": frontend,
            "activation": "candidate_only_no_activation",
            "limits": LIMITS,
        }
        manifest["application_id"] = sha(canonical(manifest))
        old.metadata_check(manifest)
        safe.write_at(fd, "application-manifest.json", canonical(manifest) + b"\n")
    verify_manifest(destination)
    return manifest


def verify_manifest(root, expected_id=None):
    root = Path(root).absolute()
    value = strict_json(read(root / "application-manifest.json"))
    if set(value) != FIELDS or value["schema_version"] != "reviewed-application-closure-v1":
        raise ValueError("Application manifest schema changed")
    if value["application_id"] != sha(
        canonical({key: val for key, val in value.items() if key != "application_id"})
    ) or (expected_id is not None and value["application_id"] != expected_id):
        raise ValueError("Application identity mismatch or stale expected ID")
    if (
        set(value["runtime_code"]) != set(RUNTIME_CODE)
        or value["limits"] != LIMITS
        or value["activation"] != "candidate_only_no_activation"
    ):
        raise ValueError("Runtime file list, limits or activation status changed")
    if set(value["runtime_environment"]) != {"python", "packages", "boundary"} or set(
        value["runtime_environment"]["packages"]
    ) != set(PACKAGES):
        raise ValueError("Runtime environment fields changed")
    if value["additions"] != {
        "lookup": LOOKUP_ID,
        "association": ASSOCIATION_ID,
        "close_names": CLOSE_ID,
        "concentration": CONCENTRATION_ID,
    }:
        raise ValueError("Added data files changed")
    expected = (
        set(old.FILES)
        | {"bundle-manifest.json"}
        | set(ADDITIONS)
        | {"runtime/" + name for name in RUNTIME_CODE}
    )
    frontend = value["frontend"]
    if frontend is not None:
        if set(frontend) != {"build_files", "source_pins", "claim"}:
            raise ValueError("Frontend record changed")
        if not {
            "package.json",
            "package-lock.json",
            "vite.config.ts",
            "tsconfig.json",
            "index.html",
        } <= set(frontend["source_pins"]):
            raise ValueError("Required frontend source/package files missing")
        if "index.html" not in frontend["build_files"] or any(
            name != "index.html" and (not name.startswith(("static/", "models/")))
            for name in frontend["build_files"]
        ):
            raise ValueError("Frontend path policy changed")
        for name in frontend["source_pins"]:
            safe.parts(name)
            if name not in (
                "package.json",
                "package-lock.json",
                "vite.config.ts",
                "tsconfig.json",
                "index.html",
            ) and (not name.startswith(("src/", "public/"))):
                raise ValueError("Frontend source files changed")
        expected |= {"frontend/dist/" + name for name in frontend["build_files"]} | {
            "frontend/source/" + name for name in frontend["source_pins"]
        }
    if set(value["files"]) != expected:
        raise ValueError("Application file list changed")
    actual = tree(root)
    if set(actual) != expected | {"application-manifest.json"}:
        raise ValueError("Unexpected/missing application file")
    for name, record in value["files"].items():
        safe.parts(name)
        if (
            set(record) != {"sha256", "bytes"}
            or not re.fullmatch("[a-f0-9]{64}", record["sha256"])
            or type(record["bytes"]) is not int
            or (record["bytes"] < 0)
        ):
            raise ValueError("Invalid application file record")
        if actual[name] != record:
            raise ValueError("Application file bytes changed: " + name)
    for name, expected_hash in ADDITIONS.items():
        if actual[name]["sha256"] != expected_hash:
            raise ValueError("Added data file changed")
    for name, expected_hash in value["runtime_code"].items():
        if (
            not re.fullmatch("[a-f0-9]{64}", expected_hash)
            or actual["runtime/" + name]["sha256"] != expected_hash
        ):
            raise ValueError("Runtime source snapshot mismatch")
    if frontend is not None:
        for label, prefix in [
            ("build_files", "frontend/dist/"),
            ("source_pins", "frontend/source/"),
        ]:
            if any(actual[prefix + name] != record for name, record in frontend[label].items()):
                raise ValueError("Frontend artifact identity mismatch")
    scientific = json.loads(read(root / "bundle-manifest.json"))
    if (
        sha(read(root / "bundle-manifest.json")) != BASE_MANIFEST_SHA
        or scientific["bundle_id"] != BASE_ID
    ):
        raise ValueError("Release bundle manifest changed")
    if scientific["bundle_id"] != legacy.sha(
        legacy.encoded({key: val for key, val in scientific.items() if key != "bundle_id"})
    ):
        raise ValueError("Release bundle ID does not match its contents")
    if set(scientific["files"]) != old.FILES or any(
        actual[name] != record for name, record in scientific["files"].items()
    ):
        raise ValueError("Release bundle files changed")
    base = value["scientific_base"]
    if (
        set(base)
        != {
            "bundle_id",
            "bundle_manifest_sha256",
            "scientific_file_count",
            "artifact_ids",
            "historical_full_code_matches_current",
            "historical_code_drift",
        }
        or base["bundle_id"] != BASE_ID
        or base["bundle_manifest_sha256"] != BASE_MANIFEST_SHA
        or (base["scientific_file_count"] != 14)
        or (base["artifact_ids"] != scientific["artifact_ids"])
    ):
        raise ValueError("Link to the release bundle changed")
    expected_drift = {
        name: {"historical": old_hash, "current": value["runtime_code"][name]}
        for name, old_hash in scientific["code_hashes"].items()
        if value["runtime_code"][name] != old_hash
    }
    if (
        base["historical_code_drift"] != expected_drift
        or base["historical_full_code_matches_current"] is not (not bool(expected_drift))
        or set(expected_drift) - {"api/main.py"}
    ):
        raise ValueError("Recorded list of code changes since the release bundle is wrong")
    old.metadata_check(value)
    return value


def scientific_semantics(root, m, companion_source, parcel_source_manifest):
    root = Path(root)
    source = Path(companion_source)
    c_raw = read(root / "analysis/rebuild/reference/investigation-c.json")
    d_raw = read(root / "app/data/investigation.json")
    c_snapshot, snapshot = legacy.snapshots(c_raw, d_raw, read(root / "app/data/uncertainty.json"))
    original = json.loads(
        legacy.read(source / "api/data/research/manifest.json", legacy.RESEARCH_SHA)
    )
    old_files = {
        name: legacy.read(source / "api/data/research" / name, digest)
        for name, digest in original["files_sha256"].items()
    }
    expected = json.loads(old_files["profiles.json"])
    for profile in expected["profiles"]:
        if profile["provenance"]["projection_sha256"] != legacy.C_SHA:
            raise ValueError("Previous release profile links changed")
        profile["provenance"]["projection_sha256"] = legacy.D_SHA
    if json.loads(read(root / "api/data/research/profiles.json")) != expected:
        raise ValueError("Bundle profiles changed beyond their updated release link")
    for name in ("graph.json", "paths.json", "sales.json"):
        if read(root / "api/data/research" / name) != old_files[name]:
            raise ValueError("Bundle research files changed")
    c_pop = json.loads(
        legacy.read(source / "api/data/population/population.json", population.C_POPULATION_SHA)
    )
    new_pop = json.loads(read(root / "api/data/population/population.json"))
    population.unchanged_except_unmapped(c_pop["population"], new_pop["population"])
    c_deriv = json.loads(legacy.read(source / "api/data/derivation/duval.json", legacy.DERIV_SHA))
    new_deriv = json.loads(read(root / "api/data/derivation/duval.json"))
    if (
        legacy.rebind_identity(c_deriv, "derivation_id", snapshot.release_id, legacy.D_SHA)
        != new_deriv
    ):
        raise ValueError("Bundle derivation changed beyond its three updated release links")
    c_pm = json.loads(read(parcel_source_manifest))
    if (
        c_pm["parcel_release_id"] != legacy.PARCEL_ID
        or sha(canonical({k: v for k, v in c_pm.items() if k != "parcel_release_id"}))
        != legacy.PARCEL_ID
    ):
        raise ValueError("Previous parcel release manifest changed")
    expected_pm = deepcopy(c_pm)
    expected_pm.pop("parcel_release_id")
    expected_pm["release_id"] = snapshot.release_id
    scientific = json.loads(read(root / "bundle-manifest.json"))
    expected_pm["source_hashes"].update(
        main_payload=legacy.D_SHA,
        main_geography_transform=legacy.GEO_CODE,
        main_geography_policy=legacy.GEO_POLICY,
        release_binding_transform=scientific["code_hashes"]["analysis/release_bundle/build.py"],
    )
    expected_pm["parcel_release_id"] = sha(canonical(expected_pm))
    if json.loads(read(root / "api/data/parcels/manifest.json")) != expected_pm:
        raise ValueError("Bundle parcel manifest changed beyond the expected release link")
    if identity(source / "api/data/parcels/parcels.sqlite")["sha256"] != legacy.PARCEL_DB:
        raise ValueError("Previous parcel database changed")
    neighborhood = legacy.neighborhood_binding(
        read(root / "api/data/leon-12073002008-parcels.geojson"), c_snapshot, snapshot
    )
    if neighborhood != json.loads(read(root / "compatibility.json"))["neighborhood_binding"]:
        raise ValueError("Neighborhood data differs from the compatibility record")
    return (
        snapshot,
        {
            "research_graph_paths_sales_identical": True,
            "profiles_only_declared_provenance_changed": 50,
            "derivation_full_content_only_three_bindings_changed": True,
            "population_only_accepted_unmapped_changes": True,
            "parcel_database_identical_C_F": True,
            "parcel_manifest_only_original_F_binding_transform": True,
            "neighborhood": neighborhood,
            "full_raw_population_replay_repeated": False,
            "historical_full_verifier": "The old full verifier only runs against the code it was "
            "written for; changes to api/main.py since then are "
            "listed. The data files and the current application are "
            "checked separately.",
        },
    )


ROUTES = {
    "/api/investigation/bootstrap",
    "/api/investigation/owners",
    "/api/investigation/owners/{group_id}",
    "/api/investigation/exports/owners.csv",
    "/api/investigation/neighborhood/{tract_geoid}",
    "/api/research/manifest",
    "/api/research/profiles",
    "/api/research/profiles/{profile_id}",
    "/api/research/profiles/{profile_id}/graph",
    "/api/research/profiles/{profile_id}/paths",
    "/api/research/edges/{edge_id}",
    "/api/research/sales/{county}",
    "/api/investigation/parcels/meta",
    "/api/investigation/parcels/lookup",
    "/api/investigation/parcels/export.csv",
    "/api/investigation/parcels/geometry",
    "/api/investigation/parcels",
    "/api/research/population/manifest",
    "/api/research/population/county",
    "/api/research/population/rankings.csv",
    "/api/research/derivation/duval",
    "/api/investigation/parcel-metadata/meta",
    "/api/investigation/parcel-metadata/lookup",
    "/api/research/associations/manifest",
    "/api/research/associations/profiles",
    "/api/research/associations/profiles/{profile_id}",
    "/api/research/associations/profiles/{profile_id}/paths",
    "/api/research/associations/profiles/{profile_id}/references",
    "/api/research/associations/profiles/{profile_id}/overlaps",
    "/api/research/associations/overlaps",
    "/api/research/close-names/manifest",
    "/api/research/close-names/groups",
    "/api/research/close-names/groups/{group_id}",
    "/api/research/close-names/groups/{group_id}/alternatives",
    "/api/research/name-concentration/manifest",
    "/api/research/name-concentration/tracts",
    "/api/research/name-concentration/tracts/{tract_geoid}",
}


@contextmanager
def configured_application(root, m, snapshot):
    from fastapi import FastAPI
    from api import investigation as shared

    root = Path(root)
    old_paths = (shared.DATA_PATH, shared.UNCERTAINTY_PATH)
    old_env = {
        name: os.environ.get(name)
        for name in ("FLHOUSE_PARCEL_PROJECTION", "FLHOUSE_PARCEL_RELEASE_ID")
    }
    modules = {}
    try:
        shared.DATA_PATH = root / "app/data/investigation.json"
        shared.UNCERTAINTY_PATH = root / "app/data/uncertainty.json"
        for name in (
            "investigation",
            "neighborhood",
            "research",
            "parcels",
            "population",
            "derivation",
            "parcel_lookup",
            "associations",
            "close_names",
            "concentration",
        ):
            modules[name] = legacy.module(ROOT / "api" / f"{name}.py", "api._application_" + name)
            modules[name].get_snapshot = lambda: snapshot
        main = modules["investigation"]
        main.DATA_PATH = shared.DATA_PATH
        main.UNCERTAINTY_PATH = shared.UNCERTAINTY_PATH
        main.get_snapshot = lambda: snapshot
        neighborhood = modules["neighborhood"]
        neighborhood.GEOMETRY_PATH = root / "api/data/leon-12073002008-parcels.geojson"
        neighborhood.RELEASE = snapshot.release_id
        research = modules["research"]
        raws = {
            name: read(root / "api/data/research" / name)
            for name in ("profiles.json", "graph.json", "paths.json", "sales.json")
        }
        research.RELEASE = snapshot.release_id
        research_store = research.ResearchStore(
            read(root / "api/data/research/manifest.json"),
            raws,
            expected_sha=m["scientific_base"]["artifact_ids"]["research"],
        )
        research.get_research = lambda: research_store
        pm = json.loads(read(root / "api/data/parcels/manifest.json"))
        os.environ["FLHOUSE_PARCEL_PROJECTION"] = str(root / "api/data/parcels/manifest.json")
        os.environ["FLHOUSE_PARCEL_RELEASE_ID"] = pm["parcel_release_id"]
        pop = modules["population"]
        pop.DATA = root / "api/data/population"
        pop.ARTIFACT_SHA = m["files"]["api/data/population/population.json"]["sha256"]
        pop.POPULATION_ID = m["scientific_base"]["artifact_ids"]["population"]
        deriv = modules["derivation"]
        deriv.DATA = root / "api/data/derivation"
        deriv.ARTIFACT_SHA = m["files"]["api/data/derivation/duval.json"]["sha256"]
        deriv.DERIVATION_ID = m["scientific_base"]["artifact_ids"]["derivation"]
        lookup = modules["parcel_lookup"]
        lookup_config = lookup.LookupConfig(
            root / "api/data/parcel_lookup/manifest.json", LOOKUP_ID
        )
        assoc = modules["associations"]
        assoc_config = assoc.AssociationConfig(
            root / "api/data/associations/candidate.json",
            root / "app/data/investigation.json",
            root / "api/data/research",
            root / "api/data/parcels/manifest.json",
            legacy.D_SHA,
            snapshot.release_id,
            m["scientific_base"]["artifact_ids"]["research"],
            m["files"]["api/data/parcels/manifest.json"]["sha256"],
        )
        association = assoc.AssociationStore(assoc_config)
        close = modules["close_names"]
        close_config = close.CloseNamesConfig(
            root / "api/data/close-names/candidates.json",
            root / "analysis/rebuild/reference/investigation-c.json",
            root / "app/data/investigation.json",
            legacy.D_SHA,
            snapshot.release_id,
            root / "api/data/close-names/source-verification.json",
            approved=True,
        )
        close_store = close.CloseNamesStore(close_config)
        concentration = modules["concentration"]
        concentration_config = concentration.ConcentrationConfig(
            root / "app/data/investigation.json", root / "app/data/uncertainty.json", approved=True
        )
        concentration_store = concentration.ConcentrationStore(concentration_config, snapshot)
        if concentration_store._id != CONCENTRATION_ID:
            raise ValueError("Name-concentration method changed since it was recorded")
        app = FastAPI()
        for name in (
            "investigation",
            "neighborhood",
            "research",
            "parcels",
            "population",
            "derivation",
        ):
            app.include_router(modules[name].router)
        app.include_router(lookup.create_router(lookup_config, snapshot_getter=lambda: snapshot))
        app.include_router(
            assoc.create_router(
                config=assoc_config,
                snapshot_getter=lambda: snapshot,
                store_getter=lambda: association,
            )
        )
        app.include_router(
            close.create_router(
                config=close_config,
                snapshot_getter=lambda: snapshot,
                store_getter=lambda: close_store,
            )
        )
        app.include_router(
            concentration.create_router(
                config=concentration_config,
                snapshot_getter=lambda: snapshot,
                store_getter=lambda: concentration_store,
            )
        )
        specification = app.openapi()
        routes = set(specification["paths"])
        if any(set(operations) != {"get"} for operations in specification["paths"].values()):
            raise ValueError("Non-GET route found in the read-only API")
        if routes != ROUTES or len(routes) != 37:
            raise ValueError(
                "API routes changed (expected ten routers, 37 paths): missing="
                + repr(sorted(ROUTES - routes))
                + " extra="
                + repr(sorted(routes - ROUTES))
            )
        yield (
            app,
            modules,
            {
                "research": research_store,
                "association": association,
                "close": close_store,
                "concentration": concentration_store,
                "lookup_config": lookup_config,
            },
            snapshot,
        )
    finally:
        shared.DATA_PATH, shared.UNCERTAINTY_PATH = old_paths
        for name, value in old_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def typed_lookup(root, lookup, config, snapshot):
    counts = {}
    rows = named = 0
    with lookup.projection(config, snapshot) as (conn, manifest):
        for row in conn.execute("SELECT * FROM parcel_metadata"):
            try:
                item = lookup.ParcelMetadata.model_validate(dict(row)).model_dump()
            except ValueError:
                raise ValueError(
                    "A parcel-metadata row does not match the expected schema"
                ) from None
            rows += 1
            gid = item["public_group_id"]
            if gid is not None:
                named += 1
                group = snapshot.groups.get(gid)
                if (
                    group is None
                    or group["name"] != item["public_name"]
                    or group["owner_type"] != item["public_owner_type"]
                ):
                    raise ValueError("Lookup public parcel list mismatch")
                tid = item["public_tract_geoid"]
                if tid is not None and (
                    tid not in snapshot.tracts or snapshot.tracts[tid]["county"] != item["county"]
                ):
                    raise ValueError("Lookup public geography frame mismatch")
            key = item["county"] + "_" + item["source_presence"]
            counts[key] = counts.get(key, 0) + 1
        if (
            rows != manifest.row_counts["lookup_rows"]
            or named != manifest.row_counts["approved_named_rows"]
            or manifest.named_parcel_release_id
            != json.loads(read(Path(root) / "api/data/parcels/manifest.json"))["parcel_release_id"]
        ):
            raise ValueError("Lookup manifest count/named-release mismatch")
    return {
        "typed_rows": rows,
        "approved_named_rows": named,
        "metadata_only_rows": rows - named,
        "county_presence_counts": counts,
        "raw_source_or_withholding_replay_repeated": False,
        "ordinary_evidence_contains_record_locators": False,
    }


def route_probes(app, modules, stores, snapshot, m, root):
    from fastapi.testclient import TestClient
    from collections import Counter

    rel = snapshot.release_id
    research = m["scientific_base"]["artifact_ids"]["research"]
    parcel = m["scientific_base"]["artifact_ids"]["parcels"]
    source = stores["research"]
    profile = next(p for p in source.profiles if source.graph["profiles"][p]["edges"])
    edge = source.graph["profiles"][profile]["edges"][0]["edge_id"]
    gid = source.profiles[profile]["group_id"]
    assoc = next(iter(stores["association"]._query._profiles))
    close = max(
        stores["close"]._groups,
        key=lambda key: len(stores["close"]._groups[key]["close_suggestions"]),
    )
    tract = next(
        key for key, row in snapshot.tracts.items() if row["counts"]["housing_parcels"] > 0
    )
    with sqlite3.connect(
        f"file:{Path(root)}/api/data/parcels/parcels.sqlite?mode=ro&immutable=1", uri=True
    ) as conn:
        county, pid = conn.execute(
            "SELECT county,parcel_id FROM public_parcel ORDER BY county,parcel_id LIMIT1".replace(
                "LIMIT1", "LIMIT 1"
            )
        ).fetchone()
    common = {"release_id": rel}
    r = common | {"research_id": research}
    p = common | {"parcel_release_id": parcel, "county": county}
    a = common | {"association_id": ASSOCIATION_ID}
    c = common | {"close_names_id": CLOSE_ID}
    n = common | {"concentration_id": CONCENTRATION_ID}
    cases = [
        ("/api/investigation/bootstrap", "/api/investigation/bootstrap", {}),
        ("/api/investigation/owners", "/api/investigation/owners", common | {"county": "duval"}),
        (
            "/api/investigation/owners/{group_id}",
            f"/api/investigation/owners/{gid}",
            common | {"county": "duval"},
        ),
        (
            "/api/investigation/exports/owners.csv",
            "/api/investigation/exports/owners.csv",
            common | {"county": "duval"},
        ),
        (
            "/api/investigation/neighborhood/{tract_geoid}",
            "/api/investigation/neighborhood/12073002008",
            common,
        ),
        ("/api/research/manifest", "/api/research/manifest", common),
        ("/api/research/profiles", "/api/research/profiles", r | {"county": "duval"}),
        ("/api/research/profiles/{profile_id}", f"/api/research/profiles/{profile}", r),
        ("/api/research/profiles/{profile_id}/graph", f"/api/research/profiles/{profile}/graph", r),
        ("/api/research/profiles/{profile_id}/paths", f"/api/research/profiles/{profile}/paths", r),
        ("/api/research/edges/{edge_id}", f"/api/research/edges/{edge}", r),
        ("/api/research/sales/{county}", "/api/research/sales/duval", r),
        ("/api/investigation/parcels/meta", "/api/investigation/parcels/meta", common),
        (
            "/api/investigation/parcels/lookup",
            "/api/investigation/parcels/lookup",
            p | {"parcel_id": pid},
        ),
        ("/api/investigation/parcels/export.csv", "/api/investigation/parcels/export.csv", p),
        ("/api/investigation/parcels/geometry", "/api/investigation/parcels/geometry", p),
        ("/api/investigation/parcels", "/api/investigation/parcels", p),
        ("/api/research/population/manifest", "/api/research/population/manifest", common),
        (
            "/api/research/population/county",
            "/api/research/population/county",
            common
            | {
                "population_id": m["scientific_base"]["artifact_ids"]["population"],
                "county": "duval",
            },
        ),
        (
            "/api/research/population/rankings.csv",
            "/api/research/population/rankings.csv",
            common
            | {
                "population_id": m["scientific_base"]["artifact_ids"]["population"],
                "county": "duval",
            },
        ),
        ("/api/research/derivation/duval", "/api/research/derivation/duval", common),
        (
            "/api/investigation/parcel-metadata/meta",
            "/api/investigation/parcel-metadata/meta",
            common,
        ),
        (
            "/api/investigation/parcel-metadata/lookup",
            "/api/investigation/parcel-metadata/lookup",
            common | {"lookup_release_id": LOOKUP_ID, "county": county, "parcel_id": pid},
        ),
        ("/api/research/associations/manifest", "/api/research/associations/manifest", common),
        (
            "/api/research/associations/profiles",
            "/api/research/associations/profiles",
            a | {"county": "duval"},
        ),
        (
            "/api/research/associations/profiles/{profile_id}",
            f"/api/research/associations/profiles/{assoc}",
            a,
        ),
        (
            "/api/research/associations/profiles/{profile_id}/paths",
            f"/api/research/associations/profiles/{assoc}/paths",
            a,
        ),
        (
            "/api/research/associations/profiles/{profile_id}/references",
            f"/api/research/associations/profiles/{assoc}/references",
            a,
        ),
        (
            "/api/research/associations/profiles/{profile_id}/overlaps",
            f"/api/research/associations/profiles/{assoc}/overlaps",
            a,
        ),
        ("/api/research/associations/overlaps", "/api/research/associations/overlaps", a),
        ("/api/research/close-names/manifest", "/api/research/close-names/manifest", common),
        ("/api/research/close-names/groups", "/api/research/close-names/groups", c),
        (
            "/api/research/close-names/groups/{group_id}",
            f"/api/research/close-names/groups/{close}",
            c,
        ),
        (
            "/api/research/close-names/groups/{group_id}/alternatives",
            f"/api/research/close-names/groups/{close}/alternatives",
            c,
        ),
        (
            "/api/research/name-concentration/manifest",
            "/api/research/name-concentration/manifest",
            common,
        ),
        ("/api/research/name-concentration/tracts", "/api/research/name-concentration/tracts", n),
        (
            "/api/research/name-concentration/tracts/{tract_geoid}",
            f"/api/research/name-concentration/tracts/{tract}",
            n,
        ),
    ]
    if {item[0] for item in cases} != ROUTES:
        raise ValueError("Route checks do not cover exactly the expected routes")
    proof = []
    stale = 0
    with TestClient(app) as client:
        for template, path, params in cases:
            response = client.get(path, params=params)
            if response.status_code != 200:
                raise ValueError(
                    "Configured bundle route failed: "
                    + template
                    + " status"
                    + str(response.status_code)
                )
            if "application/json" in response.headers.get("content-type", ""):
                body = response.json()
                if body.get("release_id", rel) != rel:
                    raise ValueError("Mixed release in route response")
            proof.append(
                {
                    "route_template": template,
                    "status": 200,
                    "response_sha256": sha(response.content),
                }
            )
        for template, path, params in [cases[i] for i in (1, 4, 5, 12, 17, 20, 21, 23, 30, 34)]:
            response = client.get(
                path, params=dict(params, release_id="0" * 64), headers={"If-None-Match": "*"}
            )
            if response.status_code != 409:
                raise ValueError("Out-of-date release ID was not rejected: " + template)
            stale += 1
        all_close = []
        page = 1
        while True:
            response = client.get(
                f"/api/research/close-names/groups/{close}/alternatives",
                params=c | {"kind": "close", "page": page, "page_size": 50},
            )
            if response.status_code != 200:
                raise ValueError("Complete close-list page failed")
            body = response.json()
            all_close.extend(body["items"])
            if not body["pagination"]["has_more"]:
                break
            page += 1
        if len(all_close) != 2679 or len({row["registry_number"] for row in all_close}) != 2679:
            raise ValueError("Largest close-name list lost or repeated alternatives across pages")
        total_tracts = 0
        for cohort in ("all_public_organizations", "business_only"):
            page = 1
            rows = []
            while True:
                response = client.get(
                    "/api/research/name-concentration/tracts",
                    params=n | {"cohort": cohort, "page": page, "page_size": 50},
                )
                if response.status_code != 200:
                    raise ValueError("Concentration page failed")
                body = response.json()
                rows.extend(body["items"])
                if not body["pagination"]["has_more"]:
                    break
                page += 1
            if len(rows) != 298 or len({row["tract_geoid"] for row in rows}) != 298:
                raise ValueError("Concentration tract universe mismatch")
            total_tracts += len(rows)
    return {
        "mounted_immutable_routers": 10,
        "exact_get_route_count": 37,
        "every_get_route_probed": proof,
        "stale_router_guards": stale,
        "largest_close_list_all_pages": {"alternatives": 2679, "pages": 54},
        "concentration_tract_cohort_results": total_tracts,
        "actual_api_main_import_or_live_activation_tested": False,
        "runtime_data_paths": "Reads only the bundle files; never falls back to the project data "
        "folder.",
    }


def verify(root, *, companion_source, parcel_source_manifest, expected_id=None, probe=True):
    root = Path(root).absolute()
    manifest = verify_manifest(root, expected_id)
    for name, expected in manifest["runtime_code"].items():
        if identity(ROOT / name)["sha256"] != expected:
            raise ValueError("Current runtime code differs from snapshot: " + name)
    if environment() != manifest["runtime_environment"]:
        raise ValueError("Recorded Python or package versions differ")
    snapshot, semantic = scientific_semantics(
        root, manifest, companion_source, parcel_source_manifest
    )
    with configured_application(root, manifest, snapshot) as (app, modules, stores, snapshot):
        lookup = typed_lookup(root, modules["parcel_lookup"], stores["lookup_config"], snapshot)
        routes = (
            route_probes(app, modules, stores, snapshot, manifest, root)
            if probe
            else {"status": "Skipped; HTTP routes not tested"}
        )
    if verify_manifest(root, manifest["application_id"]) != manifest:
        raise ValueError("Application files changed during verification")
    for name, expected in manifest["runtime_code"].items():
        if identity(ROOT / name)["sha256"] != expected:
            raise ValueError("Runtime source changed during verification")
    return {
        "status": "Bundle-file application checks passed"
        if probe
        else "Source and component checks passed; HTTP checks skipped",
        "application_id": manifest["application_id"],
        "scientific_bundle_id": BASE_ID,
        "scientific_ids_unchanged": manifest["scientific_base"]["artifact_ids"],
        "frontend_included": manifest["frontend"] is not None,
        "scientific_C_comparisons": semantic,
        "typed_lookup": lookup,
        "configured_routes": routes,
        "historical_full_code_verifier_matches_current": manifest["scientific_base"][
            "historical_full_code_matches_current"
        ],
        "current_runtime_source_and_artifacts_unchanged_during_check": True,
        "limits": LIMITS,
        "independent_acceptance": "Checked against the bundle files only; the running site, a "
        "clean install and the browser front end are checked separately.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("build")
    create.add_argument("--base", required=True, type=Path)
    create.add_argument("--destination", required=True, type=Path)
    create.add_argument("--project", default=ROOT, type=Path)
    create.add_argument("--frontend-build", type=Path)
    create.add_argument("--frontend-source", type=Path)
    check = sub.add_parser("verify")
    check.add_argument("--bundle", required=True, type=Path)
    check.add_argument("--companion-source", required=True, type=Path)
    check.add_argument("--parcel-source-manifest", required=True, type=Path)
    check.add_argument("--expected-id")
    check.add_argument("--receipt", required=True, type=Path)
    args = parser.parse_args()
    if args.command == "build":
        value = build(
            args.base,
            args.destination,
            project=args.project,
            frontend_build=args.frontend_build,
            frontend_source=args.frontend_source,
        )
        print(
            json.dumps(
                {
                    "status": "Application bundle built; run full verification next",
                    "application_id": value["application_id"],
                    "scientific_bundle_id": BASE_ID,
                    "files": len(value["files"]),
                    "frontend_included": value["frontend"] is not None,
                },
                indent=2,
            )
        )
    else:
        value = verify(
            args.bundle,
            companion_source=args.companion_source,
            parcel_source_manifest=args.parcel_source_manifest,
            expected_id=args.expected_id,
        )
        with args.receipt.open("x") as output:
            json.dump(value, output, indent=2, sort_keys=True)
            output.write("\n")
        print(
            json.dumps(
                {
                    "status": value["status"],
                    "application_id": value["application_id"],
                    "receipt_sha256": identity(args.receipt)["sha256"],
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
