"""Adds a sales table to the parcel explorer database: for each named-owner parcel, the number of
recorded sales in 2012-2019, 2020-2022, and 2023-2026 (partial), with all sales and deed sales
counted separately. Copies parcels.sqlite into a new folder and reads the saved Duval and Leon
sale event databases.
"""

from collections import Counter
from datetime import date
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location(
    "parcel_projection_base", Path(__file__).with_name("build.py")
)
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)
from scripts import rebuild_candidate as safe

BASE_RELEASE = "2cb689af242915df3e767cb8401fc73bef1a36a0b868adad02d241d6a3e9034e"
PERIODS = ("2012-2019", "2020-2022", "2023-2026 partial")
OTHER_PERIODS = ("outside_requested_periods", "unassigned_date")
COHORTS = ("all_recorded", "county_deed_candidates")
ORACLES = {
    "duval": {
        "receipt": "data/intermediate/sales-history/duval-sales-events.json",
        "receipt_sha256": "079519c49fc846d0699296d80d83ed80199c79c67fd4d1b726d158512fcaa86f",
        "database_sha256": "e82dfde525920a3207dc452f9e376c10e558a71d62c39349ab451a4454ca66d4",
        "table": "event",
        "column": "result",
        "deed_cohort": "documented_deed_candidates_qualification_unmapped",
    },
    "leon": {
        "receipt": "data/intermediate/sales-history/leon-sales-events.json",
        "receipt_sha256": "5542812adee26607c69114fa2ede469dbe5276691fa8e0d6a5192f756fd55ef0",
        "database_sha256": "1c5123dcae0a1c0f61ced46a1ba56298af9a3777186a6ddfe0aeb7b17836be28",
        "table": "event_ledger",
        "column": "summary",
        "deed_cohort": "documented_01_05_deed_candidates",
    },
}
TRANSFER_COLUMNS = ("county", "parcel_id", "period", "cohort", "event_count")


def event_membership(county, key, summary):
    if (
        county not in ORACLES
        or not isinstance(key, (list, tuple))
        or len(key) != 4
        or (key[0] != county)
    ):
        raise ValueError("Unexpected event namespace or key schema")
    parcel = b.normalize(county, key[1])
    if any(
        not isinstance(v, str) or not v.isascii() or (not v.isdigit()) or (int(v) <= 0)
        for v in key[2:]
    ):
        raise ValueError("Invalid normalized event book/page")
    period = summary.get("period")
    flags = summary.get("flags")
    if (
        period not in PERIODS + OTHER_PERIODS
        or not isinstance(flags, list)
        or any(not isinstance(x, str) for x in flags)
    ):
        raise ValueError("Invalid event period or flags")
    date_problem = bool(
        set(flags)
        & {"conflicting_dates", "missing_or_invalid_date", "missing_or_invalid_sale_date"}
    )
    if date_problem and period != "unassigned_date":
        raise ValueError("Conflicting event has an assigned date period")
    if county == "duval":
        value = summary.get("date")
        if value is not None:
            if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
                raise ValueError("Invalid event date")
            expected = (
                "2012-2019"
                if "2012-01-01" <= value <= "2019-12-31"
                else "2020-2022"
                if "2020-01-01" <= value <= "2022-12-31"
                else "2023-2026 partial"
                if "2023-01-01" <= value <= "2026-12-31"
                else "outside_requested_periods"
            )
            if period != expected:
                raise ValueError("Event date and period disagree")
        elif period != "unassigned_date":
            raise ValueError("Missing event date has an assigned period")
        if type(summary.get("deed_candidate")) is not bool:
            raise ValueError("Missing deed-candidate state")
        deed = summary["deed_candidate"] and value is not None
    else:
        cohorts = summary.get("cohorts")
        allowed = {
            "all_recorded_event_keys",
            "documented_01_05_deed_candidates",
            "documented_01_02_deed_candidates",
            "legacy_Q_deed_candidates_separate",
        }
        if (
            not isinstance(cohorts, list)
            or not set(cohorts) <= allowed
            or "all_recorded_event_keys" not in cohorts
        ):
            raise ValueError("Unknown Leon sales category")
        deed = "documented_01_05_deed_candidates" in cohorts
        if deed and period == "unassigned_date":
            raise ValueError("Undated event cannot be counted in the deed group")
    return (
        parcel,
        period,
        ("all_recorded", "county_deed_candidates") if deed else ("all_recorded",),
    )


def extract(events, county, eligible):
    members = Counter()
    all_events = Counter()
    coverage = Counter()
    any_history = set()
    dated_history = set()
    raw_ids = {}
    for raw_key, raw_summary in events:
        key = json.loads(raw_key) if isinstance(raw_key, str) else raw_key
        summary = json.loads(raw_summary) if isinstance(raw_summary, str) else raw_summary
        parcel, period, cohorts = event_membership(county, key, summary)
        coverage["source_event_keys"] += 1
        for cohort in cohorts:
            all_events[period, cohort] += 1
        if parcel not in eligible:
            continue
        prior = raw_ids.setdefault(parcel, key[1])
        if prior != key[1]:
            raise ValueError("Historical parcel normalization collision")
        any_history.add(parcel)
        coverage["current_public_parcel_event_keys"] += 1
        coverage["current_public_" + period + "_event_keys"] += 1
        if period not in PERIODS:
            continue
        dated_history.add(parcel)
        for cohort in cohorts:
            members[county, parcel, period, cohort] += 1
    coverage["current_public_parcels"] = len(eligible)
    coverage["public_parcels_with_any_retained_event_key"] = len(any_history)
    coverage["public_parcels_with_no_retained_event_key"] = len(eligible) - len(any_history)
    coverage["public_parcels_with_consistent_date_in_requested_periods"] = len(dated_history)
    coverage["public_parcels_without_consistent_date_in_requested_periods"] = len(eligible) - len(
        dated_history
    )
    return (members, all_events, dict(coverage))


def oracle_memberships(eligible):
    members = Counter()
    reports = {}
    hashes = {}
    for county, source in ORACLES.items():
        receipt_path = ROOT / source["receipt"]
        if b.sha(receipt_path) != source["receipt_sha256"]:
            raise ValueError("Sales event summary file hash mismatch")
        receipt = json.loads(receipt_path.read_text())
        path = Path(receipt["private_workdir"]) / "oracle.sqlite"
        if b.sha(path) != source["database_sha256"]:
            raise ValueError("Sales event database hash mismatch")
        with sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True) as conn:
            conn.execute("PRAGMA query_only=ON")
            conn.execute("PRAGMA cache_size=-16384")
            state, details = conn.execute("SELECT state,details FROM metadata").fetchone()
            if state != "complete" or json.loads(details) != receipt["result"]:
                raise ValueError("Sales event database and summary file disagree")
            table, col = (source["table"], source["column"])
            columns = conn.execute("PRAGMA table_info(" + table + ")").fetchall()
            if [r[1] for r in columns] != ["event_key", col] or not columns[0][5]:
                raise ValueError("Unexpected sales event table schema")
            cur = conn.execute("SELECT event_key," + col + " FROM " + table)
            part, all_events, coverage = extract(
                cur, county, {key[1] for key in eligible if key[0] == county}
            )
            members.update(part)
            expected_count = receipt["result"][
                "counts" if county == "duval" else "event_accounting"
            ]["event_keys"]
            if coverage["source_event_keys"] != expected_count:
                raise ValueError("Sales event count differs")
            expected = Counter()
            for row in receipt["result"]["cohorts"]:
                if row["scope"] == "all_uses" and row["cohort"] in {
                    "all_recorded_event_keys",
                    source["deed_cohort"],
                }:
                    expected[
                        row["period"],
                        "all_recorded"
                        if row["cohort"] == "all_recorded_event_keys"
                        else "county_deed_candidates",
                    ] += row["all"]
            if all_events != expected:
                raise ValueError(
                    "County recount by period and deed group differs from the sales event summary"
                )
            if county == "duval":
                dates = conn.execute(
                    "SELECT min(json_extract(result,'$.date')),max(json_extract(result,'$.date'))FROM event WHERE json_extract(result,'$.date')IS NOT NULL"
                ).fetchone()
            else:
                dates = conn.execute(
                    "SELECT min(json_extract(o.payload,'$.date')),max(json_extract(o.payload,'$.date'))FROM observation o JOIN event_ledger e USING(event_key)WHERE json_extract(e.summary,'$.period')!='unassigned_date'"
                ).fetchone()
        if (
            b.sha(path) != source["database_sha256"]
            or b.sha(receipt_path) != source["receipt_sha256"]
        ):
            raise ValueError("Sales event inputs changed during build")
        public_counts = []
        for period in PERIODS:
            for cohort in COHORTS:
                selected = [(key, n) for key, n in part.items() if key[2:] == (period, cohort)]
                public_counts.append(
                    {
                        "period": period,
                        "cohort": cohort,
                        "distinct_current_public_parcels": len(selected),
                        "retained_event_keys": sum(n for _, n in selected),
                    }
                )
        reports[county] = {
            "coverage": coverage,
            "public_period_counts": public_counts,
            "full_county_recount": [
                {"period": p, "cohort": c, "event_keys": n}
                for (p, c), n in sorted(all_events.items())
            ],
            "minimum_observed_consistent_event_date": dates[0],
            "maximum_observed_consistent_event_date": dates[1],
            "native_deed_cohort": source["deed_cohort"],
            "source_snapshot_not_completeness_guarantee": True,
        }
        hashes[county] = {
            "accepted_receipt_sha256": source["receipt_sha256"],
            "oracle_database_sha256": source["database_sha256"],
        }
    return (members, reports, hashes)


def extend(base_manifest, destination):
    base_manifest = Path(base_manifest).absolute()
    destination = Path(destination).absolute()
    if destination == ROOT or ROOT in destination.parents:
        raise ValueError("Output directory must be outside the project")
    base_raw = base_manifest.read_bytes()
    m = json.loads(base_raw)
    if (
        m["parcel_release_id"] != BASE_RELEASE
        or hashlib.sha256(
            b.encoded({k: v for k, v in m.items() if k != "parcel_release_id"})
        ).hexdigest()
        != BASE_RELEASE
    ):
        raise ValueError("Base parcel geometry release mismatch")
    database = base_manifest.with_name("parcels.sqlite")
    if b.sha(database) != m["database_sha256"]:
        raise ValueError("Geometry base database mismatch")
    source = sqlite3.connect(f"file:{database}?mode=ro&immutable=1", uri=True)
    source.execute("PRAGMA query_only=ON")
    try:
        eligible = set(source.execute("SELECT county,parcel_id FROM public_parcel"))
        members, reports, hashes = oracle_memberships(eligible)
        with safe.directory(destination.parent) as parent:
            os.mkdir(destination.name, 448, dir_fd=parent)
            fd = os.open(
                destination.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent
            )
            try:
                target = sqlite3.connect(f"/proc/self/fd/{fd}/parcels.sqlite")
                try:
                    source.backup(target)
                    target.executescript(
                        "CREATE TABLE parcel_transfer(county TEXT NOT NULL,parcel_id TEXT NOT "
                        "NULL,period TEXT NOT NULL,cohort TEXT NOT NULL,event_count INTEGER NOT "
                        "NULL CHECK(event_count>0),PRIMARY "
                        "KEY(county,parcel_id,period,cohort))WITHOUT ROWID;CREATE INDEX "
                        "parcel_transfer_scope ON parcel_transfer(period,cohort,county,parcel_id);"
                    )
                    target.executemany(
                        "INSERT INTO parcel_transfer VALUES(?,?,?,?,?)",
                        [(*key, n) for key, n in sorted(members.items())],
                    )
                    target.commit()
                    target.execute("VACUUM")
                    if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise ValueError("Period projection integrity failed")
                    if (
                        target.execute("SELECT count(*)FROM public_parcel").fetchone()[0]
                        != len(eligible)
                        or target.execute(
                            "SELECT count(*)FROM parcel_transfer t LEFT JOIN public_parcel p "
                            "USING(county,parcel_id)WHERE p.parcel_id IS NULL"
                        ).fetchone()[0]
                    ):
                        raise ValueError(
                            "Transfer rows reference parcels missing from the public table"
                        )
                finally:
                    target.close()
                out = {
                    k: v for k, v in m.items() if k not in {"parcel_release_id", "database_sha256"}
                }
                out["database_sha256"] = hashlib.sha256(
                    safe.read_at(fd, "parcels.sqlite")
                ).hexdigest()
                out["source_hashes"] = {
                    **m["source_hashes"],
                    "transfer_transform": b.sha(Path(__file__)),
                    "geometry_base_manifest": hashlib.sha256(base_raw).hexdigest(),
                    "transfer_oracles": hashes,
                }
                out["transfers"] = {
                    "version": "public-parcel-transfer-membership-v1",
                    "columns": list(TRANSFER_COLUMNS),
                    "periods": list(PERIODS),
                    "cohorts": {
                        "all_recorded": "Sales with consistent dates, grouped by parcel and deed "
                        "book/page, with every deed type and qualification code",
                        "county_deed_candidates": "Sales with a documented deed or title code, "
                        "chosen separately for each county; "
                        "qualification code coverage differs by county",
                    },
                    "counties": reports,
                    "basis": "The parcel, as currently listed, had a recorded transfer in this "
                    "period; this does not mean its current owner group bought it then.",
                    "limitations": [
                        "Current housing status, public-name eligibility and January 2026 owner "
                        "groups are applied back in time; housing use and owner at the time of "
                        "sale are not known.",
                        "Leon sales use documented qualification codes 01–05 plus deed or title "
                        "codes; older Duval deed qualification codes are not mapped. These are not "
                        "confirmed purchases or buyers.",
                        "Only sales with consistent valid dates are used in period filters; "
                        "conflicting, missing or out-of-period sales stay in the coverage counts.",
                        "A parcel with no recorded sale may still have had activity. The latest "
                        "date seen does not mean records are complete through that date.",
                        "Unequal period lengths and partial 2026: counts are not annualized and do "
                        "not show COVID effects.",
                        "No party names, buyer category, book/page or source event identifiers are "
                        "published.",
                    ],
                }
                out["limitations"] = [*m["limitations"], *out["transfers"]["limitations"]]
                out["parcel_release_id"] = hashlib.sha256(b.encoded(out)).hexdigest()
                safe.write_at(fd, "manifest.json", b.encoded(out) + b"\n")
                os.chmod("parcels.sqlite", 256, dir_fd=fd)
                os.chmod("manifest.json", 256, dir_fd=fd)
            finally:
                os.close(fd)
        if b.sha(database) != m["database_sha256"] or base_manifest.read_bytes() != base_raw:
            raise ValueError("Base parcel files changed during build")
        return out
    finally:
        source.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--base-manifest", type=Path, required=True)
    p.add_argument("--destination", type=Path, required=True)
    a = p.parse_args()
    m = extend(a.base_manifest, a.destination)
    print(
        json.dumps(
            {
                "parcel_release_id": m["parcel_release_id"],
                "database_sha256": m["database_sha256"],
                "transfers": m["transfers"],
            },
            indent=2,
        )
    )
