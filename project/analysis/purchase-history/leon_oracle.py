"""Builds a database of Leon sale events from the county sales history file: groups rows into sales
by parcel and book/page, puts each sale in a period, marks deed and qualified sales, and assigns
a buyer type using the party database from leon_parties.py. Buyer and seller names are kept only
as keyed hashes, and results go to a SQLite file in a new private work folder.
"""

from collections import Counter, defaultdict
from datetime import datetime
import csv
import hashlib
import hmac
import itertools
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3

HEADER = [
    "PARCEL_ID",
    "SALE_DATE",
    "SALE_PRICE",
    "BOOK",
    "PAGE",
    "SALETYPE",
    "INSTRUMENT_TYPE",
    "INSTRUMENT_DESC",
    "QUAL_CODE",
    "GRANTOR",
    "GRANTEE",
]
CATEGORIES = (
    "individual",
    "business",
    "trust_estate",
    "government",
    "other_organization",
    "mixed",
    "unknown",
)
DEED_CANDIDATES = {"WD", "QC", "TR", "CT", "ED", "TD", "AD", "FS", "TP", "PR", "US"}
HOUSING = {"001", "002", "003", "004", "005", "008"}


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def parcel_id(value):
    return value[2:-1] if value.startswith('="') and value.endswith('"') else value


def event_key(fields):
    parcel = parcel_id(fields["PARCEL_ID"])
    if len(parcel) != 13 or not parcel.strip() or (not re.fullmatch("[A-Z0-9 ]{13}", parcel)):
        return (None, "invalid_parcel_key")
    values = [fields[x].strip() for x in ("BOOK", "PAGE")]
    if not all(values):
        return (None, "incomplete_book_page")
    if not all(re.fullmatch("[0-9]+", v) and int(v) > 0 for v in values):
        return (None, "invalid_book_page")
    return (
        json.dumps(["leon", parcel, *[str(int(v)) for v in values]], separators=(",", ":")),
        None,
    )


def sale_date(value):
    if not value.strip():
        return (None, "missing_date")
    for pattern in ("%m/%d/%Y", "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %H:%M:%S"):
        try:
            return (datetime.strptime(value.strip(), pattern).date().isoformat(), None)
        except ValueError:
            pass
    return (None, "invalid_date")


def period(date):
    if date is None:
        return "unassigned_date"
    if "2012-01-01" <= date <= "2019-12-31":
        return "2012-2019"
    if "2020-01-01" <= date <= "2022-12-31":
        return "2020-2022"
    if "2023-01-01" <= date <= "2026-12-31":
        return "2023-2026 partial"
    return "outside_requested_periods"


def recorded_buyer_category(resolved):
    if resolved.get("grain") != "recorded_field":
        raise ValueError("Party data must be at the recorded_field grain")
    state = resolved.get("protection_state")
    if state not in {"cleared_under_dated_mask", "protected", "unassessed"}:
        raise ValueError("Unknown party protection state")
    for role in ("buyers", "sellers"):
        observations = resolved.get(role)
        if not isinstance(observations, list) or len(observations) > 1:
            raise ValueError("Recorded field requires zero or one classification per role")
        if state != "cleared_under_dated_mask" and observations:
            raise ValueError("Party rows not cleared for naming must not have categories")
        if observations and (
            not isinstance(observations[0], dict)
            or observations[0].get("category") not in set(CATEGORIES) - {"mixed"}
        ):
            raise ValueError("Invalid single recorded-field category")
    buyers = resolved["buyers"]
    if not buyers:
        return "unknown"
    return buyers[0]["category"]


def summarize_event(rows):
    flags = []
    dates = {r["date"] for r in rows}
    if len(dates) != 1:
        flags.append("conflicting_dates")
    if any(r["date_error"] for r in rows):
        flags.append("missing_or_invalid_date")
    date = next(iter(dates)) if len(dates) == 1 and None not in dates else None
    fields = {r["buyer_fingerprint"] for r in rows}
    sellers = {r["seller_fingerprint"] for r in rows}
    if len(fields) > 1:
        flags.append("conflicting_recorded_grantee_fields")
    if len(sellers) > 1:
        flags.append("conflicting_recorded_grantor_fields")
    states = {r["protection_state"] for r in rows}
    categories = {r["category"] for r in rows}
    if states != {"cleared_under_dated_mask"}:
        flags.append("party_evidence_not_cleared")
    category = (
        next(iter(categories))
        if len(categories) == 1
        and len(fields) == 1
        and (None not in fields)
        and (states == {"cleared_under_dated_mask"})
        else "unknown"
    )
    if category not in CATEGORIES:
        raise ValueError("Unexpected recorded-field category")
    quals = {r["qualification"] for r in rows}
    instruments = {r["instrument"] for r in rows}
    if len(quals) > 1:
        flags.append("conflicting_qualification")
    if len(instruments) > 1:
        flags.append("conflicting_instrument")
    if len({r["price"] for r in rows}) > 1:
        flags.append("conflicting_recorded_price")
    qualified = len(quals) == 1 and quals <= {"01", "02", "03", "04", "05"}
    deed = len(instruments) == 1 and instruments <= DEED_CANDIDATES
    cohorts = ["all_recorded_event_keys"]
    if date and qualified and deed:
        cohorts.append("documented_01_05_deed_candidates")
        if quals <= {"01", "02"}:
            cohorts.append("documented_01_02_deed_candidates")
    if date and quals == {"Q"} and deed:
        cohorts.append("legacy_Q_deed_candidates_separate")
    return {
        "period": period(date),
        "category": category,
        "flags": flags,
        "cohorts": cohorts,
        "current_housing": all(r["current_housing"] is True for r in rows),
        "current_join_states": sorted({r["current_join_state"] for r in rows}),
    }


class Lines:
    def __init__(self, f):
        self.f = f
        self.raw = []
        self.number = 0

    def __iter__(self):
        return self

    def __next__(self):
        b = next(self.f)
        self.number += 1
        self.raw.append(b)
        return b.decode("utf8")


def current_housing(path):
    records = {}
    counts = Counter()
    with Path(path).open(newline="", encoding="utf8") as f:
        for r in csv.DictReader(f):
            key = parcel_id(r["PARID"])
            m = re.match("\\s*(\\d{4})\\b", r["PROPERTY_USE_DESC"])
            value = "0" + m[1][:2] if m else None
            if key in records:
                raise ValueError("Duplicate current-roll parcel ID")
            records[key] = value
            counts["rows"] += 1
            counts[
                "housing" if value in HOUSING else "unknown_use" if value is None else "nonhousing"
            ] += 1
    return (records, dict(counts))


def run(history, current, party_db, work):
    work = Path(work)
    work.mkdir(mode=448, exist_ok=False)
    dbpath = work / "oracle.sqlite"
    fd = os.open(dbpath, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 384)
    os.close(fd)
    db = sqlite3.connect(dbpath)
    db.execute("PRAGMA cache_size=-16384")
    db.execute("PRAGMA temp_store=FILE")
    db.execute("CREATE TABLE metadata(state TEXT, details TEXT)")
    db.execute("INSERT INTO metadata VALUES ('loading','{}')")
    db.execute(
        "CREATE TABLE observation(hash BLOB PRIMARY KEY,event_key TEXT,payload TEXT,line_start "
        "INTEGER,line_end INTEGER,occurrences INTEGER) WITHOUT ROWID"
    )
    db.execute(
        "CREATE TABLE exceptions(line_start INTEGER,line_end INTEGER,reason TEXT,row_sha256 TEXT)"
    )
    db.commit()
    party = sqlite3.connect(f"file:{Path(party_db).resolve()}?mode=ro", uri=True)
    state, source_hash, basis = party.execute(
        "SELECT state,source_sha256,receipt FROM metadata"
    ).fetchone()
    if state != "complete" or sha(history) != source_hash:
        raise ValueError("Incomplete or mismatched party source")
    housing, roll_counts = current_housing(current)
    secret = secrets.token_bytes(32)
    counts = Counter()
    roles = Counter()
    qualified_codes = Counter()
    instrument_codes = Counter()
    try:
        with Path(history).open("rb") as f:
            lines = Lines(f)
            reader = csv.reader(lines, strict=True)
            if next(reader) != HEADER:
                raise ValueError("Leon sales history header does not match the expected layout")
            while True:
                start = lines.number + 1
                lines.raw = []
                try:
                    values = next(reader)
                except StopIteration:
                    break
                except (csv.Error, UnicodeError):
                    values = None
                counts["raw_rows"] += 1
                raw = b"".join(lines.raw).rstrip(b"\r\n")
                digest = hashlib.sha256(raw).digest()
                if values is None or len(values) != len(HEADER):
                    counts["parse_exception_rows"] += 1
                    db.execute(
                        "INSERT INTO exceptions VALUES (?,?,?,?)",
                        (start, lines.number, "strict_csv_error_or_width", digest.hex()),
                    )
                    continue
                if db.execute(
                    "UPDATE observation SET occurrences=occurrences+1 WHERE hash=?", (digest,)
                ).rowcount:
                    counts["exact_duplicate_excess"] += 1
                    continue
                r = dict(zip(HEADER, values))
                resolved = party.execute(
                    "SELECT payload FROM resolution WHERE row_hash=?", (digest,)
                ).fetchone()
                if resolved is None:
                    raise ValueError("No party resolution found for this source row")
                resolved = json.loads(resolved[0])
                category = recorded_buyer_category(resolved)
                key, key_error = event_key(r)
                date, date_error = sale_date(r["SALE_DATE"])
                pid = parcel_id(r["PARCEL_ID"])
                fingerprints = {role: None for role in ("GRANTEE", "GRANTOR")}
                if resolved["protection_state"] == "cleared_under_dated_mask":
                    for role in fingerprints:
                        if r[role].strip():
                            fingerprints[role] = hmac.new(
                                secret, r[role].strip().encode(), hashlib.sha256
                            ).hexdigest()
                for role, flags in resolved["field_flags_by_role"].items():
                    for flag in flags:
                        roles[role, flag] += 1
                use = housing.get(pid)
                join = (
                    "not_in_current_roll"
                    if pid not in housing
                    else "unknown_current_use"
                    if use is None
                    else "current_housing"
                    if use in HOUSING
                    else "current_nonhousing"
                )
                payload = {
                    "date": date,
                    "date_error": date_error,
                    "qualification": r["QUAL_CODE"].strip(),
                    "instrument": r["INSTRUMENT_TYPE"].strip(),
                    "price": r["SALE_PRICE"].strip(),
                    "buyer_fingerprint": fingerprints["GRANTEE"],
                    "seller_fingerprint": fingerprints["GRANTOR"],
                    "category": category,
                    "protection_state": resolved["protection_state"],
                    "current_housing": use in HOUSING,
                    "current_join_state": join,
                }
                db.execute(
                    "INSERT INTO observation VALUES (?,?,?,?,?,1)",
                    (digest, key, json.dumps(payload), start, lines.number),
                )
                counts["distinct_valid_rows"] += 1
                if key_error:
                    counts[key_error] += 1
                    db.execute(
                        "INSERT INTO exceptions VALUES (?,?,?,?)",
                        (start, lines.number, key_error, digest.hex()),
                    )
                qualified_codes[payload["qualification"]] += 1
                instrument_codes[payload["instrument"]] += 1
                if counts["raw_rows"] % 1000 == 0:
                    db.commit()
        db.execute("CREATE INDEX event_order ON observation(event_key)")
        db.commit()
        ledger = Counter()
        events = Counter()
        joins = Counter()
        db.execute(
            "CREATE TABLE event_ledger(event_key TEXT PRIMARY KEY,summary TEXT) WITHOUT ROWID"
        )
        cursor = db.execute(
            "SELECT event_key,payload FROM observation WHERE event_key IS NOT NULL ORDER BY "
            "event_key"
        )
        for key, group in itertools.groupby(cursor, key=lambda x: x[0]):
            rows = [json.loads(x[1]) for x in group]
            result = summarize_event(rows)
            events["event_keys"] += 1
            if len(rows) > 1:
                events["multirow_event_keys"] += 1
            for flag in result["flags"]:
                events[flag] += 1
            for join in result["current_join_states"]:
                joins[join] += 1
            for scope in ["all_uses"] + (
                ["retained_current_housing"] if result["current_housing"] else []
            ):
                for cohort in result["cohorts"]:
                    ledger[scope, cohort, result["period"], result["category"]] += 1
            db.execute("INSERT INTO event_ledger VALUES (?,?)", (key, json.dumps(result)))
        totals = defaultdict(Counter)
        for (scope, cohort, p, c), n in ledger.items():
            totals[scope, cohort, p][c] += n
        output = {
            "source_rows": dict(counts),
            "current_roll": roll_counts,
            "event_accounting": dict(events),
            "event_current_join_states": dict(joins),
            "cohorts": [
                {
                    "scope": s,
                    "cohort": c,
                    "period": p,
                    "categories": {k: v[k] for k in CATEGORIES},
                    "all": sum(v.values()),
                    "without_unknown": sum(v.values()) - v["unknown"],
                    "single_known": sum(v.values()) - v["unknown"] - v["mixed"],
                    "unknown": v["unknown"],
                    "mixed": v["mixed"],
                }
                for (s, c, p), v in sorted(totals.items())
            ],
            "qualification_distinct_rows": dict(qualified_codes),
            "instrument_distinct_rows": dict(instrument_codes),
            "role_flag_distinct_rows": [
                {"role": r, "flag": f, "rows": n} for (r, f), n in sorted(roles.items())
            ],
            "party_resolution_basis": json.loads(basis),
            "history_sha256": source_hash,
            "current_roll_sha256": sha(current),
        }
        assert (
            counts["raw_rows"]
            == counts["parse_exception_rows"]
            + counts["exact_duplicate_excess"]
            + counts["distinct_valid_rows"]
        )
        db.execute("UPDATE metadata SET state='complete',details=?", (json.dumps(output),))
        db.commit()
        return output
    except BaseException as exc:
        db.rollback()
        db.execute(
            "UPDATE metadata SET state='failed',details=?",
            (json.dumps({"error_type": type(exc).__name__, "observed_counts": dict(counts)}),),
        )
        db.commit()
        raise
    finally:
        party.close()
        db.close()
