"""Creates the FastAPI app for running the API on a local server: adds all the API routes the
website uses, and older routes that read from the Postgres database (counties, tracts,
methodology, map shapes).
"""

from __future__ import annotations
import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Any
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from psycopg import IsolationLevel
from api import payload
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
from pipeline import db as pdb, releases

app = FastAPI(
    title="FL-HOUSE API",
    version=payload.API_VERSION,
    description="Read-only housing estimates, property records and filing research for Duval and "
    "Leon counties.",
)
APP_DIR = Path(__file__).resolve().parent.parent / "app"
app.include_router(investigation_router)
app.include_router(neighborhood_router)
app.include_router(research_router)
app.include_router(parcels_router)
app.include_router(population_router)
app.include_router(derivation_router)
LOOKUP_CONFIG = LookupConfig(
    APP_DIR.parent / "api/data/parcel_lookup/manifest.json",
    "6d3b068fae8e12b2726bb478e8274b10781d0d945cde5a56d66e7bd154c4fb55",
)
app.include_router(create_parcel_lookup_router(LOOKUP_CONFIG))
ASSOCIATION_CONFIG = AssociationConfig(
    artifact_path=APP_DIR.parent / "api/data/associations/candidate.json",
    main_path=APP_DIR / "data/investigation.json",
    research_directory=APP_DIR.parent / "api/data/research",
    parcel_manifest_path=APP_DIR.parent / "api/data/parcels/manifest.json",
    main_sha256="21e6f0347f3d85d977c5e23aba77403f0cab96dba0198c6c2371d7393e1bbf90",
    release_id="63c9321af154d849b227634727cf1304d4d5ce5dff63296b6619894bc7adc945",
    research_manifest_sha256="499f336437de5481197b2a38ce037a6bec5bd536e5814086cfe6998db07b4d7b",
    parcel_manifest_sha256="83580c4e43d158a33380d2822166248234a17482c768572aed374d2d23b6e2ff",
)
app.include_router(create_association_router(config=ASSOCIATION_CONFIG))
CLOSE_NAMES_CONFIG = CloseNamesConfig(
    artifact_path=APP_DIR.parent / "api/data/close-names/candidates.json",
    source_c_main_path=APP_DIR.parent / "analysis/rebuild/reference/investigation-c.json",
    current_main_path=APP_DIR / "data/investigation.json",
    current_main_sha256=ASSOCIATION_CONFIG.main_sha256,
    release_id=ASSOCIATION_CONFIG.release_id,
    independent_source_gate_path=APP_DIR.parent / "api/data/close-names/source-verification.json",
    approved=True,
)
app.include_router(create_close_names_router(config=CLOSE_NAMES_CONFIG))
CONCENTRATION_CONFIG = ConcentrationConfig(
    main_path=APP_DIR / "data/investigation.json",
    uncertainty_path=APP_DIR / "data/uncertainty.json",
    main_sha256=ASSOCIATION_CONFIG.main_sha256,
    release_id=ASSOCIATION_CONFIG.release_id,
    approved=True,
)
app.include_router(create_concentration_router(config=CONCENTRATION_CONFIG))


@app.exception_handler(RuntimeError)
async def release_unavailable(request: Request, exc: RuntimeError):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


def get_conn():
    conn = pdb.connect()
    conn.isolation_level = IsolationLevel.REPEATABLE_READ
    try:
        yield conn
    finally:
        conn.close()


def _decimals_to_float(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, list):
        return [_decimals_to_float(v) for v in value]
    if isinstance(value, dict):
        return {k: _decimals_to_float(v) for k, v in value.items()}
    return value


def cached_json(request: Request, body: Any) -> Response:
    body = _decimals_to_float(body)
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    etag = '"' + hashlib.sha256(text.encode()).hexdigest()[:32] + '"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag})
    return JSONResponse(
        content=json.loads(text), headers={"ETag": etag, "Cache-Control": "public, max-age=60"}
    )


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "api_version": payload.API_VERSION}


@app.get("/api/meta")
def meta(request: Request, conn=Depends(get_conn)):
    return cached_json(request, payload.meta(conn))


@app.get("/api/workspace")
def workspace(request: Request, conn=Depends(get_conn)):
    data = releases.active_payload(conn)
    if data is None:
        raise RuntimeError("The product server cannot run with a staging build override")
    return cached_json(request, {**data, "details": data.get("tract_details", {})})


@app.get("/api/counties")
def counties(request: Request, conn=Depends(get_conn)):
    return cached_json(request, payload.counties(conn))


@app.get("/api/tracts")
def tracts(
    request: Request,
    county: str | None = None,
    ranked: bool = False,
    limit: int = 500,
    conn=Depends(get_conn),
):
    return cached_json(request, payload.tracts(conn, county, ranked, limit))


@app.get("/api/tracts/{geoid}")
def tract_detail(request: Request, geoid: str, conn=Depends(get_conn)):
    body = payload.tract_detail(conn, geoid)
    if body is None:
        raise HTTPException(status_code=404, detail="unknown tract")
    return cached_json(request, body)


@app.get("/api/methodology")
def methodology(request: Request, conn=Depends(get_conn)):
    return cached_json(request, payload.methodology(conn))


@app.get("/api/geo")
def geo(request: Request, conn=Depends(get_conn)):
    return cached_json(request, payload.geometry(conn))


@app.get("/")
def landing():
    return {"service": "FL-HOUSE API", "docs": "/docs"}
