"""Sorts the buyer (grantee) and seller (grantor) on each row of the Leon sales history file into
owner types and stores the results in a private SQLite file keyed by row hash. Rows for
protected parcels or with withheld names are marked and not sorted, and names are kept only as
keyed hashes.
"""

from __future__ import annotations
from collections import Counter
import csv
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sqlite3
from adapters import LEON_HEADER, _CSVLines, source_date
from staging import file_sha256
from pipeline.normalize.classifications import owner_type, VERSION as CLASSIFIER_VERSION, WITHHELD
from pipeline.normalize.names import match_key, RULES_VERSION

PLACEHOLDER_VERSION = "leon-transfer-placeholder-v1"


def withheld_field(value: str) -> bool:
    key = match_key(value)
    return bool(WITHHELD.search(key)) or key in {
        "FS 119",
        "FS119",
        "F S 119",
        "SECURE",
        "SECURE RECORD",
        "SECURE OWNER",
        "SECURE RECORD OWNER",
    }


def classify_field(value: str, secret: bytes) -> tuple[list[dict], list[str]]:
    key = match_key(value)
    if not key or withheld_field(value):
        return ([], ["missing_or_withheld_recorded_field"])
    category, reasons = owner_type(value)
    opaque = hmac.new(secret, key.encode(), hashlib.sha256).hexdigest()
    flags = list(reasons)
    if len(value.strip()) >= 40:
        flags.append("at_source_field_width_possible_truncation")
    if "&" in value or " AND " in value.upper():
        flags.append("compound_field_not_split_into_legal_parties")
    return (
        [
            {
                "key": opaque,
                "category": category,
                "classifier_version": CLASSIFIER_VERSION + "/" + RULES_VERSION,
            }
        ],
        flags,
    )


def resolve_record(
    fields: dict,
    *,
    protected_ids: set[str],
    observed_current_ids: set[str],
    protection_basis: dict,
    secret: bytes,
) -> dict:
    parcel = fields["PARCEL_ID"]
    if parcel.startswith('="') and parcel.endswith('"'):
        parcel = parcel[2:-1]
    state = (
        "protected"
        if parcel in protected_ids
        else "cleared_under_dated_mask"
        if parcel in observed_current_ids
        else "unassessed"
    )
    result = {
        "protection_state": state,
        "protection_basis": protection_basis,
        "grain": "recorded_field",
        "grain_basis": "Leon SalesHistory_Layout.xls: one captured GRANTOR/GRANTEE field per row, "
        "max40; not a complete legal party roster",
        "buyers": [],
        "sellers": [],
        "field_flags": [],
        "field_flags_by_role": {"GRANTEE": [], "GRANTOR": []},
        "interpretation": "Recorded-field name-rule categories; not validated buyer identities or "
        "ownership shares",
    }
    if state != "cleared_under_dated_mask":
        result["field_flags"] = [
            "dated_protection_union"
            if state == "protected"
            else "historical_id_not_in_observed_current_roll"
        ]
        result["field_flags_by_role"] = {
            role: ["not_evaluated_" + state] for role in ("GRANTEE", "GRANTOR")
        }
        return result
    withheld_roles = [role for role in ("GRANTEE", "GRANTOR") if withheld_field(fields[role])]
    if withheld_roles:
        result["protection_state"] = "unassessed"
        result["field_flags"] = ["withheld_party_marker"]
        result["field_flags_by_role"] = {
            role: [
                "withheld_party_marker"
                if role in withheld_roles
                else "not_evaluated_other_role_withheld"
            ]
            for role in ("GRANTEE", "GRANTOR")
        }
        return result
    result["buyers"], buyer_flags = classify_field(fields["GRANTEE"], secret)
    result["sellers"], seller_flags = classify_field(fields["GRANTOR"], secret)
    result["field_flags"] = sorted(set(buyer_flags + seller_flags))
    result["field_flags_by_role"] = {"GRANTEE": buyer_flags, "GRANTOR": seller_flags}
    return result


class LeonPartyStore:
    def __init__(self, directory: Path, source_sha256: str):
        directory.mkdir(mode=448, parents=False, exist_ok=False)
        self.directory, self.source_sha256 = (directory, source_sha256)
        self.secret = secrets.token_bytes(32)
        for name, content in [("opaque-key-secret.bin", self.secret), ("parties.sqlite", b"")]:
            fd = os.open(directory / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 384)
            with os.fdopen(fd, "wb") as f:
                f.write(content)
        self.db = sqlite3.connect(directory / "parties.sqlite")
        self.db.execute("PRAGMA cache_size=-8192")
        self.db.execute("CREATE TABLE metadata(state TEXT,source_sha256 TEXT,receipt TEXT)")
        self.db.execute("INSERT INTO metadata VALUES ('loading',?,'{}')", (source_sha256,))
        self.db.execute(
            "CREATE TABLE resolution(row_hash BLOB PRIMARY KEY,payload TEXT NOT NULL) WITHOUT ROWID"
        )
        self.db.commit()

    def close(self):
        self.db.close()

    def ingest(
        self,
        source: Path,
        *,
        protected_ids: set[str],
        observed_current_ids: set[str],
        protection_basis: dict,
    ):
        counts, categories, periods, dates = (Counter(), Counter(), Counter(), Counter())
        basis_sha = hashlib.sha256(
            json.dumps(protection_basis, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        row_basis = {"scope_sha256": basis_sha, "reference": "metadata.receipt.protection_basis"}
        if self.db.execute("SELECT state FROM metadata").fetchone()[0] != "loading":
            raise ValueError("Party store cannot overwrite a completed or failed run")
        try:
            if file_sha256(source) != self.source_sha256:
                raise ValueError("Leon party source hash mismatch")
            with source.open("rb") as f:
                lines = _CSVLines(f)
                reader = csv.reader(lines, strict=True)
                header = next(reader)
                if header != LEON_HEADER:
                    raise ValueError("Leon party source header mismatch")
                self.db.execute("BEGIN")
                while True:
                    lines.raw = []
                    try:
                        values = next(reader)
                    except StopIteration:
                        break
                    except (csv.Error, UnicodeError):
                        counts["source_rows"] += 1
                        counts["parse_exception_rows"] += 1
                        continue
                    counts["source_rows"] += 1
                    if len(values) != len(header):
                        counts["parse_exception_rows"] += 1
                        continue
                    raw = b"".join(lines.raw).rstrip(b"\r\n")
                    digest = hashlib.sha256(raw).digest()
                    fields = dict(zip(header, values))
                    resolved = resolve_record(
                        fields,
                        protected_ids=protected_ids,
                        observed_current_ids=observed_current_ids,
                        protection_basis=row_basis,
                        secret=self.secret,
                    )
                    inserted = self.db.execute(
                        "INSERT OR IGNORE INTO resolution VALUES (?,?)",
                        (digest, json.dumps(resolved, sort_keys=True, separators=(",", ":"))),
                    ).rowcount
                    if not inserted:
                        counts["exact_duplicate_excess"] += 1
                        continue
                    counts["distinct_valid_rows"] += 1
                    counts[resolved["protection_state"]] += 1
                    category = (
                        resolved["buyers"][0]["category"] if resolved["buyers"] else "unknown"
                    )
                    categories[category] += 1
                    date, error = source_date(fields["SALE_DATE"])
                    if date and "2012-01-01" <= date <= "2026-12-31":
                        dates["valid_in_requested_periods"] += 1
                        year = int(date[:4])
                        period = (
                            "2012-2019"
                            if year <= 2019
                            else "2020-2022"
                            if year <= 2022
                            else "2023-2026 partial"
                        )
                        periods[period, category] += 1
                    elif date:
                        dates["valid_outside_requested_periods"] += 1
                    else:
                        dates[error or "unassigned_date"] += 1
            receipt = {
                "counts": dict(counts),
                "all_years_recorded_grantee_field_categories": dict(categories),
                "distinct_valid_row_date_accounting": dict(dates),
                "period_category_distinct_source_rows": [
                    {"period": p, "category": c, "rows": n} for (p, c), n in sorted(periods.items())
                ],
                "source_sha256": self.source_sha256,
                "protection_basis": protection_basis,
                "protection_basis_sha256": basis_sha,
                "classification_version": CLASSIFIER_VERSION + "/" + RULES_VERSION,
                "placeholder_policy_version": PLACEHOLDER_VERSION,
                "limits": [
                    "Distinct source rows, not normalized purchases or unique deed events.",
                    "All property uses; not limited to housing.",
                    "Categories come from simple name rules and were not checked; one recorded "
                    "name field may be cut off or hold more than one party.",
                    "Protected or unchecked rows are counted as unknown; no names are stored or "
                    "exported.",
                    "Name protection comes from dated lists only; a name not on them may still be "
                    "protected.",
                ],
            }
            self.db.execute(
                "UPDATE metadata SET state='complete',receipt=?",
                (json.dumps(receipt, sort_keys=True),),
            )
            self.db.commit()
            assert (
                counts["source_rows"]
                == counts["parse_exception_rows"]
                + counts["exact_duplicate_excess"]
                + counts["distinct_valid_rows"]
            )
            assert sum(dates.values()) == counts["distinct_valid_rows"]
            return receipt
        except BaseException as exc:
            self.db.rollback()
            self.db.execute(
                "UPDATE metadata SET state='failed',receipt=?",
                (
                    json.dumps(
                        {"safe_error_type": type(exc).__name__, "observed_counts": dict(counts)}
                    ),
                ),
            )
            self.db.commit()
            raise

    def resolution_for(self, row: dict):
        state = self.db.execute("SELECT state FROM metadata").fetchone()[0]
        if state != "complete":
            raise ValueError("Incomplete party-resolution source")
        if row["source_sha256"] != self.source_sha256:
            raise ValueError("Party-resolution source does not bind occurrence")
        found = self.db.execute(
            "SELECT payload FROM resolution WHERE row_hash=?", (bytes.fromhex(row["row_sha256"]),)
        ).fetchone()
        if found is None:
            return {
                "protection_state": "unassessed",
                "protection_basis": "no valid resolved source row",
                "buyers": [],
                "sellers": [],
            }
        return json.loads(found[0])
