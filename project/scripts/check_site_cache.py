"""Check, or rebuild, the answers the website keeps ready-made.

So the website opens quickly, its first answers are saved files in
docs/workspace/runtime/precomputed/, listed in precomputed.json. Each one is what the site's own
Python code returns for one request. This script runs that code on your computer, on the same
data files, and compares each answer with the saved file. With --write it replaces the saved files.

    cd project
    uv run python scripts/check_site_cache.py
    uv run python scripts/check_site_cache.py --write
"""

import argparse
import asyncio
import gzip
import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

RUNTIME = Path(__file__).resolve().parents[2] / "docs" / "workspace" / "runtime"


def unpack(destination: Path) -> None:
    for source in sorted((RUNTIME / "files").rglob("*")):
        if not source.is_file():
            continue
        target = destination / source.relative_to(RUNTIME / "files")
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix == ".gz":
            target.with_suffix("").write_bytes(gzip.decompress(source.read_bytes()))
        else:
            shutil.copy2(source, target)


async def check(write: bool) -> int:
    import asgi_call
    import site_api

    index = json.loads((RUNTIME / "precomputed.json").read_text())
    problems = 0
    for request, entry in index.items():
        status, _, body = await asgi_call.call(site_api.app, request)
        expected_name = (
            hashlib.sha256(request.encode()).hexdigest()[:20] + Path(entry["file"]).suffix
        )
        if write:
            old_file = RUNTIME / "precomputed" / entry["file"]
            if entry["file"] != expected_name and old_file.exists():
                old_file.unlink()
            entry["file"] = expected_name
            (RUNTIME / "precomputed" / expected_name).write_bytes(bytes(body))
            entry["status"] = status
            print(f"wrote {status} {expected_name}  {request.split('?')[0]}")
            if status != 200:
                problems += 1
            continue
        saved = RUNTIME / "precomputed" / entry["file"]
        if entry["file"] != expected_name:
            print(f"wrong file name for {request}")
            problems += 1
            continue
        if status == 200 and status == entry["status"] and saved.read_bytes() == bytes(body):
            print(f"same      {entry['file']}  {request.split('?')[0]}")
            continue
        print(f"DIFFERENT {status} {entry['file']}  {request.split('?')[0]}")
        problems += 1
    if write:
        (RUNTIME / "precomputed.json").write_text(json.dumps(index))
    print(f"{len(index)} saved answers, {problems} problems")
    return 1 if problems else 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--write", action="store_true", help="replace the saved answers instead of comparing"
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        unpack(Path(work))
        sys.path.insert(0, work)
        os.chdir(work)
        return asyncio.run(check(args.write))


if __name__ == "__main__":
    sys.exit(main())
