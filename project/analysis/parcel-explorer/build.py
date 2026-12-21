"""Builds parcels.sqlite for the parcel explorer: one row for each housing parcel owned by a named
organization (about 39,600), with its owner group, tract, use code, units, evidence tier, and
registry match status. Parcels on county protected-records lists are left out, and --with-
geometry also adds parcel outlines from the county GIS files.
"""

from collections import Counter, defaultdict
from pathlib import Path
import argparse, gzip, hashlib, math, importlib.util, json, os, sqlite3, struct, sys, zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts import rebuild_candidate as safe

MAIN_SHA = "a7def252d076be621ed0b505bbb0a6863afb33b01fd7c943298eaac51bcc8786"
MAIN_RELEASE = "6c04e843eadadca0b9d8fb9ffb91d57d4cc6e2271602dcbc1ed0057d2e03f123"
PRIVACY_SHA = "73cfb8db4be8ac9b80770f3f8522da3c1212d45fe9299076497dbe55dc008422"
NEIGHBORHOOD_SHA = "473392f780c9ce152906002d625a86a9ec3b7ff2357cf5b1ee53ff9bccd04f32"
GIS = {
    "duval": (
        "project/data/raw/duval-county-2026-09/duval-gis-2026-09.zip",
        "a7991a759d3b43c70aec32f1d90d0465346c7fecfc73f9ce802236db12d60071",
        "GIS Sep 2026/Parcels",
        "STRAP",
    ),
    "leon": (
        "project/data/raw/leon-county-2026-09-28/ParcelShapeFiles.zip",
        "f592b792973c76444a828d24a21c3845a52cfeb62547eab5aaadb26076838d99",
        "FPS/gis/production/Data/Tax_Parcels",
        "ID",
    ),
}
COLUMNS = (
    "county",
    "parcel_id",
    "group_id",
    "tract_geoid",
    "use_code",
    "units",
    "tier",
    "match_status",
    "geometry_status",
)


def encoded(x):
    return json.dumps(
        x, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(1048576), b""):
            h.update(b)
    return h.hexdigest()


def privacy():
    f = ROOT / "analysis/investigation-privacy/build.py"
    if sha(f) != PRIVACY_SHA:
        raise ValueError("Privacy step code does not match its recorded hash")
    spec = importlib.util.spec_from_file_location("parcel_privacy", f)
    p = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(p)
    return p


def geometry_keys(path, member, field, normalize):
    with zipfile.ZipFile(path) as z:
        raw = z.read(member + ".dbf")
        n = struct.unpack_from("<I", raw, 4)[0]
        hl, rl = struct.unpack_from("<HH", raw, 8)
        offset = 1
        target = None
        for pos in range(32, hl - 1, 32):
            if raw[pos] == 13:
                break
            name = raw[pos : pos + 11].split(b"\x00")[0].decode()
            size = raw[pos + 16]
            if name == field:
                target = (offset, size)
            offset += size
        if target is None:
            raise ValueError("Geometry ID field missing")
        o, l = target
        out = Counter()
        for i in range(n):
            r = raw[hl + i * rl : hl + (i + 1) * rl]
            if len(r) != rl or r[0] == 42:
                raise ValueError("Incomplete/deleted geometry record")
            out[normalize(r[o : o + l].decode("utf-8").strip())] += 1
        return out


def project(records, masks, atlas, geometry, reviewed):
    parcels = {}
    states = defaultdict(set)
    seen = set()
    for r in records:
        kind = r.get("kind")
        if kind == "candidate":
            continue
        if kind not in {"parcel", "link"}:
            raise ValueError("Unknown capture row kind")
        c = r["county"]
        key = (c, normalize(c, r["parcel_id"]))
        if kind == "link":
            if key[1] not in masks[c]:
                states[key].add(r["match_status"])
            continue
        if key in seen:
            raise ValueError("Duplicate parcel key")
        seen.add(key)
        if r["housing_membership"] != "yes" or key[1] in masks[c] or (not r.get("public_name")):
            continue
        if atlas.public_name(r["public_name"], r["owner_type"]) != r["public_name"]:
            raise ValueError("Disallowed public name")
        if r["tier"] not in ("A", "B", "C", "D"):
            raise ValueError("Invalid evidence tier")
        if r["units"] is not None and (type(r["units"]) is not int or r["units"] < 0):
            raise ValueError("Invalid unit count")
        if geometry[c].get(key[1], 0) > 1:
            raise ValueError("Public parcel geometry key is not unique")
        gid = atlas.stable_id("name", "names-v1", r["owner_type"], r["public_name"])
        geo = (
            "reviewed"
            if key in reviewed
            else "unreviewed"
            if key[1] in geometry[c]
            else "unavailable"
        )
        parcels[key] = (c, key[1], gid, r["tract_geoid"], r["use_code"], r["units"], r["tier"], geo)
    result = []
    for key, row in sorted(parcels.items()):
        observed = states[key]
        if not observed.issubset({"unique", "ambiguous", "none"}):
            raise ValueError("Unknown registry state")
        state = (
            next(iter(observed))
            if len(observed) == 1
            else "not_observed"
            if not observed
            else "conflicting"
        )
        result.append((*row[:7], state, row[7]))
    return result


def normalize(county, value):
    if county not in ("duval", "leon") or not isinstance(value, str) or (not value.strip()):
        raise ValueError("Invalid county/parcel key")
    text = value.strip().upper()
    return text.replace(" ", "") if county == "duval" else text


def reconcile(rows, data):
    expected = Counter()
    expected_units = Counter()
    actual = Counter()
    actual_units = Counter()
    for h in data["holdings"]:
        k = (h["county"], h["group_id"], h["tract_geoid"])
        expected[k] += h["counts"]["housing_parcels"]
        expected_units[k] += h["counts"]["housing_units_known_sum"]
    for r in rows:
        k = (r[0], r[2], r[3])
        actual[k] += 1
        actual_units[k] += r[5] or 0
    if actual != expected or actual_units != expected_units:
        raise ValueError("Public group or tract counts or units differ from the main data release")
    if len(rows) != data["coverage"]["public_named_housing_parcels"]:
        raise ValueError("Public population differs")


def checked_geometry(rows, data):
    import io
    import shapefile
    import pyproj
    import shapely
    from shapely.geometry import shape, mapping
    from shapely.ops import transform

    pyproj.network.set_network_enabled(False)
    eligible = {(r[0], r[1]): r for r in rows}
    features = {}
    reports = {}
    prior = json.loads((ROOT / "api/data/leon-12073002008-parcels.geojson").read_text())
    prior_geoms = {
        normalize("leon", f["properties"]["parcel_id"]): shape(f["geometry"])
        for f in prior["features"]
    }
    tracts = {f["properties"]["geoid"]: shape(f["geometry"]) for f in data["geo"]["features"]}
    all_differences = []

    def rings(g):
        if g.geom_type == "Polygon":
            return 1 + len(g.interiors)
        return sum(rings(p) for p in g.geoms)

    def rounded(value):
        if isinstance(value, (tuple, list)):
            return [rounded(x) for x in value]
        if isinstance(value, float):
            return round(value, 7)
        return value

    for county, (path, digest, member, field) in GIS.items():
        seen = set()
        counts = Counter()
        maximum_roundtrip = 0.0
        maximum_prior_difference = 0.0
        max_bytes = 0
        max_points = 0
        with zipfile.ZipFile(ROOT.parent / path) as z:
            prj = z.read(member + ".prj")
            crs = pyproj.CRS.from_wkt(prj.decode("utf-8"))
            if (
                not crs.is_projected
                or len(crs.axis_info) < 2
                or any(
                    abs(a.unit_conversion_factor - 1200 / 3937) > 1e-12 for a in crs.axis_info[:2]
                )
            ):
                raise ValueError("Unexpected source CRS units")
            transformer = pyproj.Transformer.from_crs(
                crs, 4326, always_xy=True, allow_ballpark=False
            )
            with (
                z.open(member + ".shp") as shp,
                z.open(member + ".shx") as shx,
                z.open(member + ".dbf") as dbf,
            ):
                reader = shapefile.Reader(shp=shp, shx=shx, dbf=dbf)
                for sr in reader.iterShapeRecords(fields=[field]):
                    counts["source_shapes"] += 1
                    key = (county, normalize(county, str(sr.record[field])))
                    if key not in eligible:
                        continue
                    if key in seen:
                        raise ValueError("Duplicate eligible geometry identity")
                    seen.add(key)
                    counts["eligible_key_matches"] += 1
                    if sr.shape.shapeType not in {5, 15}:
                        counts["unsupported_or_null_shape"] += 1
                        continue
                    geometry = shapely.force_2d(shape(sr.shape.__geo_interface__))
                    if (
                        geometry.geom_type not in {"Polygon", "MultiPolygon"}
                        or geometry.is_empty
                        or (not math.isfinite(geometry.area))
                        or (geometry.area <= 0)
                    ):
                        counts["empty_or_nonpolygon_source"] += 1
                        continue
                    if not geometry.is_valid:
                        counts["invalid_source_topology"] += 1
                        continue
                    if rings(geometry) != len(sr.shape.parts):
                        raise ValueError("Source polygon rings were lost or added")
                    points = shapely.get_coordinates(geometry)
                    n = len(points)
                    max_points = max(max_points, n)
                    if not all(math.isfinite(float(v)) for pair in points for v in pair):
                        counts["nonfinite_source_coordinates"] += 1
                        continue
                    x, y = transformer.transform(points[:, 0], points[:, 1], errcheck=True)
                    px, py = transformer.transform(x, y, direction="INVERSE", errcheck=True)
                    error = max(
                        float(abs(px - points[:, 0]).max()), float(abs(py - points[:, 1]).max())
                    )
                    maximum_roundtrip = max(maximum_roundtrip, error)
                    if error > 0.01:
                        raise ValueError("CRS numerical roundtrip exceeded .01 source feet")
                    world = transform(transformer.transform, geometry)
                    west, south, east, north = world.bounds
                    if not (-86 <= west <= east <= -79 and 29 <= south <= north <= 32):
                        counts["outside_regional_sanity_bounds"] += 1
                        continue
                    if (
                        world.is_empty
                        or not world.is_valid
                        or world.geom_type not in {"Polygon", "MultiPolygon"}
                    ):
                        counts["invalid_transformed_topology"] += 1
                        continue
                    if rings(world) != rings(geometry):
                        raise ValueError("Converted polygon rings were lost or added")
                    raw_geo = mapping(world)
                    trial = {
                        "type": raw_geo["type"],
                        "coordinates": rounded(raw_geo["coordinates"]),
                    }
                    published = shape(trial)
                    if (
                        not published.is_valid
                        or published.is_empty
                        or published.area <= 0
                        or (abs(published.area / world.area - 1) > 0.001)
                    ):
                        trial = raw_geo
                        published = world
                        counts["full_precision_fallback"] += 1
                    if rings(published) != rings(geometry):
                        raise ValueError("Published polygon rings were lost or added")
                    tract = tracts.get(eligible[key][3])
                    if tract is None:
                        counts["assigned_tract_geometry_unavailable"] += 1
                    elif not published.intersects(tract):
                        counts["assigned_tract_no_intersection"] += 1
                    else:
                        counts["assigned_tract_intersection"] += 1
                    if county == "leon" and key[1] in prior_geoms:
                        diff = published.hausdorff_distance(prior_geoms[key[1]])
                        maximum_prior_difference = max(maximum_prior_difference, diff)
                        all_differences.append(diff)
                        counts["existing_reviewed_slice_compared"] += 1
                    raw = encoded(trial).decode()
                    max_bytes = max(max_bytes, len(raw.encode()))
                    features[key] = {"bounds": list(published.bounds), "geometry": raw}
                    counts["accepted_polygons"] += 1
                    counts["preserved_rings"] += rings(geometry)
                    counts["preserved_vertices"] += n
            operation = transformer.get_last_used_operation()
            reports[county] = {
                "counts": dict(counts),
                "eligible_public_parcels": sum(r[0] == county for r in rows),
                "source_crs_authority": crs.to_authority(),
                "source_crs_wkt_sha256": hashlib.sha256(prj).hexdigest(),
                "source_unit": "US survey foot",
                "response_crs": "WGS84 longitude/latitude",
                "axis_order": "always_xy",
                "network_enabled": False,
                "coordinate_operation": operation.description,
                "operation_declared_accuracy_m": operation.accuracy,
                "maximum_numerical_roundtrip_source_feet": maximum_roundtrip,
                "maximum_existing_slice_hausdorff_degrees": maximum_prior_difference,
                "maximum_geometry_bytes": max_bytes,
                "maximum_source_vertices": max_points,
                "validation": "Shapes are not repaired or made up. Source, converted and rounded "
                "shapes were checked, and all original rings and parts are kept. A "
                "parcel that does not touch its simplified tract shape is reported, "
                "not quietly dropped.",
            }
    if len(all_differences) != 93:
        raise ValueError("Parcel set differs from the existing neighborhood geometry")
    if max(all_differences) > 1e-05:
        raise ValueError("New geometry differs materially from the existing neighborhood geometry")
    rows = [
        (
            *r[:8],
            "reviewed"
            if (r[0], r[1]) in features
            else r[8]
            if r[8] != "reviewed"
            else "unreviewed",
        )
        for r in rows
    ]
    report = {
        "status": "automated_source_geometry_checked",
        "packages": {
            "pyshp": shapefile.__version__,
            "pyproj": pyproj.__version__,
            "shapely": shapely.__version__,
            "proj": pyproj.proj_version_str,
            "geos": shapely.geos_version_string,
        },
        "counties": reports,
        "prior_reviewed_comparison": {
            "features": 93,
            "maximum_hausdorff_degrees": max(all_differences),
            "tolerance_degrees": 1e-05,
        },
        "precision": "Usually seven decimal degrees, with unrounded full precision kept when "
        "rounding would invalidate topology or change area by more than 0.1%. This is "
        "numeric representation, not surveyed positional accuracy.",
        "limitations": [
            "Automated shape and coordinate-system (CRS) checks do not confirm that parcel "
            "boundaries are accurate or current.",
            "September county boundaries and January assessment attributes have different "
            "vintages.",
            "Geometry is parcel land extent, not a building footprint/height or tenant location.",
            "Spatial filtering uses intersection of published geometry bounds, not exact polygon "
            "intersection; records without checked geometry are excluded only when that filter is "
            "requested.",
        ],
    }
    return (rows, features, report)


def write_projection(destination, rows, metadata, features=None):
    destination = Path(destination).absolute()
    if destination == ROOT or ROOT in destination.parents:
        raise ValueError("Output directory must be outside the project")
    with safe.directory(destination.parent) as parent:
        os.mkdir(destination.name, 448, dir_fd=parent)
        fd = os.open(destination.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            conn = sqlite3.connect(f"/proc/self/fd/{fd}/parcels.sqlite")
            try:
                conn.executescript(
                    "PRAGMA journal_mode=DELETE;\n    CREATE TABLE public_parcel(county TEXT NOT "
                    "NULL,parcel_id TEXT NOT NULL,group_id TEXT NOT NULL,tract_geoid TEXT,use_code "
                    "TEXT NOT NULL,units INTEGER CHECK(units IS NULL OR units>=0),tier TEXT NOT "
                    "NULL,match_status TEXT NOT NULL,geometry_status TEXT NOT NULL,PRIMARY "
                    "KEY(county,parcel_id)) WITHOUT ROWID;\n    CREATE INDEX parcel_group ON "
                    "public_parcel(group_id,county,parcel_id);\n    CREATE INDEX parcel_scope ON "
                    "public_parcel(county,tract_geoid,tier,use_code,parcel_id);\n    CREATE INDEX "
                    "parcel_match ON public_parcel(county,match_status,parcel_id);"
                )
                conn.executemany("INSERT INTO public_parcel VALUES(?,?,?,?,?,?,?,?,?)", rows)
                if features is not None:
                    conn.executescript(
                        "CREATE TABLE parcel_geometry(county TEXT NOT NULL,parcel_id TEXT NOT "
                        "NULL,min_lon REAL NOT NULL,min_lat REAL NOT NULL,max_lon REAL NOT "
                        "NULL,max_lat REAL NOT NULL,geometry TEXT NOT NULL,PRIMARY "
                        "KEY(county,parcel_id)) WITHOUT ROWID;CREATE INDEX parcel_geometry_bounds "
                        "ON parcel_geometry(county,min_lon,max_lon,min_lat,max_lat);"
                    )
                    allowed = {(r[0], r[1]) for r in rows if r[8] == "reviewed"}
                    if set(features) != allowed:
                        raise ValueError("Geometry rows and parcel geometry states differ")
                    conn.executemany(
                        "INSERT INTO parcel_geometry VALUES(?,?,?,?,?,?,?)",
                        [
                            (*key, *f["bounds"], f["geometry"])
                            for key, f in sorted(features.items())
                        ],
                    )
                conn.commit()
                conn.execute("VACUUM")
                if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("Database integrity failed")
            finally:
                conn.close()
            raw = safe.read_at(fd, "parcels.sqlite")
            dbsha = hashlib.sha256(raw).hexdigest()
            required = {
                "counties",
                "source_hashes",
                "protection",
                "dates",
                "limitations",
                "columns",
            }
            if (
                not required <= set(metadata)
                or set(metadata) - required - {"geometry"}
                or tuple(metadata["columns"]) != COLUMNS
            ):
                raise ValueError("Invalid projection metadata schema")
            body = {
                **metadata,
                "schema_version": "public-parcels-v1",
                "release_id": MAIN_RELEASE,
                "scope_kind": "public_named_housing_only",
                "database_file": "parcels.sqlite",
                "database_sha256": dbsha,
            }
            body["parcel_release_id"] = hashlib.sha256(encoded(body)).hexdigest()
            safe.write_at(fd, "manifest.json", encoded(body) + b"\n")
            os.chmod("parcels.sqlite", 256, dir_fd=fd)
            os.chmod("manifest.json", 256, dir_fd=fd)
        finally:
            os.close(fd)
    return body


def build(destination, *, with_geometry=False, main_projection=None):
    destination = Path(destination).absolute()
    if destination.exists():
        raise FileExistsError("Output directory must be new")
    builder_sha = sha(Path(__file__))
    main_projection = Path(main_projection or ROOT / "app/data/investigation.json").absolute()
    with safe.directory(main_projection.parent) as parent:
        main_raw = safe.read_at(parent, main_projection.name)
    if hashlib.sha256(main_raw).hexdigest() != MAIN_SHA:
        raise ValueError("Main data file is not the expected release")
    p = privacy()
    atlas = p.atlas_module()
    pins = {ROOT.parent / k: v for k, v in p.PINS.items()}
    data = atlas.unpack(json.loads(main_raw))
    atlas.validate(data)
    if (
        data["schema_version"] != "investigation-v1"
        or data["meta"]["capture_snapshot_sha256"]
        != p.PINS["project/analysis/investigation-atlas/snapshot.jsonl.gz"]
        or data["meta"]["privacy_projection"]["version"] != "retained-protection-union-v1"
        or (data["coverage"]["public_named_housing_parcels"] != 39596)
    ):
        raise ValueError("Main data file schema or eligibility rules changed")
    pins[main_projection] = MAIN_SHA
    pins[ROOT / "api/data/leon-12073002008-parcels.geojson"] = NEIGHBORHOOD_SHA
    for c, (path, digest, member, field) in GIS.items():
        pins[ROOT.parent / path] = digest
    for f, h in pins.items():
        if sha(f) != h:
            raise ValueError("Input file does not match its recorded hash")
    masks = p.load_masks()
    geometry = {
        c: geometry_keys(ROOT.parent / path, member, field, lambda x, c=c: normalize(c, x))
        for c, (path, _, member, field) in GIS.items()
    }
    neighborhood = json.loads((ROOT / "api/data/leon-12073002008-parcels.geojson").read_text())
    reviewed = {
        (
            f["properties"]["county"],
            normalize(f["properties"]["county"], f["properties"]["parcel_id"]),
        )
        for f in neighborhood["features"]
    }
    with gzip.open(ROOT / "analysis/investigation-atlas/snapshot.jsonl.gz", "rt") as source:
        rows = project((json.loads(line) for line in source), masks, atlas, geometry, reviewed)
    reconcile(rows, data)
    features = None
    geometry_report = None
    if with_geometry:
        rows, features, geometry_report = checked_geometry(rows, data)
    counts = {
        c: {
            "public_parcels": sum(r[0] == c for r in rows),
            "known_units": sum(r[5] or 0 for r in rows if r[0] == c),
            "geometry": dict(Counter(r[8] for r in rows if r[0] == c)),
            "all_housing_parcels": next(
                x["counts"]["housing_parcels"] for x in data["counties"] if x["county"] == c
            ),
        }
        for c in ("duval", "leon")
    }
    if (
        len(rows) != 39596
        or sum(r[8] == "unavailable" for r in rows) != 34
        or (not with_geometry and sum(r[8] == "reviewed" for r in rows) != 93)
    ):
        raise ValueError("Unexpected parcel or geometry counts")
    for f, h in pins.items():
        if sha(f) != h:
            raise ValueError("Retained input changed during build")
    with safe.directory(main_projection.parent) as parent:
        if safe.read_at(parent, main_projection.name) != main_raw:
            raise ValueError("Main data file changed during build")
    if sha(Path(__file__)) != builder_sha:
        raise ValueError("Parcel builder source changed during build")
    metadata = {
        "counties": counts,
        "source_hashes": {
            "capture": p.PINS["project/analysis/investigation-atlas/snapshot.jsonl.gz"],
            "main_payload": MAIN_SHA,
            "privacy_transform": PRIVACY_SHA,
            "parcel_transform": builder_sha,
            "neighborhood_geometry": NEIGHBORHOOD_SHA,
            "gis": {c: v[1] for c, v in GIS.items()},
            "rules": {k.split("/")[-1]: v for k, v in p.PINS.items() if "/normalize/" in k},
        },
        "protection": data["meta"]["privacy_projection"],
        "dates": {
            "assessment_as_of": "2026-01-01",
            "registry_as_of": "2026-07-10",
            "duval_geometry_label": "2026-09",
            "leon_geometry_source": "2026-09-25",
        },
        "limitations": [
            "Only currently allowed public organization-name housing records; not all housing, all "
            "owners or legal portfolios.",
            "Tiers and name or registry categories describe the type of evidence; they are "
            "unconfirmed and are not accuracy scores.",
            "Without the geometry option, parcels are listed by key only; no new polygon is "
            "served.",
            "Units are reported property units, not occupied households.",
            "The combined county privacy lists are dated; they do not confirm current privacy "
            "status.",
        ],
        "columns": list(COLUMNS),
    }
    if with_geometry:
        metadata["geometry"] = geometry_report
        metadata["limitations"] = [
            x for x in metadata["limitations"] if "no new polygon is served" not in x
        ] + geometry_report["limitations"]
    return write_projection(destination, rows, metadata, features)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--destination", type=Path, required=True)
    ap.add_argument("--with-geometry", action="store_true")
    ap.add_argument(
        "--main-projection",
        type=Path,
        help="Main data file to use instead of app/data/investigation.json; it must still match "
        "the expected hash",
    )
    args = ap.parse_args()
    m = build(
        args.destination, with_geometry=args.with_geometry, main_projection=args.main_projection
    )
    print(
        json.dumps(
            {
                "parcel_release_id": m["parcel_release_id"],
                "database_sha256": m["database_sha256"],
                "counties": m["counties"],
            },
            indent=2,
        )
    )
