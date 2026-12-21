"""Checks a bundle made by build.py: every file matches its hash in the manifest, each file differs
from the previous release only where expected, and the API gives the expected answers from the
bundle files. Writes the check results to a JSON file.
"""

from pathlib import Path
from copy import deepcopy
import argparse, csv, hashlib, io, json, os, re, sqlite3, sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from fastapi import FastAPI
from fastapi.testclient import TestClient
from analysis.release_bundle import build as b, population as p
from scripts import rebuild_candidate as safe

FILES = {
    "app/data/investigation.json",
    "app/data/uncertainty.json",
    "dist/flhouse-workspace.json",
    "api/data/leon-12073002008-parcels.geojson",
    "api/data/research/manifest.json",
    "api/data/research/profiles.json",
    "api/data/research/graph.json",
    "api/data/research/paths.json",
    "api/data/research/sales.json",
    "api/data/parcels/manifest.json",
    "api/data/parcels/parcels.sqlite",
    "api/data/population/population.json",
    "api/data/derivation/duval.json",
    "compatibility.json",
}
FIELDS = {
    "schema_version",
    "release_id",
    "main_source_hashes",
    "files",
    "artifact_ids",
    "source_inputs",
    "code_hashes",
    "activation",
    "bundle_id",
}
CODE_NAMES = set(b.CODE_PATHS)
SOURCE_INPUTS = {
    "C_projection": b.C_SHA,
    "D2_projection": b.D_SHA,
    "uncertainty": b.UNC_SHA,
    "workspace": b.WORK_SHA,
    "C_neighborhood_geometry": b.NEIGHBORHOOD_SHA,
    "C_research_manifest": b.RESEARCH_SHA,
    "C_parcel_release": b.PARCEL_ID,
    "C_parcel_database": b.PARCEL_DB,
    "C_population": p.C_POPULATION_SHA,
    "C_derivation": b.DERIV_SHA,
}


def metadata_check(value):
    if isinstance(value, dict):
        if set(value) & {
            "parcel_id",
            "recorded_name",
            "owner_name",
            "officer_name",
            "address",
            "coordinates",
            "raw",
            "private_key",
            "private_workdir",
            "source_files",
        }:
            raise ValueError("Private field in bundle metadata")
        for child in value.values():
            metadata_check(child)
    elif isinstance(value, list):
        for child in value:
            metadata_check(child)
    elif isinstance(value, str) and any(
        marker in value for marker in ["/home/", "/tmp/", "file://", "opaque-key-secret"]
    ):
        raise ValueError("Private location in bundle metadata")


def verify_manifest(root):
    root = Path(root).absolute()
    raw = b.read(root / "bundle-manifest.json")
    m = json.loads(raw)
    if (
        set(m) != FIELDS
        or m["schema_version"] != "reviewed-release-bundle-v1"
        or set(m["files"]) != FILES
    ):
        raise ValueError("Bundle schema or file list changed")
    if m["bundle_id"] != b.sha(b.encoded({k: v for k, v in m.items() if k != "bundle_id"})):
        raise ValueError("Bundle identity mismatch")
    if (
        m["source_inputs"] != SOURCE_INPUTS
        or set(m["code_hashes"]) != CODE_NAMES
        or any(
            not isinstance(v, str) or not re.fullmatch("[a-f0-9]{64}", v)
            for v in m["code_hashes"].values()
        )
    ):
        raise ValueError("Bundle source or code list changed")
    metadata_check(m)
    actual = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError("Bundle links are forbidden")
        if path.is_file():
            actual.add(str(path.relative_to(root)))
    if actual != FILES | {"bundle-manifest.json"}:
        raise ValueError("Bundle file missing or not in the manifest")
    for name, record in m["files"].items():
        safe.parts(name)
        if (
            set(record) != {"sha256", "bytes"}
            or not re.fullmatch("[a-f0-9]{64}", record["sha256"])
            or type(record["bytes"]) is not int
            or (record["bytes"] < 0)
        ):
            raise ValueError("Invalid file identity record")
        path = root / name
        with safe.directory(path.parent) as fd:
            digest, size = b.database.hash_at(fd, path.name)
        if (digest, size) != (record["sha256"], record["bytes"]):
            raise ValueError("Bundle file bytes changed")
    if set(m["artifact_ids"]) != {"research", "parcels", "population", "derivation"} or any(
        not re.fullmatch("[a-f0-9]{64}", v) for v in m["artifact_ids"].values()
    ):
        raise ValueError("Invalid artifact IDs")
    expected = {"investigation": b.D_SHA, "uncertainty": b.UNC_SHA, "workspace": b.WORK_SHA}
    if (
        m["main_source_hashes"] != expected
        or m["release_id"] != b.sha(b.encoded(expected))
        or m["activation"] != "candidate_only_no_promotion"
    ):
        raise ValueError("Bundle release ID or activation status mismatch")
    return m


def verify(root, *, companion_source=ROOT, parcel_source_manifest=None):
    root = Path(root).absolute()
    m = verify_manifest(root)
    for name, expected in m["code_hashes"].items():
        if p.digest(ROOT / name) != expected:
            raise ValueError("Bundle code changed; use the code version it was built with")
    receipt = json.loads(b.read(root / "compatibility.json"))
    metadata_check(receipt)
    if (
        receipt["source_inputs"] != m["source_inputs"]
        or receipt["code_hashes"] != m["code_hashes"]
        or receipt["artifact_ids"] != m["artifact_ids"]
        or (receipt["main_release_id"] != m["release_id"])
    ):
        raise ValueError("Compatibility record does not match the bundle contents")
    c_raw = b.read(ROOT / "analysis/rebuild/reference/investigation-c.json", b.C_SHA)
    d_raw = b.read(root / "app/data/investigation.json", b.D_SHA)
    unc = b.read(root / "app/data/uncertainty.json", b.UNC_SHA)
    c_snapshot, snapshot = b.snapshots(c_raw, d_raw, unc)
    neighborhood_raw = b.read(
        root / "api/data/leon-12073002008-parcels.geojson", b.NEIGHBORHOOD_SHA
    )
    if (
        b.neighborhood_binding(neighborhood_raw, c_snapshot, snapshot)
        != receipt["neighborhood_binding"]
    ):
        raise ValueError("Neighborhood compatibility check differs")
    companion_source = Path(companion_source).absolute()
    if parcel_source_manifest is None:
        raise ValueError("The previous parcel release manifest is required")
    c_population = json.loads(
        b.read(companion_source / "api/data/population/population.json", p.C_POPULATION_SHA)
    )
    population = json.loads(b.read(root / "api/data/population/population.json"))
    if (
        set(population) != p.POPULATION_FIELDS
        or population["population_id"] != m["artifact_ids"]["population"]
        or population["population_id"]
        != b.sha(b.encoded({k: v for k, v in population.items() if k != "population_id"}))
        or (population["release_id"] != m["release_id"])
        or (population["source_public_projection_sha256"] != b.D_SHA)
    ):
        raise ValueError("Population binding/schema mismatch")
    p.unchanged_except_unmapped(c_population["population"], population["population"])
    pm = json.loads(b.read(root / "api/data/parcels/manifest.json"))
    if (
        pm["parcel_release_id"] != m["artifact_ids"]["parcels"]
        or pm["parcel_release_id"]
        != b.sha(b.encoded({k: v for k, v in pm.items() if k != "parcel_release_id"}))
        or pm["release_id"] != m["release_id"]
        or (pm["source_hashes"]["main_payload"] != b.D_SHA)
    ):
        raise ValueError("Parcel manifest binding mismatch")
    if p.digest(root / "api/data/parcels/parcels.sqlite") != b.PARCEL_DB:
        raise ValueError("Parcel data differs from the previous release")
    c_pm = json.loads(b.read(parcel_source_manifest))
    if (
        c_pm["parcel_release_id"] != b.PARCEL_ID
        or b.sha(b.encoded({k: v for k, v in c_pm.items() if k != "parcel_release_id"}))
        != b.PARCEL_ID
    ):
        raise ValueError("Previous parcel release ID changed")
    expected_pm = deepcopy(c_pm)
    expected_pm.pop("parcel_release_id")
    expected_pm["release_id"] = snapshot.release_id
    expected_pm["source_hashes"].update(
        main_payload=b.D_SHA,
        main_geography_transform=b.GEO_CODE,
        main_geography_policy=b.GEO_POLICY,
        release_binding_transform=m["code_hashes"]["analysis/release_bundle/build.py"],
    )
    expected_pm["parcel_release_id"] = b.sha(b.encoded(expected_pm))
    if pm != expected_pm:
        raise ValueError("Parcel manifest changed beyond the expected release link")
    research_raw = {
        name: b.read(root / "api/data/research" / name)
        for name in ["profiles.json", "graph.json", "paths.json", "sales.json"]
    }
    research = b.research_store(
        b.read(root / "api/data/research/manifest.json"), research_raw, snapshot, "Verify"
    )
    if research.research_id != m["artifact_ids"]["research"]:
        raise ValueError("Research binding mismatch")
    c_research_manifest = json.loads(
        b.read(companion_source / "api/data/research/manifest.json", b.RESEARCH_SHA)
    )
    c_research = {
        name: b.read(companion_source / "api/data/research" / name, expected)
        for name, expected in c_research_manifest["files_sha256"].items()
    }
    for name in ["graph.json", "paths.json", "sales.json"]:
        if research_raw[name] != c_research[name]:
            raise ValueError("Research content changed beyond the release link")
    expected_profiles = json.loads(c_research["profiles.json"])
    for profile in expected_profiles["profiles"]:
        if profile["provenance"]["projection_sha256"] != b.C_SHA:
            raise ValueError("Previous release profile provenance changed")
        profile["provenance"]["projection_sha256"] = b.D_SHA
    if json.loads(research_raw["profiles.json"]) != expected_profiles:
        raise ValueError("Profile changed beyond its provenance link")
    original_derivation = json.loads(
        b.read(companion_source / "api/data/derivation/duval.json", b.DERIV_SHA)
    )
    derivation = json.loads(b.read(root / "api/data/derivation/duval.json"))
    if (
        derivation["rows"] != original_derivation["rows"]
        or len(derivation["rows"]) != 40
        or derivation["derivation_id"] != m["artifact_ids"]["derivation"]
        or (
            derivation["derivation_id"]
            != b.sha(b.encoded({k: v for k, v in derivation.items() if k != "derivation_id"}))
        )
        or (derivation["release_id"] != m["release_id"])
        or (derivation["source_public_projection_sha256"] != b.D_SHA)
    ):
        raise ValueError("Derivation binding/rows mismatch")
    binding = {"release_id", "source_public_projection_sha256", "derivation_id"}
    if {k: v for k, v in derivation.items() if k not in binding} != {
        k: v for k, v in original_derivation.items() if k not in binding
    }:
        raise ValueError("Derivation changed beyond the expected release link")
    from api.research import privacy_check

    privacy_check(derivation)
    main = sys.modules[snapshot.__class__.__module__]
    main.get_snapshot = lambda: snapshot
    parcels = b.module(ROOT / "api/parcels.py", "api._verify_bundle_parcels")
    parcels.get_snapshot = lambda: snapshot
    os.environ["FLHOUSE_PARCEL_PROJECTION"] = str(root / "api/data/parcels/manifest.json")
    os.environ["FLHOUSE_PARCEL_RELEASE_ID"] = pm["parcel_release_id"]
    pop = b.module(ROOT / "api/population.py", "api._verify_bundle_population")
    pop.DATA = root / "api/data/population"
    pop.ARTIFACT_SHA = m["files"]["api/data/population/population.json"]["sha256"]
    pop.POPULATION_ID = population["population_id"]
    pop.get_snapshot = lambda: snapshot
    from api import investigation as source_api

    source_api.DATA_PATH = root / "app/data/investigation.json"
    deriv = b.module(ROOT / "api/derivation.py", "api._verify_bundle_derivation")
    deriv.DATA = root / "api/data/derivation"
    deriv.ARTIFACT_SHA = m["files"]["api/data/derivation/duval.json"]["sha256"]
    deriv.DERIVATION_ID = derivation["derivation_id"]
    deriv.get_snapshot = lambda: snapshot
    research_api = b.module(ROOT / "api/research.py", "api._verify_bundle_research")
    research_api.RELEASE = m["release_id"]
    research_api.get_snapshot = lambda: snapshot
    research_api.get_research = lambda: research
    neighborhood = b.module(ROOT / "api/neighborhood.py", "api._verify_bundle_neighborhood")
    neighborhood.RELEASE = m["release_id"]
    neighborhood.GEOMETRY_PATH = root / "api/data/leon-12073002008-parcels.geojson"
    neighborhood.get_snapshot = lambda: snapshot
    app = FastAPI()
    for router in [
        main.router,
        neighborhood.router,
        parcels.router,
        pop.router,
        deriv.router,
        research_api.router,
    ]:
        app.include_router(router)
    common = {"release_id": m["release_id"], "parcel_release_id": pm["parcel_release_id"]}
    pages = features = csv_rows = ranking_exports = 0
    period_scopes = []
    with (
        sqlite3.connect(
            f"file:{root}/api/data/parcels/parcels.sqlite?mode=ro&immutable=1", uri=True
        ) as conn,
        TestClient(app) as client,
    ):
        bootstrap = client.get("/api/investigation/bootstrap")
        assert bootstrap.status_code == 200 and bootstrap.json()["release_id"] == m["release_id"]
        closeup = client.get(
            "/api/investigation/neighborhood/12073002008", params={"release_id": m["release_id"]}
        )
        assert closeup.status_code == 200
        assert (
            closeup.json()["release_id"] == m["release_id"]
            and len(closeup.json()["geo"]["features"]) == 93
        )
        assert closeup.json()["counts"] == receipt["neighborhood_binding"]["counts"]
        assert (
            client.get(
                "/api/investigation/neighborhood/12073002008",
                params={"release_id": c_snapshot.release_id},
            ).status_code
            == 409
        )
        assert (
            client.get(
                "/api/investigation/neighborhood/12073002009",
                params={"release_id": m["release_id"]},
            ).status_code
            == 404
        )
        assert (
            client.get("/api/research/manifest", params={"release_id": m["release_id"]}).status_code
            == 200
        )
        assert (
            client.get(
                "/api/research/population/manifest", params={"release_id": m["release_id"]}
            ).status_code
            == 200
        )
        assert (
            client.get(
                "/api/research/derivation/duval",
                params={
                    "release_id": m["release_id"],
                    "derivation_id": derivation["derivation_id"],
                },
            ).json()["verified_buyers"]
            == 0
        )
        for county in ["duval", "leon"]:
            params = common | {"county": county, "page_size": 100}
            export = client.get("/api/investigation/parcels/export.csv", params=params)
            assert export.status_code == 200
            rows = list(csv.DictReader(io.StringIO(export.text)))
            expected = [
                r[0]
                for r in conn.execute(
                    "SELECT parcel_id FROM public_parcel WHERE county=?ORDER BY parcel_id",
                    (county,),
                )
            ]
            assert [r["parcel_id"] for r in rows] == expected
            csv_rows += len(rows)
            seen = set()
            page = 1
            while True:
                response = client.get(
                    "/api/investigation/parcels/geometry", params=params | {"page": page}
                )
                assert response.status_code == 200
                data = response.json()
                keys = [f["properties"]["parcel_id"] for f in data["geo"]["features"]]
                assert not seen.intersection(keys)
                seen.update(keys)
                pages += 1
                features += len(keys)
                if not data["has_more"]:
                    break
                page += 1
            expected_keys = {
                r[0]
                for r in conn.execute(
                    "SELECT parcel_id FROM parcel_geometry WHERE county=?", (county,)
                )
            }
            assert seen == expected_keys
            for period in ["2012-2019", "2020-2022", "2023-2026 partial"]:
                for cohort in ["all_recorded", "county_deed_candidates"]:
                    scope = params | {"transfer_period": period, "transfer_cohort": cohort}
                    data = client.get("/api/investigation/parcels", params=scope).json()
                    geo = client.get("/api/investigation/parcels/geometry", params=scope).json()
                    exported = client.get("/api/investigation/parcels/export.csv", params=scope)
                    rows = list(csv.DictReader(io.StringIO(exported.text)))
                    expected = [
                        tuple(r)
                        for r in conn.execute(
                            "SELECT parcel_id,event_count FROM parcel_transfer WHERE county=?AND "
                            "period=?AND cohort=?ORDER BY parcel_id",
                            (county, period, cohort),
                        )
                    ]
                    assert [
                        (r["parcel_id"], int(r["retained_event_count"])) for r in rows
                    ] == expected
                    assert (
                        len(rows) == data["total"] == geo["counts"]["parcels"]
                        and data["transfer_evidence"] == geo["transfer_evidence"]
                    )
                    period_scopes.append(
                        {
                            "county": county,
                            "period": period,
                            "cohort": cohort,
                            "parcels": len(rows),
                            "event_keys": sum(n for _, n in expected),
                        }
                    )
            for housing in ["baseline_six_codes", "expanded_eight_codes"]:
                response = client.get(
                    "/api/research/population/county",
                    params={
                        "release_id": m["release_id"],
                        "population_id": population["population_id"],
                        "county": county,
                        "housing_scope": housing,
                    },
                )
                assert response.status_code == 200, response.text
                data = response.json()
                assert data["summary"]["all_included_counts"]["unmapped_parcels"] == 0
                assert (
                    sum(row["counts"]["parcels"] for row in data["housing_type_counts"])
                    == data["summary"]["all_included_counts"]["parcels"]
                )
                assert (
                    sum(row["counts"]["unmapped_parcels"] for row in data["housing_type_counts"])
                    == 0
                )
                for metric in ["parcels", "known_units"]:
                    for ranking in [
                        "all_rankable_recorded_names",
                        "without_unknown_owner_type",
                        "reviewed_public_group_subset",
                    ]:
                        exported = client.get(
                            "/api/research/population/rankings.csv",
                            params={
                                "release_id": m["release_id"],
                                "population_id": population["population_id"],
                                "county": county,
                                "housing_scope": housing,
                                "metric": metric,
                                "ranking_population": ranking,
                            },
                        )
                        assert exported.status_code == 200
                        rows = list(csv.DictReader(io.StringIO(exported.text)))
                        ranking_exports += 1
                        expected = data["summary"]["rankings"][metric][ranking]["items"]
                        assert len(rows) == len(expected)
                        assert all(
                            row["unmapped_parcels"] == "0"
                            and (
                                row["recorded_public_name"] == ""
                                if item["public_group_id"] is None
                                else row["public_group_id"] == item["public_group_id"]
                            )
                            for row, item in zip(rows, expected, strict=True)
                        )
        for path, params in [
            ("/api/investigation/parcels", common | {"county": "duval"}),
            ("/api/research/population/manifest", {"release_id": c_snapshot.release_id}),
            ("/api/research/derivation/duval", {"release_id": c_snapshot.release_id}),
        ]:
            params["release_id"] = c_snapshot.release_id
            assert client.get(path, params=params).status_code == 409
    result = {
        "status": "Manifest, component and API checks passed",
        "bundle_id": m["bundle_id"],
        "release_id": m["release_id"],
        "all_manifest_files_checked": len(FILES),
        "compatibility_receipt_is_content_bound": True,
        "neighborhood_features": 93,
        "neighborhood_binding_counts": closeup.json()["counts"],
        "neighborhood_stale_and_unsupported_checks": True,
        "all_geometry_pages": pages,
        "all_geometry_keys_once": features,
        "all_county_csv_keys_once": csv_rows,
        "transfer_scopes": period_scopes,
        "population_ranking_exports": ranking_exports,
        "four_population_scopes_unmapped_zero": True,
        "population_changes_only_unmapped_counts_and_binding": True,
        "all_research_graph_path_relationships_typed_and_valid": True,
        "derivation40rows_unchanged_and_verified_buyers_zero": True,
        "old_release_queries_409": True,
        "configuration": "Hash and path overrides applied only inside this check; no files or "
        "running services were changed",
    }
    if features != 39562 or csv_rows != 39596 or ranking_exports != 24:
        raise ValueError("Incomplete bundle/API verification")
    for name, expected in m["code_hashes"].items():
        if p.digest(ROOT / name) != expected:
            raise ValueError("Bundle code changed during verification")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--companion-source", type=Path, default=ROOT)
    parser.add_argument("--parcel-source-manifest", type=Path, required=True)
    args = parser.parse_args()
    result = verify(
        args.bundle,
        companion_source=args.companion_source,
        parcel_source_manifest=args.parcel_source_manifest,
    )
    with args.receipt.open("x") as file:
        json.dump(result, file, indent=2)
        file.write("\n")
    print(json.dumps(result, indent=2))
