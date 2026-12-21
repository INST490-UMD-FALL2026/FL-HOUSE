"""For each owner profile, follows the company links in the saved research graph (a shared filed
address or officer in the state corporation file) and adds up the parcels and units held by the
owner names tied to those companies, by county. Keeps only links that pass its checks and also
counts parcels shared between profiles.
"""

from collections import Counter, defaultdict
from copy import deepcopy
import re

VERSION = "bounded-filing-association-footprints-v1"
AS_OF = "2026-07-10"
REGISTRY_SHA = "ddaa7c4d8f9e217dfe73f05a35f81e0842e47a365d34dc709dcede868f798a56"
RULE = "registry-filed-evidence-v1"
ADDRESS_RULE = "exact-filed-address-components-zip5-v1"
MECHANISMS = {"shared_principal_filed_address", "shared_filed_officer_observation"}
COUNT_FIELDS = ("parcels", "known_units", "missing_unit_parcels", "zero_unit_parcels")
NODE_KEYS = {
    "id",
    "registry_number",
    "name",
    "name_policy",
    "status_at_source",
    "source_as_of",
    "interpretation",
}
EDGE_KEYS = {
    "id",
    "left",
    "right",
    "evidence_ids",
    "mechanisms",
    "address_active_companies",
    "address_rule_maximum",
    "filed_roles_differ",
    "total_evidence",
    "interpretation",
}
EVIDENCE_KEYS = {
    "id",
    "mechanism",
    "rule_version",
    "source_as_of",
    "source_observations",
    "filed_roles_differ",
    "name_at_field_limit",
    "address_count_certificate",
    "interpretation",
    "private_evidence_withheld",
}
OBS_KEYS = {
    "registry_number",
    "archive_sha256",
    "member_label",
    "row_number",
    "row_sha256",
    "officer_slot",
    "formation_filed_date",
    "last_transaction_date",
    "relationship_effective_date",
}
CERT_KEYS = {
    "distinct_active_companies",
    "key_version",
    "source_sha256",
    "complete_census",
    "maximum_allowed",
    "physical_address_identity_verified",
    "scope",
}
GRAPH_PROFILE_KEYS = {
    "nodes",
    "edges",
    "seed_identity",
    "seed_registry_number",
    "status",
    "stops",
    "total_paths",
}
STOP_KEYS = {
    "reason",
    "at",
    "peer",
    "slot",
    "active_companies",
    "agent_address_active_companies",
    "maildrop",
}


def closed(value, keys):
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError("Unsupported source schema")


def doc(value):
    return isinstance(value, str) and re.fullmatch("[A-Za-z0-9]{1,12}", value) is not None


def public_id(value):
    return isinstance(value, str) and re.fullmatch("name_[a-f0-9]{24}", value) is not None


def counts(keys, units):
    result = dict.fromkeys(COUNT_FIELDS, 0)
    for key in keys:
        value = units[key]
        result["parcels"] += 1
        if value is None:
            result["missing_unit_parcels"] += 1
        else:
            result["known_units"] += value
            result["zero_unit_parcels"] += value == 0
    return result


def scoped(keys, units):
    return {
        scope: counts(
            keys if scope == "both_counties" else {k for k in keys if k[0] == scope}, units
        )
        for scope in ["duval", "leon", "both_counties"]
    }


def difference(a, b):
    return {scope: {f: a[scope][f] - b[scope][f] for f in COUNT_FIELDS} for scope in a}


def evidence_decision(proof, edge, nodes):
    closed(proof, EVIDENCE_KEYS)
    reasons = []
    warnings = []
    if proof["mechanism"] not in MECHANISMS:
        reasons.append("unsupported_or_agent_only_mechanism")
    if proof["rule_version"] != RULE:
        reasons.append("unreviewed_evidence_rule")
    if proof["source_as_of"] != AS_OF:
        reasons.append("evidence_snapshot_mismatch")
    refs = proof["source_observations"]
    if not isinstance(refs, list):
        raise ValueError("Invalid source observation collection")
    if len(refs) != 2:
        reasons.append("source_observation_pair_missing")
    else:
        for ref in refs:
            closed(ref, OBS_KEYS)
            if ref["archive_sha256"] != REGISTRY_SHA:
                reasons.append("source_archive_mismatch")
            if (
                type(ref["row_number"]) is not int
                or ref["row_number"] < 1
                or (not re.fullmatch("[a-f0-9]{64}", ref["row_sha256"]))
                or (
                    not re.fullmatch(
                        "Quarterly corporate records member [0-9]", ref["member_label"]
                    )
                )
            ):
                reasons.append("source_locator_invalid")
            if ref["relationship_effective_date"] is not None:
                reasons.append("unsupported_relationship_effective_date")
        if {r["registry_number"] for r in refs} != {edge["left"], edge["right"]}:
            reasons.append("source_pair_endpoint_mismatch")
    if any(
        nodes[n]["status_at_source"] != "A" or nodes[n]["source_as_of"] != AS_OF
        for n in [edge["left"], edge["right"]]
    ):
        reasons.append("inactive_or_wrong_snapshot_endpoint")
    flags = proof["name_at_field_limit"]
    if not isinstance(flags, list) or len(flags) != 2 or any(type(v) is not bool for v in flags):
        reasons.append("invalid_field_limit_provenance")
    elif any(flags):
        warnings.append("filed_officer_name_at_source_limit_unvalidated_identity")
    if type(proof["filed_roles_differ"]) is not bool:
        reasons.append("invalid_filed_role_provenance")
    cert = proof["address_count_certificate"]
    if proof["mechanism"] == "shared_principal_filed_address":
        if not isinstance(cert, dict):
            reasons.append("missing_complete_address_census_certificate")
        else:
            closed(cert, CERT_KEYS)
            if (
                type(cert["distinct_active_companies"]) is not int
                or not 1 <= cert["distinct_active_companies"] <= 10
            ):
                reasons.append("address_active_company_cap_violation")
            if (
                cert["complete_census"] is not True
                or cert["maximum_allowed"] != 10
                or type(cert["maximum_allowed"]) is not int
                or (cert["key_version"] != ADDRESS_RULE)
                or (cert["source_sha256"] != REGISTRY_SHA)
                or (cert["physical_address_identity_verified"] is not False)
            ):
                reasons.append("address_certificate_not_reviewed_complete_census")
    elif proof["mechanism"] == "shared_filed_officer_observation":
        if cert is not None:
            reasons.append("officer_mechanism_has_address_certificate")
        if len(refs) != 2 or any(
            type(r["officer_slot"]) is not int or not 1 <= r["officer_slot"] <= 6 for r in refs
        ):
            reasons.append("missing_supported_filed_officer_slot")
        warnings.append(
            "filed_role_and_supported_type_checks_rely_on_reviewed_rule_v1_not_raw_person_identity"
        )
    return {
        "eligible": not reasons,
        "reasons": sorted(set(reasons)),
        "warnings": sorted(set(warnings)),
    }


def build(profiles, graph, paths, groups, candidates, relationships, parcel_rows):
    closed(graph, {"schema", "nodes", "edges", "evidence", "profiles", "limits"})
    if graph["schema"] != "research-graph-v1":
        raise ValueError("Unsupported graph schema")
    for gid, group in groups.items():
        closed(group, {"id", "name", "owner_type", "registry_states"})
        if (
            not public_id(gid)
            or group["id"] != gid
            or group["owner_type"] not in {"business", "government", "other_organization"}
            or (not isinstance(group["name"], str))
        ):
            raise ValueError("Invalid public owner group")
    gdocs = defaultdict(set)
    docgroups = defaultdict(set)
    all_docgroups = defaultdict(set)
    mapping_edges = defaultdict(list)
    for cid, c in candidates.items():
        closed(c, {"id", "registry_number", "status"})
        if c["id"] != cid or not doc(c["registry_number"]):
            raise ValueError("Invalid public registry reference")
    for edge in relationships:
        closed(edge, {"group_id", "candidate_id", "match_status", "method", "rules_version"})
        gid, cid = (edge["group_id"], edge["candidate_id"])
        if gid not in groups or cid not in candidates:
            raise ValueError("Orphan candidate mapping")
        gdocs[gid].add(candidates[cid]["registry_number"])
        mapping_edges[gid].append(deepcopy(edge))
        all_docgroups[candidates[cid]["registry_number"]].add(gid)
        if (
            edge["match_status"] == "unique"
            and edge["method"] == "exact_normalized_name"
            and (edge["rules_version"] == "names-v1")
            and (candidates[cid]["status"] == "A")
            and (set(groups[gid]["registry_states"]) == {"unique"})
        ):
            docgroups[candidates[cid]["registry_number"]].add(gid)
    mappings = {}
    for nid, node in graph["nodes"].items():
        closed(node, NODE_KEYS)
        if not doc(nid) or node["id"] != nid or node["registry_number"] != nid:
            raise ValueError("Invalid graph node identity")
        possible = sorted(all_docgroups[nid])
        qualified = [gid for gid in possible if gid in docgroups[nid] and gdocs[gid] == {nid}]
        if node["status_at_source"] != "A" or node["source_as_of"] != AS_OF:
            reason = "inactive_or_wrong_snapshot_company"
        elif len(possible) > 1:
            reason = "multiple_public_groups_for_company_unresolved"
        elif len(qualified) != 1:
            reason = "missing_or_ambiguous_public_candidate_mapping"
        else:
            reason = None
        gid = qualified[0] if reason is None else None
        mappings[nid] = {
            "group_id": gid,
            "status": "unambiguous_candidate_mapping" if gid else "unresolved",
            "reasons": [] if gid else [reason],
            "candidate_group_ids": possible,
            "approved_label": groups[gid]["name"] if gid else None,
            "mapping_evidence": [e for group_id in possible for e in mapping_edges[group_id]],
            "status_at_source": node["status_at_source"],
            "source_as_of": node["source_as_of"],
            "identity_verified": False,
        }
    proofs = {}
    edge_decisions = {}
    for eid, edge in graph["edges"].items():
        closed(edge, EDGE_KEYS)
        if (
            edge["id"] != eid
            or edge["left"] not in graph["nodes"]
            or edge["right"] not in graph["nodes"]
            or (edge["left"] == edge["right"])
        ):
            raise ValueError("Invalid source edge identity")
        if len(edge["evidence_ids"]) != len(set(edge["evidence_ids"])) or edge[
            "total_evidence"
        ] != len(edge["evidence_ids"]):
            raise ValueError("Source evidence count mismatch")
        good = []
        bad = []
        for sid in edge["evidence_ids"]:
            if sid not in graph["evidence"] or graph["evidence"][sid]["id"] != sid:
                raise ValueError("Orphan source evidence")
            decision = evidence_decision(graph["evidence"][sid], edge, graph["nodes"])
            proofs[sid] = decision
            (good if decision["eligible"] else bad).append(sid)
        all_proofs = [graph["evidence"][sid] for sid in edge["evidence_ids"]]
        expected_mechanisms = sorted({p["mechanism"] for p in all_proofs})
        expected_counts = sorted(
            {
                p["address_count_certificate"]["distinct_active_companies"]
                for p in all_proofs
                if p["address_count_certificate"]
            }
        )
        summary_ok = (
            edge["mechanisms"] == expected_mechanisms
            and edge["address_active_companies"] == expected_counts
            and (edge["address_rule_maximum"] == (10 if expected_counts else None))
            and (edge["filed_roles_differ"] == any(p["filed_roles_differ"] for p in all_proofs))
        )
        reasons = []
        if not good:
            reasons.append("no_supported_active_source_evidence")
        if not summary_ok:
            reasons.append("edge_summary_differs_from_source_evidence")
        edge_decisions[eid] = {
            "eligible": bool(good) and summary_ok,
            "eligible_evidence_ids": good,
            "excluded_evidence_ids": bad,
            "reasons": reasons,
        }
    if set(proofs) != set(graph["evidence"]):
        raise ValueError("Unreferenced source evidence")
    units = {}
    members = defaultdict(set)
    input_rows = 0
    duplicate_rows = 0
    memberships = set()
    for row in parcel_rows:
        closed(row, {"county", "parcel_id", "group_id", "units"})
        county, pid, gid, value = (row[k] for k in ["county", "parcel_id", "group_id", "units"])
        if (
            county not in {"duval", "leon"}
            or not isinstance(pid, str)
            or (not pid)
            or (gid not in groups)
            or (value is not None and (type(value) is not int or value < 0))
        ):
            raise ValueError("Invalid public parcel contract")
        key = (county, pid)
        input_rows += 1
        if key in units and units[key] != value:
            raise ValueError(
                "Conflicting unit evidence for one county-qualified parcel; no winner selected"
            )
        units[key] = value
        members[gid].add(key)
        duplicate_rows += (key, gid) in memberships
        memberships.add((key, gid))
    pindex = {p["profile_id"]: p for p in profiles}
    if (
        len(pindex) != len(profiles)
        or set(pindex) != set(paths)
        or set(pindex) != set(graph["profiles"])
    ):
        raise ValueError("Seed/path/profile population mismatch")
    output = []
    footprints = {}
    all_path_ids = set()
    path_counts = Counter()
    for pid, p in sorted(pindex.items()):
        closed(p, {"profile_id", "county", "group_id", "candidate_docs"})
        if (
            p["county"] not in {"duval", "leon"}
            or p["group_id"] not in groups
            or pid != p["county"] + ":" + p["group_id"]
        ):
            raise ValueError("Invalid profile namespace")
        source = graph["profiles"][pid]
        closed(source, GRAPH_PROFILE_KEYS)
        seed = source["seed_registry_number"]
        declared = p["candidate_docs"]
        if len(set(declared)) != len(declared) or set(declared) != gdocs[p["group_id"]]:
            raise ValueError("Profile registry matches differ from the group mapping")
        if seed != (declared[0] if len(declared) == 1 else None):
            raise ValueError("Seed registry record does not match the profile")
        if source["total_paths"] != len(paths[pid]):
            raise ValueError("Seed path count mismatch")
        allowed_nodes = {x["id"]: x["min_depth"] for x in source["nodes"]}
        allowed_edges = {x["edge_id"]: x["min_depth"] for x in source["edges"]}
        if len(allowed_nodes) != len(source["nodes"]) or len(allowed_edges) != len(source["edges"]):
            raise ValueError("Duplicate node or edge in profile graph")
        seed_ok = seed in mappings and mappings[seed]["group_id"] == p["group_id"]
        reached = {seed} if seed_ok else set()
        decisions = []
        for path in paths[pid]:
            closed(path, {"id", "nodes", "edge_ids", "depth"})
            if any(n not in graph["nodes"] for n in path["nodes"]) or any(
                eid not in graph["edges"] for eid in path["edge_ids"]
            ):
                raise ValueError("Orphan source path reference")
            key = (pid, path["id"])
            if key in all_path_ids:
                raise ValueError("Duplicate path identity")
            all_path_ids.add(key)
            reasons = []
            if not seed_ok:
                reasons.append("no_unambiguous_active_seed_mapping")
            if (
                type(path["depth"]) is not int
                or not 1 <= path["depth"] <= 2
                or len(path["nodes"]) != len(path["edge_ids"]) + 1
                or (path["depth"] != len(path["edge_ids"]))
            ):
                reasons.append("path_depth_or_grain_violation")
            if not path["nodes"] or path["nodes"][0] != seed:
                reasons.append("path_does_not_start_at_reviewed_seed")
            if len(set(path["nodes"])) != len(path["nodes"]):
                reasons.append("cyclic_path_excluded")
            for i, n in enumerate(path["nodes"]):
                if n not in graph["nodes"] or n not in allowed_nodes or allowed_nodes[n] > i:
                    reasons.append("node_outside_reviewed_seed_scope")
                elif (
                    graph["nodes"][n]["status_at_source"] != "A"
                    or graph["nodes"][n]["source_as_of"] != AS_OF
                ):
                    reasons.append("inactive_or_wrong_snapshot_path_node")
            for i, eid in enumerate(path["edge_ids"]):
                if (
                    eid not in graph["edges"]
                    or eid not in allowed_edges
                    or allowed_edges[eid] > i + 1
                ):
                    reasons.append("edge_outside_reviewed_seed_scope")
                    continue
                edge = graph["edges"][eid]
                if i + 1 >= len(path["nodes"]) or {edge["left"], edge["right"]} != set(
                    path["nodes"][i : i + 2]
                ):
                    reasons.append("path_edge_endpoint_mismatch")
                if not edge_decisions[eid]["eligible"]:
                    reasons.append("path_contains_unsupported_edge")
            accepted = not reasons
            if accepted:
                reached.update(path["nodes"])
            decisions.append(
                dict(path, accepted_for_footprint=accepted, reasons=sorted(set(reasons)))
            )
            path_counts["accepted" if accepted else "excluded"] += 1
        group_ids = {p["group_id"]} | {
            mappings[n]["group_id"] for n in reached if mappings[n]["group_id"] is not None
        }
        baseline = set(members[p["group_id"]])
        keys = set().union(*(members[gid] for gid in group_ids))
        footprints[pid] = keys
        base, foot = (scoped(baseline, units), scoped(keys, units))
        extra = difference(foot, base)
        assert all(v >= 0 for s in extra.values() for v in s.values())
        summed = {
            scope: {
                f: sum(scoped(members[gid], units)[scope][f] for gid in group_ids)
                for f in COUNT_FIELDS
            }
            for scope in foot
        }
        stops = []
        for stop in source["stops"]:
            if not isinstance(stop, dict) or set(stop) - STOP_KEYS or "reason" not in stop:
                raise ValueError("Unsupported stop schema")
            stops.append(deepcopy(stop))
        output.append(
            {
                "profile_id": pid,
                "seed_profile_county": p["county"],
                "seed_group_id": p["group_id"],
                "seed_recorded_name": groups[p["group_id"]]["name"],
                "status": "unvalidated_filing_association_footprint",
                "verified_operation": False,
                "unambiguous_active_seed_mapping": seed_ok,
                "seed_registry_number": seed,
                "source_graph_status": source["status"],
                "source_stops": stops,
                "baseline_counts": base,
                "footprint_counts": foot,
                "additional_counts": extra,
                "raw_group_membership_counts": summed,
                "within_footprint_duplicate_membership_excess": difference(summed, foot),
                "included_public_groups": [
                    {"group_id": gid, "approved_recorded_name": groups[gid]["name"]}
                    for gid in sorted(group_ids)
                ],
                "reached_company_nodes": sorted(reached),
                "unresolved_reached_nodes": [
                    n for n in sorted(reached) if mappings[n]["group_id"] is None
                ],
                "paths": decisions,
                "path_counts": {
                    "source": len(decisions),
                    "accepted": sum(x["accepted_for_footprint"] for x in decisions),
                    "excluded": sum(not x["accepted_for_footprint"] for x in decisions),
                },
                "baseline_scope": "Original recorded-name group, kept even when it has no usable "
                "starting point for finding relationships",
                "expansion_scope": "Only companies on paths from a starting group, at most 2 links "
                "away; links are not followed beyond that",
            }
        )
    multiplicity = Counter(k for keys in footprints.values() for k in keys)
    union = set(multiplicity)
    weighted = {
        s: {f: sum(o["footprint_counts"][s][f] for o in output) for f in COUNT_FIELDS}
        for s in ["duval", "leon", "both_counties"]
    }
    histogram = [
        {
            "seed_footprint_memberships": n,
            "counts": scoped({k for k, v in multiplicity.items() if v == n}, units),
        }
        for n in sorted(set(multiplicity.values()))
    ]
    for scope in weighted:
        for f in COUNT_FIELDS:
            assert (
                sum(x["seed_footprint_memberships"] * x["counts"][scope][f] for x in histogram)
                == weighted[scope][f]
            )
    pairwise = []
    for i, left in enumerate(sorted(footprints)):
        for right in sorted(footprints)[i + 1 :]:
            pairwise.append(
                {
                    "left_profile_id": left,
                    "right_profile_id": right,
                    "intersection_counts": scoped(footprints[left] & footprints[right], units),
                }
            )
    membership_multiplicity = Counter(k for k, gid in memberships)
    result = {
        "schema_version": VERSION,
        "interpretation": "Unconfirmed groups linked through registry filings; not confirmed "
        "owners, operations, control or market concentration",
        "rules": {
            "maximum_depth": 2,
            "source_as_of": AS_OF,
            "registry_archive_sha256": REGISTRY_SHA,
            "reviewed_evidence_rule": RULE,
            "address_maximum_active_companies": 10,
            "mapping": "Exact cleaned-name match to one active registry company; every name in the "
            "group matched uniquely, the group links to exactly 1 company, and that "
            "company links to exactly 1 public group",
            "officer_role_basis": "Uses the documented link rule and the registry's officer slots; "
            "private filed role, type, name and address text is not reread "
            "or guessed",
            "field_limit_policy": "Keep the rule-based links, with warnings where a field hit its "
            "length limit; a filed value is never treated as identifying a "
            "person",
            "parcel_key": "County plus source parcel key, used internally only; never published or "
            "hashed per key",
            "seed_footprints_are_partition": False,
        },
        "profiles": output,
        "node_mappings": mappings,
        "edge_decisions": edge_decisions,
        "evidence_decisions": proofs,
        "source_edges": deepcopy(graph["edges"]),
        "source_evidence": deepcopy(graph["evidence"]),
        "accounting": {
            "source_profile_count": len(profiles),
            "source_paths": len(all_path_ids),
            "path_decisions": dict(path_counts),
            "source_edges": len(graph["edges"]),
            "source_evidence": len(graph["evidence"]),
            "public_input_rows": input_rows,
            "distinct_public_parcel_keys": len(units),
            "exact_duplicate_membership_rows": duplicate_rows,
            "distinct_group_memberships": len(memberships),
            "multi_group_parcel_keys": sum(v > 1 for v in membership_multiplicity.values()),
        },
        "overlap": {
            "footprints_are_not_additive": True,
            "union_counts": scoped(union, units),
            "summed_seed_footprint_memberships": weighted,
            "summation_excess_over_union": difference(weighted, scoped(union, units)),
            "multiplicity_histogram": histogram,
            "pairwise_intersections": pairwise,
        },
        "limits": [
            "Links between starting groups, registry records and filings are not confirmed; they "
            "do not show identity, corporate family, parent company, operations or control",
            "Public named housing only, not all housing or rental stock; a company that is unknown "
            "or not mapped may still own property",
            "Active means at the retained quarterly snapshot; relationship effective dates and "
            "missing officer slots are not supplied",
            "Starting groups overlap, including the same recorded name chosen in both counties; "
            "never add them up to count owners or measure concentration",
            "County-specific and both-county counts are separate; units are recorded units, not "
            "occupied households or verified rentals",
            "All original links, evidence, paths, exclusions and stopping points are kept; no new "
            "source records were traced and the main relationship graph is unchanged",
        ],
    }
    privacy_check(result)
    return result


def privacy_check(value):
    forbidden = {
        "parcel_id",
        "officer_name",
        "owner_name",
        "private_key",
        "match_key",
        "address",
        "street_address",
        "raw",
        "private_workdir",
    }
    if isinstance(value, dict):
        if set(value) & forbidden:
            raise ValueError("Private field found in output")
        for item in value.values():
            privacy_check(item)
    elif isinstance(value, list):
        for item in value:
            privacy_check(item)
    elif isinstance(value, str) and any(
        s in value for s in ["/home/", "/tmp/", "file://", "Bearer "]
    ):
        raise ValueError("Output contains a private path or credential")
