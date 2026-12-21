"""Starting from each owner profile's business registry match, finds other Florida companies that
share a filed principal address or officer, up to two steps away, using a temporary SQLite index
of the state corporation file. Skips mail drops, very busy addresses, and names used by company
filing services, and writes the links and the reasons any were skipped to a JSON file.
"""

from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import zipfile

ARCHIVE_SHA = "ddaa7c4d8f9e217dfe73f05a35f81e0842e47a365d34dc709dcede868f798a56"
PROFILE_SHA = "c7672b64722e38bea990f03e9d26ba3ecb80401b926fb2df72efb60abe8f8e0b"
VERSION = "registry-filed-evidence-v1"
ADDRESS_VERSION = "exact-filed-address-components-zip5-v1"
MAIL_DROP = re.compile("\\b(?:P[.\\s]*O[.\\s]*BOX|POBOX|PMB|PRIVATE MAIL)\\b")


def canonical(value):
    return " ".join(value.upper().split())


def packed(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def file_digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def address_key(a1, a2, city, state, postcode, country=""):
    a1, a2, city, state, postcode, country = map(
        canonical, (a1, a2, city, state, postcode, country)
    )
    if not a1 or not city or (not state) or (not postcode):
        return None
    if len(a1) == 42 or len(a2) == 42 or len(city) == 28:
        return None
    if re.fullmatch("\\d{5}(?:-?\\d{4})?", postcode):
        postcode = postcode[:5]
    return packed([a1, a2, city, state, postcode])


def parse_record(raw):
    if len(raw) != 1440:
        raise ValueError("Registry record length must be exactly 1440 bytes")
    line = raw.decode("ascii")
    get = lambda start, width: line[start - 1 : start - 1 + width].strip()
    record = {
        "id": get(1, 12),
        "status": get(205, 1),
        "file_date": get(473, 8),
        "last_transaction_date": get(496, 8),
        "more_than_six": get(495, 1),
        "principal_country": canonical(get(345, 2)),
        "principal": address_key(
            get(221, 42), get(263, 42), get(305, 28), get(333, 2), get(335, 10), get(345, 2)
        ),
        "principal_maildrop": bool(MAIL_DROP.search(canonical(get(221, 42) + " " + get(263, 42)))),
        "agent_address": address_key(get(588, 42), "", get(630, 28), get(658, 2), get(660, 9)),
        "agent_name": canonical(get(545, 42)),
        "officers": [],
    }
    if not record["id"]:
        raise ValueError("Missing corporate document ID")
    for slot in range(6):
        start = 669 + slot * 128
        title, kind, name = (get(start, 4), get(start + 4, 1), get(start + 5, 42))
        raw_name = line[start + 4 : start + 46]
        if not name:
            continue
        names = (
            [canonical(raw_name[:20]), canonical(raw_name[20:34]), canonical(raw_name[34:42])]
            if kind == "P"
            else [canonical(name)]
        )
        address = address_key(
            get(start + 47, 42), "", get(start + 89, 28), get(start + 117, 2), get(start + 119, 9)
        )
        key = packed([kind, names, address]) if kind in {"P", "C"} and title and address else None
        record["officers"].append(
            {
                "slot": slot + 1,
                "title": title,
                "type": kind,
                "name_key": canonical(name),
                "key": key,
                "name_at_field_limit": any(
                    len(part.rstrip()) == width
                    for part, width in zip(
                        [raw_name[:20], raw_name[20:34], raw_name[34:42]], [20, 14, 8]
                    )
                )
                if kind == "P"
                else len(name) == 42,
            }
        )
    return record


def features(record):
    if record["principal"]:
        yield ("P", record["principal"], 0)
    if record["agent_address"]:
        yield ("R", record["agent_address"], 0)
    if record["agent_name"]:
        yield ("N", record["agent_name"], 0)
    for officer in record["officers"]:
        if officer["key"]:
            yield ("O", officer["key"], officer["slot"])


def build_index(archive, directory, seed_ids, *, expected_sha=ARCHIVE_SHA):
    archive, directory = (Path(archive), Path(directory))
    if file_digest(archive) != expected_sha:
        raise ValueError("Registry archive does not match declared snapshot hash")
    directory.mkdir(mode=448)
    path = directory / "registry.sqlite"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 384)
    os.close(fd)
    conn = sqlite3.connect(path)
    conn.executescript(
        "PRAGMA temp_store=MEMORY; PRAGMA cache_size=-131072; CREATE TABLE meta(key TEXT PRIMARY "
        "KEY,value TEXT); CREATE TABLE company(doc TEXT PRIMARY KEY,raw BLOB,member TEXT,row_no "
        "INTEGER,row_sha TEXT); CREATE TABLE feature(kind TEXT,key TEXT,doc TEXT,slot INTEGER);"
    )
    meta = {
        "status": "loading",
        "source_sha256": expected_sha,
        "key_version": ADDRESS_VERSION,
        "snapshot_as_of": "2026-07-10",
        "scope": "Full quarterly snapshot; distinct active registry IDs",
        "missing_key_policy": "Not a count of physical sites; missing, cut-off or differently "
        "filed values are not resolved",
    }
    conn.executemany("INSERT INTO meta VALUES (?,?)", [(k, packed(v)) for k, v in meta.items()])
    conn.commit()
    counts = Counter()
    member_counts = {}
    started = time.monotonic()
    try:
        with zipfile.ZipFile(archive) as z:
            members = sorted(n for n in z.namelist() if re.fullmatch("cordata[0-9]\\.txt", n))
            if len(members) != 10:
                raise ValueError("Expected all ten quarterly members")
            for member in members:
                n = 0
                with z.open(member) as stream:
                    for row_no, line in enumerate(stream, 1):
                        raw = line.rstrip(b"\r\n")
                        n += 1
                        counts["records"] += 1
                        if len(raw) != 1440:
                            raise ValueError(
                                "Malformed registry row; address links need a complete registry "
                                "scan"
                            )
                        doc = raw[:12].decode("ascii").strip()
                        active = raw[204:205] == b"A"
                        if not active and doc not in seed_ids:
                            continue
                        record = parse_record(raw)
                        conn.execute(
                            "INSERT INTO company VALUES (?,?,?,?,?)",
                            (doc, raw, member, row_no, digest(raw)),
                        )
                        if active:
                            counts["active_distinct_companies"] += 1
                            rows = list(features(record))
                            conn.executemany(
                                "INSERT INTO feature VALUES (?,?,?,?)",
                                [(kind, key, doc, slot) for kind, key, slot in rows],
                            )
                            counts["feature_rows"] += len(rows)
                            counts["active_missing_or_truncated_principal"] += (
                                record["principal"] is None
                            )
                        if counts["records"] % 10000 == 0:
                            conn.commit()
                conn.commit()
                member_counts[member] = n
                print(
                    json.dumps(
                        {
                            "member_complete": member,
                            "records": n,
                            "cumulative_active_companies": counts["active_distinct_companies"],
                        }
                    ),
                    flush=True,
                )
        if file_digest(archive) != expected_sha:
            raise ValueError("Registry input changed during the scan")
        print(
            json.dumps({"census_rows_complete": dict(counts), "phase": "building_lookup_index"}),
            flush=True,
        )
        conn.execute("CREATE INDEX feature_lookup ON feature(kind,key,doc)")
        meta.update(
            status="complete",
            counts=dict(counts),
            members=member_counts,
            elapsed_seconds=time.monotonic() - started,
        )
        for key, value in meta.items():
            conn.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, packed(value)))
        conn.commit()
        meta["private_index_sha256"] = file_digest(path)
        (directory / "census.json").write_text(json.dumps(meta, indent=2) + "\n")
        return meta
    except BaseException:
        conn.rollback()
        conn.execute("UPDATE meta SET value=? WHERE key=?", (packed("failed"), "status"))
        conn.commit()
        raise
    finally:
        conn.close()


def metadata(conn):
    return {key: json.loads(value) for key, value in conn.execute("SELECT key,value FROM meta")}


def trace(conn, seeds):
    meta = metadata(conn)
    if meta.get("status") != "complete" or meta.get("key_version") != ADDRESS_VERSION:
        raise ValueError("A complete registry scan is required before tracing links")
    cache = {}
    adjacency = {}
    blocked = defaultdict(list)

    def observation(doc):
        if doc not in cache:
            row = conn.execute(
                "SELECT raw,member,row_no,row_sha FROM company WHERE doc=?", (doc,)
            ).fetchone()
            cache[doc] = (
                None
                if row is None
                else (
                    parse_record(row[0]),
                    {
                        "member": row[1],
                        "row": row[2],
                        "row_sha256": row[3],
                        "snapshot_sha256": meta["source_sha256"],
                    },
                )
            )
        return cache[doc]

    def count(kind, key):
        return conn.execute(
            "SELECT count(DISTINCT doc) FROM feature WHERE kind=? AND key=?", (kind, key)
        ).fetchone()[0]

    def neighbors(doc):
        if doc in adjacency:
            return adjacency[doc]
        adjacency[doc] = result = defaultdict(list)
        item = observation(doc)
        if item is None or item[0]["status"] != "A":
            blocked[doc].append({"reason": "missing_or_inactive_registry_seed_or_peer"})
            return result
        record, locator = item
        if not record["principal"]:
            blocked[doc].append({"reason": "missing_or_truncated_principal_address"})
        if record["more_than_six"] == "Y":
            blocked[doc].append(
                {
                    "reason": "source_reports_more_than_six_officers; "
                    "additional_officers_not_supplied"
                }
            )
        for officer in record["officers"]:
            if not officer["key"]:
                blocked[doc].append(
                    {
                        "reason": "officer_observation_missing_role_or_address_or_supported_type",
                        "slot": officer["slot"],
                    }
                )
            elif officer["name_at_field_limit"]:
                blocked[doc].append(
                    {
                        "reason": "officer_name_at_field_limit; identity_not_verified",
                        "slot": officer["slot"],
                    }
                )
        for kind, key, slot in features(record):
            if kind not in {"P", "O"}:
                continue
            if kind == "P":
                active_count, service_count = (count("P", key), count("R", key))
                if (
                    active_count > 10
                    or active_count < 1
                    or service_count >= 10
                    or record["principal_maildrop"]
                ):
                    blocked[doc].append(
                        {
                            "reason": "principal_address_candidate_safeguard",
                            "active_companies": active_count,
                            "agent_address_active_companies": service_count,
                            "maildrop": record["principal_maildrop"],
                        }
                    )
                    continue
            else:
                officer = next(o for o in record["officers"] if o["slot"] == slot)
                service_count = count("N", officer["name_key"])
                if service_count >= 100:
                    blocked[doc].append(
                        {
                            "reason": "officer_label_used_by_high_volume_registered_agent",
                            "slot": slot,
                            "active_companies": service_count,
                        }
                    )
                    continue
            for peer, peer_slot in conn.execute(
                "SELECT DISTINCT doc,slot FROM feature WHERE kind=? AND key=? AND doc!=? ORDER BY "
                "doc,slot",
                (kind, key, doc),
            ):
                peer_item = observation(peer)
                if peer_item is None:
                    raise ValueError("Indexed peer observation missing")
                if (kind, key, peer_slot) not in list(features(peer_item[0])):
                    raise ValueError("Peer source fields do not match indexed evidence")
                if (
                    kind == "P"
                    and record["principal_country"]
                    and peer_item[0]["principal_country"]
                    and (record["principal_country"] != peer_item[0]["principal_country"])
                ):
                    blocked[doc].append({"reason": "principal_country_conflict", "peer": peer})
                    continue
                evidence = {
                    "kind": "shared_principal_filed_address"
                    if kind == "P"
                    else "shared_filed_officer_observation",
                    "left": locator,
                    "right": peer_item[1],
                    "left_slot": slot,
                    "right_slot": peer_slot,
                    "rule_version": VERSION,
                    "source_as_of": meta["snapshot_as_of"],
                    "source_dates": [
                        {
                            "formation_filed": r["file_date"],
                            "last_transaction": r["last_transaction_date"],
                            "relationship_effective_date": None,
                        }
                        for r in [record, peer_item[0]]
                    ],
                    "interpretation": "possible relationship, inferred; not proof of the same "
                    "person, ownership or control",
                }
                if kind == "P":
                    evidence["address_count_certificate"] = {
                        "distinct_active_companies": active_count,
                        "key_version": ADDRESS_VERSION,
                        "source_sha256": meta["source_sha256"],
                        "complete_census": True,
                    }
                else:
                    other = next(o for o in peer_item[0]["officers"] if o["slot"] == peer_slot)
                    evidence["filed_roles"] = [officer["title"], other["title"]]
                    evidence["filed_types"] = [officer["type"], other["type"]]
                    evidence["name_at_field_limit"] = [
                        officer["name_at_field_limit"],
                        other["name_at_field_limit"],
                    ]
                result[peer].append(evidence)
        return result

    profiles = []
    for seed in seeds:
        doc = seed.get("registry_number")
        record = observation(doc) if doc else None
        result = {
            "profile_id": seed["profile_id"],
            "seed_registry_number": doc,
            "seed_identity": "unconfirmed recorded-name match; the relationship does not confirm "
            "the starting group",
            "paths": [],
            "stops": [],
            "status": "candidate_evidence",
            "unresolved_seed_candidates": seed.get("unresolved_seed_candidates", []),
        }
        if record is None or record[0]["status"] != "A":
            result["status"] = "unresolved"
            result["stops"].append({"reason": "no_active_registry_seed_observation"})
        else:
            first = neighbors(doc)
            for peer in sorted(first):
                result["paths"].append({"nodes": [doc, peer], "edges": [first[peer]]})
                for last in sorted(neighbors(peer)):
                    if last in {doc, peer}:
                        continue
                    result["paths"].append(
                        {"nodes": [doc, peer, last], "edges": [first[peer], adjacency[peer][last]]}
                    )
            for visited in sorted({doc, *first}):
                result["stops"].extend({"at": visited, **stop} for stop in blocked[visited])
            if not result["paths"]:
                result["stops"].append(
                    {"at": doc, "reason": "no_eligible_edges_under_declared_rules_and_snapshot"}
                )
        profiles.append(result)
    return {
        "schema": VERSION,
        "census": meta,
        "profiles": profiles,
        "limits": [
            "Matching filed values do not confirm that an address or person is the same.",
            "Country/address spelling differences and absent/truncated fields can miss "
            "relationships.",
            "Only active registry records are used to find possible relationships; inactive "
            "records are not followed.",
            "Only the six officer slots the registry supplies; no parent-company field and no "
            "conclusion about final control.",
            "No parcel or unit totals or main recorded-name groups are changed.",
            "Groups found within two links of different starting groups may overlap and are not "
            "merged.",
        ],
    }


def profile_seeds(raw):
    data = json.loads(raw)
    seeds = []
    for profile in data["profiles"]:
        edges = profile["candidate_relationships"]
        if len(edges) > 1:
            seeds.append(
                {
                    "profile_id": profile["profile_id"],
                    "registry_number": None,
                    "unresolved_seed_candidates": [
                        e["candidate"]["registry_number"] for e in edges
                    ],
                }
            )
        else:
            seeds.append(
                {
                    "profile_id": profile["profile_id"],
                    "registry_number": edges[0]["candidate"]["registry_number"] if edges else None,
                }
            )
    return seeds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--profiles", type=Path, required=True)
    parser.add_argument(
        "--private-root",
        type=Path,
        required=True,
        help="New private folder for the raw registry rows and index; kept on this computer only",
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="New output JSON with counts and corporate IDs"
    )
    args = parser.parse_args()
    private = Path(os.path.abspath(args.private_root))
    if private.parent.resolve() != private.parent or Path("/tmp") not in private.parents:
        raise ValueError("Raw private index must be in a new nonsymlink directory under /tmp")
    output = Path(os.path.abspath(args.output))
    if (
        Path(__file__).resolve().parent not in output.parents
        or output.parent.resolve() != output.parent
    ):
        raise ValueError(
            "Output must stay inside analysis/owner-profiles with no symlinked parent folders"
        )
    raw = args.profiles.read_bytes()
    if digest(raw) != PROFILE_SHA:
        raise ValueError("Profile selection identity changed")
    if args.output.exists() or args.output.is_symlink():
        raise FileExistsError("Output must be new")
    seeds = profile_seeds(raw)
    census = build_index(
        args.archive,
        args.private_root,
        {s["registry_number"] for s in seeds if s["registry_number"]},
    )
    if file_digest(args.private_root / "registry.sqlite") != census["private_index_sha256"]:
        raise ValueError("Private registry index changed before extraction")
    conn = sqlite3.connect(f"file:{args.private_root / 'registry.sqlite'}?mode=ro", uri=True)
    try:
        result = trace(conn, seeds)
    finally:
        conn.close()
    result["profile_source_sha256"] = PROFILE_SHA
    result["private_index_sha256"] = census["private_index_sha256"]
    result["implementation_sha256"] = file_digest(Path(__file__))
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(
        json.dumps(
            {
                "profiles": len(result["profiles"]),
                "paths": sum(len(p["paths"]) for p in result["profiles"]),
                "output": str(args.output),
            }
        )
    )


if __name__ == "__main__":
    main()
