"""Builds lookup.sqlite for the parcel search: one row per parcel in the state roll or county files
for both counties, with use codes, unit counts, and the owner name only when it is a named
organization. Parcels on protected-records lists, with withheld owner names, or with duplicate
county IDs are left out.
"""

from __future__ import annotations
from collections import Counter
from pathlib import Path
import argparse
import gzip
import hashlib
import importlib.util
import io
import json
import os
import re
import sqlite3
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from api.parcel_lookup import COLUMNS, SCHEMA, SCOPE, ParcelMetadata, SourceDates, encoded
from api.investigation import get_snapshot
from scripts import rebuild_candidate as safe

HELPER_SHA = "b74c9738f0b8de4d4d8ff366ece9f879bd8786da358809de0d60de2eb66f2b8f"
MAIN_SHA = "21e6f0347f3d85d977c5e23aba77403f0cab96dba0198c6c2371d7393e1bbf90"
NAMED_MANIFEST_SHA = "83580c4e43d158a33380d2822166248234a17482c768572aed374d2d23b6e2ff"
NAMED_DATABASE_SHA = "5c921a19855e92197db283ce707d4d7fcf8ac025fe3eeff7a7246189e3103756"
LIMITATIONS = [
    "Retained snapshots, not current ownership, occupancy, rental status or verified control.",
    "Names are shown only for organizations on the public housing owner list; no private "
    "identities or addresses are included.",
    "Record not available means absent or withheld; this lookup does not distinguish those states.",
    "County privacy lists are dated, and records the source marks as private are left out, but "
    "this does not confirm that every record protected today is hidden.",
    "Withholding only catches known English privacy-notice wording in each field; other wording is "
    "not detected, so a record is not confirmed safe to show. If the source file changes, these "
    "rules must be checked again.",
    "Housing status from county codes alone is unknown; a county code that looks like housing does "
    "not change the main six-code analysis.",
    "DOR residential units and the Duval building-file unit estimate are separate source values; "
    "neither identifies households or occupied homes.",
    "Leon retained county attributes have no residential unit count field; missing units are never "
    "zero-filled.",
    "Raw DOR code 000 means vacant residential; the analysis still records its housing status as "
    "unknown.",
    "County and DOR use codes come from the same source, so agreement between them does not show "
    "the codes are accurate.",
    "No parcel geometry or survey-household-to-property linkage is supplied by this lookup.",
]
WITHHOLDING_RULE = "source-field-withholding-v2"


def withholding_placeholder(value):
    text = (value or "").strip().upper()
    words = re.sub("[^A-Z0-9]+", " ", text).strip()
    status = {"CONFIDENTIAL", "PROTECTED", "SECURE", "WITHHELD", "REDACTED", "SUPPRESSED"}
    if words in status:
        return True
    label_words = {
        "OWNER",
        "OWNERS",
        "NAME",
        "NAMES",
        "RECORD",
        "RECORDS",
        "INFORMATION",
        "ADDRESS",
        "ADDRESSES",
        "DATA",
        "IS",
        "ARE",
        "NOT",
        "PUBLIC",
        "DO",
        "RELEASE",
        "DISCLOSED",
        "DISCLOSE",
        "AVAILABLE",
        "FOR",
        "PRIVACY",
        "PER",
        "UNDER",
        "SEE",
        "FLORIDA",
        "STATUTE",
        "STATUTES",
        "FS",
        "F",
        "S",
        "SECTION",
    }
    tokens = words.split()
    if (
        tokens
        and set(tokens) & status
        and all(token in status | label_words or token.isdigit() for token in tokens)
    ):
        return True
    if re.match("^(?:FS|F S|FLORIDA STATUTES?) ?119(?:\\s|$)", words):
        return True
    if re.match(
        "^(?:\\*{2,}|\\[|<{2,})\\s*(?:CONFIDENTIAL|PROTECTED|SECURE|WITHHELD|REDACTED|SUPPRESSED)\\s*(?:\\*{2,}|\\]|>{2,})",
        text,
    ):
        return True
    return False


def sha(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            result.update(block)
    return result.hexdigest()


def helper():
    path = ROOT / "analysis/housing-coverage/audit.py"
    if sha(path) != HELPER_SHA:
        raise ValueError("Raw observation helper changed")
    spec = importlib.util.spec_from_file_location("lookup_raw_observation", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def marker_keys(source, h):
    result = {"duval": set(), "leon": set()}
    with zipfile.ZipFile(source["county-duval"]) as z:
        members = [n for n in z.namelist() if not n.endswith("/")]
        if len(members) != 1:
            raise ValueError("Unexpected county archive")
        with z.open(members[0]) as binary:
            for line in io.TextIOWrapper(binary, encoding="utf-8-sig", errors="strict"):
                p = line.rstrip("\r\n").split("|")
                if p[0] == "00003":
                    if len(p) < 4:
                        raise ValueError("Malformed owner observation")
                    key = h.parcel_key("duval", p[1])
                    if key is not None and withholding_placeholder(p[3]):
                        result["duval"].add(key)
    iterator = h.safe_csv(source["county-leon"])
    header = next(iterator)
    indexes = [header.index(f) for f in ["OWNER1", "OWNER1A", "OWNER2"]]
    key_index = header.index("TAXID")
    for values in iterator:
        if len(values) != len(header):
            raise ValueError("Malformed county observation")
        key = h.parcel_key("leon", values[key_index])
        if key is not None and any(withholding_placeholder(values[i]) for i in indexes):
            result["leon"].add(key)
    return result


def project_one(county, pid, nal, captured, local, rm_rows, named, groups, h):
    has_nal, has_county = (nal is not None, local is not None)
    if not has_nal and (not has_county):
        raise ValueError("No source observation")
    if has_nal:
        _, code_state, code = h.raw_code(nal["DOR_UC"])
        unit_state, unit_value, _ = h.units(nal["NO_RES_UNTS"])
        if captured is None or captured["housing_membership"] not in {"yes", "no", "unknown"}:
            raise ValueError("Missing housing membership")
        membership = captured["housing_membership"]
        if captured["units"] != unit_value:
            raise ValueError("Recorded units and source differ")
    else:
        code = unit_value = None
        code_state = unit_state = "not_in_source"
        membership = "unknown"
    if has_county:
        local_code, local_state, crosswalk = local
        local_code = local_code if local_state == "four_digit_local" else None
        if county == "duval":
            proxy_state, proxy_value = h.RM_units(rm_rows)
        else:
            proxy_state, proxy_value = ("unavailable_in_retained_county_fieldset", None)
    else:
        local_code = crosswalk = proxy_value = None
        local_state = proxy_state = "not_in_source"
    relation = (
        ("same_code" if code == crosswalk else "different_code")
        if code is not None and crosswalk is not None
        else "unavailable_comparison"
    )
    gid = name = owner_type = tract = None
    if named is not None:
        if not has_nal or membership != "yes" or named["units"] != unit_value:
            raise ValueError("Public record falls outside its source scope")
        gid = named["group_id"]
        group = groups.get(gid)
        if group is None or group["owner_type"] not in {
            "business",
            "government",
            "other_organization",
        }:
            raise ValueError("Public name not in the current owner group list")
        name, owner_type, tract = (group["name"], group["owner_type"], named["tract_geoid"])
    item = dict(
        zip(
            COLUMNS,
            (
                county,
                pid,
                "both" if has_nal and has_county else "nal_only" if has_nal else "county_only",
                membership,
                code,
                code_state,
                unit_value,
                unit_state,
                local_code,
                crosswalk,
                local_state,
                proxy_value,
                proxy_state,
                relation,
                gid,
                name,
                owner_type,
                tract,
            ),
        )
    )
    try:
        return ParcelMetadata.model_validate(item).model_dump()
    except ValueError:
        raise ValueError("Lookup row failed validation; values withheld") from None


def partition_keys(union, county, masks, markers):
    withheld = {(c, pid) for c, pid in union if pid in masks[c] or pid in markers[c]}
    duplicate = {
        (c, pid) for c, pid in union if county[c].get(pid) is not None and county[c][pid][0] != 1
    }
    eligible = union - (withheld | duplicate)
    if eligible & (withheld | duplicate) or eligible | withheld | duplicate != union:
        raise ValueError("Lookup eligibility partition failed")
    return (eligible, withheld, duplicate)


def write_projection(destination, rows, metadata):
    destination = Path(destination).absolute()
    if destination == ROOT or ROOT in destination.parents:
        raise ValueError("Output directory must be outside the project")
    required = {
        "release_id",
        "main_source_sha256",
        "named_parcel_release_id",
        "source_hashes",
        "row_counts",
        "dates",
        "limitations",
    }
    if set(metadata) != required:
        raise ValueError("Invalid projection metadata schema")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Output directory must be new")
    with safe.directory(destination.parent) as parent:
        os.mkdir(destination.name, 448, dir_fd=parent)
    with safe.directory(destination) as parent:
        conn = sqlite3.connect(f"/proc/self/fd/{parent}/lookup.sqlite")
        try:
            sql = "CREATE TABLE parcel_metadata(\n              county TEXT NOT NULL, parcel_id TEXT NOT NULL, source_presence TEXT NOT NULL,\n              housing_membership TEXT NOT NULL, nal_use_code TEXT, nal_use_state TEXT NOT NULL,\n              nal_units INTEGER, nal_unit_state TEXT NOT NULL, county_use_code TEXT,\n              county_crosswalk_code TEXT, county_use_state TEXT NOT NULL, county_unit_proxy INTEGER,\n              county_unit_state TEXT NOT NULL, source_code_relation TEXT NOT NULL,\n              public_group_id TEXT, public_name TEXT, public_owner_type TEXT, public_tract_geoid TEXT,\n              PRIMARY KEY(county,parcel_id)) WITHOUT ROWID;"
            conn.executescript("PRAGMA journal_mode=DELETE;" + sql)

            def checked_rows():
                for r in rows:
                    try:
                        checked = ParcelMetadata.model_validate(r).model_dump()
                    except ValueError:
                        raise ValueError("Lookup row failed validation; values withheld") from None
                    yield tuple(checked[k] for k in COLUMNS)

            conn.executemany(
                "INSERT INTO parcel_metadata VALUES(" + ",".join("?" for _ in COLUMNS) + ")",
                checked_rows(),
            )
            conn.commit()
            conn.execute("VACUUM")
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Projection integrity check failed")
        finally:
            conn.close()
        m = {
            **metadata,
            "schema_version": SCHEMA,
            "scope_kind": SCOPE,
            "withholding_rule_version": WITHHOLDING_RULE,
            "database_file": "lookup.sqlite",
            "database_sha256": sha(destination / "lookup.sqlite"),
            "columns": list(COLUMNS),
        }
        m["lookup_release_id"] = hashlib.sha256(encoded(m)).hexdigest()
        from api.parcel_lookup import LookupManifest

        LookupManifest.model_validate(m)
        safe.write_at(parent, "manifest.json", encoded(m) + b"\n")
        os.chmod("lookup.sqlite", 256, dir_fd=parent, follow_symlinks=False)
        os.chmod("manifest.json", 256, dir_fd=parent, follow_symlinks=False)
    return m


def build(destination):
    h = helper()
    paths = {
        k: p
        for k, p in h.paths().items()
        if k
        in {
            "dor-nal-duval",
            "dor-nal-leon",
            "county-duval",
            "county-leon",
            "leon-certified",
            "leon-historical-mask",
            "leon-current-mask",
            "capture",
        }
    }
    pins = {k: h.PINS[k] for k in paths}
    paths |= {
        "main": ROOT / "app/data/investigation.json",
        "named_manifest": ROOT / "api/data/parcels/manifest.json",
        "named_database": ROOT / "api/data/parcels/parcels.sqlite",
        "raw_observation_helper": ROOT / "analysis/housing-coverage/audit.py",
        "lookup_builder": Path(__file__),
        "lookup_contract": ROOT / "api/parcel_lookup.py",
    }
    pins |= {
        "main": MAIN_SHA,
        "named_manifest": NAMED_MANIFEST_SHA,
        "named_database": NAMED_DATABASE_SHA,
        "raw_observation_helper": HELPER_SHA,
        "lookup_builder": sha(__file__),
        "lookup_contract": sha(paths["lookup_contract"]),
    }

    def unchanged():
        if any(sha(path) != pins[label] for label, path in paths.items()):
            raise ValueError("An input file or script changed since its hash was recorded")

    unchanged()
    snapshot = get_snapshot()
    if snapshot.source_hashes["investigation"] != MAIN_SHA:
        raise ValueError("Main data file differs from the expected version")
    named_manifest = json.loads(paths["named_manifest"].read_bytes())
    if (
        named_manifest["release_id"] != snapshot.release_id
        or named_manifest["database_sha256"] != NAMED_DATABASE_SHA
        or named_manifest["scope_kind"] != "public_named_housing_only"
    ):
        raise ValueError("Named projection source frame mismatch")
    with sqlite3.connect(f"file:{paths['named_database']}?mode=ro&immutable=1", uri=True) as conn:
        conn.row_factory = sqlite3.Row
        named = {
            (r["county"], r["parcel_id"]): dict(r)
            for r in conn.execute("SELECT * FROM public_parcel")
        }
    if len(named) != 39596:
        raise ValueError("Named source population differs")
    capture = {}
    with gzip.open(paths["capture"], "rt") as stream:
        for line in stream:
            r = json.loads(line)
            if r["kind"] != "parcel":
                continue
            k = (r["county"], h.parcel_key(r["county"], r["parcel_id"]))
            if k in capture:
                raise ValueError("Duplicate capture key")
            capture[k] = {"housing_membership": r["housing_membership"], "units": r["units"]}
    if len(capture) != 515892:
        raise ValueError("Captured population differs")
    county, _, rm, masks, accounting, _, _ = h.county_sources(paths)
    if {c: len(v) for c, v in masks.items()} != {"duval": 1400, "leon": 1739}:
        raise ValueError("Combined protected-record list changed")
    markers = marker_keys(paths, h)
    nal = {}
    nal_counts = Counter()
    nal_lexical = {"duval": set(), "leon": set()}
    for c in ["duval", "leon"]:
        for r in h.nal_iterator(paths["dor-nal-" + c]):
            nal_counts[c] += 1
            if r is None or r["CO_NO"].strip() not in (
                {"26", "026"} if c == "duval" else {"47", "047"}
            ):
                raise ValueError("Invalid retained NAL row")
            pid = h.parcel_key(c, r["PARCEL_ID"])
            if pid is None or (c, pid) in nal:
                raise ValueError("Invalid or duplicate retained NAL key")
            nal[c, pid] = {k: r[k] for k in ["DOR_UC", "NO_RES_UNTS"]}
            if h.owner_signal(r["OWN_NAME"])[0] == "visible_marker":
                nal_lexical[c].add(pid)
            if withholding_placeholder(r["OWN_NAME"]):
                markers[c].add(pid)
    if set(nal) != set(capture):
        raise ValueError("NAL/capture unique keys differ")
    union = set(nal) | {(c, pid) for c, values in county.items() for pid in values}
    if len(union) != 519314 or len(union - set(nal)) != 3422:
        raise ValueError("Combined protected-record counts do not add up")
    eligible, withheld, duplicate = partition_keys(union, county, masks, markers)
    if set(named) & (withheld | duplicate):
        raise ValueError(
            "Existing named projection collides with conservative withholding: "
            + str(len(set(named) & (withheld | duplicate)))
        )
    output = []
    for c, pid in sorted(eligible):
        local = county[c].get(pid)
        output.append(
            project_one(
                c,
                pid,
                nal.get((c, pid)),
                capture.get((c, pid)),
                local[1] if local else None,
                rm.get(pid, []) if c == "duval" else [],
                named.get((c, pid)),
                snapshot.groups,
                h,
            )
        )
    out_keys = {(r["county"], r["parcel_id"]) for r in output}
    if (
        len(out_keys) != len(output)
        or out_keys & (withheld | duplicate)
        or out_keys | withheld | duplicate != union
        or (
            set(named)
            != {(r["county"], r["parcel_id"]) for r in output if r["public_group_id"] is not None}
        )
    ):
        raise ValueError("Eligible and named row counts do not add up")
    if set(named) & (withheld | duplicate):
        raise ValueError("Existing named projection collides with stronger withholding")
    for r in output:
        k = (r["county"], r["parcel_id"])
        if k in named and (
            r["nal_units"] != named[k]["units"]
            or r["public_group_id"] != named[k]["group_id"]
            or r["public_tract_geoid"] != named[k]["tract_geoid"]
        ):
            raise ValueError("Public metadata diverged from existing named register")
    counts = {
        "source_union": len(union),
        "NAL_keys": len(nal),
        "county_only_keys": len(union - set(nal)),
        "withheld_union_keys": len(withheld),
        "duplicate_blocked_keys": len(duplicate),
        "lookup_rows": len(output),
        "approved_named_rows": len(named),
        "metadata_only_rows": len(output) - len(named),
        "named_withholding_collisions": len(set(named) & (withheld | duplicate)),
        "NAL_lexical_marker_keys": sum(len(v) for v in nal_lexical.values()),
        "NAL_placeholder_outside_mask": sum(
            pid not in masks[c] for c, pid in nal if pid in markers[c]
        ),
        "NAL_embedded_word_only_keys": sum(
            pid not in markers[c] for c, pid in nal if pid in nal_lexical[c]
        ),
        "duval_mask_keys": len(masks["duval"]),
        "leon_mask_keys": len(masks["leon"]),
    }
    for c in ["duval", "leon"]:
        counts[c + "_NAL_rows"] = nal_counts[c]
        counts[c + "_county_only_keys"] = len({(c, pid) for pid in county[c]} - set(nal))
        counts[c + "_lookup_rows"] = sum(r["county"] == c for r in output)
    unchanged()
    metadata = {
        "release_id": snapshot.release_id,
        "main_source_sha256": MAIN_SHA,
        "named_parcel_release_id": named_manifest["parcel_release_id"],
        "source_hashes": pins,
        "row_counts": counts,
        "dates": SourceDates().model_dump(),
        "limitations": LIMITATIONS,
    }
    manifest = write_projection(destination, output, metadata)
    unchanged()
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    result = build(args.destination)
    print(
        json.dumps(
            {
                "lookup_release_id": result["lookup_release_id"],
                "database_sha256": result["database_sha256"],
                "row_counts": result["row_counts"],
            },
            indent=2,
        )
    )
