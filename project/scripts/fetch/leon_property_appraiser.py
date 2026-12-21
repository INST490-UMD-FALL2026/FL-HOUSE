#!/usr/bin/env python3
"""Downloads Leon County property files: the property appraiser's tax roll, sales, parcel shapefile
and file layouts, and the parcel attribute table from the Tallahassee-Leon County GIS map
service, which it pulls page by page into a CSV. Use --list to see the keys and --get to
download into a new run folder.
"""

from __future__ import annotations
import argparse
import csv
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import download, log_entry, new_run_dir, now_et, sha256_file

LCPA = "https://search.leonpa.gov/Downloads/"
LAYOUTS = "https://www.leonpa.gov/Portals/0/Documents/"
TLCGIS_NAL = "https://intervector.leoncountyfl.gov/intervector/rest/services/MapServices/TLC_OverlayParnal_D_WM/MapServer/0"
TLCGIS_PARCELS = "https://intervector.leoncountyfl.gov/intervector/rest/services/MapServices/TLC_OverlayParcel_D_WM/MapServer/0"
PAGE = 5000
CATALOG: dict[str, tuple[str, str, str]] = {
    "certified": (
        LCPA + "Certified_Data.csv",
        "Certified_Data.csv",
        "tax roll, one row per non-protected parcel; ~67 MB; no Content-Length",
    ),
    "saleshistory": (
        LCPA + "SalesHistory.csv",
        "SalesHistory.csv",
        "full deed/transfer history; ~57 MB",
    ),
    "salesdata": (
        LCPA + "SalesData.csv",
        "SalesData.csv",
        "last 2 years of sales with parcel attributes; ~9 MB",
    ),
    "shapefile": (
        LCPA + "ParcelShapeFiles.zip",
        "ParcelShapeFiles.zip",
        "Tax_Parcels polygons, no owner attributes; ~23 MB",
    ),
    "subdivisions": (
        LCPA + "Subdivisions.zip",
        "Subdivisions.zip",
        "subdivision list; not profiled",
    ),
    "buildingdata": (
        LCPA + "BuildingData.zip",
        "BuildingData.zip",
        "building/land/feature files; ~6.1 MB; not profiled",
    ),
    "sketch": (LCPA + "Sketch.zip", "Sketch.zip", "building sketch vectors; not profiled"),
    "cert_layout": (
        LAYOUTS + "Cert_Layout.xls",
        "Cert_Layout.xls",
        "official layout (stale; check fields before use); ~60 KB",
    ),
    "salesdata_layout": (
        LAYOUTS + "SalesData_Layout.xls",
        "SalesData_Layout.xls",
        "official layout; ~54 KB",
    ),
    "saleshistory_layout": (
        LAYOUTS + "SalesHistory_Layout.xls",
        "SalesHistory_Layout.xls",
        "official layout; ~46 KB",
    ),
    "tlcgis_meta": (
        TLCGIS_NAL + "?f=json",
        "tlcgis_layer0_meta.json",
        "TLCGIS Parcels - NAL layer metadata (fields, types, lengths); ~8 KB",
    ),
    "tlcgis_parcels_meta": (
        TLCGIS_PARCELS + "?f=json",
        "tlcgis_parcels_layer0_meta.json",
        "TLCGIS Parcels (geometry-only layer) metadata",
    ),
}
SPECIAL = {
    "tlcgis_parcels_nal": "TLCGIS Parcels - NAL attributes via paged REST query (no geometry) -> "
    "raw/tlcgis_parnal_attributes.csv + raw/tlcgis_pages/*.json; ~49 MB for "
    "all rows"
}


def rest_get(base: str, params: dict) -> dict:
    url = base + "/query?" + urllib.parse.urlencode(params)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=120) as response:
                data = json.load(response)
            if "error" in data:
                raise RuntimeError(data["error"])
            return data
        except Exception:
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))
    raise AssertionError("unreachable")


def probe() -> None:
    for key, (url, _, _) in CATALOG.items():
        if "?f=json" in url:
            continue
        request = urllib.request.Request(url, method="HEAD")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                print(
                    f"{key:20} {response.status} Last-Modified={response.headers.get('Last-Modified')} Content-Length={response.headers.get('Content-Length')}"
                )
        except Exception as error:
            print(f"{key:20} ERROR {error!r}")
    for name, base in (("tlcgis_parcels_nal", TLCGIS_NAL), ("tlcgis_parcels", TLCGIS_PARCELS)):
        try:
            count = rest_get(base, {"where": "1=1", "returnCountOnly": "true", "f": "json"})[
                "count"
            ]
            print(f"{name:20} returnCountOnly={count}")
        except Exception as error:
            print(f"{name:20} ERROR {error!r}")


def pull_tlcgis(run: Path, max_records: int | None) -> dict:
    raw = run / "raw"
    start_et = now_et()
    meta_path = raw / "tlcgis_layer0_meta.json"
    if not meta_path.exists():
        download(run, "tlcgis_meta", TLCGIS_NAL + "?f=json", meta_path.name)
    meta = json.loads(meta_path.read_text())
    fields = [f["name"] for f in meta["fields"] if f["type"] != "esriFieldTypeGeometry"]
    for required in ("SECURE",):
        if required not in fields:
            fields.append(required)
    count = rest_get(TLCGIS_NAL, {"where": "1=1", "returnCountOnly": "true", "f": "json"})["count"]
    extent = rest_get(
        TLCGIS_NAL,
        {
            "where": "1=1",
            "outStatistics": json.dumps(
                [
                    {
                        "statisticType": "min",
                        "onStatisticField": "OBJECTID_1",
                        "outStatisticFieldName": "lo",
                    },
                    {
                        "statisticType": "max",
                        "onStatisticField": "OBJECTID_1",
                        "outStatisticFieldName": "hi",
                    },
                ]
            ),
            "f": "json",
        },
    )["features"][0]["attributes"]
    lo, hi = (int(extent["lo"]), int(extent["hi"]))
    if max_records is not None:
        hi = min(hi, lo + max_records - 1)
    pages_dir = raw / "tlcgis_pages"
    pages_dir.mkdir(exist_ok=True)
    split_ranges: list[list[int]] = []
    query_example = None

    def fetch_range(a: int, b: int) -> list[dict]:
        nonlocal query_example
        params = {
            "where": f"OBJECTID_1 >= {a} AND OBJECTID_1 <= {b}",
            "outFields": ",".join(fields),
            "returnGeometry": "false",
            "f": "json",
        }
        query_example = query_example or TLCGIS_NAL + "/query?" + urllib.parse.urlencode(params)
        try:
            data = rest_get(TLCGIS_NAL, params)
            if data.get("exceededTransferLimit"):
                raise RuntimeError("transfer limit exceeded")
            feats = [feature["attributes"] for feature in data.get("features", [])]
        except RuntimeError:
            if a == b:
                raise
            mid = (a + b) // 2
            split_ranges.append([a, b])
            return fetch_range(a, mid) + fetch_range(mid + 1, b)
        (pages_dir / f"{a:07d}_{b:07d}.json").write_text(json.dumps(feats))
        return feats

    out = raw / "tlcgis_parnal_attributes.csv"
    rows = pages = 0
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(fields)
        a = lo
        while a <= hi:
            b = min(a + PAGE - 1, hi)
            feats = fetch_range(a, b)
            pages += 1
            for attrs in feats:
                writer.writerow(["" if attrs.get(k) is None else attrs.get(k) for k in fields])
            rows += len(feats)
            print(f"OBJECTID_1 {a}-{b}: {len(feats)} rows", flush=True)
            a = b + 1
    page_hashes = {p.name: sha256_file(p) for p in sorted(pages_dir.glob("*.json"))}
    entry = {
        "key": "tlcgis_parcels_nal",
        "url": TLCGIS_NAL + "/query",
        "query_example": query_example,
        "local_file": str(out.relative_to(run)),
        "retrieved_start_et": start_et,
        "retrieved_end_et": now_et(),
        "http_status": 200,
        "last_modified": None,
        "content_type": "application/json (pages); CSV written locally",
        "content_length_header": None,
        "returnCountOnly": count,
        "objectid_1_range_requested": [lo, hi],
        "pages": pages,
        "rows_written": rows,
        "ranges_split_after_error": split_ranges,
        "page_files_sha256": page_hashes,
        "bytes": out.stat().st_size,
        "sha256": sha256_file(out),
        "truncated": max_records is not None,
        "error": None,
    }
    log_entry(run, entry)
    return entry


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--list", action="store_true", help="print the catalog of keys and URLs")
    parser.add_argument(
        "--probe", action="store_true", help="with --list: HEAD each file and count TLCGIS rows"
    )
    parser.add_argument("--get", nargs="+", metavar="KEY", help="keys to download (see --list)")
    parser.add_argument(
        "--max-bytes", type=int, help="stop each file download after this many bytes (smoke tests)"
    )
    parser.add_argument(
        "--tlcgis-max-records",
        type=int,
        help="limit tlcgis_parcels_nal to the first N OBJECTID_1 values (smoke tests)",
    )
    parser.add_argument("--slug", default="leon-fetch", help="run folder slug (default leon-fetch)")
    parser.add_argument("--run-date", help="run folder date, default today (YYYY-MM-DD)")
    args = parser.parse_args()
    if args.list or not args.get:
        for key, (url, _, note) in CATALOG.items():
            print(f"{key:20} {url}\n{'':20} {note}")
        for key, note in SPECIAL.items():
            print(f"{key:20} {TLCGIS_NAL}/query\n{'':20} {note}")
        if args.probe:
            probe()
        if not args.get:
            return
    unknown = [k for k in args.get if k not in CATALOG and k not in SPECIAL]
    if unknown:
        sys.exit(f"unknown key(s): {unknown}; see --list")
    run = new_run_dir(args.slug, args.run_date)
    print(f"run folder: {run}")
    for key in args.get:
        if key == "tlcgis_parcels_nal":
            entry = pull_tlcgis(run, args.tlcgis_max_records)
        else:
            url, filename, _ = CATALOG[key]
            try:
                entry = download(run, key, url, filename, max_bytes=args.max_bytes)
            except Exception as error:
                print(f"{key}: ERROR {error!r} (logged)")
                continue
        print(
            json.dumps(
                {
                    k: entry.get(k)
                    for k in (
                        "key",
                        "http_status",
                        "last_modified",
                        "bytes",
                        "sha256",
                        "truncated",
                        "rows_written",
                    )
                }
            )
        )


if __name__ == "__main__":
    main()
