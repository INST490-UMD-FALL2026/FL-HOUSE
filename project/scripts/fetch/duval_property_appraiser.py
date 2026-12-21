#!/usr/bin/env python3
"""Downloads files from the Duval County Property Appraiser's data offerings page. It reads the
links on the page, sorts them by type and date, prints them with --list, and with --get
downloads matching files (or 'latest' for the newest real estate, sales and GIS files) into a
new run folder.
"""

from __future__ import annotations
import argparse
import fnmatch
import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import download, http_get, new_run_dir, now_et

PAGE = "https://www.jacksonville.gov/departments/property-appraiser/data-offerings"
CODES = "https://paopropertysearch.coj.net/Codes.aspx"
CODE_KEYS = {
    "PU": f"{CODES}?Code=PU",
    "ET": f"{CODES}?Code=ET",
    "IT": f"{CODES}?Code=IT",
    "SUC": f"{CODES}?Code=SUC",
    "index": CODES,
}
ANCHOR = re.compile('<a\\b[^>]*?href="([^"]*getContentAsset[^"]*)"[^>]*>(.*?)</a>', re.S | re.I)
MONTHS = {
    m: i
    for i, m in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1
    )
}


def classify(name: str) -> tuple[str, str | None]:
    up = name.upper()
    m = re.search("(\\d{2})-(\\d{2})-(\\d{4})", up)
    date = f"{m.group(3)}-{m.group(1)}-{m.group(2)}" if m else None
    if up.endswith(".PDF"):
        return ("layout-or-document", None)
    if up.startswith("GIS-") and (g := re.match("GIS-([A-Z][a-z]{2})-(\\d{4})", name)):
        return ("gis-monthly", f"{g.group(2)}-{MONTHS[g.group(1)]:02d}-01")
    if "GIS" in up:
        return ("gis-certification", None)
    if "SALES-FIXED-FORMAT" in up:
        return ("sales-fixed-monthly", date)
    if "SALES-FILE-PIPE" in up:
        return ("sales-pipe-certification", None)
    if "TANGIBLE" in up:
        return ("tangible", date)
    if "UNCERTIFIED" in up and "PIPE-DELIMITED-TEXT" in up:
        return ("re-txt-monthly", date)
    if "UNCERTIFIED" in up and "ACCESS" in up:
        return ("re-access-monthly", date)
    if "PRELIM" in up:
        return ("re-prelim", None)
    if "CERTIFIED" in up or "RECERTIFIED" in up:
        return ("re-certified", None)
    return ("other", date)


def scrape() -> tuple[bytes, list[dict]]:
    raw = http_get(PAGE)
    text = raw.decode("utf-8", errors="replace")
    seen, items = (set(), [])
    for href, label in ANCHOR.findall(text):
        url = urljoin(PAGE, html.unescape(href))
        if url in seen:
            continue
        seen.add(url)
        name = unquote(Path(urlparse(url).path).name)
        kind, date = classify(name)
        items.append(
            {
                "name": name,
                "url": url,
                "label": re.sub("\\s+", " ", re.sub("<[^>]+>", "", label)).strip(),
                "kind": kind,
                "name_date": date,
            }
        )
    return (raw, items)


def head(url: str) -> dict:
    request = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(request, timeout=60) as r:
            return {
                "http_status": r.status,
                "content_length": r.headers.get("Content-Length"),
                "last_modified": r.headers.get("Last-Modified"),
            }
    except urllib.error.HTTPError as e:
        return {"http_status": e.code}
    except Exception as e:
        return {"http_status": None, "error": repr(e)}


def newest(items: list[dict], kind: str) -> dict | None:
    dated = [i for i in items if i["kind"] == kind and i["name_date"]]
    return max(dated, key=lambda i: i["name_date"]) if dated else None


def resolve(patterns: list[str], items: list[dict]) -> list[tuple[str, str, str]]:
    wanted: list[tuple[str, str, str]] = []
    alias = {"latest": ["latest-re-txt", "latest-sales", "latest-gis"]}
    kinds = {
        "latest-re-txt": "re-txt-monthly",
        "latest-re-access": "re-access-monthly",
        "latest-sales": "sales-fixed-monthly",
        "latest-gis": "gis-monthly",
    }
    expanded = [p2 for p in patterns for p2 in alias.get(p.lower(), [p])]
    for pat in expanded:
        if pat.startswith("codes:"):
            code = pat.split(":", 1)[1]
            if code not in CODE_KEYS:
                sys.exit(f"unknown code table {code!r}; choose from {sorted(CODE_KEYS)}")
            wanted.append((pat, CODE_KEYS[code], f"codes/codes-{code}.html"))
            continue
        if pat.lower() in kinds:
            hit = newest(items, kinds[pat.lower()])
            if not hit:
                sys.exit(f"no file of kind {kinds[pat.lower()]} on the page")
            wanted.append((pat, hit["url"], hit["name"]))
            continue
        low = pat.lower()
        hits = [
            i
            for i in items
            if fnmatch.fnmatch(i["name"].lower(), low)
            or (not any(c in pat for c in "*?[") and low in i["name"].lower())
        ]
        if not hits:
            sys.exit(f"pattern {pat!r} matched no file on the page")
        wanted += [(pat, i["url"], i["name"]) for i in hits]
    unique, seen = ([], set())
    for w in wanted:
        if w[1] not in seen:
            seen.add(w[1])
            unique.append(w)
    return unique


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--list", action="store_true", help="print the files the page offers")
    ap.add_argument(
        "--no-head", action="store_true", help="with --list: skip the HEAD request per file"
    )
    ap.add_argument(
        "--get", nargs="+", metavar="PATTERN", help="download matching files into a new run"
    )
    ap.add_argument("--slug", default="duval-property-appraiser-fetch", help="run folder slug")
    ap.add_argument("--max-bytes", type=int, help="stop each download after N bytes (smoke tests)")
    ap.add_argument(
        "--json", action="store_true", help="with --list: print JSON instead of a table"
    )
    args = ap.parse_args()
    if not (args.list or args.get):
        ap.error("choose --list and/or --get")
    started = now_et()
    raw_page, items = scrape()
    if args.list and (not args.no_head):
        for i in items:
            i.update(head(i["url"]))
            time.sleep(0.2)
    if args.list:
        if args.json:
            print(json.dumps(items, indent=1))
        else:
            print(f"# {PAGE} scraped {started}: {len(items)} unique getContentAsset links")
            for i in items:
                size = i.get("content_length") or "-"
                print(
                    f"{i['kind']:<24} {i.get('name_date') or '-':<10} {str(i.get('http_status', '-')):<4} {size:>11} {i.get('last_modified') or '-':<30} {i['name']}"
                )
                print(f"    {i['url']}")
            for k, u in CODE_KEYS.items():
                print(
                    f"{'code-table':<24} {'-':<10} {'-':<4} {'-':>11} {'-':<30} codes:{k}\n    {u}"
                )
    if args.get:
        wanted = resolve(args.get, items)
        run = new_run_dir(args.slug)
        download(run, "landing-page", PAGE, "data-offerings.html")
        (run / "results" / "listing.json").write_text(
            json.dumps({"page": PAGE, "scraped_et": started, "items": items}, indent=1) + "\n",
            encoding="utf-8",
        )
        for key, url, filename in wanted:
            try:
                entry = download(run, key, url, filename, max_bytes=args.max_bytes)
                note = " (truncated)" if entry.get("truncated") else ""
                print(
                    f"{entry['http_status']} {entry['bytes']:>12} {entry['sha256']} {filename}{note}"
                )
            except Exception as error:
                print(f"FAILED {filename}: {error!r}", file=sys.stderr)
        print(f"run folder: {run}")


if __name__ == "__main__":
    main()
