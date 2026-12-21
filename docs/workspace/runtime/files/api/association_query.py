"""Loads the saved company association file, checks its hash and layout, and answers paged
questions about it: profiles by county, one profile's linked companies, and parcels shared
between profiles. Used by api/associations.py.
"""

from __future__ import annotations
import copy
import hashlib
import json
import math
import re
from typing import Any

SCHEMA_VERSION = "bounded-filing-association-footprints-v1"
COUNTY_SCOPES = ("duval", "leon", "both_counties")
COUNT_FIELDS = ("parcels", "known_units", "missing_unit_parcels", "zero_unit_parcels")
PROFILE_ID_RE = re.compile("^(duval|leon):name_[a-f0-9]{24}$")
PROFILE_KEYS = {
    "profile_id",
    "seed_profile_county",
    "seed_group_id",
    "seed_recorded_name",
    "status",
    "verified_operation",
    "unambiguous_active_seed_mapping",
    "seed_registry_number",
    "source_graph_status",
    "source_stops",
    "baseline_counts",
    "footprint_counts",
    "additional_counts",
    "raw_group_membership_counts",
    "within_footprint_duplicate_membership_excess",
    "included_public_groups",
    "reached_company_nodes",
    "unresolved_reached_nodes",
    "paths",
    "path_counts",
    "baseline_scope",
    "expansion_scope",
}
MAPPING_KEYS = {
    "group_id",
    "status",
    "reasons",
    "candidate_group_ids",
    "approved_label",
    "mapping_evidence",
    "status_at_source",
    "source_as_of",
    "identity_verified",
}
PAIR_KEYS = {"left_profile_id", "right_profile_id", "intersection_counts"}
STOP_KEYS = {
    "reason",
    "at",
    "peer",
    "slot",
    "active_companies",
    "agent_address_active_companies",
    "maildrop",
}
SOURCE_PIN_KEYS = {
    "graph",
    "parcel_manifest",
    "paths",
    "profiles",
    "public_C",
    "public_parcel_database",
    "research_manifest",
}
MAX_PAGE_SIZE = 50
MAX_PAGE = 100000


class FootprintQueryError(ValueError):
    pass


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _is_int(value: Any) -> bool:
    return type(value) is int


def _check_counts(value: Any, where: str) -> None:
    if not isinstance(value, dict) or set(value) != set(COUNTY_SCOPES):
        raise FootprintQueryError(f"Invalid scope set in {where}")
    for scope in COUNTY_SCOPES:
        block = value[scope]
        if not isinstance(block, dict) or set(block) != set(COUNT_FIELDS):
            raise FootprintQueryError(f"Invalid count fields in {where}:{scope}")
        for field in COUNT_FIELDS:
            if not _is_int(block[field]) or block[field] < 0:
                raise FootprintQueryError(f"Invalid count value in {where}:{scope}:{field}")


def _check_profile(profile: Any, where: str) -> None:
    if not isinstance(profile, dict) or set(profile) != PROFILE_KEYS:
        raise FootprintQueryError(f"Invalid profile shape in {where}")
    if not isinstance(profile["profile_id"], str) or not PROFILE_ID_RE.fullmatch(
        profile["profile_id"]
    ):
        raise FootprintQueryError(f"Invalid profile_id in {where}")
    if profile["seed_profile_county"] != profile["profile_id"].split(":", 1)[0]:
        raise FootprintQueryError(f"Profile county mismatch in {where}")
    if profile["verified_operation"] is not False:
        raise FootprintQueryError(f"Profile must keep verified_operation false in {where}")
    for key in (
        "baseline_counts",
        "footprint_counts",
        "additional_counts",
        "raw_group_membership_counts",
        "within_footprint_duplicate_membership_excess",
    ):
        _check_counts(profile[key], f"{where}:{key}")
    if not isinstance(profile["paths"], list):
        raise FootprintQueryError(f"Invalid paths list in {where}")
    if not isinstance(profile["source_stops"], list):
        raise FootprintQueryError(f"Invalid source_stops list in {where}")
    for stop in profile["source_stops"]:
        if not isinstance(stop, dict) or not set(stop) <= STOP_KEYS or "reason" not in stop:
            raise FootprintQueryError(f"Invalid stop shape in {where}")
    groups = profile["included_public_groups"]
    if not isinstance(groups, list) or not groups:
        raise FootprintQueryError(f"Empty or invalid included_public_groups in {where}")
    for group in groups:
        if not isinstance(group, dict) or set(group) != {"group_id", "approved_recorded_name"}:
            raise FootprintQueryError(f"Invalid included group shape in {where}")


def _check_pair(pair: Any, where: str) -> None:
    if not isinstance(pair, dict) or set(pair) != PAIR_KEYS:
        raise FootprintQueryError(f"Invalid overlap pair shape in {where}")
    _check_counts(pair["intersection_counts"], where)


def _check_page(page: Any, page_size: Any) -> tuple[int, int]:
    if isinstance(page, bool) or not _is_int(page) or (not 1 <= page <= MAX_PAGE):
        raise FootprintQueryError(f"page must be an integer between 1 and {MAX_PAGE}")
    if (
        isinstance(page_size, bool)
        or not _is_int(page_size)
        or (not 1 <= page_size <= MAX_PAGE_SIZE)
    ):
        raise FootprintQueryError(f"page_size must be an integer between 1 and {MAX_PAGE_SIZE}")
    return (page, page_size)


def _page(items: list, page: int, page_size: int) -> dict:
    total = len(items)
    start = (page - 1) * page_size
    return {
        "items": copy.deepcopy(items[start : start + page_size]),
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": math.ceil(total / page_size),
            "has_more": start + page_size < total,
        },
    }


class FootprintQuery:
    def __init__(
        self,
        raw: bytes,
        *,
        expected_sha256: str,
        expected_association_id: str,
        expected_source_pins: dict[str, str],
    ) -> None:
        if not isinstance(raw, (bytes, bytearray)):
            raise FootprintQueryError("Artifact bytes required")
        raw = bytes(raw)
        if _sha256(raw) != expected_sha256:
            raise FootprintQueryError("Artifact bytes do not match expected SHA-256")
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise FootprintQueryError("Artifact is not valid JSON") from exc
        if not isinstance(data, dict) or set(data) != {
            "schema_version",
            "association_id",
            "source",
            "rules",
            "limits",
            "profiles",
            "node_mappings",
            "edge_decisions",
            "evidence_decisions",
            "source_edges",
            "source_evidence",
            "accounting",
            "overlap",
            "interpretation",
        }:
            raise FootprintQueryError("Artifact top-level shape mismatch")
        if data["schema_version"] != SCHEMA_VERSION:
            raise FootprintQueryError("Artifact schema version mismatch")
        if data["association_id"] != expected_association_id:
            raise FootprintQueryError("Association ID mismatch")
        source = data["source"]
        if not isinstance(source, dict) or set(source["input_sha256"]) != SOURCE_PIN_KEYS:
            raise FootprintQueryError("Source pin set mismatch")
        if set(expected_source_pins) != SOURCE_PIN_KEYS:
            raise FootprintQueryError("Expected source pins must cover all pinned inputs")
        for name, pin in expected_source_pins.items():
            if source["input_sha256"].get(name) != pin:
                raise FootprintQueryError(f"Source pin mismatch for {name}")
        profiles = data["profiles"]
        if not isinstance(profiles, list) or not profiles:
            raise FootprintQueryError("Artifact has no profiles")
        ids = [p.get("profile_id") for p in profiles]
        if len(set(ids)) != len(ids):
            raise FootprintQueryError("Duplicate profile IDs")
        if ids != sorted(ids):
            raise FootprintQueryError("Profiles not sorted by profile_id")
        for i, profile in enumerate(profiles):
            _check_profile(profile, f"profiles[{i}]")
        mappings = data["node_mappings"]
        if not isinstance(mappings, dict) or not mappings:
            raise FootprintQueryError("Invalid node_mappings")
        for node_id, mapping in mappings.items():
            if not isinstance(mapping, dict) or set(mapping) != MAPPING_KEYS:
                raise FootprintQueryError(f"Invalid node mapping for {node_id}")
        pairs = data["overlap"]["pairwise_intersections"]
        if not isinstance(pairs, list) or not pairs:
            raise FootprintQueryError("Invalid overlap pairs")
        for i, pair in enumerate(pairs):
            _check_pair(pair, f"pairwise[{i}]")
        _check_counts(data["overlap"]["union_counts"], "overlap.union_counts")
        self._data = data
        self._profiles = {p["profile_id"]: p for p in profiles}
        self._pairs = pairs

    @property
    def association_id(self) -> str:
        return self._data["association_id"]

    @property
    def source_pins(self) -> dict[str, str]:
        return copy.deepcopy(self._data["source"]["input_sha256"])

    def manifest(self) -> dict:
        data = self._data
        return copy.deepcopy(
            {
                "schema_version": data["schema_version"],
                "association_id": data["association_id"],
                "interpretation": data["interpretation"],
                "rules": data["rules"],
                "source": data["source"],
                "limits": data["limits"],
                "accounting": data["accounting"],
                "overlap_summary": {
                    "footprints_are_not_additive": data["overlap"]["footprints_are_not_additive"],
                    "union_counts": data["overlap"]["union_counts"],
                    "summed_seed_footprint_memberships": data["overlap"][
                        "summed_seed_footprint_memberships"
                    ],
                    "summation_excess_over_union": data["overlap"]["summation_excess_over_union"],
                    "multiplicity_histogram": data["overlap"]["multiplicity_histogram"],
                    "pairwise_pair_count": len(self._pairs),
                    "nonzero_overlap_pair_count": sum(
                        p["intersection_counts"]["both_counties"]["parcels"] > 0
                        for p in self._pairs
                    ),
                },
            }
        )

    def county_seed_summaries(self, county: str) -> dict:
        if county not in ("duval", "leon"):
            raise FootprintQueryError(f"Unknown county scope: {county!r}")
        items = []
        for profile in self._data["profiles"]:
            if profile["seed_profile_county"] != county:
                continue
            items.append(
                {
                    "profile_id": profile["profile_id"],
                    "seed_recorded_name": profile["seed_recorded_name"],
                    "seed_group_id": profile["seed_group_id"],
                    "seed_registry_number": profile["seed_registry_number"],
                    "unambiguous_active_seed_mapping": profile["unambiguous_active_seed_mapping"],
                    "source_graph_status": profile["source_graph_status"],
                    "verified_operation": profile["verified_operation"],
                    "baseline_counts": profile["baseline_counts"],
                    "footprint_counts": profile["footprint_counts"],
                    "additional_counts": profile["additional_counts"],
                    "included_public_group_count": len(profile["included_public_groups"]),
                    "reached_company_node_count": len(profile["reached_company_nodes"]),
                    "unresolved_reached_node_count": len(profile["unresolved_reached_nodes"]),
                    "path_counts": profile["path_counts"],
                    "source_stop_count": len(profile["source_stops"]),
                    "overlap_summary": self.overlap_summary(profile["profile_id"]),
                }
            )
        return copy.deepcopy({"county": county, "count": len(items), "items": items})

    def _profile(self, profile_id: str) -> dict:
        profile = self._profiles.get(profile_id)
        if profile is None:
            raise FootprintQueryError(f"Unknown profile: {profile_id!r}")
        return profile

    def profile_detail(self, profile_id: str) -> dict:
        profile = self._profile(profile_id)
        unresolved = profile["unresolved_reached_nodes"]
        node_mappings = self._data["node_mappings"]
        mapping_view = {
            node: {
                "status": node_mappings[node]["status"],
                "group_id": node_mappings[node]["group_id"],
                "approved_label": node_mappings[node]["approved_label"],
                "reasons": node_mappings[node]["reasons"],
                "identity_verified": node_mappings[node]["identity_verified"],
            }
            for node in profile["reached_company_nodes"]
        }
        return copy.deepcopy(
            {
                "profile_id": profile["profile_id"],
                "seed_profile_county": profile["seed_profile_county"],
                "seed_recorded_name": profile["seed_recorded_name"],
                "seed_group_id": profile["seed_group_id"],
                "seed_registry_number": profile["seed_registry_number"],
                "unambiguous_active_seed_mapping": profile["unambiguous_active_seed_mapping"],
                "source_graph_status": profile["source_graph_status"],
                "verified_operation": profile["verified_operation"],
                "status": profile["status"],
                "baseline_counts": profile["baseline_counts"],
                "footprint_counts": profile["footprint_counts"],
                "additional_counts": profile["additional_counts"],
                "raw_group_membership_counts": profile["raw_group_membership_counts"],
                "within_footprint_duplicate_membership_excess": profile[
                    "within_footprint_duplicate_membership_excess"
                ],
                "included_public_groups": profile["included_public_groups"],
                "reached_company_nodes": profile["reached_company_nodes"],
                "unresolved_reached_nodes": unresolved,
                "reached_node_mappings": mapping_view,
                "source_stops": profile["source_stops"],
                "path_counts": profile["path_counts"],
                "baseline_scope": profile["baseline_scope"],
                "expansion_scope": profile["expansion_scope"],
                "limits": self._data["limits"],
                "overlap_summary": self.overlap_summary(profile_id),
            }
        )

    def profile_paths(self, profile_id: str, page: int = 1, page_size: int = 25) -> dict:
        profile = self._profile(profile_id)
        page, page_size = _check_page(page, page_size)
        result = _page(profile["paths"], page, page_size)
        result["profile_id"] = profile_id
        result["path_counts"] = copy.deepcopy(profile["path_counts"])
        return result

    def profile_overlaps(self, profile_id: str, page: int = 1, page_size: int = 25) -> dict:
        profile = self._profile(profile_id)
        page, page_size = _check_page(page, page_size)
        pairs = [
            pair
            for pair in self._pairs
            if pair["left_profile_id"] == profile_id or pair["right_profile_id"] == profile_id
        ]
        result = _page(pairs, page, page_size)
        result["profile_id"] = profile_id
        return result

    def overlap_pairs(self, page: int = 1, page_size: int = 25) -> dict:
        page, page_size = _check_page(page, page_size)
        result = _page(self._pairs, page, page_size)
        result["footprints_are_not_additive"] = True
        return result

    def overlap_summary(self, profile_id: str) -> dict:
        self._profile(profile_id)
        pairs = [
            p for p in self._pairs if profile_id in (p["left_profile_id"], p["right_profile_id"])
        ]
        return {
            "pair_count": len(pairs),
            "nonzero_overlap_pair_count": sum(
                p["intersection_counts"]["both_counties"]["parcels"] > 0 for p in pairs
            ),
            "footprints_are_not_additive": True,
        }

    def source_references(
        self, profile_id: str, page: int = 1, page_size: int = 25, kind: str = "edges"
    ) -> dict:
        profile = self._profile(profile_id)
        page, page_size = _check_page(page, page_size)
        if kind not in ("edges", "evidence"):
            raise FootprintQueryError("Unknown reference kind")
        edges = sorted({eid for path in profile["paths"] for eid in path["edge_ids"]})
        edge_decisions = self._data["edge_decisions"]
        evidence = self._data["evidence_decisions"]
        evidence_edges = {}
        for eid in edges:
            for sid in self._data["source_edges"][eid]["evidence_ids"]:
                evidence_edges.setdefault(sid, []).append(eid)
        if kind == "edges":
            items = [
                {
                    "kind": "edge",
                    "id": eid,
                    "eligible": edge_decisions[eid]["eligible"],
                    "reasons": edge_decisions[eid]["reasons"],
                    "evidence_id_count": len(self._data["source_edges"][eid]["evidence_ids"]),
                }
                for eid in edges
            ]
        else:
            items = [
                {
                    "kind": "evidence",
                    "id": sid,
                    "eligible": evidence[sid]["eligible"],
                    "reasons": evidence[sid]["reasons"],
                    "warnings": evidence[sid]["warnings"],
                    "edge_ids": evidence_edges[sid],
                }
                for sid in sorted(evidence_edges)
            ]
        result = _page(items, page, page_size)
        result.update(
            {
                "profile_id": profile_id,
                "kind": kind,
                "selected_profile_edge_count": len(edges),
                "selected_profile_evidence_count": len(evidence_edges),
                "artifact_wide_evidence_decision_counts": {
                    "eligible": sum(d["eligible"] for d in evidence.values()),
                    "excluded": sum(not d["eligible"] for d in evidence.values()),
                    "total": len(evidence),
                },
                "resolution": "Look up evidence IDs with the research edge evidence endpoint, "
                "using the same release_id and research_id.",
            }
        )
        return result
