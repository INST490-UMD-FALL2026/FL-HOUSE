"""Loads the raw county sales files into a private SQLite file (observations.sqlite) after checking
each file's hash, keeping every sale row with its line number and row hash. A finished file can
be reopened read-only for later steps.
"""

from __future__ import annotations
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import zipfile
from adapters import canonical_book_page, duval_rows, leon_rows, period_for_date


@dataclass(frozen=True)
class SourceSpec:
    source_id: str
    county: str
    path: Path
    sha256: str
    adapter: str
    declared_as_of: str | None
    retrieved_at: str | None
    completeness_through: str | None = None
    completeness_basis: str = "unestablished"
    member: str | None = None
    source_label_date: str | None = None


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


@contextmanager
def source_stream(spec: SourceSpec):
    if file_sha256(spec.path) != spec.sha256:
        raise ValueError("Source hash does not match the recorded hash")
    if spec.adapter == "duval_fixed_2026_09":
        with zipfile.ZipFile(spec.path) as archive:
            names = archive.namelist()
            member = spec.member or (names[0] if len(names) == 1 else None)
            if member is None or member not in names:
                raise ValueError("ZIP member must be explicit and present")
            with archive.open(member) as stream:
                yield duval_rows(stream)
    elif spec.adapter == "leon_history_csv":
        with spec.path.open("rb") as stream:
            yield leon_rows(stream)
    else:
        raise ValueError("Unsupported source adapter")


class PrivateStage:
    def __init__(self, workdir: Path):
        workdir.mkdir(mode=448, parents=False, exist_ok=False)
        if workdir.is_symlink() or stat.S_IMODE(workdir.stat().st_mode) != 448:
            raise ValueError("Private staging directory must have mode 0700")
        self.workdir = workdir
        self.readonly = False
        self.path = workdir / "observations.sqlite"
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 384)
        os.close(fd)
        self.db = sqlite3.connect(self.path)
        self.db.executescript(
            "\n            PRAGMA cache_size=-16384;\n            PRAGMA temp_store=FILE;\n        "
            "    CREATE TABLE source (\n                id TEXT PRIMARY KEY, sha256 TEXT NOT NULL "
            "UNIQUE, manifest TEXT NOT NULL,\n                state TEXT NOT NULL CHECK(state IN "
            "('loading','complete','failed')),\n                checkpoint_line INTEGER NOT NULL "
            "DEFAULT 0,\n                committed_occurrences INTEGER NOT NULL DEFAULT 0,\n       "
            "         observed_counts TEXT NOT NULL DEFAULT '{}', safe_error_type TEXT);\n         "
            "   CREATE TABLE observation (\n                source TEXT NOT NULL, hash BLOB NOT "
            "NULL,\n                county TEXT, parcel TEXT, sale_date TEXT, record_date TEXT,\n  "
            "              book TEXT, page TEXT, payload TEXT NOT NULL, errors TEXT NOT NULL,\n    "
            "            UNIQUE(source, hash));\n            CREATE TABLE occurrence (\n           "
            "     source TEXT NOT NULL, start_line INTEGER NOT NULL, end_line INTEGER NOT NULL,\n  "
            "              hash BLOB NOT NULL, PRIMARY KEY(source,start_line)) WITHOUT ROWID;\n    "
            "    "
        )

    @classmethod
    def open_readonly(cls, workdir: Path):
        path = workdir / "observations.sqlite"
        if workdir.is_symlink() or path.is_symlink():
            raise ValueError("Private stage must not be a symbolic link")
        if stat.S_IMODE(workdir.stat().st_mode) != 448 or stat.S_IMODE(path.stat().st_mode) != 384:
            raise ValueError("Private stage requires 0700 directory / 0600 database")
        obj = cls.__new__(cls)
        obj.workdir, obj.path, obj.readonly = (workdir, path, True)
        obj.db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        obj.db.execute("PRAGMA cache_size=-16384")
        obj.db.execute("PRAGMA temp_store=FILE")
        try:
            obj.require_complete()
        except BaseException:
            obj.close()
            raise
        return obj

    def close(self):
        self.db.close()

    def ingest(self, spec: SourceSpec, rows=None) -> dict:
        if self.readonly:
            raise ValueError("Read-only stage cannot ingest or change source states")
        if spec.county not in ("duval", "leon"):
            raise ValueError("Unsupported county")
        if not re.fullmatch("[0-9a-f]{64}", spec.sha256):
            raise ValueError("Source SHA-256 must be a lowercase hexadecimal digest")
        manifest = asdict(spec)
        manifest["path"] = str(spec.path)
        if self.db.execute(
            "SELECT 1 FROM source WHERE id=? OR sha256=?", (spec.source_id, spec.sha256)
        ).fetchone():
            raise ValueError(
                "Source identity/hash already staged; duplicate aliases are not a new snapshot"
            )
        self.db.execute(
            "INSERT INTO source(id,sha256,manifest,state) VALUES (?,?,?,'loading')",
            (spec.source_id, spec.sha256, json.dumps(manifest, sort_keys=True)),
        )
        self.db.commit()
        counters = Counter()
        batch, occurrences = ([], [])
        checkpoint = 0

        def flush():
            nonlocal checkpoint
            self.db.executemany(
                "INSERT OR IGNORE INTO observation VALUES (?,?,?,?,?,?,?,?,?,?)", batch
            )
            self.db.executemany("INSERT INTO occurrence VALUES (?,?,?,?)", occurrences)
            if occurrences:
                checkpoint = occurrences[-1][2]
            self.db.execute(
                "UPDATE source SET checkpoint_line=?,\n                "
                "committed_occurrences=committed_occurrences+?, observed_counts=? WHERE id=?",
                (checkpoint, len(occurrences), json.dumps(dict(counters)), spec.source_id),
            )
            self.db.commit()
            batch.clear()
            occurrences.clear()

        def consume(stream):
            for row in stream:
                counters[row.kind] += 1
                counters["physical_data_lines"] += row.end_line - row.source_row + 1
                if row.kind != "sale":
                    continue
                f = row.fields
                if f and f["county"] != spec.county:
                    raise ValueError("Adapter county differs from source manifest")
                digest = bytes.fromhex(row.row_sha256)
                batch.append(
                    (
                        spec.source_id,
                        digest,
                        spec.county,
                        f.get("parcel_id"),
                        f.get("sale_date"),
                        f.get("record_date"),
                        canonical_book_page(f.get("book_raw", "")),
                        canonical_book_page(f.get("page_raw", "")),
                        json.dumps(f, sort_keys=True, separators=(",", ":")),
                        json.dumps(row.errors),
                    )
                )
                occurrences.append((spec.source_id, row.source_row, row.end_line, digest))
                if len(batch) >= 1000:
                    flush()
            flush()

        try:
            if rows is None:
                with source_stream(spec) as stream:
                    consume(stream)
            else:
                consume(rows)
        except BaseException as exc:
            self.db.rollback()
            self.db.execute(
                "UPDATE source SET state='failed',observed_counts=?,safe_error_type=? WHERE id=?",
                (json.dumps(dict(counters)), type(exc).__name__, spec.source_id),
            )
            self.db.commit()
            raise
        self.db.execute(
            "UPDATE source SET state='complete',observed_counts=? WHERE id=?",
            (json.dumps(dict(counters)), spec.source_id),
        )
        self.db.commit()
        distinct = self.db.execute(
            "SELECT COUNT(*) FROM observation WHERE source=?", (spec.source_id,)
        ).fetchone()[0]
        dates = self.db.execute(
            "SELECT MIN(sale_date),MAX(sale_date),MAX(record_date) FROM observation WHERE source=?",
            (spec.source_id,),
        ).fetchone()
        result = {
            "source_id": spec.source_id,
            "counters": dict(counters),
            "distinct_sale_rows": distinct,
            "exact_duplicate_excess": counters["sale"] - distinct,
            "source_dates": {
                "source_label_date": spec.source_label_date,
                "declared_as_of": spec.declared_as_of,
                "retrieved_at": spec.retrieved_at,
                "latest_observed_sale_date": dates[1],
                "earliest_observed_sale_date": dates[0],
                "latest_observed_record_date": dates[2],
                "completeness_through": spec.completeness_through,
                "completeness_basis": spec.completeness_basis,
            },
            "qualification": "all unmapped; no crosswalk applied",
            "party_handling": "presence only; no names, categories or inference",
        }
        assert counters["sale"] == distinct + result["exact_duplicate_excess"]
        return result

    def source_states(self) -> list[dict]:
        return [
            {
                "source_id": sid,
                "state": state,
                "checkpoint_line": checkpoint,
                "committed_occurrences": committed,
                "observed_counts": json.loads(counts),
                "safe_error_type": error,
            }
            for sid, state, checkpoint, committed, counts, error in self.db.execute(
                "SELECT id,state,checkpoint_line,committed_occurrences,observed_counts,safe_error_type FROM source ORDER BY id"
            )
        ]

    def require_complete(self):
        if self.db.execute("SELECT 1 FROM source WHERE state!='complete' LIMIT 1").fetchone():
            raise ValueError(
                "A source is incomplete or failed; check source_states before summarizing"
            )

    def summarize(self) -> dict:
        self.require_complete()
        if not self.readonly:
            self.db.execute(
                "CREATE INDEX IF NOT EXISTS chronology ON "
                "observation(county,parcel,book,page,sale_date)"
            )
        years, periods, errors = (Counter(), Counter(), Counter())
        for date, n in self.db.execute(
            "SELECT sale_date,COUNT(*) FROM observation GROUP BY sale_date"
        ):
            years[date[:4] if date else "unassigned"] += n
            periods[period_for_date(date)] += n
        for payload, n in self.db.execute(
            "SELECT errors,COUNT(*) FROM observation GROUP BY errors"
        ):
            reasons = json.loads(payload)
            if not reasons:
                errors["no_parse_errors"] += n
            for reason in reasons:
                errors[reason] += n
        groups, conflicts, largest_rows, largest_parcel = (0, 0, 0, 0)
        query = "SELECT COUNT(*),COUNT(DISTINCT sale_date) FROM observation\n                   WHERE parcel IS NOT NULL AND parcel!='' AND book IS NOT NULL AND page IS NOT NULL\n                   GROUP BY county,parcel,book,page"
        for n, ndates in self.db.execute(query):
            groups += 1
            conflicts += ndates > 1
            largest_rows = max(largest_rows, n)
        for (n,) in self.db.execute(
            "SELECT COUNT(*) FROM observation WHERE parcel IS NOT NULL AND trim(parcel)!='' GROUP "
            "BY county,parcel"
        ):
            largest_parcel = max(largest_parcel, n)
        without_parcel = self.db.execute(
            "SELECT COUNT(*) FROM observation WHERE parcel IS NULL OR trim(parcel)='' "
        ).fetchone()[0]
        return {
            "years_distinct_observations": dict(sorted(years.items())),
            "periods_distinct_observations": dict(sorted(periods.items())),
            "parse_reasons": dict(sorted(errors.items())),
            "candidate_parcel_book_page_keys": groups,
            "keys_with_conflicting_sale_dates": conflicts,
            "largest_distinct_rows_per_candidate_key": largest_rows,
            "largest_distinct_rows_per_parcel": largest_parcel,
            "distinct_observations_without_parcel_id": without_parcel,
            "limits": "Counts of source rows only. Not purchases, buyers, historical housing, or "
            "proof that the file is complete.",
        }

    def iter_parcel_rows(self):
        self.require_complete()
        for (
            county,
            parcel,
            payload,
            errors,
            source_id,
            source_hash,
            row_hash,
            start,
            end,
        ) in self.db.execute(
            "SELECT o.county,o.parcel,o.payload,o.errors,o.source,s.sha256,o.hash,c.start_line,c.end_line\n               FROM observation o JOIN source s ON s.id=o.source\n               JOIN occurrence c ON c.source=o.source AND c.hash=o.hash\n               ORDER BY o.county,o.parcel,o.sale_date,o.source,o.hash,c.start_line"
        ):
            yield {
                "county": county,
                "parcel_id": parcel,
                "fields": json.loads(payload),
                "errors": json.loads(errors),
                "source_id": source_id,
                "source_sha256": source_hash,
                "row_sha256": row_hash.hex(),
                "source_row": start,
                "end_line": end,
            }
