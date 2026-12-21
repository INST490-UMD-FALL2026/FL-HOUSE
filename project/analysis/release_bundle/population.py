"""Remakes the owner-name population summary (population.json) for the current data release by
reading every parcel from the database and the state property roll, hiding names on protected
parcels, and running owner-profiles/population_summary.py. Checks that only the unmapped-parcel
counts differ from the previous version.
"""

from collections import Counter, defaultdict
from pathlib import Path
import csv, gzip, hashlib, importlib.util, io, json, re, time, zipfile

ROOT = Path(__file__).resolve().parents[2]
from scripts import rebuild_candidate as safe
from analysis.rebuild import database
from config import sources, use_codes

PINS = {
    "capture": "42cdb73ab2442eb9ac9eaf6780aa74514b76ba4f60cac0468d25ec5fbb2ffaa2",
    "capture_manifest": "f26898c122b02c18a5732df47c53b72b03d30b1c888b21d6fa01f2a2d1b09e4f",
    "county-duval": "723357d2dc34d97dbd68612e23a9fec196cb0f279cc0f3e564dbea645b1fc628",
    "county-leon": "a501bfbaaad977334134616335407c6707e268872c754ef8601be2be8077944b",
    "leon-mask-historical": "b28bb26bf1185f46032d9aa31206ba18ea8a551a480f479c9f25077705a61a7e",
    "leon-mask-current": "524529336e34d351b09e0bad257698ec7d43f2d5dfc92760726f45d185b5e89f",
    "dor-nal-duval": "aa6d3d89e2d47dba042077433e3b869d32f1df21fcbbb0defc93a7b1c2f6d896",
    "dor-nal-leon": "25e94fa001b1857df891aaac5cd8e4c042817f021e98cd96f7e2f1efda4f56c9",
}
CODE_PINS = {
    "analysis/owner-profiles/population_summary.py": "43be849fba0795367509b29d5cb20f2ec1ef8e422d44a1b6eff59a91683f9d08",
    "pipeline/normalize/names.py": "c7edcff0fdb09413f484cb777395c42688c7bd156e462dd76ec3c52b12cb30d7",
    "pipeline/normalize/classifications.py": "1e4580d3a21446735621a33922a840768e9a725320fe55f0c947b48b18af83ac",
    "config/use_codes.py": "947f39ab6efb675cdf73ad67a63d42327a6611a46ba762f199915675c08c82c2",
    "config/sources.py": "b0e96fdc422e2dc1ef045bf366fe5f9418ac41c253609773fcfb4a5a89cff9ae",
}
C_POPULATION_SHA = "28fd51dff8194cb37e1563e15b70d0d7e8aa87ae5b64e2952d736a9c9659533c"
POPULATION_FIELDS = {
    "official_code_definitions",
    "population",
    "population_id",
    "release_id",
    "schema_version",
    "source_archive_sha256",
    "source_periods",
    "source_public_projection_sha256",
}


def digest(path):
    path = Path(path)
    with safe.directory(path.parent) as fd:
        return database.hash_at(fd, path.name)[0]


def encoded(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode()


def key(county, value):
    if county not in {"duval", "leon"} or not isinstance(value, str) or (not value.strip()):
        raise ValueError("Invalid county/parcel source key")
    value = value.strip().upper()
    return value.replace(" ", "") if county == "duval" else value


def placeholder(value):
    text = (value or "").strip().upper()
    return bool(text) and (
        text
        in {
            "PROTECTED",
            "CONFIDENTIAL",
            "SECURE",
            "REDACTED",
            "WITHHELD",
            "SECURE RECORD",
            "SECURE OWNER",
        }
        or "CONFIDENTIAL" in text
        or "FS#119" in text
        or text.startswith("FS 119")
    )


def county_masks(duval, leon, historical, current):
    keys = {"duval": set(), "leon": set()}
    masks = {"duval": set(), "leon": set()}
    with zipfile.ZipFile(duval) as archive:
        members = [n for n in archive.namelist() if not n.endswith("/")]
        if len(members) != 1:
            raise ValueError("Unexpected retained Duval archive")
        with archive.open(members[0]) as stream:
            for line in io.TextIOWrapper(stream, encoding="utf-8-sig", errors="strict"):
                parts = line.rstrip("\r\n").split("|")
                if len(parts) < 3 or parts[0] not in {"00001", "00003"}:
                    continue
                pid = key("duval", parts[1])
                if parts[0] == "00001":
                    if len(parts) != 31:
                        raise ValueError("Retained Duval parcel layout changed")
                    keys["duval"].add(pid)
                    if parts[6].strip().upper() == "Y":
                        masks["duval"].add(pid)
                elif parts[0] == "00003" and len(parts) > 3 and placeholder(parts[3]):
                    masks["duval"].add(pid)
    with Path(leon).open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            pid = key("leon", row["TAXID"])
            keys["leon"].add(pid)
            if row.get("SECURE", "").strip().upper() == "S" or any(
                placeholder(row.get(f)) for f in ["OWNER1", "OWNER1A", "OWNER2"]
            ):
                masks["leon"].add(pid)
    for path in [historical, current]:
        body = json.loads(Path(path).read_text())
        if body.get("exceededTransferLimit"):
            raise ValueError("Incomplete retained mask response")
        masks["leon"].update(key("leon", f["attributes"]["TAXID"]) for f in body["features"])
    return (keys, masks)


def source_paths():
    repo = ROOT.parent
    return {
        "capture": ROOT / "analysis/investigation-atlas/snapshot.jsonl.gz",
        "capture_manifest": ROOT / "analysis/investigation-atlas/snapshot-manifest.json",
        "county-duval": repo
        / "project/data/raw/duval-county-2026-09/duval-real-estate-uncertified-2026-09-01.zip",
        "county-leon": repo
        / "project/data/raw/leon-county-2026-09-28/tlcgis_parnal_attributes.csv",
        "leon-mask-historical": repo
        / "project/data/raw/county-checks-2026-09-30/leon/protected-ids.json",
        "leon-mask-current": ROOT
        / "data/raw/leon-protected-2026-11-12/leon-current-secure-taxids.json",
        **{
            "dor-nal-" + c: Path(sources.resolve_local(sources.get("dor-nal-" + c)))
            for c in ["duval", "leon"]
        },
    }


def projected_geography(county, tract, membership, use_code, released):
    derived = (
        county == "duval"
        and tract == "12031010600"
        and (membership == "yes")
        and (use_code in {"001", "002", "003", "004", "005", "008"})
    )
    if derived:
        if tract in released or released.get("12031010602") != "duval":
            raise ValueError("Conditions for the tract correction changed")
        return (True, True)
    return (tract in released, False)


def unchanged_except_unmapped(old, new, path=()):
    if isinstance(old, dict):
        if not isinstance(new, dict) or set(old) != set(new):
            raise ValueError("Population public field set changed")
        for name, value in old.items():
            unchanged_except_unmapped(value, new[name], path + (name,))
    elif isinstance(old, list):
        if not isinstance(new, list) or len(old) != len(new):
            raise ValueError("Population list/rank membership changed")
        for i, (left, right) in enumerate(zip(old, new, strict=True)):
            unchanged_except_unmapped(left, right, path + (i,))
    elif old != new:
        if (
            not path
            or path[-1] != "unmapped_parcels"
            or type(old) is not int
            or (type(new) is not int)
            or (not old >= new == 0)
        ):
            raise ValueError("Population changed in fields other than unmapped_parcels")


def build(c_data, d_data, c_population, release_id, main_sha):
    import psycopg
    from psycopg.rows import dict_row

    start = time.monotonic()
    paths = source_paths()
    for name, path in paths.items():
        if digest(path) != PINS[name]:
            raise ValueError("Saved population input does not match its recorded hash")
    for name, expected in CODE_PINS.items():
        if digest(ROOT / name) != expected:
            raise ValueError("Population code changed since it was recorded")
    module_path = ROOT / "analysis/owner-profiles/population_summary.py"
    spec = importlib.util.spec_from_file_location("release_population_kernel", module_path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    county_keys, masks = county_masks(
        paths["county-duval"],
        paths["county-leon"],
        paths["leon-mask-historical"],
        paths["leon-mask-current"],
    )
    if {c: len(v) for c, v in masks.items()} != {"duval": 1400, "leon": 1739}:
        raise ValueError("Number of protected parcels changed")
    frozen = {}
    with gzip.open(paths["capture"], "rt") as stream:
        for line in stream:
            row = json.loads(line)
            if row["kind"] != "parcel":
                continue
            k = (row["county"], key(row["county"], row["parcel_id"]))
            if k in frozen:
                raise ValueError("Duplicate capture key")
            frozen[k] = (
                row["tract_geoid"],
                row["housing_membership"],
                row["use_code"],
                row["units"],
                row["owner_type"],
                row["rental_status"],
                row["classification_version"],
                row["snapshot_id"],
            )
    if len(frozen) != 515892:
        raise ValueError("Full captured population changed")
    nal = {}
    for county in ["duval", "leon"]:
        with zipfile.ZipFile(paths["dor-nal-" + county]) as archive:
            members = [n for n in archive.namelist() if n.lower().endswith(".csv")]
            if len(members) != 1:
                raise ValueError("Unexpected retained NAL archive")
            with archive.open(members[0]) as stream:
                for row in csv.DictReader(
                    io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")
                ):
                    pid = key(county, row["PARCEL_ID"])
                    k = (county, pid)
                    if k in nal:
                        raise ValueError("Duplicate retained NAL key")
                    name = (
                        None
                        if pid in masks[county]
                        else (row.get("OWN_NAME") or "").strip() or None
                    )
                    block = (row.get("CENSUS_BK") or "").strip()
                    tract = block[:11] if block.isdigit() and len(block) >= 11 else None
                    nal[k] = (
                        name,
                        use_codes.normalize_dor_code(row.get("DOR_UC")) or "unknown",
                        m.units(row.get("NO_RES_UNTS")),
                        tract,
                    )
    if set(nal) != set(frozen):
        raise ValueError("NAL and captured populations differ")
    groups = c_data["groups"]
    released = {t["tract_geoid"]: t["county"] for t in d_data["tracts"]}
    if groups != d_data["groups"]:
        raise ValueError("Public group definition changed")
    lookup = m.public_keys(groups)
    observed_public = {c: defaultdict(m.counts) for c in ["duval", "leon"]}
    seen = set()
    rows = []
    derived = Counter()
    known_derived_units = 0
    observed = Counter()
    query = "SELECT county,parcel_id,tract_geoid,housing_membership,dor_use_code AS use_code,units,owner_type,rental_status,classification_version,snapshot_id,CASE WHEN(county='duval'AND parcel_id=ANY(%s))OR(county='leon'AND parcel_id=ANY(%s))THEN NULL ELSE owner_name_raw END recorded_name FROM parcel WHERE build_id=%s ORDER BY county,parcel_id,snapshot_id"
    with psycopg.connect("dbname=fl_house_dev host=/run/postgresql connect_timeout=10") as conn:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.read_only = True
        transaction = conn.execute(
            "SELECT current_setting('transaction_read_only'),current_setting('transaction_isolation')"
        ).fetchone()
        if transaction != ("on", "repeatable read"):
            raise ValueError("Read-only repeatable source snapshot required")
        with conn.cursor(name="release_population_all", row_factory=dict_row) as cur:
            cur.itersize = 2000
            cur.execute(
                query, (sorted(masks["duval"]), sorted(masks["leon"]), "2026-11-10-dor-2026f")
            )
            for row in cur:
                c = row["county"]
                pid = key(c, row["parcel_id"])
                k = (c, pid)
                if k in seen or k not in frozen:
                    raise ValueError("DB/capture key mismatch")
                seen.add(k)
                current = (
                    row["tract_geoid"],
                    row["housing_membership"],
                    row["use_code"] or "unknown",
                    row["units"],
                    row["owner_type"] or "unknown",
                    row["rental_status"] or "unknown",
                    row["classification_version"],
                    row["snapshot_id"],
                )
                if current != frozen[k]:
                    raise ValueError("Database and saved capture differ before tract mapping")
                if (row["recorded_name"], current[2], row["units"], row["tract_geoid"]) != nal[k]:
                    raise ValueError(
                        "DB/retained NAL name/use/units/tract mismatch before geography"
                    )
                mapped, changed = projected_geography(
                    c, row["tract_geoid"], row["housing_membership"], current[2], released
                )
                protected = pid in masks[c]
                observed[c + "/all_rows"] += 1
                observed[c + "/protected_rows"] += protected
                if changed:
                    derived[c] += 1
                    known_derived_units += row["units"] or 0
                    if protected:
                        observed["derived_protected"] += 1
                if not protected and current[2] in m.BASELINE_CODES:
                    gid = lookup.get((current[4], m.names.match_key(row["recorded_name"] or "")))
                    if gid is not None:
                        if changed:
                            raise ValueError(
                                "Corrected tract parcels unexpectedly include a public named group"
                            )
                        m.add(observed_public[c][gid], row["units"], mapped)
                rows.append(
                    {
                        "county": c,
                        "parcel_id": pid,
                        "recorded_name": row["recorded_name"],
                        "owner_type": current[4],
                        "protected": protected,
                        "use_code": current[2],
                        "units": row["units"],
                        "mapped_tract": mapped,
                        "county_key_present": pid in county_keys[c],
                        "record_assigned_mapped": row["tract_geoid"] in released,
                    }
                )
    if seen != set(frozen) or derived != {"duval": 24} or known_derived_units != 24:
        raise ValueError("Row counts for the corrected tract parcels do not add up")
    old_summary = m.summarize(
        ({**r, "mapped_tract": r["record_assigned_mapped"]} for r in rows), groups
    )
    if old_summary != c_population["population"]:
        raise ValueError("Full population recount differs from the previous release")
    summary = m.summarize(iter(rows), groups)
    unchanged_except_unmapped(old_summary, summary)
    fields = {
        "parcels": "housing_parcels",
        "known_units": "housing_units_known_sum",
        "missing_units_parcels": "housing_units_missing_parcels",
        "zero_units_parcels": "housing_units_zero_parcels",
    }
    public_counts = {}
    for c in ["duval", "leon"]:
        expected = next(x["counts"] for x in d_data["counties"] if x["county"] == c)
        for field, old in fields.items():
            if (
                summary["counties"][c]["baseline_six_codes"]["all_included_counts"][field]
                != expected[old]
            ):
                raise ValueError("Current population county counts do not add up")
        expected_public = {
            g["id"]: g["counties"][c]
            for g in groups
            if c in g["counties"] and g["counties"][c]["housing_parcels"] > 0
        }
        if set(observed_public[c]) != set(expected_public):
            raise ValueError("Public population ID membership changed")
        for gid, counts in observed_public[c].items():
            if any(counts[field] != expected_public[gid][old] for field, old in fields.items()):
                raise ValueError("Public population count changed")
        for scope in ["baseline_six_codes", "expanded_eight_codes"]:
            if summary["counties"][c][scope]["all_included_counts"]["unmapped_parcels"] != 0:
                raise ValueError("Current population still has unmapped parcels")
        public_counts[c] = len(expected_public)
    for name, path in paths.items():
        if digest(path) != PINS[name]:
            raise ValueError("Population source changed during full recount")
    for name, expected in CODE_PINS.items():
        if digest(ROOT / name) != expected:
            raise ValueError("Population code changed during full recount")
    body = {k: v for k, v in c_population.items() if k != "population_id"}
    body.update(release_id=release_id, source_public_projection_sha256=main_sha, population=summary)
    body["population_id"] = hashlib.sha256(encoded(body)).hexdigest()
    if set(body) != POPULATION_FIELDS:
        raise ValueError("Population public schema changed")
    receipt = {
        "status": "Full recount of all rows passed",
        "all_source_rows": len(seen),
        "source_observations": dict(observed),
        "all_raw_DB_NAL_capture_fields_equal_before_geography": True,
        "C_population_full_replay_exact": True,
        "derived_assignment_records": dict(derived),
        "derived_known_units": known_derived_units,
        "all_public_group_ids_and_counts_unchanged": public_counts,
        "source_hashes": PINS,
        "code_hashes": CODE_PINS,
        "county_mask_counts": {c: len(v) for c, v in masks.items()},
        "read_only_transaction": list(transaction),
        "seconds": round(time.monotonic() - start, 2),
        "scope_unmapped_after": {
            c: {
                scope: summary["counties"][c][scope]["all_included_counts"]["unmapped_parcels"]
                for scope in summary["scopes"]
            }
            for c in ["duval", "leon"]
        },
        "method": "All 515892 source rows were grouped, ranked and banded twice, without the "
        "subtract-24 shortcut; only mapped_tract changed for the corrected parcels, and "
        "the recorded tract is unchanged",
    }
    return (body, receipt)
