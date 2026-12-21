"""API routes under /api/research/associations for the owner profiles' company links: the companies
tied to each profile through a shared address or officer in state corporation filings, the
parcels and units their owner names hold, and overlaps between profiles.
"""

from __future__ import annotations
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import stat
from typing import Annotated, Callable, Literal
from fastapi import APIRouter, HTTPException, Path as PathParameter, Query, Request
from pydantic import Field, model_validator
from .association_query import FootprintQuery
from .investigation import Contract, County, decode_table, fingerprint, get_snapshot, json_response
from .research import privacy_check

PROJECT = Path(__file__).resolve().parents[1]
ARTIFACT_SHA = "34fbea9f2a25d0cc9f9d11e4ae75ab890fb1c475ef8089a5d092cf43123966d7"
ASSOCIATION_ID = "1c28ab1a65cb7462aad2730a54be2bec70e6981665c36469d55ef4c871b3624d"
C_MAIN_SHA = "a7def252d076be621ed0b505bbb0a6863afb33b01fd7c943298eaac51bcc8786"
D2_MAIN_SHA = "21e6f0347f3d85d977c5e23aba77403f0cab96dba0198c6c2371d7393e1bbf90"
C_RELEASE = "6c04e843eadadca0b9d8fb9ffb91d57d4cc6e2271602dcbc1ed0057d2e03f123"
D2_RELEASE = "63c9321af154d849b227634727cf1304d4d5ce5dff63296b6619894bc7adc945"
UNCERTAINTY_SHA = "e320f9b39865e902810a71bb9143efb175dea7a4db5fd5884d40d016d2be903e"
WORKSPACE_SHA = "0fb5d7440f623bcb38d58e7fd3894d330087c6643ba6eb28b375a4a7e901da8e"
SOURCE_PINS = {
    "graph": "f7184b6d8e00647d25dbd44bff08908f114c2f19bd090a13bc2014598e998d2a",
    "parcel_manifest": "03695915e6481c3bd5e8b36f51a9a3920874e87e5044d02ee08f27d4d8261756",
    "paths": "826cf1664786d9dc56438f6106c6028de50f3828babe1630d14735e804f01b70",
    "profiles": "2d676e013ba50b02bd0077059fd23de5b5983b67d64940ddd65fce730dfbd322",
    "public_C": C_MAIN_SHA,
    "public_parcel_database": "5c921a19855e92197db283ce707d4d7fcf8ac025fe3eeff7a7246189e3103756",
    "research_manifest": "470c8b4f7c18818e8eeb730b818b107f49c03853aa520af1fc43bc6123464bb0",
}
C_PUBLIC_SECTIONS = {
    "groups": "9af4db50c6874cca15343fdae5f7610d7dcd81c398c294ce200be36ff2213147",
    "holdings": "bea8e8efaad94ff80f470660896d7d491d940bf2ec86f12018441e0c7ca2a597",
    "group_cells": "beb784e75ff24b2d515cc10963b217b34616df79a6eb43c44dac20d6fd0ea860",
    "registry_candidates": "9c4a6956150b7f1d903876ee3dd71610de58245703c6212a91fe63d8c987eef5",
    "relationships": "7253ce11f4030c44ac05b09ed5481a71d11bb740393b07bd47f52e5d0c6d22c3",
}
C_PROFILE_FRAME_SHA = "4c345a0c9847ea43fb97095653eecba2b8b799b9ac6fc697ec626f1308688b2d"
Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
GroupID = Annotated[str, Field(pattern="^name_[a-f0-9]{24}$")]
ProfileID = Annotated[str, Field(pattern="^(duval|leon):name_[a-f0-9]{24}$")]
RegistryID = Annotated[str, Field(pattern="^[A-Za-z0-9]{1,12}$")]
EdgeID = Annotated[str, Field(pattern="^re_[a-f0-9]{64}$")]
EvidenceID = Annotated[str, Field(pattern="^rs_[a-f0-9]{64}$")]
Nonnegative = Annotated[int, Field(ge=0, strict=True)]
GraphStatus = Literal[
    "active_seed_with_paths",
    "active_seed_no_eligible_paths",
    "inactive_or_unavailable_seed",
    "no_unambiguous_registry_seed",
]


class FootprintCounts(Contract):
    parcels: Nonnegative
    known_units: Nonnegative
    missing_unit_parcels: Nonnegative
    zero_unit_parcels: Nonnegative

    @model_validator(mode="after")
    def valid_units(self):
        if self.missing_unit_parcels + self.zero_unit_parcels > self.parcels:
            raise ValueError("Unit states exceed parcel count")
        return self


class ScopedCounts(Contract):
    duval: FootprintCounts
    leon: FootprintCounts
    both_counties: FootprintCounts

    @model_validator(mode="after")
    def reconcile(self):
        for field in FootprintCounts.model_fields:
            if getattr(self.both_counties, field) != getattr(self.duval, field) + getattr(
                self.leon, field
            ):
                raise ValueError("County counts do not add up")
        return self


class SourcePins(Contract):
    graph: Digest
    parcel_manifest: Digest
    paths: Digest
    profiles: Digest
    public_C: Digest
    public_parcel_database: Digest
    research_manifest: Digest


class ArtifactSource(Contract):
    input_sha256: SourcePins
    main_release_id: Digest
    parcel_release_id: Digest
    research_id: Digest
    scope: str


class MainHashes(Contract):
    investigation: Digest
    uncertainty: Digest
    workspace: Digest


class PublicSectionPins(Contract):
    groups: Digest
    holdings: Digest
    group_cells: Digest
    registry_candidates: Digest
    relationships: Digest


class Compatibility(Contract):
    mode: Literal["exact_source_C", "C_public_frame_compatible_D2"]
    association_rebuilt_for_current_main: Literal[False] = False
    public_wire_sections_sha256: PublicSectionPins
    profile_frame_sha256: Digest
    graph_sha256: Digest
    paths_sha256: Digest
    public_parcel_database_sha256: Digest
    interpretation: str


class Envelope(Contract):
    schema_version: Literal["association-api-v1"] = "association-api-v1"
    release_id: Digest
    association_id: Digest
    research_id: Digest
    parcel_release_id: Digest
    current_main_source_hashes: MainHashes
    artifact_source: ArtifactSource
    compatibility: Compatibility


class Pagination(Contract):
    page: int = Field(ge=1, le=100000)
    page_size: int = Field(ge=1, le=50)
    total: Nonnegative
    total_pages: Nonnegative
    has_more: bool


class PathCounts(Contract):
    source: Nonnegative
    accepted: Nonnegative
    excluded: Nonnegative

    @model_validator(mode="after")
    def conserve(self):
        if self.source != self.accepted + self.excluded:
            raise ValueError("Path counts do not add up")
        return self


class DecisionCounts(Contract):
    eligible: Nonnegative
    excluded: Nonnegative
    total: Nonnegative


class OverlapSummary(Contract):
    pair_count: Nonnegative
    nonzero_overlap_pair_count: Nonnegative
    footprints_are_not_additive: Literal[True]


class Rules(Contract):
    address_maximum_active_companies: Literal[10]
    field_limit_policy: str
    mapping: str
    maximum_depth: Literal[2]
    officer_role_basis: str
    parcel_key: str
    registry_archive_sha256: Digest
    reviewed_evidence_rule: Literal["registry-filed-evidence-v1"]
    seed_footprints_are_partition: Literal[False]
    source_as_of: Literal["2026-07-10"]


class PathDecisionCounts(Contract):
    accepted: Nonnegative = 0
    excluded: Nonnegative = 0


class Accounting(Contract):
    distinct_group_memberships: Nonnegative
    distinct_public_parcel_keys: Nonnegative
    exact_duplicate_membership_rows: Nonnegative
    multi_group_parcel_keys: Nonnegative
    path_decisions: PathDecisionCounts
    public_input_rows: Nonnegative
    source_edges: Nonnegative
    source_evidence: Nonnegative
    source_paths: Nonnegative
    source_profile_count: Nonnegative


class Multiplicity(Contract):
    counts: ScopedCounts
    seed_footprint_memberships: int = Field(ge=1, strict=True)


class GlobalOverlap(Contract):
    footprints_are_not_additive: Literal[True]
    union_counts: ScopedCounts
    summed_seed_footprint_memberships: ScopedCounts
    summation_excess_over_union: ScopedCounts
    multiplicity_histogram: list[Multiplicity]
    pairwise_pair_count: Nonnegative
    nonzero_overlap_pair_count: Nonnegative


class ManifestResponse(Envelope):
    artifact_schema_version: Literal["bounded-filing-association-footprints-v1"]
    interpretation: str
    rules: Rules
    limits: list[str]
    accounting: Accounting
    overlap_summary: GlobalOverlap
    supported_counties: list[County]
    maximum_page_size: Literal[50] = 50


class ProfileSummary(Contract):
    profile_id: ProfileID
    seed_recorded_name: str
    seed_group_id: GroupID
    seed_registry_number: RegistryID | None
    unambiguous_active_seed_mapping: bool
    source_graph_status: GraphStatus
    verified_operation: Literal[False]
    baseline_counts: ScopedCounts
    footprint_counts: ScopedCounts
    additional_counts: ScopedCounts
    included_public_group_count: Nonnegative
    reached_company_node_count: Nonnegative
    unresolved_reached_node_count: Nonnegative
    path_counts: PathCounts
    source_stop_count: Nonnegative
    overlap_summary: OverlapSummary

    @model_validator(mode="after")
    def difference(self):
        for scope in ScopedCounts.model_fields:
            for field in FootprintCounts.model_fields:
                a, b, c = (
                    getattr(getattr(self, k), scope)
                    for k in ("baseline_counts", "footprint_counts", "additional_counts")
                )
                if getattr(b, field) - getattr(a, field) != getattr(c, field):
                    raise ValueError("Additional counts do not reconcile")
        return self


class CountyProfiles(Envelope):
    county: County
    count: Nonnegative
    items: list[ProfileSummary]
    limits: list[str]


class SourceStop(Contract):
    reason: Literal[
        "no_active_registry_seed_observation",
        "no_eligible_edges_under_declared_rules_and_snapshot",
        "officer_name_at_field_limit; identity_not_verified",
        "officer_observation_missing_role_or_address_or_supported_type",
        "principal_address_candidate_safeguard",
        "principal_country_conflict",
        "source_reports_more_than_six_officers; additional_officers_not_supplied",
    ]
    at: RegistryID | None = None
    peer: RegistryID | None = None
    slot: int | None = Field(default=None, ge=1, le=6, strict=True)
    active_companies: Nonnegative | None = None
    agent_address_active_companies: Nonnegative | None = None
    maildrop: bool | None = Field(default=None, strict=True)


class IncludedGroup(Contract):
    group_id: GroupID
    approved_recorded_name: str


class ReachedMapping(Contract):
    status: Literal["unresolved", "unambiguous_candidate_mapping"]
    group_id: GroupID | None
    approved_label: str | None
    reasons: list[str]
    identity_verified: Literal[False]


class ProfileDetail(Contract):
    profile_id: ProfileID
    seed_profile_county: County
    seed_recorded_name: str
    seed_group_id: GroupID
    seed_registry_number: RegistryID | None
    unambiguous_active_seed_mapping: bool
    source_graph_status: GraphStatus
    verified_operation: Literal[False]
    status: Literal["unvalidated_filing_association_footprint"]
    baseline_counts: ScopedCounts
    footprint_counts: ScopedCounts
    additional_counts: ScopedCounts
    raw_group_membership_counts: ScopedCounts
    within_footprint_duplicate_membership_excess: ScopedCounts
    included_public_groups: list[IncludedGroup]
    reached_company_nodes: list[RegistryID]
    unresolved_reached_nodes: list[RegistryID]
    reached_node_mappings: dict[RegistryID, ReachedMapping]
    source_stops: list[SourceStop]
    path_counts: PathCounts
    baseline_scope: str
    expansion_scope: str
    limits: list[str]
    overlap_summary: OverlapSummary

    @model_validator(mode="after")
    def differences(self):
        if self.profile_id != self.seed_profile_county + ":" + self.seed_group_id:
            raise ValueError("Profile ID does not match its starting county and group")
        for scope in ScopedCounts.model_fields:
            for field in FootprintCounts.model_fields:
                values = {
                    k: getattr(getattr(getattr(self, k), scope), field)
                    for k in (
                        "baseline_counts",
                        "footprint_counts",
                        "additional_counts",
                        "raw_group_membership_counts",
                        "within_footprint_duplicate_membership_excess",
                    )
                }
                if (
                    values["footprint_counts"] - values["baseline_counts"]
                    != values["additional_counts"]
                    or values["raw_group_membership_counts"] - values["footprint_counts"]
                    != values["within_footprint_duplicate_membership_excess"]
                ):
                    raise ValueError("Footprint differences do not reconcile")
        return self


class ProfileResponse(Envelope):
    profile: ProfileDetail


class PathDecision(Contract):
    id: Annotated[str, Field(pattern="^rp_[a-f0-9]{64}$")]
    nodes: list[RegistryID] = Field(min_length=2, max_length=3)
    edge_ids: list[EdgeID] = Field(min_length=1, max_length=2)
    depth: int = Field(ge=1, le=2, strict=True)
    accepted_for_footprint: bool = Field(strict=True)
    reasons: list[str]

    @model_validator(mode="after")
    def depth_matches(self):
        if self.depth != len(self.edge_ids) or len(self.nodes) != self.depth + 1:
            raise ValueError("Path depth mismatch")
        return self


class PathPage(Envelope):
    profile_id: ProfileID
    path_counts: PathCounts
    pagination: Pagination
    items: list[PathDecision]


class OverlapPair(Contract):
    left_profile_id: ProfileID
    right_profile_id: ProfileID
    intersection_counts: ScopedCounts


class OverlapPage(Envelope):
    profile_id: ProfileID | None = None
    footprints_are_not_additive: Literal[True] = True
    pagination: Pagination
    items: list[OverlapPair]


class EdgeReference(Contract):
    kind: Literal["edge"]
    id: EdgeID
    eligible: bool = Field(strict=True)
    reasons: list[str]
    evidence_id_count: Nonnegative


class EvidenceReference(Contract):
    kind: Literal["evidence"]
    id: EvidenceID
    eligible: bool = Field(strict=True)
    reasons: list[str]
    warnings: list[str]
    edge_ids: list[EdgeID]


class ReferencesPage(Envelope):
    profile_id: ProfileID
    kind: Literal["edges", "evidence"]
    selected_profile_edge_count: Nonnegative
    selected_profile_evidence_count: Nonnegative
    artifact_wide_evidence_decision_counts: DecisionCounts
    pagination: Pagination
    items: list[Annotated[EdgeReference | EvidenceReference, Field(discriminator="kind")]]
    resolution: str


class ReleaseQuery(Contract):
    release_id: Digest


class IdentityQuery(ReleaseQuery):
    association_id: Digest
    research_id: Digest | None = None
    parcel_release_id: Digest | None = None


class CountyQuery(IdentityQuery):
    county: County


class PageQuery(IdentityQuery):
    page: int = Field(default=1, ge=1, le=100000)
    page_size: int = Field(default=25, ge=1, le=50)


class ReferencesQuery(PageQuery):
    kind: Literal["edges", "evidence"] = "edges"


@dataclass(frozen=True)
class AssociationConfig:
    artifact_path: Path
    main_path: Path
    research_directory: Path
    parcel_manifest_path: Path
    main_sha256: str
    release_id: str
    research_manifest_sha256: str
    parcel_manifest_sha256: str


def canonical(value) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def unavailable() -> HTTPException:
    return HTTPException(503, "Association data is unavailable or inconsistent")


def signature(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


class AssociationStore:
    def __init__(self, config: AssociationConfig):
        self.config = config
        self._files = {}
        if (config.release_id, config.main_sha256) not in {
            (C_RELEASE, C_MAIN_SHA),
            (D2_RELEASE, D2_MAIN_SHA),
        }:
            raise ValueError("Main release is not one this association file supports")
        raw = self._read(config.artifact_path, ARTIFACT_SHA)
        self._query = FootprintQuery(
            raw,
            expected_sha256=ARTIFACT_SHA,
            expected_association_id=ASSOCIATION_ID,
            expected_source_pins=SOURCE_PINS,
        )
        main = json.loads(self._read(config.main_path, config.main_sha256))
        if (
            main["schema_version"] != "investigation-v1"
            or main["meta"]["workspace_sha256"] != WORKSPACE_SHA
        ):
            raise ValueError("Unsupported main source")
        self._main_hashes = {
            "investigation": config.main_sha256,
            "uncertainty": UNCERTAINTY_SHA,
            "workspace": WORKSPACE_SHA,
        }
        if fingerprint(config.main_sha256, UNCERTAINTY_SHA, WORKSPACE_SHA) != config.release_id:
            raise ValueError("Main release identity mismatch")
        sections = {k: sha(canonical(main[k])) for k in C_PUBLIC_SECTIONS}
        if sections != C_PUBLIC_SECTIONS:
            raise ValueError("Association public group list changed")
        groups = {g["id"]: g for g in decode_table(main, "groups")}
        candidates = {c["id"]: c for c in decode_table(main, "registry_candidates")}
        relations = decode_table(main, "relationships")
        rm = json.loads(
            self._read(config.research_directory / "manifest.json", config.research_manifest_sha256)
        )
        if (
            rm["schema"] != "research-api-evidence-v1"
            or rm["release_id"] != config.release_id
            or rm["main_source_hashes"] != self._main_hashes
        ):
            raise ValueError("Research data does not match the main data")
        for name in ("graph", "paths"):
            self._read(config.research_directory / (name + ".json"), SOURCE_PINS[name])
            if rm["files_sha256"][name + ".json"] != SOURCE_PINS[name]:
                raise ValueError("Research graph/path mismatch")
        profiles = json.loads(
            self._read(
                config.research_directory / "profiles.json", rm["files_sha256"]["profiles.json"]
            )
        )
        frame = [{k: v for k, v in p.items() if k != "provenance"} for p in profiles["profiles"]]
        if sha(canonical(frame)) != C_PROFILE_FRAME_SHA or len(frame) != 50:
            raise ValueError("Research profile list changed")
        source_profiles = self._query._profiles
        if {p["profile_id"] for p in frame} != set(source_profiles):
            raise ValueError("Association starting groups changed")
        for profile in profiles["profiles"]:
            a = source_profiles[profile["profile_id"]]
            group = groups[profile["group_id"]]
            docs = sorted(
                {
                    candidates[r["candidate_id"]]["registry_number"]
                    for r in relations
                    if r["group_id"] == group["id"]
                }
            )
            if (
                profile["provenance"]["projection_sha256"] != config.main_sha256
                or profile["profile_id"] != profile["county"] + ":" + group["id"]
                or a["seed_profile_county"] != profile["county"]
                or (a["seed_group_id"] != group["id"])
                or (a["seed_recorded_name"] != group["name"])
                or (profile["recorded_name"] != group["name"])
                or (a["seed_registry_number"] != (docs[0] if len(docs) == 1 else None))
            ):
                raise ValueError("Starting group mapping changed")
        pm = json.loads(self._read(config.parcel_manifest_path, config.parcel_manifest_sha256))
        unsigned = {k: v for k, v in pm.items() if k != "parcel_release_id"}
        parcel_id = sha(
            json.dumps(
                unsigned, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
            ).encode()
        )
        if (
            pm["parcel_release_id"] != parcel_id
            or pm["schema_version"] != "public-parcels-v1"
            or pm["release_id"] != config.release_id
            or (pm["source_hashes"]["main_payload"] != config.main_sha256)
            or (pm["scope_kind"] != "public_named_housing_only")
            or (pm["database_file"] != "parcels.sqlite")
            or (pm["database_sha256"] != SOURCE_PINS["public_parcel_database"])
        ):
            raise ValueError("Parcel source mismatch")
        self._read(
            config.parcel_manifest_path.parent / "parcels.sqlite",
            SOURCE_PINS["public_parcel_database"],
            keep=False,
        )
        self._base = {
            "release_id": config.release_id,
            "association_id": ASSOCIATION_ID,
            "research_id": config.research_manifest_sha256,
            "parcel_release_id": parcel_id,
            "current_main_source_hashes": self._main_hashes,
            "artifact_source": self._query.manifest()["source"],
            "compatibility": {
                "mode": "exact_source_C"
                if config.release_id == C_RELEASE
                else "C_public_frame_compatible_D2",
                "association_rebuilt_for_current_main": False,
                "public_wire_sections_sha256": sections,
                "profile_frame_sha256": C_PROFILE_FRAME_SHA,
                "graph_sha256": SOURCE_PINS["graph"],
                "paths_sha256": SOURCE_PINS["paths"],
                "public_parcel_database_sha256": SOURCE_PINS["public_parcel_database"],
                "interpretation": "The association file built for the earlier data release is used "
                "unchanged. Its public owner groups match the current release "
                "exactly; the associations were not rebuilt from raw sources.",
            },
        }
        privacy_check(self._base)
        Envelope.model_validate(self._base)
        ManifestResponse.model_validate(self.manifest())
        for county in ("duval", "leon"):
            CountyProfiles.model_validate(self.county(county))
        for pid in source_profiles:
            ProfileResponse.model_validate(self.detail(pid))
            for page in range(1, (len(source_profiles[pid]["paths"]) + 49) // 50 + 1):
                PathPage.model_validate(self.paths(pid, page, 50))
            for kind in ("edges", "evidence"):
                first = self.references(pid, 1, 50, kind)
                ReferencesPage.model_validate(first)
                for page in range(2, first["pagination"]["total_pages"] + 1):
                    ReferencesPage.model_validate(self.references(pid, page, 50, kind))
        for page in range(1, 26):
            OverlapPage.model_validate(self.overlaps(None, page, 50))

    def _read(self, path: Path, expected: str, *, keep=True):
        path = Path(path).absolute()
        if path.resolve() != path:
            raise ValueError("Symlink artifact paths are not accepted")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode):
                raise ValueError("Only regular artifact files are accepted")
            digest = hashlib.sha256()
            chunks = []
            while chunk := os.read(fd, 1024 * 1024):
                digest.update(chunk)
                if keep:
                    chunks.append(chunk)
            if digest.hexdigest() != expected or signature(os.fstat(fd)) != signature(before):
                raise ValueError("Artifact bytes changed or hash mismatch")
            self._files[path] = signature(before)
            return b"".join(chunks)
        finally:
            os.close(fd)

    def checked(self, snapshot, query: ReleaseQuery):
        if (
            query.release_id != self.config.release_id
            or snapshot.release_id != self.config.release_id
            or snapshot.source_hashes != self._main_hashes
        ):
            raise HTTPException(409, "Association or main data changed; reload the workspace")
        if isinstance(query, IdentityQuery) and (
            query.association_id != ASSOCIATION_ID
            or (query.research_id is not None and query.research_id != self._base["research_id"])
            or (
                query.parcel_release_id is not None
                and query.parcel_release_id != self._base["parcel_release_id"]
            )
        ):
            raise HTTPException(
                409, "Association companion changed; reload the association manifest"
            )
        for path, sig in self._files.items():
            current = path.stat(follow_symlinks=False)
            if (
                not stat.S_ISREG(current.st_mode)
                or signature(current) != sig
                or path.resolve() != path
            ):
                raise ValueError("Pinned artifact changed after loading")
        return self

    def base(self):
        return deepcopy(self._base)

    def manifest(self):
        m = self._query.manifest()
        return self.base() | {
            "artifact_schema_version": m["schema_version"],
            **{
                k: m[k]
                for k in ("interpretation", "rules", "limits", "accounting", "overlap_summary")
            },
            "supported_counties": ["duval", "leon"],
            "maximum_page_size": 50,
        }

    def county(self, county):
        return (
            self.base()
            | self._query.county_seed_summaries(county)
            | {"limits": self._query.manifest()["limits"]}
        )

    def _known(self, pid):
        if pid not in self._query._profiles:
            raise HTTPException(404, "Association profile not available")

    def detail(self, pid):
        self._known(pid)
        return self.base() | {"profile": self._query.profile_detail(pid)}

    def paths(self, pid, page, size):
        self._known(pid)
        return self.base() | self._query.profile_paths(pid, page, size)

    def overlaps(self, pid, page, size):
        if pid is not None:
            self._known(pid)
            result = self._query.profile_overlaps(pid, page, size)
        else:
            result = self._query.overlap_pairs(page, size)
        return self.base() | result

    def references(self, pid, page, size, kind):
        self._known(pid)
        return self.base() | self._query.source_references(pid, page, size, kind)


def default_config():
    return AssociationConfig(
        PROJECT / "api/data/associations/candidate.json",
        PROJECT / "app/data/investigation.json",
        PROJECT / "api/data/research",
        PROJECT / "api/data/parcels/manifest.json",
        C_MAIN_SHA,
        C_RELEASE,
        SOURCE_PINS["research_manifest"],
        SOURCE_PINS["parcel_manifest"],
    )


def create_router(
    *,
    config: AssociationConfig | None = None,
    snapshot_getter: Callable = get_snapshot,
    store_getter: Callable | None = None,
) -> APIRouter:
    selected = config if config is not None else default_config()
    load = store_getter or lru_cache(maxsize=1)(lambda: AssociationStore(selected))
    routes = APIRouter(prefix="/api/research/associations", tags=["Company associations"])

    def respond(request, query, model, callback):
        try:
            s = load().checked(snapshot_getter(), query)
            body = callback(s)
            privacy_check(body)
            return json_response(request, body, model)
        except HTTPException:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            raise unavailable() from None

    @routes.get("/manifest", response_model=ManifestResponse)
    def manifest(request: Request, query: Annotated[ReleaseQuery, Query()]):
        return respond(request, query, ManifestResponse, lambda s: s.manifest())

    @routes.get("/profiles", response_model=CountyProfiles)
    def profiles(request: Request, query: Annotated[CountyQuery, Query()]):
        return respond(request, query, CountyProfiles, lambda s: s.county(query.county))

    @routes.get("/profiles/{profile_id}", response_model=ProfileResponse)
    def profile_detail(
        request: Request,
        profile_id: Annotated[str, PathParameter(pattern="^(duval|leon):name_[a-f0-9]{24}$")],
        query: Annotated[IdentityQuery, Query()],
    ):
        return respond(request, query, ProfileResponse, lambda s: s.detail(profile_id))

    @routes.get("/profiles/{profile_id}/paths", response_model=PathPage)
    def paths(
        request: Request,
        profile_id: Annotated[str, PathParameter(pattern="^(duval|leon):name_[a-f0-9]{24}$")],
        query: Annotated[PageQuery, Query()],
    ):
        return respond(
            request, query, PathPage, lambda s: s.paths(profile_id, query.page, query.page_size)
        )

    @routes.get("/profiles/{profile_id}/overlaps", response_model=OverlapPage)
    def profile_overlaps(
        request: Request,
        profile_id: Annotated[str, PathParameter(pattern="^(duval|leon):name_[a-f0-9]{24}$")],
        query: Annotated[PageQuery, Query()],
    ):
        return respond(
            request,
            query,
            OverlapPage,
            lambda s: s.overlaps(profile_id, query.page, query.page_size),
        )

    @routes.get("/profiles/{profile_id}/references", response_model=ReferencesPage)
    def references(
        request: Request,
        profile_id: Annotated[str, PathParameter(pattern="^(duval|leon):name_[a-f0-9]{24}$")],
        query: Annotated[ReferencesQuery, Query()],
    ):
        return respond(
            request,
            query,
            ReferencesPage,
            lambda s: s.references(profile_id, query.page, query.page_size, query.kind),
        )

    @routes.get("/overlaps", response_model=OverlapPage)
    def overlaps(request: Request, query: Annotated[PageQuery, Query()]):
        return respond(
            request, query, OverlapPage, lambda s: s.overlaps(None, query.page, query.page_size)
        )

    return routes


router = create_router()
