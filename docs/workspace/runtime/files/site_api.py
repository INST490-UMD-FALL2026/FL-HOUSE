"""Builds the API app the website runs in the browser: the same routes as api/main.py, minus the
database routes and HTML pages, with file paths set to the data files that ship with the site.
"""

from pathlib import Path
from fastapi import FastAPI
from api.investigation import router as investigation_router
from api.neighborhood import router as neighborhood_router
from api.research import router as research_router
from api.parcels import router as parcels_router
from api.population import router as population_router
from api.derivation import router as derivation_router
from api.parcel_lookup import LookupConfig, create_router as create_parcel_lookup_router
from api.associations import AssociationConfig, create_router as create_association_router
from api.close_names import CloseNamesConfig, create_router as create_close_names_router
from api.concentration import ConcentrationConfig, create_router as create_concentration_router

ROOT = Path(__file__).resolve().parent
app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
for r in (
    investigation_router,
    neighborhood_router,
    research_router,
    parcels_router,
    population_router,
    derivation_router,
):
    app.include_router(r)
app.include_router(
    create_parcel_lookup_router(
        LookupConfig(
            ROOT / "api/data/parcel_lookup/manifest.json",
            "6d3b068fae8e12b2726bb478e8274b10781d0d945cde5a56d66e7bd154c4fb55",
        )
    )
)
association = AssociationConfig(
    artifact_path=ROOT / "api/data/associations/candidate.json",
    main_path=ROOT / "app/data/investigation.json",
    research_directory=ROOT / "api/data/research",
    parcel_manifest_path=ROOT / "api/data/parcels/manifest.json",
    main_sha256="21e6f0347f3d85d977c5e23aba77403f0cab96dba0198c6c2371d7393e1bbf90",
    release_id="63c9321af154d849b227634727cf1304d4d5ce5dff63296b6619894bc7adc945",
    research_manifest_sha256="499f336437de5481197b2a38ce037a6bec5bd536e5814086cfe6998db07b4d7b",
    parcel_manifest_sha256="83580c4e43d158a33380d2822166248234a17482c768572aed374d2d23b6e2ff",
)
app.include_router(create_association_router(config=association))
app.include_router(
    create_close_names_router(
        config=CloseNamesConfig(
            artifact_path=ROOT / "api/data/close-names/candidates.json",
            source_c_main_path=ROOT / "analysis/rebuild/reference/investigation-c.json",
            current_main_path=ROOT / "app/data/investigation.json",
            current_main_sha256=association.main_sha256,
            release_id=association.release_id,
            independent_source_gate_path=ROOT / "api/data/close-names/source-verification.json",
            approved=True,
        )
    )
)
app.include_router(
    create_concentration_router(
        config=ConcentrationConfig(
            main_path=ROOT / "app/data/investigation.json",
            uncertainty_path=ROOT / "app/data/uncertainty.json",
            main_sha256=association.main_sha256,
            release_id=association.release_id,
            approved=True,
        )
    )
)
