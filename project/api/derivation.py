"""API route /api/research/derivation/duval that serves the saved Duval buyer-type summary
(api/data/derivation/duval.json), where each sale's buyer is taken from the seller named on the
parcel's next sale. Checks the file matches the current data release first.
"""

from functools import lru_cache
from pathlib import Path
from typing import Annotated
import hashlib, json
from fastapi import APIRouter, HTTPException, Query, Request
from api.investigation import get_snapshot, json_response
from scripts import rebuild_candidate as safe

router = APIRouter(
    prefix="/api/research/derivation", tags=["Conditional recorded-field sensitivity"]
)
DATA = Path(__file__).parent / "data/derivation"
ARTIFACT_SHA = "e5b77a66e1338988e75a1b5bd6edaecc2e689f8dca4845c29c4f825932cd5411"
DERIVATION_ID = "1470d0214e0db5a01d4d23781222eda56f503f089d81378e03bd9644c0b3d474"
Fingerprint = Annotated[str, Query(pattern="^[a-f0-9]{64}$")]


def encoded(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode()


@lru_cache(maxsize=1)
def artifact():
    try:
        with safe.directory(DATA) as fd:
            raw = safe.read_at(fd, "duval.json")
        if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA:
            raise ValueError("Aggregate file hash mismatch")
        value = json.loads(raw)
        if (
            value["schema_version"] != "next-seller-projection-v1"
            or value["derivation_id"] != DERIVATION_ID
            or hashlib.sha256(
                encoded({k: v for k, v in value.items() if k != "derivation_id"})
            ).hexdigest()
            != DERIVATION_ID
        ):
            raise ValueError("Unexpected aggregate schema or ID")
        return value
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(
            503, "Recorded-field sensitivity data is unavailable or inconsistent"
        ) from None


@router.get("/duval")
def duval(request: Request, release_id: Fingerprint, derivation_id: Fingerprint | None = None):
    source = artifact()
    snapshot = get_snapshot()
    if (
        release_id != snapshot.release_id
        or source["release_id"] != snapshot.release_id
        or (derivation_id is not None and derivation_id != DERIVATION_ID)
    ):
        raise HTTPException(409, "Data changed; reload before combining these results")
    if source["source_public_projection_sha256"] != snapshot.source_hashes["investigation"]:
        raise HTTPException(503, "Sensitivity does not match the main evidence release")
    return json_response(
        request, {**source, "schema_version": "derivation-api-v1", "verified_buyers": 0}
    )
