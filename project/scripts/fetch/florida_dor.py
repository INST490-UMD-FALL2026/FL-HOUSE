#!/usr/bin/env python3
"""Lists and downloads Florida Department of Revenue property files from its data portal: the NAL,
SDF and NAP tax roll files, parcel map files and user guides, filtered by year and county.
Downloads go into a new run folder.
"""

from __future__ import annotations
import argparse
import json
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import download, http_get, log_entry, new_run_dir, now_et, sha256_file

SITE = "https://floridarevenue.com"
ROOT = "/property/dataportal/Documents/PTO Data Portal/"
API = SITE + "/property/dataportal/_api/web/GetFolderByServerRelativeUrl('{}')/{}"
ACCEPT = {"Accept": "application/json;odata=verbose"}
COUNTY_NO = {"duval": "26", "leon": "47"}


def folder_for(kind: str, year: str) -> str:
    kind = kind.upper()
    digits = re.match("(\\d{4})", year)
    if not digits:
        sys.exit("--year must start with a 4-digit year, e.g. 2026P, 2026F, 2025")
    yyyy = digits.group(1)
    if kind in ("NAL", "SDF", "NAP"):
        suffix = year[4:].upper() or "P"
        return f"Tax Roll Data Files/{kind}/{yyyy}{suffix}"
    if kind in ("PAR", "PIN"):
        return f"Map Data/{yyyy}F/{yyyy}F {kind}" if int(yyyy) >= 2024 else f"Map Data/{yyyy}F"
    if kind == "DOCS":
        return f"User Guides/{yyyy} Users guide and quick reference"
    if kind == "MAPROOT":
        return "Map Data"
    sys.exit(f"unknown --kind {kind}")


def list_folder(sub: str, what: str = "Files") -> list[dict]:
    url = API.format(urllib.parse.quote(ROOT + sub), what)
    data = json.loads(http_get(url, headers=ACCEPT, timeout=60))
    return data["d"]["results"]


def matches(name: str, county: str | None) -> bool:
    if not county:
        return True
    low = name.lower()
    c = county.lower()
    number = COUNTY_NO.get(c)
    return low.startswith(c) or (number is not None and re.match(f"{number}\\b", low) is not None)


def file_url(server_relative_url: str) -> str:
    return SITE + urllib.parse.quote(server_relative_url, safe="/")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="list matching files (name, bytes, TimeLastModified, URL)",
    )
    parser.add_argument("--get", action="store_true", help="download every matching file")
    parser.add_argument(
        "--year",
        default="2026P",
        help="roll year: 2026P / 2026F for NAL/SDF/NAP; 2026 for PAR/PIN/DOCS",
    )
    parser.add_argument(
        "--kind", default="NAL", help="NAL | SDF | NAP | PAR | PIN | DOCS | MAPROOT"
    )
    parser.add_argument(
        "--county", help="county name (Duval, Leon, ...); omit for all files in the folder"
    )
    parser.add_argument(
        "--all", action="store_true", help="with --get: allow more than 3 matching files"
    )
    parser.add_argument(
        "--max-bytes", type=int, help="stop each download after this many bytes (smoke tests)"
    )
    parser.add_argument(
        "--save",
        action="store_true",
        help="with --list: write the listing into a new run's results/",
    )
    parser.add_argument("--slug", default="dor-fetch", help="run folder slug (default dor-fetch)")
    parser.add_argument("--run-date", help="run folder date, default today (YYYY-MM-DD)")
    args = parser.parse_args()
    if not (args.list or args.get):
        parser.print_help()
        return
    sub = folder_for(args.kind, args.year)
    queried = now_et()
    if args.kind.upper() == "MAPROOT":
        folders = sorted(f["Name"] for f in list_folder(sub, "Folders"))
        print(json.dumps({"folder": sub, "queried_et": queried, "subfolders": folders}, indent=1))
        return
    files = [f for f in list_folder(sub) if matches(f["Name"], args.county)]
    rows = [
        {
            "name": f["Name"],
            "bytes": int(f["Length"]),
            "time_last_modified": f["TimeLastModified"],
            "url": file_url(f["ServerRelativeUrl"]),
        }
        for f in files
    ]
    listing = {
        "folder": sub,
        "api": API.format(urllib.parse.quote(ROOT + sub), "Files"),
        "queried_et": queried,
        "county_filter": args.county,
        "files": rows,
    }
    if args.list:
        print(json.dumps(listing, indent=1))
    run = None
    if args.list and args.save or args.get:
        run = new_run_dir(args.slug, args.run_date)
        print(f"run folder: {run}")
    if args.list and args.save:
        tag = (
            re.sub("[^A-Za-z0-9]+", "-", f"{args.kind}-{args.year}-{args.county or 'all'}")
            .strip("-")
            .lower()
        )
        saved = run / "results" / f"listing-{tag}.json"
        saved.write_text(json.dumps(listing, indent=1) + "\n")
        log_entry(
            run,
            {
                "key": f"listing-{tag}",
                "url": listing["api"],
                "local_file": str(saved.relative_to(run)),
                "retrieved_start_et": queried,
                "retrieved_end_et": now_et(),
                "http_status": 200,
                "last_modified": None,
                "content_type": "application/json;odata=verbose (re-serialized)",
                "content_length_header": None,
                "bytes": saved.stat().st_size,
                "sha256": sha256_file(saved),
                "error": None,
                "files_listed": len(rows),
            },
        )
    if args.get:
        if not rows:
            sys.exit("no matching file")
        if len(rows) > 3 and (not args.all):
            sys.exit(f"{len(rows)} files match; narrow with --county or pass --all")
        for row in rows:
            local = re.sub("\\s+", "_", row["name"])
            try:
                entry = download(
                    run,
                    f"{args.kind}-{args.year}-{row['name']}",
                    row["url"],
                    local,
                    max_bytes=args.max_bytes,
                )
            except Exception as error:
                print(f"{row['name']}: ERROR {error!r} (logged)")
                continue
            entry["listing_bytes"] = row["bytes"]
            entry["listing_time_last_modified"] = row["time_last_modified"]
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
                            "listing_bytes",
                        )
                    }
                )
            )


if __name__ == "__main__":
    main()
