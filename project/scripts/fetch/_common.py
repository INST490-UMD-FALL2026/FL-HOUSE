"""Shared helpers for the download scripts in this folder. They make a new dated run folder under
data/fetch-runs/, download files without overwriting anything, and log each download's link,
time, size and SHA-256 hash to results/download-log.jsonl.
"""

from __future__ import annotations
import hashlib
import json
import os
import sys
import urllib.request
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

PROJECT = Path(__file__).resolve().parents[2]
RUNS = Path(os.environ.get("FLHOUSE_FETCH_RUNS") or PROJECT / "data" / "fetch-runs")
ET = ZoneInfo("America/New_York")


def now_et() -> str:
    return datetime.now(ET).isoformat(timespec="seconds")


def new_run_dir(slug: str, run_date: str | None = None) -> Path:
    run = RUNS / f"{run_date or date.today().isoformat()}-{slug}"
    results = run / "results"
    if run.exists() and any(run.iterdir()):
        sys.exit(f"{run} already has files; choose a new slug")
    for sub in ("raw", "results", "scripts"):
        (run / sub).mkdir(parents=True, exist_ok=True)
    return run


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def log_entry(run: Path, entry: dict) -> None:
    with (run / "results" / "download-log.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry, sort_keys=True) + "\n")


def http_get(url: str, headers: dict | None = None, timeout: int = 120) -> bytes:
    request = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def download(
    run: Path,
    key: str,
    url: str,
    filename: str,
    headers: dict | None = None,
    max_bytes: int | None = None,
    timeout: int = 600,
) -> dict:
    dest = run / "raw" / filename
    if dest.exists():
        raise FileExistsError(f"Refusing to overwrite existing file: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "key": key,
        "url": url,
        "local_file": str(dest.relative_to(run)),
        "retrieved_start_et": now_et(),
        "error": None,
    }
    digest, size, truncated = (hashlib.sha256(), 0, False)
    try:
        request = urllib.request.Request(url, headers=headers or {})
        with urllib.request.urlopen(request, timeout=timeout) as response, dest.open("xb") as out:
            entry.update(
                http_status=response.status,
                last_modified=response.headers.get("Last-Modified"),
                content_type=response.headers.get("Content-Type"),
                content_length_header=response.headers.get("Content-Length"),
            )
            while chunk := response.read(1 << 20):
                if max_bytes is not None and size + len(chunk) > max_bytes:
                    chunk, truncated = (chunk[: max_bytes - size], True)
                digest.update(chunk)
                out.write(chunk)
                size += len(chunk)
                if truncated:
                    break
    except Exception as error:
        entry["error"] = repr(error)
        entry["retrieved_end_et"] = now_et()
        log_entry(run, entry)
        raise
    entry.update(
        retrieved_end_et=now_et(), bytes=size, sha256=digest.hexdigest(), truncated=truncated
    )
    log_entry(run, entry)
    return entry
