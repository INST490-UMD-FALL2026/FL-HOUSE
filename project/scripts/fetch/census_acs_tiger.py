#!/usr/bin/env python3
"""Downloads Census Bureau files: American Community Survey 5-year summary file tables and their
documentation, the variance replicate file for table B25070, and the TIGER tract map. Use --list
to see what is available (and whether a newer year is out) and --get to download into a new run
folder, where the summary tables are also cut down to Duval and Leon tracts.
"""

from __future__ import annotations
import argparse
import csv
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import download, log_entry, new_run_dir, now_et

TABLES = [
    "B25071",
    "B25070",
    "B25064",
    "B25003",
    "B25119",
    "B14007",
    "B25072",
    "B25007",
    "B26001",
    "B01003",
]
WWW2 = "https://www2.census.gov"
WWW = "https://www.census.gov"
DESCRIPTIVE_UA = {"User-Agent": "FL-HOUSE-fetch/1.0 (Python urllib)"}
API = "https://api.census.gov/data"


def urls(acs_year: int, tiger_year: int, state: str) -> dict[str, tuple[str, str]]:
    sf = f"{WWW2}/programs-surveys/acs/summary_file/{acs_year}/table-based-SF"
    out = {
        "sf-doc:readme": (f"{sf}/documentation/README.txt", "summary_file/README.txt"),
        "sf-doc:shells": (
            f"{sf}/documentation/ACS{acs_year}5YR_Table_Shells.txt",
            f"summary_file/ACS{acs_year}5YR_Table_Shells.txt",
        ),
        "sf-doc:geos": (
            f"{sf}/documentation/Geos{acs_year}5YR.txt",
            f"summary_file/Geos{acs_year}5YR.txt",
        ),
        "tiger:tract": (
            f"{WWW2}/geo/tiger/TIGER{tiger_year}/TRACT/tl_{tiger_year}_{state}_tract.zip",
            f"tiger/tl_{tiger_year}_{state}_tract.zip",
        ),
        "api-meta:dataset": (f"{API}/{acs_year}/acs/acs5", f"api/dataset_acs5_{acs_year}.json"),
    }
    for t in TABLES:
        out[f"sf:{t}"] = (
            f"{sf}/data/5YRData/acsdt5y{acs_year}-{t.lower()}.dat",
            f"summary_file/acsdt5y{acs_year}-{t.lower()}.dat",
        )
        out[f"api-meta:{t}"] = (
            f"{API}/{acs_year}/acs/acs5/groups/{t}.json",
            f"api/{t}_variables.json",
        )
    vdoc = f"{WWW2}/programs-surveys/acs/replicate_estimates/{acs_year}/documentation/5-year"
    out["doc:vrt-documentation"] = (
        f"{vdoc}/{acs_year - 4}-{acs_year}_Variance_Replicate_Table_Documentation.pdf",
        f"docs/{acs_year - 4}-{acs_year}_Variance_Replicate_Table_Documentation.pdf",
    )
    out["doc:vrt-table-list"] = (
        f"{vdoc}/VRE_TABLE_LIST_{acs_year}.csv",
        f"docs/VRE_TABLE_LIST_{acs_year}.csv",
    )
    out["doc:subject-definitions"] = (
        f"{WWW2}/programs-surveys/acs/tech_docs/subject_definitions/{acs_year}_ACSSubjectDefinitions.pdf",
        f"docs/{acs_year}_ACSSubjectDefinitions.pdf",
    )
    out["doc:handbook-ch08"] = (
        f"{WWW}/content/dam/Census/library/publications/2020/acs/acs_general_handbook_2020_ch08.pdf",
        "docs/acs_general_handbook_2020_ch08.pdf",
    )
    out["vrt:B25070"] = (
        f"{WWW2}/programs-surveys/acs/replicate_estimates/{acs_year}/data/5-year/140/B25070_{state}.csv.zip",
        f"vrt/B25070_{state}.csv.zip",
    )
    return out


def headers_for(url: str) -> dict:
    return DESCRIPTIVE_UA if url.startswith(WWW + "/") else {}


def head(url: str) -> dict:

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(
            urllib.request.Request(url, headers=headers_for(url), method="HEAD"), timeout=60
        ) as r:
            return {
                "status": r.status,
                "content_length": r.headers.get("Content-Length"),
                "last_modified": r.headers.get("Last-Modified"),
            }
    except urllib.error.HTTPError as e:
        return {"status": e.code, "location": e.headers.get("Location")}
    except Exception as e:
        return {"status": None, "error": repr(e)}


def do_list(acs_year: int, tiger_year: int, state: str) -> dict:
    items = urls(acs_year, tiger_year, state)
    listing = {
        "checked_et": now_et(),
        "acs_year": acs_year,
        "tiger_year": tiger_year,
        "state": state,
        "items": {},
    }
    for key, (url, _) in items.items():
        listing["items"][key] = {"url": url, **head(url)}
        print(json.dumps({key: listing["items"][key]}), flush=True)
    nxt = acs_year + 1
    probes = {
        f"next_acs_summary_file_{nxt}": f"{WWW2}/programs-surveys/acs/summary_file/{nxt}/table-based-SF/",
        f"next_acs_5yr_data_dir_{nxt}": f"{WWW2}/programs-surveys/acs/summary_file/{nxt}/table-based-SF/data/5YRData/",
        f"next_acs_5yr_b25071_{nxt}": f"{WWW2}/programs-surveys/acs/summary_file/{nxt}/table-based-SF/data/5YRData/acsdt5y{nxt}-b25071.dat",
        f"next_acs_api_{nxt}": f"{API}/{nxt}/acs/acs5",
        f"next_tiger_{nxt}": f"{WWW2}/geo/tiger/TIGER{nxt}/TRACT/tl_{nxt}_{state}_tract.zip",
    }
    listing["next_vintage_probes"] = {k: {"url": u, **head(u)} for k, u in probes.items()}
    print(json.dumps({"next_vintage_probes": listing["next_vintage_probes"]}), flush=True)
    return listing


def extract_tracts(run: Path, dat: Path, table: str, state: str, counties: list[str]) -> int:
    prefixes = tuple(f"1400000US{state}{c}" for c in counties)
    out_dir = run / "raw" / "summary_file" / f"tracts_{'_'.join(state + c for c in counties)}"
    out_dir.mkdir(parents=True, exist_ok=True)
    n = 0
    with (
        dat.open(newline="", encoding="ascii") as f,
        (out_dir / f"{table}.csv").open("w", newline="") as g,
    ):
        rd, wr = (csv.reader(f, delimiter="|"), csv.writer(g))
        wr.writerow(next(rd))
        for row in rd:
            if row[0].startswith(prefixes):
                wr.writerow(row)
                n += 1
    return n


def api_data(
    run: Path, acs_year: int, table: str, state: str, counties: list[str], key: str
) -> dict:
    base = f"{API}/{acs_year}/acs/acs5?get=group({table})&for=tract:*&in=state:{state}&in=county:{','.join(counties)}"
    dest = run / "raw" / "api" / f"{table}_tracts_{state}_{'_'.join(counties)}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "key": f"api-data:{table}",
        "url": base + "&key=REDACTED",
        "local_file": str(dest.relative_to(run)),
        "retrieved_start_et": now_et(),
        "error": None,
    }
    try:
        with urllib.request.urlopen(base + "&key=" + key, timeout=300) as r:
            body = r.read()
            final = r.geturl().replace(key, "REDACTED")
            entry.update(
                http_status=r.status,
                final_url=final,
                content_type=r.headers.get("Content-Type"),
                key_error_header=r.headers.get("X-DataWebAPI-KeyError"),
            )
        if "missing_key" in final or "invalid_key" in final or entry["key_error_header"]:
            raise RuntimeError(f"API rejected the key (final URL {final})")
        dest.write_bytes(body)
        entry.update(bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
    except Exception as e:
        entry["error"] = repr(e).replace(key, "REDACTED")
    entry["retrieved_end_et"] = now_et()
    log_entry(run, entry)
    return entry


def expand(keys: list[str]) -> list[str]:
    out = []
    for k in keys:
        if k == "sf:all":
            out += [f"sf:{t}" for t in TABLES]
        elif k == "api-meta:all":
            out += ["api-meta:dataset"] + [f"api-meta:{t}" for t in TABLES]
        else:
            out.append(k)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--list", action="store_true", help="HEAD every known item and probe the next vintage"
    )
    ap.add_argument(
        "--get", nargs="+", metavar="KEY", default=[], help="items to download (see keys above)"
    )
    ap.add_argument(
        "--acs-year", type=int, default=2024, help="last year of the 5-year period (default 2024)"
    )
    ap.add_argument("--tiger-year", type=int, help="TIGER/Line vintage (default: --acs-year)")
    ap.add_argument("--state", default="12", help="state FIPS (default 12, Florida)")
    ap.add_argument(
        "--counties",
        default="031,073",
        help="county FIPS for tract extraction / API (default Duval, Leon)",
    )
    ap.add_argument("--max-bytes", type=int, help="stop each download after N bytes (smoke tests)")
    ap.add_argument("--slug", default="census-fetch", help="run folder slug (default census-fetch)")
    ap.add_argument("--run-date", help="run folder date YYYY-MM-DD (default today)")
    ap.add_argument(
        "--api-key-env", default="CENSUS_API_KEY", help="environment variable holding the API key"
    )
    a = ap.parse_args()
    tiger_year = a.tiger_year or a.acs_year
    counties = a.counties.split(",")
    if not (a.list or a.get):
        ap.error("give --list and/or --get")
    listing = do_list(a.acs_year, tiger_year, a.state) if a.list else None
    if not a.get:
        return
    items = urls(a.acs_year, tiger_year, a.state)
    keys = expand(a.get)
    unknown = [k for k in keys if k not in items and (not k.startswith("api-data:"))]
    if unknown:
        sys.exit(f"unknown keys: {unknown}; see --help")
    api_key = None
    if any(k.startswith("api-data:") for k in keys):
        api_key = os.environ.get(a.api_key_env)
        if not api_key:
            sys.exit(f"api-data needs a key in ${a.api_key_env}; the Summary File (sf:) needs none")
    run = new_run_dir(a.slug, a.run_date)
    if listing:
        (run / "results" / "listing.json").write_text(json.dumps(listing, indent=2) + "\n")
    for k in keys:
        if k.startswith("api-data:"):
            e = api_data(run, a.acs_year, k.split(":", 1)[1], a.state, counties, api_key)
        else:
            url, name = items[k]
            try:
                e = download(run, k, url, name, headers=headers_for(url), max_bytes=a.max_bytes)
            except Exception as err:
                print(json.dumps({"key": k, "error": repr(err)}), flush=True)
                continue
            if k.startswith("sf:") and (not e.get("truncated")):
                e["study_tract_rows"] = extract_tracts(
                    run, run / "raw" / name, k[3:], a.state, counties
                )
        print(
            json.dumps(
                {
                    x: e.get(x)
                    for x in (
                        "key",
                        "http_status",
                        "bytes",
                        "sha256",
                        "truncated",
                        "last_modified",
                        "study_tract_rows",
                        "error",
                    )
                }
            ),
            flush=True,
        )
    print(f"run folder: {run}")


if __name__ == "__main__":
    main()
