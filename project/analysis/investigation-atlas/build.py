"""Saves the parcel, owner name, and business registry match rows from the database into a
compressed snapshot file, and turns that snapshot into the county, tract, and owner-name totals
the site uses. Other build scripts load this file for its shared functions to total, pack, and
check that data.
"""

from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from pipeline.normalize import classifications, names

HERE = Path(__file__).resolve().parent
EVIDENCE = ROOT / "data/build/investigation"
WORKSPACE = ROOT / "dist/flhouse-workspace.json"
WORKSPACE_SHA = "0fb5d7440f623bcb38d58e7fd3894d330087c6643ba6eb28b375a4a7e901da8e"
BUILD = "2026-11-10-dor-2026f"
INPUT = HERE / "snapshot.jsonl.gz"
MANIFEST = HERE / "snapshot-manifest.json"
OUTPUT = ROOT / "app/data/investigation.json"
TABLE_SECTIONS = (
    "groups",
    "holdings",
    "joint_cells",
    "group_cells",
    "registry_candidates",
    "relationships",
)
PUBLIC_TYPES = {"business", "government", "other_organization"}
COUNT_KEYS = (
    "all_parcels",
    "housing_parcels",
    "nonhousing_parcels",
    "unknown_membership_parcels",
    "housing_units_known_sum",
    "housing_units_missing_parcels",
    "housing_units_zero_parcels",
)
TRANSFORM_PATHS = [
    "analysis/investigation-atlas/build.py",
    "analysis/investigation-atlas/contract.json",
    "analysis/investigation-atlas/decode.js",
    "pipeline/normalize/names.py",
    "pipeline/normalize/classifications.py",
]


def encoded(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
        default=str,
    ).encode()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stable_id(prefix, *values):
    return prefix + "_" + hashlib.sha256(encoded(values)).hexdigest()[:24]


def public_name(raw, recorded_type=None):
    kind, basis = classifications.owner_type(raw)
    if kind not in PUBLIC_TYPES or (recorded_type is not None and recorded_type != kind):
        return None
    expected = {
        "business": "explicit_entity_suffix",
        "government": "government_name_pattern",
        "other_organization": "organization_name_pattern",
    }[kind]
    if expected not in basis:
        return None
    return names.match_key(raw)


def workspace():
    if digest(WORKSPACE) != WORKSPACE_SHA:
        raise ValueError("Saved workspace hash differs from the expected input")
    value = json.loads(WORKSPACE.read_text())
    if value["meta"]["parcel_build_id"] != BUILD:
        raise ValueError("Wrong saved build")
    return value


def counts():
    return dict.fromkeys(COUNT_KEYS, 0)


def add_count(out, p):
    out["all_parcels"] += 1
    membership = p["housing_membership"]
    if membership == "yes":
        out["housing_parcels"] += 1
        units = p["units"]
        if units is None:
            out["housing_units_missing_parcels"] += 1
        else:
            if isinstance(units, bool) or not isinstance(units, int) or units < 0:
                raise ValueError("Invalid housing unit count")
            out["housing_units_known_sum"] += units
            out["housing_units_zero_parcels"] += units == 0
    elif membership == "no":
        out["nonhousing_parcels"] += 1
    elif membership == "unknown":
        out["unknown_membership_parcels"] += 1
    else:
        raise ValueError("Invalid housing membership")


def area():
    return {
        "counts": counts(),
        "owner_types": Counter(),
        "rental_statuses": Counter(),
        "use_code_counts": Counter(),
        "tier_counts": Counter(),
    }


def add_area(out, p):
    add_count(out["counts"], p)
    if p["housing_membership"] == "yes":
        for field, source in [
            ("owner_types", "owner_type"),
            ("rental_statuses", "rental_status"),
            ("use_code_counts", "use_code"),
            ("tier_counts", "tier"),
        ]:
            out[field][p[source]] += 1


def capture():
    import psycopg
    from psycopg.rows import dict_row
    from pipeline import db

    frozen = workspace()
    if INPUT.exists() or MANIFEST.exists():
        raise ValueError(
            "Capture file already exists and will not be overwritten. Rebuild offline or choose a "
            "different capture path."
        )
    raw_hash = hashlib.sha256()
    rows_written = Counter()
    public_parcels = set()
    candidate_ids = set()
    source_versions = set()
    tmp = INPUT.with_suffix(".tmp")
    queries = {
        "parcels": "SELECT county,parcel_id,tract_geoid,housing_membership,dor_use_code AS "
        "use_code,\n            "
        "tier,units,owner_name_raw,owner_type,rental_status,classification_version,snapshot_id\n            FROM parcel WHERE build_id=%s ORDER BY county,parcel_id,snapshot_id",
        "links": "SELECT l.county,l.parcel_id,l.match_status,l.match_key,l.candidate_id,l.rules_version,l.snapshot_id\n            FROM owner_link l JOIN parcel p ON p.build_id=l.build_id AND p.county=l.county AND p.parcel_id=l.parcel_id\n            WHERE l.build_id=%s AND p.housing_membership='yes'\n            ORDER BY l.county,l.parcel_id,l.match_key,l.link_id",
        "candidates": "SELECT DISTINCT "
        "e.candidate_id,e.cor_number,e.cor_name,e.status,e.filing_type,e.snapshot_id\n            FROM entity_candidate e JOIN owner_link l USING(candidate_id)\n            WHERE l.build_id=%s ORDER BY e.candidate_id",
    }
    try:
        with db.connect() as conn:
            conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            conn.read_only = True
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute("SET LOCAL statement_timeout='120s'")
                cur.execute(
                    "SELECT current_setting('transaction_read_only') AS "
                    "read_only,current_setting('transaction_isolation') AS "
                    "isolation,pg_current_snapshot()::text AS snapshot,current_timestamp AS "
                    "captured_at"
                )
                tx = cur.fetchone()
                assert tx["read_only"] == "on" and tx["isolation"] == "repeatable read"
                cur.execute(
                    "SELECT r.build_id,r.payload FROM product_release r JOIN product_active a "
                    "USING(build_id) WHERE a.singleton"
                )
                active = cur.fetchone()
                if active["build_id"] != BUILD:
                    raise ValueError("Active build changed")
                for field in ("meta", "tracts", "counties", "geo", "methodology"):
                    if encoded(active["payload"][field]) != encoded(frozen[field]):
                        raise ValueError("Active release differs from saved workspace: " + field)
            with (
                tmp.open("wb") as file,
                gzip.GzipFile(fileobj=file, mode="wb", mtime=0, filename="") as out,
            ):

                def write(record):
                    out.write(encoded(record) + b"\n")
                    rows_written[record["kind"]] += 1

                with conn.cursor(name="investigation_parcels", row_factory=dict_row) as cur:
                    cur.execute(queries["parcels"], (BUILD,))
                    for raw in cur:
                        raw_hash.update(encoded({"kind": "source_parcel", **raw}) + b"\n")
                        p = dict(raw)
                        raw_name = p.pop("owner_name_raw")
                        p["owner_type"] = p["owner_type"] or "unknown"
                        p["rental_status"] = p["rental_status"] or "unknown"
                        p["use_code"] = p["use_code"] or "unknown"
                        p["public_name"] = (
                            public_name(raw_name, p["owner_type"])
                            if p["housing_membership"] == "yes"
                            else None
                        )
                        if p["public_name"]:
                            public_parcels.add((p["county"], p["parcel_id"]))
                        source_versions.add(p["classification_version"])
                        write({"kind": "parcel", **p})
                with conn.cursor(name="investigation_links", row_factory=dict_row) as cur:
                    cur.execute(queries["links"], (BUILD,))
                    for raw in cur:
                        raw_hash.update(encoded({"kind": "source_link", **raw}) + b"\n")
                        if (raw["county"], raw["parcel_id"]) not in public_parcels:
                            rows_written["private_link_rows_not_exported"] += 1
                            continue
                        item = dict(raw)
                        item.pop("match_key")
                        if item["candidate_id"] is not None:
                            candidate_ids.add(item["candidate_id"])
                        write({"kind": "link", **item})
                with conn.cursor(name="investigation_candidates", row_factory=dict_row) as cur:
                    cur.execute(queries["candidates"], (BUILD,))
                    for raw in cur:
                        raw_hash.update(encoded({"kind": "source_candidate", **raw}) + b"\n")
                        if raw["candidate_id"] not in candidate_ids:
                            continue
                        item = dict(raw)
                        item["name"] = public_name(item.pop("cor_name"))
                        write({"kind": "candidate", **item})
            manifest = {
                "schema_version": "investigation-input-v1",
                "build_id": BUILD,
                "workspace_sha256": WORKSPACE_SHA,
                "transaction": tx,
                "queries": queries,
                "source_selected_rows_sha256": raw_hash.hexdigest(),
                "snapshot_sha256": digest(tmp),
                "record_counts": dict(rows_written),
                "classification_versions": sorted(source_versions, key=str),
                "privacy": "No addresses selected; private names are dropped before anything is "
                "saved; only names on the allowed list are cleaned.",
                "normalization_sha256": digest(ROOT / "pipeline/normalize/names.py"),
                "classification_sha256": digest(ROOT / "pipeline/normalize/classifications.py"),
                "capture_script_sha256": digest(Path(__file__)),
            }
        tmp.replace(INPUT)
        MANIFEST.write_bytes(encoded(manifest) + b"\n")
        print(
            json.dumps(
                {
                    "captured": rows_written,
                    "snapshot_bytes": INPUT.stat().st_size,
                    "snapshot_sha256": digest(INPUT),
                }
            )
        )
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def read_input(path=INPUT):
    with gzip.open(path, "rt") as file:
        for line in file:
            yield json.loads(line)


def aggregate(records, frozen):
    all_rows, links, candidates = ({}, [], {})
    for row in records:
        if row["kind"] == "parcel":
            key = (row["county"], row["parcel_id"])
            if key in all_rows:
                raise ValueError("Duplicate source parcel key")
            if (
                row["owner_type"] not in classifications.OWNER_TYPES
                or row["rental_status"] not in classifications.RENTAL_STATUSES
            ):
                raise ValueError("Unrecognized classification")
            if row["tier"] not in {"A", "B", "C", "D"}:
                raise ValueError("Unrecognized tier")
            if (
                row.get("public_name")
                and public_name(row["public_name"], row["owner_type"]) != row["public_name"]
            ):
                raise ValueError("Unsafe or non-normalized public name")
            all_rows[key] = row
        elif row["kind"] == "link":
            links.append(row)
        elif row["kind"] == "candidate":
            if row["candidate_id"] in candidates and candidates[row["candidate_id"]] != row:
                raise ValueError("Conflicting registry candidate")
            if row.get("name") and public_name(row["name"]) != row["name"]:
                raise ValueError("Unsafe candidate name")
            candidates[row["candidate_id"]] = row
        else:
            raise ValueError("Unknown snapshot record kind")
    tract_context = {r["tract_geoid"]: r for r in frozen["tracts"]["tracts"]}
    county_stats, tract_stats, unmapped = (defaultdict(area), defaultdict(area), defaultdict(area))
    group_stats, group_keys, parcel_groups = ({}, {}, {})
    holdings, cells, group_cells = (defaultdict(counts), defaultdict(counts), defaultdict(counts))
    global_counts = counts()
    for key, p in all_rows.items():
        county, geoid = (p["county"], p["tract_geoid"])
        add_count(global_counts, p)
        add_area(county_stats[county], p)
        if geoid in tract_context:
            if tract_context[geoid]["county"] != county:
                raise ValueError("Parcel county conflicts with tract")
            add_area(tract_stats[geoid], p)
        else:
            add_area(unmapped[county, geoid], p)
        if p["housing_membership"] != "yes":
            continue
        cell = (county, geoid, p["owner_type"], p["rental_status"], p["use_code"], p["tier"])
        add_count(cells[cell], p)
        if not p.get("public_name"):
            continue
        identity = (p["owner_type"], p["public_name"])
        group_id = stable_id("name", names.RULES_VERSION, *identity)
        if group_id in group_keys and group_keys[group_id] != identity:
            raise ValueError("Stable group ID collision")
        group_keys[group_id] = identity
        parcel_groups[key] = group_id
        if group_id not in group_stats:
            group_stats[group_id] = {
                "id": group_id,
                "name": p["public_name"],
                "owner_type": p["owner_type"],
                "counts": counts(),
                "counties": defaultdict(counts),
                "use_code_counts": Counter(),
                "rental_statuses": Counter(),
                "tier_counts": Counter(),
                "registry_statuses": Counter(),
                "unmapped_housing_parcels": 0,
            }
        g = group_stats[group_id]
        add_count(g["counts"], p)
        add_count(g["counties"][county], p)
        for field, source in [
            ("use_code_counts", "use_code"),
            ("rental_statuses", "rental_status"),
            ("tier_counts", "tier"),
        ]:
            g[field][p[source]] += 1
        g["unmapped_housing_parcels"] += geoid not in tract_context
        add_count(holdings[group_id, county, geoid], p)
        add_count(group_cells[group_id, *cell], p)
    parcel_links = defaultdict(list)
    link_seen, duplicate_links = (set(), 0)
    for row in links:
        key = (row["county"], row["parcel_id"])
        if key not in parcel_groups:
            raise ValueError("Link references a non-public housing parcel")
        signature = encoded({k: v for k, v in row.items() if k != "kind"})
        if signature in link_seen:
            duplicate_links += 1
            continue
        link_seen.add(signature)
        if row["match_status"] not in {"unique", "ambiguous", "none"}:
            raise ValueError("Unknown match status")
        if (row["candidate_id"] is not None) != (row["match_status"] == "unique"):
            raise ValueError("Match status contradicts candidate reference")
        parcel_links[key].append(row)
    registry, registry_identities, edges = ({}, {}, {})
    for key, group_id in parcel_groups.items():
        observed = parcel_links.get(key, [])
        statuses = {l["match_status"] for l in observed}
        status = (
            "no_link_observation"
            if not observed
            else next(iter(statuses))
            if len(observed) == 1
            else "multiple_link_observations"
        )
        group_stats[group_id]["registry_statuses"][status] += 1
        for link in observed:
            if link["candidate_id"] is None:
                continue
            c = candidates.get(link["candidate_id"])
            if c is None:
                raise ValueError("Missing referenced registry candidate")
            if (
                link["rules_version"] != names.RULES_VERSION
                or c["name"] != group_stats[group_id]["name"]
            ):
                raise ValueError("Exact-normalized relationship evidence does not agree")
            cid = stable_id("registry", c["snapshot_id"], c["cor_number"])
            identity = (c["snapshot_id"], c["cor_number"])
            if cid in registry_identities and registry_identities[cid] != identity:
                raise ValueError("Registry ID collision")
            registry_identities[cid] = identity
            record = {
                "id": cid,
                "registry_number": c["cor_number"],
                "name": c["name"],
                "status": c["status"],
                "filing_type": c["filing_type"],
                "snapshot_id": c["snapshot_id"],
            }
            if cid in registry and registry[cid] != record:
                raise ValueError("Conflicting duplicate registry identity")
            registry[cid] = record
            edge_key = (group_id, cid, link["rules_version"])
            edge = edges.setdefault(edge_key, {"parcels": set(), "tier_counts": Counter()})
            if key not in edge["parcels"]:
                edge["parcels"].add(key)
                edge["tier_counts"][all_rows[key]["tier"]] += 1
    tract_groups = defaultdict(set)
    for gid, county, geoid in holdings:
        tract_groups[geoid].add(gid)
    tracts = []
    for geoid, overview in sorted(tract_context.items()):
        stats = tract_stats[geoid]
        if stats["counts"]["housing_parcels"] != overview["housing_parcels"]:
            raise ValueError("Saved tract housing differs from captured source: " + geoid)
        for field in ("owner_types", "rental_statuses"):
            if dict(stats[field]) != overview[field]:
                raise ValueError("Saved tract distribution differs: " + field + " " + geoid)
        tracts.append(
            {
                "tract_geoid": geoid,
                "county": overview["county"],
                "context": frozen["details"][geoid]["tract"],
                **stats,
                "public_group_count": len(tract_groups[geoid]),
            }
        )
    public_total = sum(g["counts"]["housing_parcels"] for g in group_stats.values())
    cell_fields = ["county", "tract_geoid", "owner_type", "rental_status", "use_code", "tier"]
    ordered = lambda keys: sorted(keys, key=lambda k: encoded(k))
    result = {
        "schema_version": "investigation-v1",
        "counties": [{"county": k, **county_stats[k]} for k in sorted(county_stats)],
        "tracts": tracts,
        "geo": frozen["geo"],
        "groups": [group_stats[k] for k in sorted(group_stats)],
        "holdings": [
            dict(zip(["group_id", "county", "tract_geoid"], k), counts=holdings[k])
            for k in ordered(holdings)
        ],
        "joint_cells": [dict(zip(cell_fields, k), counts=cells[k]) for k in ordered(cells)],
        "group_cells": [
            dict(zip(["group_id", *cell_fields], k), counts=group_cells[k])
            for k in ordered(group_cells)
        ],
        "registry_candidates": [registry[k] for k in sorted(registry)],
        "relationships": [
            {
                "group_id": k[0],
                "candidate_id": k[1],
                "rules_version": k[2],
                "match_status": "unique",
                "method": "exact_normalized_name",
                "confidence_label": "unique_registry_candidate_unvalidated",
                "parcel_count": len(edges[k]["parcels"]),
                "tier_counts": dict(edges[k]["tier_counts"]),
            }
            for k in sorted(edges)
        ],
        "coverage": {
            "counts": global_counts,
            "mapped_housing_parcels": sum(t["counts"]["housing_parcels"] for t in tracts),
            "unmapped": [
                dict(zip(["county", "tract_geoid"], k), **unmapped[k]) for k in ordered(unmapped)
            ],
            "public_named_housing_parcels": public_total,
            "housing_parcels_without_public_group": global_counts["housing_parcels"] - public_total,
            "source_parcel_duplicates": 0,
            "exact_duplicate_link_rows_ignored": duplicate_links,
            "public_group_count": len(group_stats),
            "all_public_groups_included": True,
        },
    }
    validate(result)
    return result


def validate(data):
    total = data["coverage"]["counts"]["housing_parcels"]
    for section in ("counties", "joint_cells"):
        if sum(r["counts"]["housing_parcels"] for r in data[section]) != total:
            raise ValueError("Housing partition mismatch: " + section)
    if (
        sum(r["counts"]["housing_parcels"] for r in data["tracts"])
        + sum(r["counts"]["housing_parcels"] for r in data["coverage"]["unmapped"])
        != total
    ):
        raise ValueError("Mapped/unmapped housing mismatch")
    public_total = data["coverage"]["public_named_housing_parcels"]
    for section in ("groups", "holdings", "group_cells"):
        if sum(r["counts"]["housing_parcels"] for r in data[section]) != public_total:
            raise ValueError("Public partition mismatch: " + section)
    gids = {g["id"] for g in data["groups"]}
    if len(gids) != len(data["groups"]):
        raise ValueError("Duplicate group ID")
    per_group = {section: defaultdict(counts) for section in ("holdings", "group_cells")}
    for section, index in per_group.items():
        for row in data[section]:
            for k in COUNT_KEYS:
                index[row["group_id"]][k] += row["counts"][k]
    for g in data["groups"]:
        if public_name(g["name"], g["owner_type"]) != g["name"]:
            raise ValueError("Private group name")
        n = g["counts"]["housing_parcels"]
        for key in ("use_code_counts", "rental_statuses", "tier_counts", "registry_statuses"):
            if sum(g[key].values()) != n:
                raise ValueError("Group partition mismatch: " + key)
        for section in ("holdings", "group_cells"):
            if per_group[section][g["id"]] != g["counts"]:
                raise ValueError("Group holdings mismatch")
        if any(sum(c[k] for c in g["counties"].values()) != g["counts"][k] for k in COUNT_KEYS):
            raise ValueError("Group county partition mismatch")
    for r in data["holdings"] + data["group_cells"]:
        if r["group_id"] not in gids:
            raise ValueError("Orphan holding")
    holding_counts = {
        (r["group_id"], r["county"], r["tract_geoid"]): r["counts"] for r in data["holdings"]
    }
    if len(holding_counts) != len(data["holdings"]):
        raise ValueError("Duplicate sparse holding key")
    cell_holdings = defaultdict(counts)
    group_types = {g["id"]: g["owner_type"] for g in data["groups"]}
    for r in data["group_cells"]:
        if r["owner_type"] != group_types[r["group_id"]]:
            raise ValueError("Group joint type differs")
        bucket = cell_holdings[r["group_id"], r["county"], r["tract_geoid"]]
        for k in COUNT_KEYS:
            bucket[k] += r["counts"][k]
    if dict(cell_holdings) != holding_counts:
        raise ValueError("Group joint cells differ from tract holdings")
    cids = {c["id"] for c in data["registry_candidates"]}
    for r in data["relationships"]:
        if r["group_id"] not in gids or r["candidate_id"] not in cids:
            raise ValueError("Orphan registry relationship")
        if sum(r["tier_counts"].values()) != r["parcel_count"]:
            raise ValueError("Relationship tier mismatch")
    by_county, by_tract = (defaultdict(area), defaultdict(area))
    for row in data["joint_cells"]:
        n = row["counts"]["housing_parcels"]
        if n <= 0 or row["counts"]["all_parcels"] != n:
            raise ValueError("Invalid joint cell count")
        for summary in (by_county[row["county"]], by_tract[row["county"], row["tract_geoid"]]):
            for k in COUNT_KEYS:
                summary["counts"][k] += row["counts"][k]
            for target, source in [
                ("owner_types", "owner_type"),
                ("rental_statuses", "rental_status"),
                ("use_code_counts", "use_code"),
                ("tier_counts", "tier"),
            ]:
                summary[target][row[source]] += n
    areas = [(r, by_county[r["county"]]) for r in data["counties"]]
    areas += [
        (r, by_tract[r["county"], r["tract_geoid"]])
        for r in data["tracts"] + data["coverage"]["unmapped"]
    ]
    for actual, joint in areas:
        for k in (
            "housing_parcels",
            "housing_units_known_sum",
            "housing_units_missing_parcels",
            "housing_units_zero_parcels",
        ):
            if actual["counts"][k] != joint["counts"][k]:
                raise ValueError("Joint area unit/count mismatch")
        for field in ("owner_types", "rental_statuses", "use_code_counts", "tier_counts"):
            if actual[field] != joint[field]:
                raise ValueError("Joint area marginal mismatch")
    forbidden = {
        "owner_name_raw",
        "owner_mailing_address",
        "situs_address",
        "mailing_address",
        "match_key",
        "parcel_id",
    }

    def walk(value):
        if isinstance(value, dict):
            if forbidden.intersection(value):
                raise ValueError("Forbidden public field")
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(data)


def pack(data):
    data = json.loads(encoded(data))
    for section in TABLE_SECTIONS:
        records = data[section]
        for row in records:
            if "counts" in row:
                row["counts"] = [row["counts"][k] for k in COUNT_KEYS]
            if "counties" in row:
                row["counties"] = {
                    k: [v[c] for c in COUNT_KEYS] for k, v in row["counties"].items()
                }
        columns = sorted(records[0]) if records else []
        if any(sorted(r) != columns for r in records):
            raise ValueError("Inconsistent compact table columns")
        data[section] = {"columns": columns, "rows": [[r[k] for k in columns] for r in records]}
    data["encoding"] = {
        "format": "column_tables_v1",
        "tables": list(TABLE_SECTIONS),
        "count_columns": list(COUNT_KEYS),
    }
    return data


def unpack(data):
    data = json.loads(encoded(data))
    enc = data.pop("encoding")
    if enc != {
        "format": "column_tables_v1",
        "tables": list(TABLE_SECTIONS),
        "count_columns": list(COUNT_KEYS),
    }:
        raise ValueError("Unknown investigation encoding")
    for section in TABLE_SECTIONS:
        table = data[section]
        columns = table["columns"]
        if len(set(columns)) != len(columns) or any(len(r) != len(columns) for r in table["rows"]):
            raise ValueError("Invalid compact table row or columns")
        records = [dict(zip(columns, r)) for r in table["rows"]]
        for row in records:
            if "counts" in row:
                if len(row["counts"]) != len(COUNT_KEYS):
                    raise ValueError("Invalid compact counts")
                row["counts"] = dict(zip(COUNT_KEYS, row["counts"]))
            if "counties" in row:
                if any(len(v) != len(COUNT_KEYS) for v in row["counties"].values()):
                    raise ValueError("Invalid compact county counts")
                row["counties"] = {k: dict(zip(COUNT_KEYS, v)) for k, v in row["counties"].items()}
        data[section] = records
    return data


def build():
    if OUTPUT.resolve() == (ROOT / "app/data/investigation.json").resolve():
        raise RuntimeError(
            "Building straight into app/data/investigation.json is no longer supported; use the "
            "investigation-privacy builder. To reproduce an old build, set a different OUTPUT."
        )
    frozen = workspace()
    manifest = json.loads(MANIFEST.read_text())
    if digest(INPUT) != manifest["snapshot_sha256"]:
        raise ValueError("Capture hash mismatch")
    for key, file in [
        ("normalization_sha256", "names.py"),
        ("classification_sha256", "classifications.py"),
    ]:
        if manifest[key] != digest(ROOT / "pipeline/normalize" / file):
            raise ValueError("Name or classification rules changed since capture")
    data = aggregate(read_input(), frozen)
    if (
        data["coverage"]["counts"]["all_parcels"] != frozen["meta"]["counts"]["parcels"]
        or data["coverage"]["counts"]["housing_parcels"] != frozen["meta"]["counts"]["housing"]
    ):
        raise ValueError("Saved county totals differ from source")
    contract = json.loads((HERE / "contract.json").read_text())
    data["meta"] = {
        "build_id": BUILD,
        "workspace_sha256": WORKSPACE_SHA,
        "captured_at": manifest["transaction"]["captured_at"],
        "capture_snapshot_sha256": manifest["snapshot_sha256"],
        "selected_source_rows_sha256": manifest["source_selected_rows_sha256"],
        "transform_sha256": {p: digest(ROOT / p) for p in TRANSFORM_PATHS},
        "source_snapshots": frozen["meta"]["snapshots"],
        "classification_status": "heuristic_unvalidated",
        "normalization_version": names.RULES_VERSION,
        "classification_version": classifications.VERSION,
        "uncertainty": {
            "status": "historical_context_not_for_uncertainty_display",
            "companion": "uncertainty.json",
            "note": "ACS context fields are kept as originally built. Their stored margins of "
            "error mix methods with VRT-based CVs, so use the separate corrected "
            "uncertainty file for uncertainty displays. This file does not fix those older "
            "fields.",
        },
        "enumerations": {
            "owner_types": sorted(classifications.OWNER_TYPES),
            "rental_statuses": sorted(classifications.RENTAL_STATUSES),
            "tiers": ["A", "B", "C", "D"],
        },
        "definitions": {
            k: contract[k]
            for k in (
                "scope",
                "counts",
                "public_name_policy",
                "group_definition",
                "relationship_definition",
                "filters",
            )
        },
        "limits": [
            "Recorded-name groups are not verified legal entities, corporate families, beneficial "
            "owners or confirmed rental portfolios.",
            "No sale history, tenant-level rents, evictions or displacement outcomes are present.",
            "Tract ACS 2020–2024 context and DOR 2026 ownership are different vintages and units "
            "of observation.",
            "Other organizations are name-pattern categories, not certified nonprofits.",
            "Cut-off names and name cleaning may merge different owners or split one owner.",
            "Housing units sum reported non-null counts; they are not households or confirmed "
            "rentals.",
            "An absent link is not evidence that an owner is an individual; ambiguous matches have "
            "no selected registry candidate.",
        ],
    }
    validate(data)
    compact = pack(data)
    if encoded(unpack(compact)) != encoded(data):
        raise ValueError("Lossy compact-table roundtrip")
    OUTPUT.write_bytes(encoded(compact) + b"\n")
    receipt = {
        "verdict": "Build checks passed",
        "payload_sha256": digest(OUTPUT),
        "payload_bytes": OUTPUT.stat().st_size,
        "capture_sha256": digest(INPUT),
        "counts": {
            k: len(data[k])
            for k in (
                "tracts",
                "groups",
                "holdings",
                "joint_cells",
                "group_cells",
                "registry_candidates",
                "relationships",
            )
        },
        "coverage": data["coverage"],
        "command": ".venv/bin/python analysis/investigation-atlas/build.py build",
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "build.json").write_bytes(encoded(receipt) + b"\n")
    print(json.dumps({k: receipt[k] for k in ("payload_sha256", "payload_bytes", "counts")}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["capture", "build", "check"])
    args = parser.parse_args()
    if args.command == "capture":
        capture()
    elif args.command == "build":
        build()
    else:
        validate(unpack(json.loads(OUTPUT.read_text())))
        print("investigation contract checks passed")
