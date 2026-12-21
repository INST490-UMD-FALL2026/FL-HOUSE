"""Recounts housing use codes and unit counts straight from the raw state property roll and county
parcel files for both counties and compares them with the saved parcel snapshot. Writes the
counts to coverage.json in a new folder and does not change which parcels are included.
"""

from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
import argparse, csv, gzip, hashlib, io, json, re, sys, zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts import rebuild_candidate as safe
from config import sources

VERSION = "raw-housing-coverage-v1"
NAL_HEADER_SHA = "b95c7238fcc2b397834eafea2c6fdac9a55951b5c87cc8f33ec0f462f147f7fa"
SIX = frozenset({"001", "002", "003", "004", "005", "008"})
EIGHT = SIX | {"006", "007"}
PINS = {
    "dor-nal-duval": "aa6d3d89e2d47dba042077433e3b869d32f1df21fcbbb0defc93a7b1c2f6d896",
    "dor-nal-leon": "25e94fa001b1857df891aaac5cd8e4c042817f021e98cd96f7e2f1efda4f56c9",
    "county-duval": "723357d2dc34d97dbd68612e23a9fec196cb0f279cc0f3e564dbea645b1fc628",
    "county-leon": "a501bfbaaad977334134616335407c6707e268872c754ef8601be2be8077944b",
    "leon-certified": "7595e88445df6fed8bea9d8d26d6dcdac0a7787aebb154da994f274148c1a406",
    "leon-historical-mask": "b28bb26bf1185f46032d9aa31206ba18ea8a551a480f479c9f25077705a61a7e",
    "leon-current-mask": "524529336e34d351b09e0bad257698ec7d43f2d5dfc92760726f45d185b5e89f",
    "capture": "42cdb73ab2442eb9ac9eaf6780aa74514b76ba4f60cac0468d25ec5fbb2ffaa2",
    "old-housing-review": "77da1e9eaa588ef184687c89c81f67557668ff12f129b83a185b437a42a394f8",
    "population-C": "28fd51dff8194cb37e1563e15b70d0d7e8aa87ae5b64e2952d736a9c9659533c",
}
PINS["nal-layout"] = "7d64b3bb63bf98cf56573c14313fdb6384ea7f400aa1e33b8a6289bce398c410"


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def parcel_key(county, raw):
    if county not in {"duval", "leon"} or not isinstance(raw, str) or (not raw.strip()):
        return None
    value = raw.strip().upper()
    return value.replace(" ", "") if county == "duval" else value


def raw_code(raw):
    text = (raw or "").strip()
    if not text:
        return ("blank", "blank", None)
    if not re.fullmatch("[0-9]+", text):
        return ("invalid_non_numeric", "invalid_non_numeric", None)
    if len(text) != 3:
        return ("invalid_numeric_width", "invalid_numeric_width", None)
    if int(text) > 99:
        return (text, "outside_documented_000_099", None)
    return (text, "three_digit_000_099", text)


def county_code(raw, *, description=False):
    text = (raw or "").strip()
    if not text:
        return ("blank", "blank", None)
    if description:
        match = re.match("^([0-9]{4})(?:\\s|$)", text)
        if not match:
            return ("invalid_format", "invalid_format", None)
        text = match[1]
    if not re.fullmatch("[0-9]{4}", text):
        return ("invalid_format", "invalid_format", None)
    return (text, "four_digit_local", "0" + text[:2])


def units(raw):
    text = "" if raw is None else str(raw).strip()
    if not text:
        return ("missing", None, "blank")
    if isinstance(raw, bool):
        return ("invalid", None, "boolean")
    try:
        value = Decimal(text)
    except InvalidOperation:
        return ("invalid", None, "non_numeric")
    if not value.is_finite():
        return ("invalid", None, "non_finite")
    if not re.fullmatch("[+-]?[0-9]+(?:\\.[0-9]+)?", text):
        return ("invalid", None, "unsupported_numeric_format")
    if value < 0:
        return ("invalid", None, "negative")
    if value != value.to_integral_value():
        return ("invalid", None, "fractional")
    value = int(value)
    return ("positive" if value > 0 else "zero", value, None)


def family(code):
    if code in SIX:
        return "six_code_working_scope"
    if code in {"006", "007"}:
        return "additional_006_007"
    if code == "000":
        return "vacant_residential_000"
    if code == "009":
        return "residential_common_elements_009"
    if code == "012":
        return "mixed_use_012"
    if code == "028":
        return "parking_or_mobile_home_parks_028"
    if code == "039":
        return "hotels_motels_039"
    if code is None:
        return "blank_or_invalid_raw_code"
    n = int(code)
    if 70 <= n <= 79:
        return "institutional_070_079"
    if 80 <= n <= 89:
        return "governmental_080_089"
    if 50 <= n <= 69:
        return "agricultural_050_069"
    if 40 <= n <= 49:
        return "industrial_040_049"
    return "other_documented_use_code"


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


def owner_signal(value):
    text = (value or "").strip().upper()
    if not text:
        return ("blank", ())
    markers = [
        word.lower()
        for word in ["CONFIDENTIAL", "SECURE", "WITHHELD", "REDACTED", "PROTECTED"]
        if re.search("\\b" + word + "\\b", text)
    ]
    if re.search("FS\\s*#?\\s*119|119\\.0?7", text):
        markers.append("statutory_marker")
    return ("visible_marker" if markers else "unmarked_nonblank", tuple(markers))


def mask_key_coverage(county, normalized_mask, raw_mask, source_raw):
    normalized = {parcel_key(county, value) for value in source_raw}
    exact = {parcel_key(county, value) for value in raw_mask & source_raw}
    matched = normalized_mask & normalized
    return {
        "mask_normalized_ids": len(normalized_mask),
        "mask_raw_spellings": len(raw_mask),
        "source_normalized_keys": len(normalized),
        "source_raw_spellings": len(source_raw),
        "mask_ids_present_by_normalized_key": len(matched),
        "mask_ids_absent_by_normalized_key": len(normalized_mask - normalized),
        "mask_ids_with_exact_raw_spelling_match": len(exact),
        "normalization_added_mask_matches": len(matched - exact),
        "source_keys_with_outer_whitespace": sum(raw != raw.strip() for raw in source_raw),
        "source_keys_with_internal_ASCII_spaces": sum(" " in raw.strip() for raw in source_raw),
        "source_keys_with_lowercase": sum(raw != raw.upper() for raw in source_raw),
    }


def paths():
    repo = ROOT.parent
    leon = repo / "project/data/raw/leon-county-2026-09-28"
    return {
        **{
            "dor-nal-" + c: Path(sources.resolve_local(sources.get("dor-nal-" + c)))
            for c in ["duval", "leon"]
        },
        "county-duval": repo
        / "project/data/raw/duval-county-2026-09/duval-real-estate-uncertified-2026-09-01.zip",
        "county-leon": leon / "tlcgis_parnal_attributes.csv",
        "leon-certified": leon / "Certified_Data.csv",
        "leon-historical-mask": repo
        / "project/data/raw/county-checks-2026-09-30/leon/protected-ids.json",
        "leon-current-mask": ROOT
        / "data/raw/leon-protected-2026-11-12/leon-current-secure-taxids.json",
        "capture": ROOT / "analysis/investigation-atlas/snapshot.jsonl.gz",
        "old-housing-review": ROOT
        / "data/intermediate/housing-coverage/earlier-housing-counts.json",
        "population-C": ROOT / "data/intermediate/housing-coverage/owner-population.json",
        "nal-layout": repo / "project/config/schemas/dor-nal-final.schema.json",
    }


def safe_csv(path, *, zipped=False):
    if zipped:
        archive = zipfile.ZipFile(path)
        members = [n for n in archive.namelist() if n.lower().endswith(".csv")]
        if len(members) != 1:
            archive.close()
            raise ValueError("One retained CSV member required")
        binary = archive.open(members[0])
        stream = io.TextIOWrapper(binary, encoding="utf-8-sig", newline="")
    else:
        archive = None
        stream = Path(path).open(encoding="utf-8-sig", newline="")
    try:
        reader = csv.reader(stream)
        header = next(reader)
        if len(header) != len(set(header)):
            raise ValueError("Duplicate source columns")
        yield header
        for row in reader:
            yield row
    finally:
        stream.close()
        if archive:
            archive.close()


def county_sources(source):
    observations = {c: {} for c in ["duval", "leon"]}
    masks = {c: set() for c in ["duval", "leon"]}
    rm = defaultdict(list)
    accounting = {}
    dates = {}
    certified = {}
    private_keys = {
        "mask_raw": {c: set() for c in ["duval", "leon"]},
        "source_raw": {name: set() for name in ["county-duval", "county-leon", "leon-certified"]},
    }

    def add(store, pid, code):
        if pid in store:
            store[pid] = (store[pid][0] + 1, None)
        else:
            store[pid] = (1, code)

    counts = Counter()
    raw_types = Counter()
    with zipfile.ZipFile(source["county-duval"]) as archive:
        members = [n for n in archive.namelist() if not n.endswith("/")]
        if len(members) != 1:
            raise ValueError("Unexpected Duval archive members")
        with archive.open(members[0]) as binary:
            for line in io.TextIOWrapper(binary, encoding="utf-8-sig", errors="strict"):
                p = line.rstrip("\r\n").split("|")
                counts["all_physical_rows"] += 1
                kind = p[0] if p else ""
                raw_types[kind if re.fullmatch("[0-9]{5}", kind) else "invalid_record_type"] += 1
                if kind not in {"00001", "00003", "00007"}:
                    counts["excluded_other_record_types"] += 1
                    continue
                if len(p) < 2 or parcel_key("duval", p[1]) is None:
                    counts["invalid_selected_missing_key"] += 1
                    continue
                pid = parcel_key("duval", p[1])
                if kind == "00001":
                    if len(p) != 31:
                        counts["invalid_parcel_width"] += 1
                        continue
                    counts["accepted_parcel_rows"] += 1
                    add(observations["duval"], pid, county_code(p[12]))
                    private_keys["source_raw"]["county-duval"].add(p[1])
                    if p[6].strip().upper() == "Y":
                        masks["duval"].add(pid)
                        private_keys["mask_raw"]["duval"].add(p[1])
                elif kind == "00003":
                    if len(p) < 4:
                        counts["invalid_owner_mask_width"] += 1
                        continue
                    counts["protection_only_rows"] += 1
                    if placeholder(p[3]):
                        masks["duval"].add(pid)
                        private_keys["mask_raw"]["duval"].add(p[1])
                elif len(p) != 6:
                    counts["invalid_utility_width"] += 1
                elif p[3].strip() != "RM":
                    counts["excluded_non_RM_utility"] += 1
                elif not p[2].strip():
                    counts["invalid_RM_building_key"] += 1
                else:
                    counts["accepted_RM_observation_rows"] += 1
                    rm[pid].append((p[2].strip(), units(p[5])))
    if sum(v for k, v in counts.items() if k != "all_physical_rows") != counts["all_physical_rows"]:
        raise ValueError("Duval row counts do not add up")
    accounting["duval"] = {**dict(counts), "record_type_rows": dict(sorted(raw_types.items()))}
    for label, filename, pidfield, usefield, store, description in [
        ("leon_current", "county-leon", "TAXID", "PROP_USE", observations["leon"], False),
        ("leon_certified", "leon-certified", "PARID", "PROPERTY_USE_DESC", certified, True),
    ]:
        iterator = safe_csv(source[filename])
        header = next(iterator)
        index = {f: header.index(f) for f in [pidfield, usefield]}
        counts = Counter()
        date_counts = Counter()
        for values in iterator:
            counts["raw_data_rows"] += 1
            if len(values) != len(header):
                counts["invalid_width"] += 1
                continue
            pid = parcel_key("leon", values[index[pidfield]])
            if pid is None:
                counts["invalid_missing_key"] += 1
                continue
            counts["accepted_structural_rows"] += 1
            add(store, pid, county_code(values[index[usefield]], description=description))
            private_keys["source_raw"][filename].add(values[index[pidfield]])
            if label == "leon_current":
                if values[header.index("SECURE")].strip().upper() == "S" or any(
                    placeholder(values[header.index(f)]) for f in ["OWNER1", "OWNER1A", "OWNER2"]
                ):
                    masks["leon"].add(pid)
                    private_keys["mask_raw"]["leon"].add(values[index[pidfield]])
                value = values[header.index("EDIT_DATE")].strip()
                date_counts[
                    "blank" if not value else "nonblank_edit_date_not_use_effective_date"
                ] += 1
            else:
                value = values[header.index("CERT_UPLOAD_DATE")].strip()
                date_counts[
                    value if re.fullmatch("[0-9/ -]{1,10}", value) else "blank_or_invalid_date"
                ] += 1
        if sum(v for k, v in counts.items() if k != "raw_data_rows") != counts["raw_data_rows"]:
            raise ValueError("Leon source row counts do not add up")
        accounting[label] = {
            **dict(counts),
            "source_columns": len(header),
            "residential_unit_column_present": any("UNIT" in f.upper() for f in header),
        }
        dates[label] = dict(date_counts)
    for name in ["leon-historical-mask", "leon-current-mask"]:
        body = json.loads(source[name].read_text())
        if body.get("exceededTransferLimit"):
            raise ValueError("Incomplete retained mask")
        for row in body["features"]:
            raw = row["attributes"]["TAXID"]
            pid = parcel_key("leon", raw)
            if pid is None:
                raise ValueError("Invalid retained mask key")
            masks["leon"].add(pid)
            private_keys["mask_raw"]["leon"].add(raw)
    return (observations, certified, rm, masks, accounting, dates, private_keys)


def RM_units(rows):
    if not rows:
        return ("unavailable_no_RM_observation", None)
    buildings = Counter(building for building, _ in rows)
    if any(n > 1 for n in buildings.values()):
        return ("ambiguous_multiple_RM_per_building", None)
    values = [value for _, value in rows]
    if any(state == "invalid" for state, _, _ in values):
        return ("invalid_RM_value", None)
    if any(state == "missing" for state, _, _ in values):
        return ("incomplete_blank_RM_value", None)
    total = sum(v for _, v, _ in values)
    return ("positive" if total > 0 else "zero", total)


def nal_iterator(path):
    iterator = safe_csv(path, zipped=True)
    header = next(iterator)
    required = ["CO_NO", "PARCEL_ID", "ASMNT_YR", "DOR_UC", "NO_RES_UNTS", "OWN_NAME"]
    if (
        len(header) != 167
        or hashlib.sha256(json.dumps(header, separators=(",", ":")).encode()).hexdigest()
        != NAL_HEADER_SHA
        or (not set(required) <= set(header))
    ):
        raise ValueError("Retained FINAL NAL layout changed")
    indexes = {f: header.index(f) for f in required}
    for values in iterator:
        if len(values) != len(header):
            yield None
            continue
        yield {f: values[i] for f, i in indexes.items()}


def join_state(observations, pid, code):
    county = observations.get(pid)
    if county is None:
        return ("county_key_missing", None)
    if county[0] != 1:
        return ("county_duplicate_key_blocked", None)
    local, state, crosswalk = county[1]
    if crosswalk is None:
        return ("county_blank_or_invalid_code", None)
    if code is None:
        return ("NAL_blank_or_invalid_code", crosswalk)
    return ("same_code" if code == crosswalk else "different_code", crosswalk)


def run(destination):
    destination = Path(destination).absolute()
    if destination.exists():
        raise FileExistsError("Output folder already exists; choose a new one")
    source = paths()
    for label, path in source.items():
        if digest(path) != PINS[label]:
            raise ValueError("Retained source identity changed")
    own_hash = digest(Path(__file__))
    observations, certified, rm, masks, county_accounting, dates, private_keys = county_sources(
        source
    )
    if {c: len(v) for c, v in masks.items()} != {"duval": 1400, "leon": 1739}:
        raise ValueError("Combined protected-record list changed")
    capture = {}
    with gzip.open(source["capture"], "rt") as stream:
        for line in stream:
            row = json.loads(line)
            if row["kind"] != "parcel":
                continue
            k = (row["county"], parcel_key(row["county"], row["parcel_id"]))
            if k in capture:
                raise ValueError("Duplicate captured key")
            capture[k] = (row["housing_membership"], row["use_code"], row["units"])
    if len(capture) != 515892:
        raise ValueError("Captured source population changed")
    results = {}
    all_ledger = []
    positive_ledger = []
    joins_ledger = []
    unit_ledger = []
    raw_ledger = []
    old = json.loads(source["old-housing-review"].read_text())
    population = json.loads(source["population-C"].read_text())["population"]
    for county in ["duval", "leon"]:
        path = source["dor-nal-" + county]
        seen = Counter()
        structural = Counter()
        keys = set()
        source_raw_keys = set()
        code_counts = defaultdict(Counter)
        positive = defaultdict(Counter)
        matrix = Counter()
        unitmatrix = Counter()
        rowflags = Counter()
        raw_observation = Counter()
        years = Counter()
        legacy_positive = defaultdict(Counter)
        visibility = Counter()
        owner_markers = Counter()
        for row in nal_iterator(path):
            structural["raw_data_rows"] += 1
            if row is None:
                structural["invalid_width"] += 1
                continue
            pid = parcel_key(county, row["PARCEL_ID"])
            if pid is None:
                structural["invalid_missing_key"] += 1
                continue
            if row["CO_NO"].strip() not in ({"26", "026"} if county == "duval" else {"47", "047"}):
                structural["invalid_county_identity"] += 1
                continue
            seen[pid] += 1
        for row in nal_iterator(path):
            if row is None:
                continue
            pid = parcel_key(county, row["PARCEL_ID"])
            label, codestate, code = raw_code(row["DOR_UC"])
            unitstate, value, reason = units(row["NO_RES_UNTS"])
            raw_observation[label, unitstate] += 1
            if pid is None or row["CO_NO"].strip() not in (
                {"26", "026"} if county == "duval" else {"47", "047"}
            ):
                continue
            if seen[pid] > 1:
                structural["excluded_all_duplicate_key_occurrences"] += 1
                continue
            structural["accepted_unique_key_rows"] += 1
            keys.add(pid)
            k = (county, pid)
            source_raw_keys.add(row["PARCEL_ID"])
            masked = pid in masks[county]
            visible, markers = owner_signal(row["OWN_NAME"])
            visibility[visible, masked] += 1
            for marker in markers:
                owner_markers[marker, masked] += 1
            if k not in capture:
                raise ValueError("Retained NAL key absent from capture")
            member, recorded_code, recorded_units = capture[k]
            record = code_counts[label, codestate, code, member, unitstate]
            record["rows"] += 1
            record["known_nonnegative_units"] += value or 0
            record["protected_rows"] += pid in masks[county]
            if unitstate == "invalid":
                rowflags["invalid_units/" + reason] += 1
            if codestate != "three_digit_000_099":
                rowflags["raw_code/" + codestate] += 1
            if unitstate in {"positive", "zero"} and value != recorded_units:
                rowflags["raw_units_differ_from_recorded_capture"] += 1
            if row["ASMNT_YR"].strip() == "2026":
                years["2026"] += 1
            else:
                years["blank_or_unexpected_year"] += 1
            state, crosswalk = join_state(observations[county], pid, code)
            matrix[label, crosswalk or "unavailable", state] += 1
            if county == "leon":
                certstate, certcode = join_state(certified, pid, code)
                matrix["certified/" + label, certcode or "unavailable", certstate] += 1
            if county == "duval":
                rmstate, rmvalue = RM_units(rm.get(pid, []))
                relation = (
                    "equal"
                    if value is not None and rmvalue is not None and (value == rmvalue)
                    else "different"
                    if value is not None and rmvalue is not None
                    else "unavailable_comparison"
                )
                unitmatrix[label, unitstate, rmstate, relation] += 1
            if unitstate == "positive" and code not in SIX:
                entry = positive[label, code, member, state]
                entry["rows"] += 1
                entry["recorded_units"] += value
                entry["protected_rows"] += pid in masks[county]
            if unitstate == "positive" and member != "yes":
                old_label = code if member != "unknown" else "unknown"
                legacy_positive[old_label]["parcels"] += 1
                legacy_positive[old_label]["recorded_units"] += value
        accounted = sum(v for key, v in structural.items() if key != "raw_data_rows")
        if accounted != structural["raw_data_rows"] or keys != {
            pid for c, pid in capture if c == county
        }:
            raise ValueError("Source, capture and key counts do not add up")
        if {k: dict(v) for k, v in legacy_positive.items()} != old["counties"][county][
            "by_nal_use_code"
        ]:
            raise ValueError("Positive-unit recount differs from the earlier saved result")
        for (label, codestate, code, member, unitstate), values in sorted(
            code_counts.items(), key=lambda x: repr(x[0])
        ):
            all_ledger.append(
                {
                    "county": county,
                    "raw_DOR_code": label,
                    "raw_code_state": codestate,
                    "observed_DOR_code": code,
                    "working_family": family(code),
                    "recorded_housing_membership": member,
                    "unit_state": unitstate,
                    **dict(values),
                }
            )
        for (label, code, member, state), values in sorted(
            positive.items(), key=lambda x: repr(x[0])
        ):
            positive_ledger.append(
                {
                    "county": county,
                    "raw_DOR_code": label,
                    "observed_DOR_code": code,
                    "working_family": family(code),
                    "recorded_housing_membership": member,
                    "county_use_comparison": state,
                    "outside_eight_codes": code not in EIGHT,
                    **dict(values),
                }
            )
        for (label, crosswalk, state), n in sorted(matrix.items()):
            joins_ledger.append(
                {
                    "county": county,
                    "NAL_code": label,
                    "county_crosswalk_code": crosswalk,
                    "comparison": state,
                    "rows": n,
                }
            )
        for (label, unitstate, rmstate, relation), n in sorted(unitmatrix.items()):
            unit_ledger.append(
                {
                    "county": county,
                    "raw_DOR_code": label,
                    "NAL_unit_state": unitstate,
                    "Duval_RM_unit_state": rmstate,
                    "comparison": relation,
                    "rows": n,
                }
            )
        for (label, unitstate), n in sorted(raw_observation.items()):
            raw_ledger.append(
                {"county": county, "raw_DOR_code": label, "unit_state": unitstate, "rows": n}
            )
        county_keys = set(observations[county])
        county_only = county_keys - keys
        county_only_codes = Counter()
        county_only_units = defaultdict(Counter)
        duplicate_county_rows = sum(n for n, _ in observations[county].values() if n > 1)
        for pid in county_only:
            n, local = observations[county][pid]
            label = local[0] if n == 1 else "duplicate_key_blocked"
            county_only_codes[label, pid in masks[county]] += 1
            code = local[2] if n == 1 else None
            state, value = (
                RM_units(rm.get(pid, []))
                if county == "duval"
                else ("unavailable_in_retained_county_fieldset", None)
            )
            entry = county_only_units[label, code, state, pid in masks[county]]
            entry["keys"] += 1
            entry["known_proxy_units"] += value or 0
        extra = {
            code: {
                "rows": sum(v["rows"] for (k, _, c, _, _), v in code_counts.items() if c == code),
                "known_units": sum(
                    v["known_nonnegative_units"]
                    for (k, _, c, _, _), v in code_counts.items()
                    if c == code
                ),
                "missing_units": sum(
                    v["rows"]
                    for (k, _, c, _, u), v in code_counts.items()
                    if c == code and u == "missing"
                ),
            }
            for code in ["006", "007"]
        }
        for code, values in extra.items():
            expected = population["additional_residential_code_review"][county][code]["all"]
            if (values["rows"], values["known_units"], values["missing_units"]) != (
                expected["parcels"],
                expected["known_units"],
                expected["missing_units_parcels"],
            ):
                raise ValueError(
                    "Recount of use codes 006 and 007 differs from the saved population counts"
                )
        results[county] = {
            "row_accounting": dict(structural),
            "raw_field_observation_rows": sum(raw_observation.values()),
            "assessment_year_counts": dict(years),
            "field_flags_overlapping": dict(rowflags),
            "county_unique_keys": len(county_keys),
            "county_duplicate_key_occurrences_blocked": duplicate_county_rows,
            "NAL_unique_keys": len(keys),
            "NAL_keys_missing_county": len(keys - county_keys),
            "county_only_keys": len(county_only),
            "county_only_protected_keys": len(county_only & masks[county]),
            "county_only_by_local_code": [
                {"local_code": label, "protected": protected, "keys": n}
                for (label, protected), n in sorted(county_only_codes.items())
            ],
            "county_only_unit_proxy_ledger": [
                {
                    "local_code": label,
                    "crosswalk_DOR_code": code,
                    "unit_proxy_state": state,
                    "protected": protected,
                    **dict(values),
                }
                for (label, code, state, protected), values in sorted(
                    county_only_units.items(), key=lambda x: repr(x[0])
                )
            ],
            "extra006007_reference_parity": extra,
            "prior_positive_unit_review_exact": True,
        }
        if county == "leon":
            unique_cert = {pid for pid, (n, _) in certified.items() if n == 1}
            results[county]["certified_key_coverage"] = {
                "source_unique_keys": len(certified),
                "nonduplicate_keys": len(unique_cert),
                "NAL_keys_missing_certified": len(keys - set(certified)),
                "certified_only_keys": len(set(certified) - keys),
                "certified_only_protected_keys": len(set(certified) - keys & masks[county]),
                "duplicate_key_occurrences_blocked": sum(n for n, _ in certified.values() if n > 1),
            }
        source_coverage = {
            "NAL_final": mask_key_coverage(
                county, masks[county], private_keys["mask_raw"][county], source_raw_keys
            ),
            "county_current": mask_key_coverage(
                county,
                masks[county],
                private_keys["mask_raw"][county],
                private_keys["source_raw"]["county-" + county],
            ),
        }
        if county == "leon":
            source_coverage["county_prior_certified"] = mask_key_coverage(
                county,
                masks[county],
                private_keys["mask_raw"][county],
                private_keys["source_raw"]["leon-certified"],
            )
        results[county]["protection_key_date_observations"] = {
            "key_semantics": "Uppercase and trim exterior spaces; Duval removes ASCII spaces; Leon "
            "preserves embedded spaces; leading zeroes retained; no zero-fill or "
            "surrogate matching",
            "source_key_scope": "NAL valid unique parcel rows; current county property rows "
            "(Duval00001/TLCGIS TAXID); Leon prior-certified PARID",
            "source_coverage": source_coverage,
            "NAL_owner_visibility_by_mask": [
                {"raw_owner_signal": signal, "in_retained_ID_union": masked, "rows": n}
                for (signal, masked), n in sorted(visibility.items())
            ],
            "NAL_owner_markers_overlapping": [
                {"literal_marker": signal, "in_retained_ID_union": masked, "rows": n}
                for (signal, masked), n in sorted(owner_markers.items())
            ],
            "interpretation": "A blank owner is different from a visible protection marker and "
            "from being on a protected-ID list. An owner name with no marker may "
            "still be protected. These dates and keys do not explain why a "
            "county left out or changed a record.",
        }
    if (
        any(digest(path) != PINS[name] for name, path in source.items())
        or digest(Path(__file__)) != own_hash
    ):
        raise ValueError("Source or audit code changed during run")
    output = {
        "schema_version": VERSION,
        "status": "Coverage counts only; does not change what is included or released",
        "source_hashes": PINS,
        "audit_code_sha256": own_hash,
        "NAL_layout": {
            "columns": 167,
            "header_order_sha256": NAL_HEADER_SHA,
            "source_schema_sha256": PINS["nal-layout"],
            "raw_fields": ["CO_NO", "PARCEL_ID", "ASMNT_YR", "DOR_UC", "NO_RES_UNTS"],
            "key_field_used_only_in_memory": True,
        },
        "counts": results,
        "county_raw_row_accounting": county_accounting,
        "county_date_observations": dates,
        "mask_union_counts": {c: len(v) for c, v in masks.items()},
        "all_width_valid_raw_NAL_code_unit_rows": raw_ledger,
        "NAL_code_unit_membership_ledger": all_ledger,
        "positive_units_outside_six_code_scope": positive_ledger,
        "county_DOR_use_comparison": joins_ledger,
        "Duval_RM_NAL_unit_comparison": unit_ledger,
        "limits": [
            "No names, addresses, parcel IDs or per-key hashes are emitted.",
            "Use code 000 means vacant residential land, not a missing value; the classifier "
            "handles it as before.",
            "Residential units recorded outside the selected use codes are worth a closer look, "
            "but are not counted as occupied or rental housing.",
            "Duval RM is a partial stand-in for building units; a missing RM value is not zero, "
            "and parcels with several conflicting RM values are not compared.",
            "Retained Leon current/certified tables have no residential unit count column. "
            "Building count/area is not substituted.",
            "County and NAL use codes come from the same records, so agreement between them does "
            "not show the codes are accurate or when they took effect.",
            "This audit downloads nothing and changes no code, settings, database, API, site or "
            "release.",
        ],
    }
    with safe.directory(destination.parent) as fd:
        __import__("os").mkdir(destination.name, 448, dir_fd=fd)
    with safe.directory(destination) as fd:
        safe.write_at(fd, "coverage.json", (json.dumps(output, indent=2) + "\n").encode())
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.destination)
    print(json.dumps({"status": result["status"], "counties": result["counts"]}, indent=2))
