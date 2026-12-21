"""Copy the finished data the website ships with into project/app/data and project/api/data.

The website keeps these files under docs/workspace/runtime/files/, with large ones gzip-compressed.
The later pipeline steps read them from inside project/, uncompressed. Existing files are never
overwritten: delete them first if you mean to replace them.

    python3 project/scripts/unpack_site_data.py
"""

import gzip
import shutil
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
SITE_FILES = PROJECT.parent / "docs" / "workspace" / "runtime" / "files"
FOLDERS = ["app/data", "api/data", "analysis/rebuild/reference"]


def main() -> int:
    copied = skipped = 0
    for folder in FOLDERS:
        for source in sorted((SITE_FILES / folder).rglob("*")):
            if not source.is_file():
                continue
            relative = source.relative_to(SITE_FILES)
            target = PROJECT / (relative.with_suffix("") if source.suffix == ".gz" else relative)
            if target.exists():
                skipped += 1
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.suffix == ".gz":
                with gzip.open(source, "rb") as read, open(target, "wb") as write:
                    shutil.copyfileobj(read, write)
            else:
                shutil.copy2(source, target)
            copied += 1
    print(f"copied {copied} files, left {skipped} existing files alone")
    return 0


if __name__ == "__main__":
    sys.exit(main())
