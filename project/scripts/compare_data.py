"""Compare two JSON data files field by field and list every difference.

Use it to check a rebuilt file against the published one:

    python3 scripts/compare_data.py REBUILT.json PUBLISHED.json

Fields that record a code file's fingerprint (transform_sha256, builder_sha256), the run time
(generated_at) and source file locations (path) are reported separately: they change whenever
the code, the clock or the folder layout changes, even when the data is the same.
"""

import json
import sys

RECORD_KEYS = ("sha256", "generated_at", "/path")


def walk(a, b, where, out):
    if type(a) is not type(b):
        out.append((where, "different kinds of value"))
    elif isinstance(a, dict):
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                out.append((f"{where}/{key}", "only in one file"))
            else:
                walk(a[key], b[key], f"{where}/{key}", out)
    elif isinstance(a, list):
        if len(a) != len(b):
            out.append((where, f"{len(a)} items vs {len(b)}"))
        else:
            for i, (x, y) in enumerate(zip(a, b)):
                walk(x, y, f"{where}[{i}]", out)
    elif a != b:
        out.append((where, f"{str(a)[:60]} | {str(b)[:60]}"))


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    with open(sys.argv[1]) as first, open(sys.argv[2]) as second:
        differences = []
        walk(json.load(first), json.load(second), "", differences)
    record = [d for d in differences if d[0].endswith(RECORD_KEYS) or "transform_sha256" in d[0]]
    data = [d for d in differences if d not in record]
    print(f"{len(data)} differences in the data")
    for where, what in data[:50]:
        print(f"  {where}: {what}")
    print(f"{len(record)} differences in code fingerprints, run times or file locations")
    for where, what in record:
        print(f"  {where}: {what}")
    return 1 if data else 0


if __name__ == "__main__":
    sys.exit(main())
