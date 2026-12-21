"""Compare the tables in your database with the ones we built.

For each table it counts the rows and computes a fingerprint of their contents, leaving out
fields that change on every run, such as load times. Then it compares both with
config/database-check.json, which holds the values from our own database.

    export FLHOUSE_DSN="dbname=flhouse"
    uv run python scripts/check_database.py
"""

import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from analysis.rebuild import database
from pipeline import db


def main() -> int:
    expected = json.loads((PROJECT / "config" / "database-check.json").read_text())["tables"]
    snapshots = [source["snapshot_id"] for source in database.input_plan(PROJECT)["sources"]]
    with db.connect() as conn:
        found = database.fingerprints(conn, snapshots)
    different = 0
    for table, want in expected.items():
        got = found[table]
        same = got["rows"] == want["rows"] and got["semantic_sha256"] == want["semantic_sha256"]
        different += not same
        print(
            f"{table:18} {got['rows']:>8} rows (ours {want['rows']:>8})  {('same' if same else 'DIFFERENT')}"
        )
    print("all tables match" if not different else f"{different} tables differ")
    return 1 if different else 0


if __name__ == "__main__":
    sys.exit(main())
