"""Downloads one source file into a dated folder under data/raw/ and writes a manifest.json with
its link, size, SHA-256 hash and download time. It tries each listed link in order, skips the
download when the file has not changed, and can find the newest saved copy of a source.
"""

from __future__ import annotations
import hashlib
import json
import os
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

USER_AGENT = "FL-HOUSE/0.1 (public-records research; read-only)"


class NotFound(Exception):
    pass


@dataclass
class ManifestEntry:
    source_id: str
    url: str
    filename: str
    bytes: int
    sha256: str
    retrieved_at: str
    http_status: int
    etag: str | None = None
    last_modified: str | None = None


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def raw_root() -> Path:
    root = os.environ.get("FLHOUSE_RAW")
    if root:
        return Path(root)
    here = Path(__file__).resolve().parents[2]
    return here / "data" / "raw"


def latest_snapshot(source_id: str, root: Path | None = None) -> tuple[Path, dict] | None:
    base = (root or raw_root()) / source_id
    if not base.is_dir():
        return None
    for day in sorted((d for d in base.iterdir() if d.is_dir()), reverse=True):
        manifest = day / "manifest.json"
        if not manifest.exists():
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        target = day / data.get("filename", "")
        if target.exists():
            return (day, data)
    return None


def _head(url: str, timeout: float = 30.0) -> dict:
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return {
            "status": response.status,
            "etag": response.headers.get("ETag"),
            "last_modified": response.headers.get("Last-Modified"),
            "content_length": response.headers.get("Content-Length"),
        }


def _download(url: str, dest: Path, timeout: float = 180.0) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response, dest.open("wb") as out:
            status = response.status
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
            return {
                "status": status,
                "etag": response.headers.get("ETag"),
                "last_modified": response.headers.get("Last-Modified"),
            }
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise NotFound(url) from exc
        raise


def _same_revision(head: dict, previous: dict) -> bool:
    if head.get("etag") and previous.get("etag"):
        return head["etag"] == previous["etag"]
    if head.get("last_modified") and previous.get("last_modified"):
        return head["last_modified"] == previous["last_modified"]
    return False


def acquire(source, *, root: Path | None = None, force: bool = False) -> dict:
    root = root or raw_root()
    acquired = getattr(source, "acquire", None)
    if acquired is None:
        raise ValueError(
            f"{source.id}: no download settings (source added manually or fixed to one vintage)"
        )
    existing = latest_snapshot(source.id, root)
    if existing and (not force):
        day, previous = existing
        try:
            head = _head(previous["url"])
        except (urllib.error.URLError, NotFound):
            head = None
        if head and _same_revision(head, previous):
            return {**previous, "skipped": True, "snapshot_dir": str(day)}
    last_error: Exception | None = None
    for url in acquired.candidates:
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        day_dir = root / source.id / day
        day_dir.mkdir(parents=True, exist_ok=True)
        filename = acquired.filename or Path(url).name
        temp = day_dir / f".{filename}.part-{os.getpid()}"
        try:
            head = _head(url)
            info = _download(url, temp)
        except NotFound as exc:
            last_error = exc
            temp.unlink(missing_ok=True)
            continue
        except urllib.error.URLError as exc:
            last_error = exc
            temp.unlink(missing_ok=True)
            continue
        sha = sha256_of(temp)
        previous_manifest = day_dir / "manifest.json"
        if existing and (not force) and (existing[1].get("sha256") == sha):
            temp.unlink(missing_ok=True)
            return {
                **existing[1],
                "skipped": True,
                "snapshot_dir": existing[1].get("snapshot_dir") or str(existing[0]),
            }
        snapshot_dir = day_dir
        if previous_manifest.exists():
            try:
                previous = json.loads(previous_manifest.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                previous = {}
            if previous.get("sha256") and previous["sha256"] != sha:
                snapshot_dir = root / source.id / f"{day}-{sha[:8]}"
                snapshot_dir.mkdir(parents=True, exist_ok=True)
        dest = snapshot_dir / filename
        temp.replace(dest)
        size = dest.stat().st_size
        entry = ManifestEntry(
            source_id=source.id,
            url=url,
            filename=filename,
            bytes=size,
            sha256=sha,
            retrieved_at=datetime.now(timezone.utc).isoformat(),
            http_status=info.get("status", 200),
            etag=info.get("etag") or head.get("etag"),
            last_modified=info.get("last_modified") or head.get("last_modified"),
        )
        payload = {**asdict(entry), "snapshot_dir": str(snapshot_dir), "skipped": False}
        (snapshot_dir / "manifest.json").write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return payload
    raise NotFound(f"{source.id}: no candidate URL is currently available ({last_error})")
