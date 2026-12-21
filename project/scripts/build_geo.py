"""Turns the Census TIGER 2024 tract shapefile into a simplified map of the Duval and Leon tracts,
data/build/tracts.geo.json, with each tract's ID, name and center point. It needs the pyshp and
shapely packages (see RUNBOOK step 3).
"""

from __future__ import annotations
import json
import sys
import tempfile
import zipfile
from pathlib import Path
import shapefile
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from config import sources

OUT = ROOT / "data" / "build" / "tracts.geo.json"


def tiger_base() -> Path:
    resolved = sources.resolve_local(sources.get("tiger-tracts"))
    if resolved.suffix == ".zip":
        tmp = Path(tempfile.mkdtemp(prefix="tiger-"))
        with zipfile.ZipFile(resolved) as archive:
            archive.extractall(tmp)
        shp = next(tmp.glob("*.shp"))
        return shp.with_suffix("")
    return resolved


COUNTY_PREFIXES = ("12031", "12073")
SIMPLIFY_TOLERANCE = 0.0006
MIN_RING_AREA = 1e-06


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    reader = shapefile.Reader(str(tiger_base()))
    fields = [f[0] for f in reader.fields[1:]]
    gi = fields.index("GEOID")
    ni = fields.index("NAMELSAD") if "NAMELSAD" in fields else None
    features = []
    minx = miny = 1000000000.0
    maxx = maxy = -1000000000.0
    for sr in reader.iterShapeRecords():
        geoid = sr.record[gi]
        if not geoid.startswith(COUNTY_PREFIXES):
            continue
        geom = shape(sr.shape.__geo_interface__).simplify(
            SIMPLIFY_TOLERANCE, preserve_topology=True
        )
        if geom.is_empty:
            continue
        polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
        rings = []
        for poly in polys:
            if poly.area < MIN_RING_AREA:
                continue
            ring = [(round(x, 5), round(y, 5)) for x, y in poly.exterior.coords]
            if len(ring) >= 4:
                rings.append(ring)
        if not rings:
            continue
        centroid = geom.centroid
        minx, miny = (min(minx, geom.bounds[0]), min(miny, geom.bounds[1]))
        maxx, maxy = (max(maxx, geom.bounds[2]), max(maxy, geom.bounds[3]))
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "geoid": geoid,
                    "name": sr.record[ni] if ni is not None else geoid,
                    "cx": round(centroid.x, 5),
                    "cy": round(centroid.y, 5),
                },
                "geometry": {"type": "Polygon", "coordinates": rings},
            }
        )
    payload = {
        "type": "FeatureCollection",
        "bbox": [round(minx, 4), round(miny, 4), round(maxx, 4), round(maxy, 4)],
        "features": features,
    }
    text = json.dumps(payload, separators=(",", ":"))
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT} — {len(features)} tracts, {len(text) / 1000000.0:.2f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
