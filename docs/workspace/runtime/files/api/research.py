"""API routes under /api/research for the owner profiles (the 25 largest named owners in each
county): the profile list and details, the companies linked to each one through corporation
filings with the evidence for each link, and sales counts by county. Also holds a check that
stops private fields such as parcel IDs and addresses from being sent.
"""

from __future__ import annotations
from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
from typing import Annotated, Any, Literal
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import Field
from .investigation import Contract, Counts, County, get_snapshot, json_response

router = APIRouter(prefix="/api/research", tags=["Owner research"])
DATA = Path(__file__).parent / "data/research"
MANIFEST_SHA = "499f336437de5481197b2a38ce037a6bec5bd536e5814086cfe6998db07b4d7b"
RELEASE = "63c9321af154d849b227634727cf1304d4d5ce5dff63296b6619894bc7adc945"
FILES = {"profiles.json", "graph.json", "paths.json", "sales.json"}
Fingerprint = Annotated[str, Query(pattern="^[0-9a-f]{64}$")]
Page = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=50)]
Mechanism = Literal["shared_principal_filed_address", "shared_filed_officer_observation"]
Nonnegative = Annotated[int, Field(ge=0)]
SalesCategory = Literal[
    "individual", "business", "trust_estate", "government", "other_organization", "mixed", "unknown"
]


class Envelope(Contract):
    schema_version: Literal["research-api-v1"] = "research-api-v1"
    release_id: str
    research_id: str


class Pagination(Contract):
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=50)
    total: int = Field(ge=0)
    total_pages: int = Field(ge=0)
    has_more: bool


class Rank(Contract):
    ordinal: int = Field(ge=1)
    tie_first: int = Field(ge=1)
    tie_last: int = Field(ge=1)
    value: int = Field(ge=0)
    metric: str
    eligible_groups: int = Field(ge=1)


class GraphSummary(Contract):
    seed_registry_number: str | None
    status: Literal[
        "active_seed_with_paths",
        "active_seed_no_eligible_paths",
        "inactive_or_unavailable_seed",
        "no_unambiguous_registry_seed",
    ]
    seed_identity: str
    total_nodes: int = Field(ge=0)
    total_edges: int = Field(ge=0)
    total_paths: int = Field(ge=0)
    maximum_depth: Literal[2] = 2
    source_as_of: Literal["2026-07-10"] = "2026-07-10"


class ProfileSummary(Contract):
    profile_id: str
    county: County
    group_id: str
    recorded_name: str
    owner_type: Literal["business", "government", "other_organization"]
    county_counts: Counts
    parcel_rank: Rank
    known_unit_rank: Rank
    own_known_unit_count_incomplete: bool
    known_unit_comparison_incomplete: bool
    graph: GraphSummary


class ProfileDocument(Contract):
    profile_id: str
    county: County
    group_id: str
    recorded_name: str
    owner_type: Literal["business", "government", "other_organization"]
    identity_status: str
    county_name_enrichment: str
    selection: dict[str, Any]
    county_counts: Counts
    county_public_subset_counts: Counts
    county_all_record_counts: Counts
    own_known_unit_count_incomplete: bool
    known_unit_comparison_incomplete: bool
    unit_rank_definition: str
    tract_distribution: list[dict[str, Any]]
    unmapped_housing_parcels: int
    broader_group_counts: Counts
    registry_observation_scope: str
    registry_observations: dict[str, int]
    candidate_relationships: list[dict[str, Any]]
    provenance: dict[str, Any]
    limits: list[str]
    review_status: str


class Node(Contract):
    id: str
    registry_number: str
    name: str | None
    name_policy: Literal["existing_public_registry_projection", "registry_id_only"]
    status_at_source: str
    source_as_of: str
    interpretation: str
    min_depth: int | None = Field(default=None, ge=0, le=2)


class Edge(Contract):
    id: str
    left: str
    right: str
    mechanisms: list[Mechanism]
    address_active_companies: list[int]
    address_rule_maximum: Literal[10] | None
    filed_roles_differ: bool
    total_evidence: int = Field(ge=1)
    interpretation: str
    min_depth: int | None = Field(default=None, ge=1, le=2)


class SourceObservation(Contract):
    registry_number: str
    archive_sha256: str
    member_label: str
    row_number: int = Field(ge=1)
    row_sha256: str
    officer_slot: int | None = Field(default=None, ge=1, le=6)
    formation_filed_date: str | None
    last_transaction_date: str | None
    relationship_effective_date: None = None


class AddressCertificate(Contract):
    distinct_active_companies: int = Field(ge=1, le=10)
    key_version: str
    source_sha256: str
    complete_census: Literal[True]
    maximum_allowed: Literal[10]
    physical_address_identity_verified: Literal[False]
    scope: str


class Evidence(Contract):
    id: str
    mechanism: Mechanism
    rule_version: str
    source_as_of: str
    source_observations: list[SourceObservation] = Field(min_length=2, max_length=2)
    filed_roles_differ: bool
    name_at_field_limit: list[bool] = Field(min_length=2, max_length=2)
    address_count_certificate: AddressCertificate | None
    interpretation: str
    private_evidence_withheld: str


class AlternativePath(Contract):
    id: str
    nodes: list[str] = Field(min_length=2, max_length=3)
    edge_ids: list[str] = Field(min_length=1, max_length=2)
    depth: int = Field(ge=1, le=2)


class ManifestResponse(Envelope):
    counts: dict[str, Any]
    source_hashes: dict[str, str]
    main_source_hashes: dict[str, str]
    privacy_scope: dict[str, Any]
    relationship_seed_alignment: str
    sales_status: dict[County, str]
    limits: list[str]


class CountyProfiles(Envelope):
    county: County
    population: str
    county_summary: dict[str, Any]
    items: list[ProfileSummary]
    limits: list[str]


class ProfileDetail(Envelope):
    profile: ProfileDocument
    graph: GraphSummary
    stops: list[dict[str, Any]]
    limits: list[str]


class GraphPage(Envelope):
    profile_id: str
    summary: GraphSummary
    ordering: Literal["first_hop_then_stable_edge_id"] = "first_hop_then_stable_edge_id"
    pagination: Pagination
    nodes: list[Node]
    edges: list[Edge]
    limits: list[str]


class PathPage(Envelope):
    profile_id: str
    summary: GraphSummary
    pagination: Pagination
    items: list[AlternativePath]
    limits: list[str]


class EdgeEvidencePage(Envelope):
    edge: Edge
    pagination: Pagination
    items: list[Evidence]
    limits: list[str]


class SalesRow(Contract):
    scope: Literal["all_uses", "retained_current_housing"]
    cohort: str
    period: str
    categories: dict[SalesCategory, Nonnegative]
    all: Nonnegative
    without_unknown: Nonnegative
    single_known: Nonnegative
    unknown: Nonnegative
    mixed: Nonnegative
    business_share_without_unknown: float | None = Field(default=None, ge=0, le=1)


class SalesResponse(Envelope):
    county: County
    status: Literal["available_descriptive_aggregate", "pending_independent_acceptance"]
    reason: str | None = None
    grouping: str | None = None
    party_grain: str | None = None
    classification_status: str | None = None
    classification_version: str | None = None
    buyer_status: str | None = None
    source_observations: list[dict[str, Any]] = []
    protection_scope: dict[str, Any] | None = None
    periods: list[dict[str, Any]] = []
    maximum_observed_sale_date: str | None = None
    partial_2026_dated_groups: int | None = None
    cohort_definitions: dict[str, str] = {}
    cohort_coverage: dict[str, dict[str, Any]] = {}
    qualification_policy: dict[str, Any] | None = None
    scope_definitions: dict[str, str] = {}
    denominator: str | None = None
    source_rows: dict[str, int] | None = None
    event_accounting: dict[str, int] | None = None
    current_roll: dict[str, int] | None = None
    event_current_join_states: dict[str, int] | None = None
    cohorts: list[SalesRow] = []
    limits: list[str] = []


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def privacy_check(value):
    forbidden = {
        "parcel_id",
        "owner_name",
        "officer_name",
        "address",
        "prin_addr1",
        "prin_addr2",
        "ra_name",
        "raw",
        "private_key",
        "private_workdir",
        "source_files",
    }
    if isinstance(value, dict):
        if set(value) & forbidden:
            raise ValueError("Unexpected private data field")
        for item in value.values():
            privacy_check(item)
    elif isinstance(value, list):
        for item in value:
            privacy_check(item)
    elif isinstance(value, str) and any(
        marker in value for marker in ["/home/", "/tmp/", "file://", "opaque-key-secret"]
    ):
        raise ValueError("Unexpected private location")


class ResearchStore:
    def __init__(self, raw_manifest, raw_files, *, expected_sha=MANIFEST_SHA):
        if sha(raw_manifest) != expected_sha:
            raise ValueError("Research manifest hash mismatch")
        self.research_id = sha(raw_manifest)
        self.manifest = json.loads(raw_manifest)
        privacy_check(self.manifest)
        if (
            self.manifest["schema"] != "research-api-evidence-v1"
            or self.manifest["release_id"] != RELEASE
        ):
            raise ValueError("Research release mismatch")
        canonical = json.dumps(
            self.manifest["main_source_hashes"], sort_keys=True, separators=(",", ":")
        ).encode()
        if sha(canonical) != RELEASE:
            raise ValueError("Main source hashes do not match the release")
        if set(raw_files) != FILES or set(self.manifest["files_sha256"]) != FILES:
            raise ValueError("Research files incomplete")
        data = {}
        for name, raw in raw_files.items():
            if sha(raw) != self.manifest["files_sha256"][name]:
                raise ValueError("Research file identity mismatch")
            data[name] = json.loads(raw)
            privacy_check(data[name])
        self.profile_data = data["profiles.json"]
        self.graph = data["graph.json"]
        self.paths = data["paths.json"]["profiles"]
        self.sales = data["sales.json"]
        if [data[name]["schema"] for name in ["profiles.json", "graph.json", "paths.json"]] != [
            "research-profiles-v1",
            "research-graph-v1",
            "research-paths-v1",
        ]:
            raise ValueError("Unsupported research schema")
        self.profiles = {
            p["profile_id"]: ProfileDocument.model_validate(p).model_dump()
            for p in self.profile_data["profiles"]
        }
        if len(self.profiles) != 50 or Counter(p["county"] for p in self.profiles.values()) != {
            "duval": 25,
            "leon": 25,
        }:
            raise ValueError("Unexpected profile population")
        if set(self.profiles) != set(self.paths) or set(self.profiles) != set(
            self.graph["profiles"]
        ):
            raise ValueError("Profile/graph scope mismatch")
        for nid, node in self.graph["nodes"].items():
            Node.model_validate(node)
            if node["id"] != nid or node["registry_number"] != nid:
                raise ValueError("Node identity mismatch")
        for sid, item in self.graph["evidence"].items():
            Evidence.model_validate(item)
            if item["id"] != sid:
                raise ValueError("Evidence identity mismatch")
            if (item["mechanism"] == "shared_principal_filed_address") != (
                item["address_count_certificate"] is not None
            ):
                raise ValueError("Evidence mechanism/certificate mismatch")
        pairs = set()
        used_evidence = set()
        for eid, edge in self.graph["edges"].items():
            if (
                edge["id"] != eid
                or edge["left"] not in self.graph["nodes"]
                or edge["right"] not in self.graph["nodes"]
            ):
                raise ValueError("Invalid edge nodes")
            pair = tuple(sorted([edge["left"], edge["right"]]))
            if pair in pairs or len(set(pair)) != 2:
                raise ValueError("Duplicate or cyclic edge")
            pairs.add(pair)
            for sid in edge["evidence_ids"]:
                proof = self.graph["evidence"][sid]
                if {r["registry_number"] for r in proof["source_observations"]} != {
                    edge["left"],
                    edge["right"],
                }:
                    raise ValueError("Evidence belongs to different edge")
                used_evidence.add(sid)
            if edge["total_evidence"] != len(set(edge["evidence_ids"])) or len(
                edge["evidence_ids"]
            ) != len(set(edge["evidence_ids"])):
                raise ValueError("Edge evidence count mismatch")
            proofs = [self.graph["evidence"][sid] for sid in edge["evidence_ids"]]
            mechanisms = sorted({p["mechanism"] for p in proofs})
            address_counts = sorted(
                {
                    p["address_count_certificate"]["distinct_active_companies"]
                    for p in proofs
                    if p["address_count_certificate"]
                }
            )
            if (
                edge["mechanisms"] != mechanisms
                or edge["address_active_companies"] != address_counts
                or edge["address_rule_maximum"] != (10 if address_counts else None)
                or (edge["filed_roles_differ"] != any(p["filed_roles_differ"] for p in proofs))
            ):
                raise ValueError("Edge summary differs from source evidence")
            Edge.model_validate(self.edge(eid))
        if used_evidence != set(self.graph["evidence"]):
            raise ValueError("Unreachable source evidence")
        used_nodes = set()
        used_edges = set()
        for pid, profile in self.profiles.items():
            g = self.graph["profiles"][pid]
            if (
                profile["provenance"]["projection_sha256"]
                != self.manifest["main_source_hashes"]["investigation"]
            ):
                raise ValueError("Mixed profile source")
            if profile["profile_id"] != profile["county"] + ":" + profile["group_id"]:
                raise ValueError("Profile county namespace mismatch")
            if g["total_paths"] != len(self.paths[pid]):
                raise ValueError("Path coverage mismatch")
            candidates = profile["candidate_relationships"]
            seed = candidates[0]["candidate"]["registry_number"] if len(candidates) == 1 else None
            if seed != g["seed_registry_number"]:
                raise ValueError("Starting group mapping mismatch")
            ndepth = {n["id"]: n["min_depth"] for n in g["nodes"]}
            edepth = {e["edge_id"]: e["min_depth"] for e in g["edges"]}
            if len(ndepth) != len(g["nodes"]) or len(edepth) != len(g["edges"]):
                raise ValueError("Duplicate graph item")
            expected_nodes = {seed: 0} if seed else {}
            expected_edges = {}
            path_ids = set()
            for path in self.paths[pid]:
                AlternativePath.model_validate(path)
                if (
                    path["nodes"][0] != g["seed_registry_number"]
                    or len(set(path["nodes"])) != len(path["nodes"])
                    or len(path["edge_ids"]) != len(path["nodes"]) - 1
                    or (path["depth"] != len(path["edge_ids"]))
                ):
                    raise ValueError("Path depth or starting group mismatch")
                if path["id"] in path_ids:
                    raise ValueError("Duplicate alternative path")
                path_ids.add(path["id"])
                for i, doc in enumerate(path["nodes"]):
                    expected_nodes[doc] = min(i, expected_nodes.get(doc, i))
                for i, eid in enumerate(path["edge_ids"]):
                    e = self.graph["edges"][eid]
                    if {e["left"], e["right"]} != set(
                        path["nodes"][i : i + 2]
                    ) or eid not in edepth:
                        raise ValueError("Path edge mismatch")
                    expected_edges[eid] = min(i + 1, expected_edges.get(eid, i + 1))
                if any(doc not in ndepth or ndepth[doc] > i for i, doc in enumerate(path["nodes"])):
                    raise ValueError("Path node depth mismatch")
            if ndepth != expected_nodes or edepth != expected_edges:
                raise ValueError("Graph depth/coverage mismatch")
            used_nodes.update(ndepth)
            used_edges.update(edepth)
            self.summary(pid)
        if used_nodes != set(self.graph["nodes"]) or used_edges != set(self.graph["edges"]):
            raise ValueError("Unreachable graph items")
        if sum(len(v) for v in self.paths.values()) != self.manifest["counts"]["alternative_paths"]:
            raise ValueError("Alternative paths omitted")
        expected_counts = {
            "profiles": len(self.profiles),
            "profile_count_by_county": dict(Counter(p["county"] for p in self.profiles.values())),
            "graph_nodes": len(self.graph["nodes"]),
            "graph_edges": len(self.graph["edges"]),
            "source_evidence": len(self.graph["evidence"]),
            "alternative_paths": sum(len(v) for v in self.paths.values()),
        }
        if self.manifest["counts"] != expected_counts:
            raise ValueError("Research totals mismatch")
        for county, value in self.sales.items():
            SalesResponse.model_validate({**self.base(), **value})
            for row in value.get("cohorts", []):
                if (
                    set(row["categories"])
                    != {
                        "individual",
                        "business",
                        "trust_estate",
                        "government",
                        "other_organization",
                        "mixed",
                        "unknown",
                    }
                    or row["cohort"] not in value["cohort_definitions"]
                    or row["all"] != sum(row["categories"].values())
                    or (row["without_unknown"] != row["single_known"] + row["mixed"])
                    or (row["all"] - row["unknown"] != row["without_unknown"])
                ):
                    raise ValueError("Sales denominators do not reconcile")
                share = row.get("business_share_without_unknown")
                if not row["without_unknown"] and share is not None:
                    raise ValueError("Zero known denominator cannot have a defined share")

    def base(self):
        return {"release_id": RELEASE, "research_id": self.research_id}

    def checked(self, release_id, research_id=None):
        snapshot = get_snapshot()
        if (
            release_id != RELEASE
            or snapshot.release_id != RELEASE
            or snapshot.source_hashes != self.manifest["main_source_hashes"]
            or (research_id is not None and research_id != self.research_id)
        ):
            raise HTTPException(409, "Research or main data changed; reload the workspace")
        for profile in self.profiles.values():
            group = snapshot.groups.get(profile["group_id"])
            if (
                group is None
                or group["name"] != profile["recorded_name"]
                or group["owner_type"] != profile["owner_type"]
                or (group["counties"].get(profile["county"]) != profile["county_counts"])
            ):
                raise HTTPException(503, "Research profile is inconsistent with the main release")
        names = defaultdict(set)
        for candidate in snapshot.candidates.values():
            if candidate["name"]:
                names[candidate["registry_number"]].add(candidate["name"])
        for node in self.graph["nodes"].values():
            if node["name"] is not None and node["name"] not in names[node["registry_number"]]:
                raise HTTPException(503, "Research name does not match the main public owner list")
        return self

    def profile(self, pid):
        if pid not in self.profiles:
            raise HTTPException(404, "Unknown research profile")
        return self.profiles[pid]

    def summary(self, pid):
        g = self.graph["profiles"][pid]
        return GraphSummary.model_validate(
            {k: g[k] for k in ["seed_registry_number", "status", "seed_identity", "total_paths"]}
            | {"total_nodes": len(g["nodes"]), "total_edges": len(g["edges"])}
        ).model_dump()

    def edge(self, eid, depth=None):
        if eid not in self.graph["edges"]:
            raise HTTPException(404, "Unknown research edge")
        return {k: v for k, v in self.graph["edges"][eid].items() if k != "evidence_ids"} | {
            "min_depth": depth
        }


@lru_cache(maxsize=1)
def get_research():
    try:
        return ResearchStore(
            (DATA / "manifest.json").read_bytes(),
            {name: (DATA / name).read_bytes() for name in FILES},
        )
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, "Research data is unavailable or inconsistent") from None


def page_slice(items, page, page_size):
    total = len(items)
    return (
        items[(page - 1) * page_size : page * page_size],
        {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": math.ceil(total / page_size),
            "has_more": page * page_size < total,
        },
    )


@router.get("/manifest", response_model=ManifestResponse)
def manifest(request: Request, release_id: Fingerprint):
    s = get_research().checked(release_id)
    body = {
        **s.base(),
        **{
            k: s.manifest[k]
            for k in [
                "counts",
                "source_hashes",
                "main_source_hashes",
                "privacy_scope",
                "relationship_seed_alignment",
                "limits",
            ]
        },
        "sales_status": {c: v["status"] for c, v in s.sales.items()},
    }
    return json_response(request, body, ManifestResponse)


@router.get("/profiles", response_model=CountyProfiles)
def profiles(request: Request, county: County, release_id: Fingerprint, research_id: Fingerprint):
    s = get_research().checked(release_id, research_id)
    items = []
    for p in s.profiles.values():
        if p["county"] != county:
            continue
        items.append(
            {
                k: p[k]
                for k in [
                    "profile_id",
                    "county",
                    "group_id",
                    "recorded_name",
                    "owner_type",
                    "county_counts",
                    "own_known_unit_count_incomplete",
                    "known_unit_comparison_incomplete",
                ]
            }
            | {
                "parcel_rank": p["selection"]["primary_rank"],
                "known_unit_rank": p["selection"]["known_unit_rank"],
                "graph": s.summary(p["profile_id"]),
            }
        )
    items.sort(key=lambda p: p["parcel_rank"]["ordinal"])
    return json_response(
        request,
        {
            **s.base(),
            "county": county,
            "population": "Selected 25 public recorded-name organization groups by included county "
            "housing parcels; not largest verified owner families",
            "county_summary": next(c for c in s.profile_data["counties"] if c["county"] == county),
            "items": items,
            "limits": s.profile_data["limits"],
        },
        CountyProfiles,
    )


@router.get("/profiles/{profile_id}", response_model=ProfileDetail)
def profile_detail(
    profile_id: str, request: Request, release_id: Fingerprint, research_id: Fingerprint
):
    s = get_research().checked(release_id, research_id)
    p = s.profile(profile_id)
    return json_response(
        request,
        {
            **s.base(),
            "profile": p,
            "graph": s.summary(profile_id),
            "stops": s.graph["profiles"][profile_id]["stops"],
            "limits": s.graph["limits"],
        },
        ProfileDetail,
    )


@router.get("/profiles/{profile_id}/graph", response_model=GraphPage)
def graph_page(
    profile_id: str,
    request: Request,
    release_id: Fingerprint,
    research_id: Fingerprint,
    page: Page = 1,
    page_size: PageSize = 50,
):
    s = get_research().checked(release_id, research_id)
    s.profile(profile_id)
    graph = s.graph["profiles"][profile_id]
    items = sorted(graph["edges"], key=lambda e: (e["min_depth"], e["edge_id"]))
    selected, pagination = page_slice(items, page, page_size)
    edges = [s.edge(e["edge_id"], e["min_depth"]) for e in selected]
    node_ids = {doc for e in edges for doc in [e["left"], e["right"]]}
    if graph["seed_registry_number"]:
        node_ids.add(graph["seed_registry_number"])
    depths = {n["id"]: n["min_depth"] for n in graph["nodes"]}
    nodes = [
        s.graph["nodes"][doc] | {"min_depth": depths[doc]}
        for doc in sorted(node_ids, key=lambda d: (depths[d], d))
    ]
    return json_response(
        request,
        {
            **s.base(),
            "profile_id": profile_id,
            "summary": s.summary(profile_id),
            "pagination": pagination,
            "nodes": nodes,
            "edges": edges,
            "limits": s.graph["limits"],
        },
        GraphPage,
    )


@router.get("/profiles/{profile_id}/paths", response_model=PathPage)
def alternative_paths(
    profile_id: str,
    request: Request,
    release_id: Fingerprint,
    research_id: Fingerprint,
    page: Page = 1,
    page_size: PageSize = 50,
):
    s = get_research().checked(release_id, research_id)
    s.profile(profile_id)
    selected, pagination = page_slice(s.paths[profile_id], page, page_size)
    return json_response(
        request,
        {
            **s.base(),
            "profile_id": profile_id,
            "summary": s.summary(profile_id),
            "pagination": pagination,
            "items": selected,
            "limits": s.graph["limits"],
        },
        PathPage,
    )


@router.get("/edges/{edge_id}", response_model=EdgeEvidencePage)
def edge_evidence(
    edge_id: str,
    request: Request,
    release_id: Fingerprint,
    research_id: Fingerprint,
    page: Page = 1,
    page_size: PageSize = 25,
):
    s = get_research().checked(release_id, research_id)
    edge = s.edge(edge_id)
    selected, pagination = page_slice(s.graph["edges"][edge_id]["evidence_ids"], page, page_size)
    return json_response(
        request,
        {
            **s.base(),
            "edge": edge,
            "pagination": pagination,
            "items": [s.graph["evidence"][sid] for sid in selected],
            "limits": s.graph["limits"],
        },
        EdgeEvidencePage,
    )


@router.get("/sales/{county}", response_model=SalesResponse)
def sales(county: County, request: Request, release_id: Fingerprint, research_id: Fingerprint):
    s = get_research().checked(release_id, research_id)
    return json_response(request, {**s.base(), **s.sales[county]}, SalesResponse)
