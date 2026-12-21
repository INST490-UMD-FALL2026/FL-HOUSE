"""Builds a database of Duval sale events from the staged sales rows: groups rows into sales by
parcel and book/page, puts each sale in a period, marks deed sales, matches them to the state
sales file's qualification codes, and notes whether the parcel is housing today. Writes a SQLite
file to a new private work folder.
"""

from collections import Counter, defaultdict
from datetime import date
import csv, hashlib, io, itertools, json, os, re, sqlite3, zipfile
from pathlib import Path

DEEDS = {"WD", "SW", "QC", "TD", "CT"}
HOUSING = {"001", "002", "003", "004", "005", "008"}
CATEGORIES = (
    "individual",
    "business",
    "trust_estate",
    "government",
    "other_organization",
    "mixed",
    "unknown",
)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(1048576), b""):
            h.update(b)
    return h.hexdigest()


def book_page(value):
    value = (value or "").strip()
    return str(int(value)) if re.fullmatch("[0-9]+", value) and int(value) > 0 else None


def key_for(county, parcel, book, page):
    if county != "duval":
        raise ValueError("Duval sales history only accepts Duval parcels")
    if not isinstance(parcel, str) or not parcel.strip():
        return (None, "missing_parcel")
    b, p = (book_page(book), book_page(page))
    if b is None or p is None:
        return (None, "invalid_or_incomplete_book_page")
    return (("duval", parcel, b, p), None)


def period(value):
    if value is None:
        return "unassigned_date"
    if "2012-01-01" <= value <= "2019-12-31":
        return "2012-2019"
    if "2020-01-01" <= value <= "2022-12-31":
        return "2020-2022"
    if "2023-01-01" <= value <= "2026-12-31":
        return "2023-2026 partial"
    return "outside_requested_periods"


def event_summary(rows):
    dates = set()
    flags = []
    for r in rows:
        value = r["sale_date"]
        if value is not None and (
            not isinstance(value, str) or date.fromisoformat(value).isoformat() != value
        ):
            raise ValueError("Invalid staged ISO date")
        if r.get("county") != "duval":
            raise ValueError("Mixed county group")
        if r.get("buyer_present"):
            raise ValueError("Unexpected direct-buyer source; it needs its own handling")
        dates.add(value)
    if len(dates) > 1:
        flags.append("conflicting_dates")
    if None in dates:
        flags.append("missing_or_invalid_sale_date")
    value = next(iter(dates)) if len(dates) == 1 and None not in dates else None
    instruments = {r.get("instrument_type", "") for r in rows}
    quals = {r.get("qualification_code", "") for r in rows}
    if len(instruments) > 1:
        flags.append("conflicting_county_instrument")
    if len(quals) > 1:
        flags.append("conflicting_unmapped_county_qualification")
    if len(rows) > 1:
        flags.append("multiple_distinct_county_rows")
    return {
        "date": value,
        "period": period(value),
        "flags": flags,
        "county_qualification_codes": sorted(quals),
        "instrument_codes": sorted(instruments),
        "deed_candidate": len(instruments) == 1 and instruments <= DEEDS,
        "buyer_category": "unknown",
        "buyer_evidence": "no_direct_buyer_in_retained_county_history; no derivation attempted",
        "lineage_state": "unassessed",
    }


def sdf_decision(event, records):
    if not records:
        return {
            "status": "no_sdf_key",
            "eligible_broad": False,
            "eligible_narrow": False,
            "codes": [],
        }
    if event["date"] is None:
        return {
            "status": "county_date_unassigned",
            "eligible_broad": False,
            "eligible_narrow": False,
            "codes": [],
        }
    matched = [r for r in records if r["month"] == event["date"][:7]]
    if not matched:
        return {
            "status": "sale_month_mismatch",
            "eligible_broad": False,
            "eligible_narrow": False,
            "codes": [],
        }
    codes = sorted({r["code"] for r in matched})
    if len(codes) != 1:
        return {
            "status": "conflicting_sdf_qualification",
            "eligible_broad": False,
            "eligible_narrow": False,
            "codes": codes,
        }
    eligible = event["deed_candidate"]
    return {
        "status": "exact_key_month_link",
        "eligible_broad": eligible and codes[0] in {"01", "02", "03", "04", "05"},
        "eligible_narrow": eligible and codes[0] in {"01", "02"},
        "codes": codes,
        "county_code_agreement": event["county_qualification_codes"] == codes,
        "sdf_observations": len(matched),
    }


def current_stock(path):
    uses = defaultdict(set)
    counts = Counter()
    with zipfile.ZipFile(path) as z:
        if len(z.namelist()) != 1:
            raise ValueError("Explicit single current-stock member required")
        with z.open(z.namelist()[0]) as f:
            for raw in f:
                if not raw.startswith(b"00001|"):
                    continue
                cells = raw.decode("cp1252").rstrip("\r\n").split("|")
                counts["parcel_record_rows"] += 1
                if len(cells) < 13 or not cells[1].strip():
                    raise ValueError("Malformed current-stock parcel record")
                code = cells[12].strip()
                use = "0" + code[:2] if re.fullmatch("[0-9]{4}", code) else None
                uses[cells[1].strip()].add(use)
    result = {}
    for pid, values in uses.items():
        value = next(iter(values)) if len(values) == 1 else None
        state = "housing" if value in HOUSING else "unknown_use" if value is None else "nonhousing"
        result[pid] = state
        counts[state] += 1
        if len(values) > 1:
            counts["conflicting_current_use_ids"] += 1
    counts["unique_parcels"] = len(result)
    return (result, dict(counts))


def load_sdf(conn, path, source, expected):
    if sha(path) != expected:
        raise ValueError("SDF source hash mismatch")
    counts = Counter()
    with zipfile.ZipFile(path) as z:
        if len(z.namelist()) != 1:
            raise ValueError("Single SDF member required")
        member = z.namelist()[0]
        with z.open(member) as f:
            for number, r in enumerate(
                csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")), 2
            ):
                counts["rows"] += 1
                if r["CO_NO"].strip() != "26":
                    raise ValueError("Unexpected SDF county")
                key, error = key_for("duval", r["PARCEL_ID"], r["OR_BOOK"], r["OR_PAGE"])
                try:
                    month = date(int(r["SALE_YR"]), int(r["SALE_MO"]), 1).strftime("%Y-%m")
                except (ValueError, TypeError):
                    month = None
                if error or month is None:
                    counts["invalid_key_or_month"] += 1
                    conn.execute(
                        "INSERT INTO sdf_exceptions VALUES (?,?,?)",
                        (source, number, error or "invalid_month"),
                    )
                    continue
                values = (json.dumps(key), month, r["QUAL_CD"].strip())
                identity = hashlib.sha256(json.dumps(values).encode()).hexdigest()
                conn.execute(
                    "INSERT INTO sdf VALUES (?,?,?,?,?,?,?)",
                    (source, values[0], month, values[2], number, identity, expected),
                )
    counts["distinct_key_month_code"] = conn.execute(
        "SELECT count(DISTINCT fingerprint) FROM sdf WHERE source=?", (source,)
    ).fetchone()[0]
    counts["repeated_key_month_code_excess"] = (
        counts["rows"] - counts["invalid_key_or_month"] - counts["distinct_key_month_code"]
    )
    return {"source": source, "sha256": expected, "member": member, "counts": dict(counts)}


def run(stage_path, current_path, sdf_sources, work, *, history_sha256, current_sha256):
    if len({s["id"] for s in sdf_sources}) != len(sdf_sources) or len(
        {s["sha256"] for s in sdf_sources}
    ) != len(sdf_sources):
        raise ValueError("Duplicate SDF source identity")
    if sha(current_path) != current_sha256:
        raise ValueError("Current stock hash mismatch")
    stage = sqlite3.connect(f"file:{Path(stage_path).resolve()}?mode=ro", uri=True)
    stage.execute("PRAGMA cache_size=-16384")
    stage.execute("PRAGMA temp_store=FILE")
    src = stage.execute(
        "SELECT id,sha256,manifest,state,committed_occurrences FROM source WHERE sha256=?",
        (history_sha256,),
    ).fetchone()
    if src is None or src[3] != "complete":
        raise ValueError("Complete exact history source required")
    manifest = json.loads(src[2])
    if manifest["county"] != "duval" or sha(manifest["path"]) != history_sha256:
        raise ValueError("County/source identity mismatch")
    raw_occurrences = stage.execute(
        "SELECT count(*) FROM occurrence WHERE source=?", (src[0],)
    ).fetchone()[0]
    if raw_occurrences != src[4]:
        raise ValueError("Source row counts do not add up")
    work = Path(work)
    work.mkdir(mode=448, exist_ok=False)
    path = work / "oracle.sqlite"
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 384)
    os.close(fd)
    db = sqlite3.connect(path)
    db.executescript(
        "PRAGMA cache_size=-16384; PRAGMA temp_store=FILE; CREATE TABLE metadata(state "
        "TEXT,details TEXT); INSERT INTO metadata VALUES ('loading','{}'); CREATE TABLE "
        "event(event_key TEXT PRIMARY KEY,result TEXT); CREATE TABLE exceptions(source_row_sha256 "
        "TEXT,reason TEXT); CREATE TABLE sdf(source TEXT,event_key TEXT,month TEXT,code "
        "TEXT,row_number INTEGER,fingerprint TEXT,source_sha256 TEXT); CREATE TABLE "
        "sdf_exceptions(source TEXT,row_number INTEGER,reason TEXT);"
    )
    db.commit()
    counts = Counter()
    cohorts = Counter()
    joins = Counter()
    sdf_states = Counter()
    years = Counter()
    try:
        stock, stock_counts = current_stock(current_path)
        sdf_receipts = [load_sdf(db, Path(s["path"]), s["id"], s["sha256"]) for s in sdf_sources]
        db.execute("CREATE INDEX sdf_lookup ON sdf(event_key,source)")
        db.commit()
        cursor = stage.execute(
            "SELECT parcel,book,page,payload,hash FROM observation WHERE source=? AND "
            "county='duval' ORDER BY parcel,book,page",
            (src[0],),
        )
        for triple, group in itertools.groupby(cursor, key=lambda x: x[:3]):
            rows = []
            row_hashes = []
            for _, _, _, payload, h in group:
                counts["distinct_county_rows"] += 1
                rows.append(json.loads(payload))
                row_hashes.append(h.hex())
            counts["largest_distinct_rows_per_key"] = max(
                counts["largest_distinct_rows_per_key"], len(rows)
            )
            key, error = key_for("duval", *triple)
            if error or any(not r for r in rows):
                reason = "malformed_county_row" if any(not r for r in rows) else error
                counts["excluded_" + reason] += len(rows)
                db.executemany(
                    "INSERT INTO exceptions VALUES (?,?)", [(h, reason) for h in row_hashes]
                )
                continue
            result = event_summary(rows)
            counts["event_keys"] += 1
            for flag in result["flags"]:
                counts[flag] += 1
            state = stock.get(key[1], "not_in_current_stock")
            joins[state] += 1
            result["current_stock_state"] = state
            if result["date"]:
                years[result["date"][:4]] += 1
                counts["sale_after_filename_label_only"] += result["date"] > "2026-09-01"
            qualified = ["all_recorded_event_keys"]
            if result["date"] and result["deed_candidate"]:
                qualified.append("documented_deed_candidates_qualification_unmapped")
            skey = json.dumps(key)
            matches = defaultdict(list)
            for source, month, code, line in db.execute(
                "SELECT source,month,code,row_number FROM sdf WHERE event_key=?", (skey,)
            ):
                matches[source].append({"month": month, "code": code, "row": line})
            result["sdf"] = {}
            for s in sdf_sources:
                decision = sdf_decision(result, matches[s["id"]])
                result["sdf"][s["id"]] = decision
                sdf_states[s["id"], decision["status"]] += 1
                if decision["eligible_broad"]:
                    qualified.append(s["id"] + "_linked_01_05_deed_candidates")
                if decision["eligible_narrow"]:
                    qualified.append(s["id"] + "_linked_01_02_deed_candidates")
            codes = [
                d["codes"] for d in result["sdf"].values() if d["status"] == "exact_key_month_link"
            ]
            result["sdf_revision_code_conflict"] = len(codes) > 1 and any(
                x != codes[0] for x in codes[1:]
            )
            counts["preliminary_final_code_conflict_events"] += result["sdf_revision_code_conflict"]
            for scope in ["all_uses"] + (
                ["retained_current_housing"] if state == "housing" else []
            ):
                for cohort in qualified:
                    cohorts[scope, cohort, result["period"]] += 1
            result["county_source_row_hashes"] = row_hashes
            result["source_id"] = src[0]
            result["source_sha256"] = history_sha256
            db.execute(
                "INSERT INTO event VALUES (?,?)", (skey, json.dumps(result, separators=(",", ":")))
            )
            if counts["event_keys"] % 5000 == 0:
                db.commit()
        expected_distinct = stage.execute(
            "SELECT count(*) FROM observation WHERE source=?", (src[0],)
        ).fetchone()[0]
        if counts["distinct_county_rows"] != expected_distinct:
            raise ValueError("Source county or distinct row counts do not match")
        counts["raw_sale_occurrences"] = raw_occurrences
        counts["exact_duplicate_excess"] = raw_occurrences - counts["distinct_county_rows"]
        assert counts["event_keys"] == sum(joins.values())
        output = {
            "counts": dict(counts),
            "current_stock": stock_counts,
            "event_current_stock": dict(joins),
            "source_manifest": manifest,
            "sdf_sources": sdf_receipts,
            "sdf_event_statuses": [
                {"source": s, "status": st, "events": n}
                for (s, st), n in sorted(sdf_states.items())
            ],
            "cohorts": [
                {
                    "scope": scope,
                    "cohort": cohort,
                    "period": p,
                    "all": n,
                    "without_unknown": 0,
                    "single_known": 0,
                    "mixed": 0,
                    "unknown": n,
                    "business_share_without_unknown": None,
                }
                for (scope, cohort, p), n in sorted(cohorts.items())
            ],
            "consistently_dated_event_years": dict(sorted(years.items())),
            "current_stock_sha256": current_sha256,
        }
        for s in sdf_sources:
            status = db.execute(
                "SELECT count(*) FROM sdf WHERE source=? AND event_key NOT IN (SELECT event_key "
                "FROM event)",
                (s["id"],),
            ).fetchone()[0]
            output["sdf_sources"][next(i for i, x in enumerate(sdf_sources) if x["id"] == s["id"])][
                "sdf_rows_without_valid_county_event_key"
            ] = status
        db.execute("UPDATE metadata SET state='complete',details=?", (json.dumps(output),))
        db.commit()
        return output
    except BaseException as exc:
        db.rollback()
        db.execute(
            "UPDATE metadata SET state='failed',details=?",
            (json.dumps({"safe_error_type": type(exc).__name__, "observed_counts": dict(counts)}),),
        )
        db.commit()
        raise
    finally:
        stage.close()
        db.close()
