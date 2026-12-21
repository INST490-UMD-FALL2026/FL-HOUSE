"""API route that returns the parcel outlines for the one Leon County census tract (12073002008)
with a detailed parcel map, after checking them against the owner group counts.
"""

from collections import defaultdict
from functools import lru_cache
import hashlib
import json
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request
from .investigation import get_snapshot, json_response

router = APIRouter(prefix="/api/investigation/neighborhood", tags=["Investigation"])
TRACT = "12073002008"
RELEASE = "63c9321af154d849b227634727cf1304d4d5ce5dff63296b6619894bc7adc945"
GEOMETRY_SHA = "473392f780c9ce152906002d625a86a9ec3b7ff2357cf5b1ee53ff9bccd04f32"
GEOMETRY_PATH = Path(__file__).parent / "data/leon-12073002008-parcels.geojson"
ALLOWED = {
    "county",
    "county_fips",
    "parcel_id",
    "source_fid_zero_based",
    "tract_geoid_assigned",
    "group_id",
    "use_code",
    "units",
    "geometry_source_date",
    "record_as_of_date",
    "inside_selected_tract_area_fraction",
}


def build_neighborhood(raw, snapshot):
    if snapshot.release_id != RELEASE:
        raise ValueError("Neighborhood geometry does not match this release")
    if hashlib.sha256(raw).hexdigest() != GEOMETRY_SHA:
        raise ValueError("Neighborhood geometry hash mismatch")
    geo = json.loads(raw)
    features = geo["features"]
    if geo["type"] != "FeatureCollection" or len(features) != 93:
        raise ValueError("Unexpected neighborhood feature population")
    parcel_ids, feature_ids, groups = (
        set(),
        set(),
        defaultdict(lambda: {"parcels": 0, "known_units": 0}),
    )
    for feature in features:
        p = feature["properties"]
        if set(p) != ALLOWED or p["county"] != "leon" or p["tract_geoid_assigned"] != TRACT:
            raise ValueError("Unexpected feature properties or geography")
        if p["group_id"] not in snapshot.groups:
            raise ValueError("Parcel is not in the public named-owner list")
        if p["parcel_id"] in parcel_ids or feature["id"] in feature_ids:
            raise ValueError("Duplicate neighborhood parcel or feature ID")
        parcel_ids.add(p["parcel_id"])
        feature_ids.add(feature["id"])
        groups[p["group_id"]]["parcels"] += 1
        groups[p["group_id"]]["known_units"] += p["units"]
    expected = defaultdict(lambda: {"parcels": 0, "known_units": 0})
    for cell in snapshot.cells:
        if cell["county"] == "leon" and cell["tract_geoid"] == TRACT:
            expected[cell["group_id"]]["parcels"] += cell["counts"]["housing_parcels"]
            expected[cell["group_id"]]["known_units"] += cell["counts"]["housing_units_known_sum"]
    if dict(groups) != dict(expected):
        raise ValueError("Parcel geometry and public group counts differ")
    housing = snapshot.tracts[TRACT]["counts"]["housing_parcels"]
    return {
        "schema_version": "neighborhood-public-parcels-v1",
        "release_id": RELEASE,
        "tract_geoid": TRACT,
        "county": "leon",
        "geometry_source_date": "2026-09-25",
        "record_as_of_date": "2026-01-01",
        "protection_checked_at": "2026-11-12T04:43:05Z",
        "counts": {
            "housing_parcels": housing,
            "displayed_parcels": len(features),
            "not_displayed_parcels": housing - len(features),
            "public_groups": len(groups),
            "known_units": sum(v["known_units"] for v in groups.values()),
        },
        "geo": geo,
        "groups": sorted(
            [
                {"id": gid, "name": snapshot.groups[gid]["name"], **counts}
                for gid, counts in groups.items()
            ],
            key=lambda g: (-g["parcels"], g["name"], g["id"]),
        ),
        "provenance": {
            "geometry_sha256": GEOMETRY_SHA,
            "protection_evidence": {
                "current_response_sha256": "524529336e34d351b09e0bad257698ec7d43f2d5dfc92760726f45d185b5e89f",
                "historical_response_sha256": "b28bb26bf1185f46032d9aa31206ba18ea8a551a480f479c9f25077705a61a7e",
                "current_id_count": 1729,
                "historical_id_count": 1726,
                "excluded_union_id_count": 1739,
                "excluded_union_id_set_sha256": "3c86bc5582a75e45963d52af066798bb2554fa5f0d2c0d5604a40b6a55ff150d",
                "union_hash_encoding": "UTF-8 JSON sorted exact ID strings; ensure_ascii=true; "
                "separators comma/colon, no trailing newline",
            },
            "protection_policy": "Excludes parcels on either the current or the historical "
            "protected-record list; none fall in this tract",
            "source_crs": "EPSG:2883 (US survey feet)",
            "response_crs": "WGS84 longitude/latitude",
        },
        "limitations": [
            "Parcel outlines are not building footprints or measured heights.",
            "Recorded-name groups do not show corporate control or rental use.",
            "Recorded units are not occupied households or tenants.",
            "Only housing parcels with public organization owner names are shown; a parcel missing "
            "from the map may still be housing.",
            "Source dates differ. Current protected-record status was checked separately; this "
            "does not show current ownership.",
            "Tract survey estimates do not describe any individual parcel.",
        ],
    }


@lru_cache(maxsize=1)
def neighborhood_snapshot():
    try:
        return build_neighborhood(GEOMETRY_PATH.read_bytes(), get_snapshot())
    except (ValueError, KeyError, TypeError, OSError):
        raise HTTPException(503, "Neighborhood data is unavailable or inconsistent") from None


@router.get("/{tract_geoid}")
def neighborhood(tract_geoid: str, request: Request, release_id: str):
    if tract_geoid != TRACT:
        raise HTTPException(404, "No parcel geometry for this tract")
    if release_id != RELEASE or get_snapshot().release_id != RELEASE:
        raise HTTPException(409, "Neighborhood release mismatch; reload the workspace")
    return json_response(request, neighborhood_snapshot())
