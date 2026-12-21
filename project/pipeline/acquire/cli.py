"""Command-line tool that downloads sources listed in config/sources.py into dated folders under
data/raw/. Use --source for one source or --all for every source with a download link (the two
state property rolls and the Census tract map).
"""

from __future__ import annotations
import argparse
import sys
from config import sources
from pipeline.acquire import fetch


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Acquire public FL-HOUSE sources.")
    parser.add_argument("--source", action="append", default=[])
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    if args.all:
        ids = [s.id for s in sources.SOURCES.values() if s.acquire is not None]
    elif args.source:
        ids = args.source
    else:
        parser.error("pass --all or --source")
    failures = 0
    for source_id in ids:
        source = sources.get(source_id)
        try:
            entry = fetch.acquire(source, force=args.force)
        except fetch.NotFound as exc:
            failures += 1
            print(f"[acquire] MISSING {source_id}: {exc}")
            continue
        except Exception as exc:
            failures += 1
            print(f"[acquire] FAILED {source_id}: {type(exc).__name__}: {exc}")
            continue
        verb = "unchanged" if entry.get("skipped") else "fetched"
        print(
            f"[acquire] {verb} {source_id}: {entry['filename']} {entry['bytes']:,} bytes sha256={entry['sha256'][:16]}… ({entry['snapshot_dir']})"
        )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
