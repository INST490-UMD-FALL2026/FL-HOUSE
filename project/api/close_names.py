"""API routes under /api/research/close-names for owner names that did not get exactly one registry
match: lists those names and, for each one, the exact and close-spelling company names in the
Florida corporation file as possible matches.
"""

from __future__ import annotations
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import stat
from typing import Annotated, Callable, Literal
from fastapi import APIRouter, HTTPException, Path as PathParameter, Query, Request
from pydantic import Field, field_validator, model_validator
from .investigation import Contract, decode_table, fingerprint, get_snapshot, json_response
from .research import privacy_check

PROJECT = Path(__file__).resolve().parents[1]
ARTIFACT_SHA = "b9e1d467d92cd44408159aaa263540fd5cd4949b2b8e95628527e6a3a0cace4c"
CLOSE_NAMES_ID = ARTIFACT_SHA
SOURCE_GATE_SHA = "eb32a02bbae3dc82edb71a7d1aac36e7b9dda3721ec77255be298247538eaba5"
C_MAIN_SHA = "a7def252d076be621ed0b505bbb0a6863afb33b01fd7c943298eaac51bcc8786"
D2_MAIN_SHA = "21e6f0347f3d85d977c5e23aba77403f0cab96dba0198c6c2371d7393e1bbf90"
C_RELEASE = "6c04e843eadadca0b9d8fb9ffb91d57d4cc6e2271602dcbc1ed0057d2e03f123"
D2_RELEASE = "63c9321af154d849b227634727cf1304d4d5ce5dff63296b6619894bc7adc945"
UNCERTAINTY_SHA = "e320f9b39865e902810a71bb9143efb175dea7a4db5fd5884d40d016d2be903e"
WORKSPACE_SHA = "0fb5d7440f623bcb38d58e7fd3894d330087c6643ba6eb28b375a4a7e901da8e"
REGISTRY_SHA = "ddaa7c4d8f9e217dfe73f05a35f81e0842e47a365d34dc709dcede868f798a56"
C_GROUP_TABLE_SHA = "9af4db50c6874cca15343fdae5f7610d7dcd81c398c294ce200be36ff2213147"
PREFIX = "/api/research/close-names"
Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
GroupID = Annotated[str, Field(pattern="^name_[a-f0-9]{24}$")]
RegistryID = Annotated[str, Field(pattern="^[A-Za-z0-9]{1,12}$")]
Member = Annotated[str, Field(pattern="^cordata[0-9]\\.txt$")]
Count = Annotated[int, Field(ge=0, strict=True)]
OwnerType = Literal["business", "government", "other_organization"]
PriorState = Literal["unique", "ambiguous", "none", "no_link_observation"]
SuggestionState = Literal[
    "exact_ambiguous_candidates",
    "exact_single_candidate",
    "close_ambiguous_suggestions",
    "close_single_suggestion",
    "none_under_declared_rules",
]
Method = Literal[
    "exact_normalized_name",
    "bounded_core_levenshtein",
    "same_core_suffix_variant",
    "token_order_only",
]
Kind = Literal["all", "exact", "close"]
Reason = Literal[
    "identity_unvalidated",
    "previous_ambiguous",
    "previous_no_link_observation",
    "previous_no_link_observation_and_unique",
    "previous_none",
    "at_or_above_observed_NAL_30_character_width_possible_truncation",
    "close_rule_disabled_short_core",
    "no_exact_normalized_candidate_in_complete_retained_registry",
    "no_close_candidate_under_bounded_rules_not_proof_of_absence",
    "alternatives_retained_no_winner_selected",
]


class SourceRef(Contract):
    member: Member
    row: int = Field(ge=1, strict=True)


class Alternative(Contract):
    registry_number: RegistryID
    registry_status: Literal["A", "I"]
    source_ref: SourceRef
    method: Method
    similarity: float = Field(ge=0, le=1, strict=True, allow_inf_nan=False)
    edit_distance: Annotated[int, Field(ge=1, le=2, strict=True)] | None
    similarity_is_probability: Literal[False]
    identity_accepted: Literal[False]
    numeric_guard_agreement: Literal[True]
    registry_name_at_field_limit: bool = Field(strict=True)

    @model_validator(mode="after")
    def lexical_only(self):
        if self.method == "bounded_core_levenshtein":
            if self.edit_distance is None or self.similarity < 0.875:
                raise ValueError("Edit-rule boundary mismatch")
        elif self.edit_distance is not None or self.similarity != 1:
            raise ValueError("Exact/core/token method boundary mismatch")
        return self


class AlternativeItem(Alternative):
    kind: Literal["exact_candidate", "close_suggestion"]


class CandidateGroup(Contract):
    group_id: GroupID
    approved_name: str
    owner_type: OwnerType
    previous_states: list[PriorState]
    reason_codes: list[Reason]
    suggestion_state: SuggestionState
    next_evidence: str
    exact_candidates: list[Alternative]
    close_suggestions: list[Alternative]


class MemberCounts(Contract):
    rows: int = Field(ge=1, strict=True)
    uncompressed_bytes: int = Field(ge=1, strict=True)


class OriginalSource(Contract):
    assessment_as_of: Literal["2026-01-01"]
    registry_as_of: Literal["2026-07-10 quarterly"]
    public_projection_sha256: Literal[C_MAIN_SHA]
    registry_archive_sha256: Literal[REGISTRY_SHA]
    registry_members: dict[Member, MemberCounts]
    county_primary_sensitivity: str
    protection: str
    query_label_authorization: str


class Rules(Contract):
    acceptance: str
    all_statuses: Literal[True]
    candidate_limit: None
    core: str
    maximum_edit_distance: Literal[2]
    minimum_core_length_for_close: Literal[8]
    minimum_similarity: Literal[0.875]
    numeric_guard: str
    score: str


class RegistryStatusCounts(Contract):
    A: Count
    I: Count


class Census(Contract):
    bounded_distance_pairs_evaluated: Count
    distinct_corporate_ids: Count
    largest_retrieval_query_pool: Count
    normalized_empty_registry_names: Count
    numeric_guard_pairs_rejected: Count
    qgram_bound_pairs_rejected: Count
    registry_ids_with_lowercase_preserved: Count
    registry_records: Count
    retrieval_query_record_pairs: Count
    status_counts: RegistryStatusCounts


class StateCounts(Contract):
    exact_ambiguous_candidates: Count
    exact_single_candidate: Count
    close_ambiguous_suggestions: Count
    close_single_suggestion: Count
    none_under_declared_rules: Count


class CandidateDocument(Contract):
    schema_version: Literal["public-close-registry-suggestions-v1"]
    normalization_version: Literal["names-v1"]
    classification_version: Literal["owner-rental-v1"]
    cohort_count: Literal[2800]
    census: Census
    groups: list[CandidateGroup]
    state_counts: StateCounts
    rules: Rules
    source: OriginalSource
    limits: list[str]


class MainHashes(Contract):
    investigation: Digest
    uncertainty: Digest
    workspace: Digest


class Compatibility(Contract):
    mode: Literal["exact_source_C", "C_public_group_frame_compatible_D2"]
    artifact_rebuilt_for_current_main: Literal[False] = False
    source_C_release_id: Literal[C_RELEASE] = C_RELEASE
    source_C_main_sha256: Literal[C_MAIN_SHA] = C_MAIN_SHA
    approved_public_groups_table_sha256: Literal[C_GROUP_TABLE_SHA] = C_GROUP_TABLE_SHA
    original_independent_source_gate_sha256: Literal[SOURCE_GATE_SHA] = SOURCE_GATE_SHA
    interpretation: str


class Envelope(Contract):
    schema_version: Literal["close-names-api-v1"] = "close-names-api-v1"
    release_id: Digest
    close_names_id: Literal[CLOSE_NAMES_ID] = CLOSE_NAMES_ID
    current_main_source_hashes: MainHashes
    compatibility: Compatibility


class AlternativeCounts(Contract):
    exact_candidates: Count
    close_suggestions: Count
    all_alternatives: Count


class MethodCounts(Contract):
    exact_normalized_name: Count
    bounded_core_levenshtein: Count
    same_core_suffix_variant: Count
    token_order_only: Count


class Coverage(Contract):
    all_approved_public_groups: Literal[13241] = 13241
    query_groups: Literal[2800] = 2800
    groups_with_exact_candidates: Count
    groups_with_close_suggestions: Count
    largest_close_list: Count
    alternatives: AlternativeCounts
    alternatives_by_method: MethodCounts
    alternative_status_counts: RegistryStatusCounts
    state_counts: StateCounts
    scope: str


class IndependentSourceCheck(Contract):
    receipt_sha256: Literal[SOURCE_GATE_SHA] = SOURCE_GATE_SHA
    verified_alternative_count: Literal[82659] = 82659
    distinct_source_rows_verified: Literal[61289] = 61289
    census_rows_counted: Literal[12808196] = 12808196
    raw_registry_rechecked_for_this_api: Literal[False] = False
    limits: list[str]


class ManifestResponse(Envelope):
    artifact_schema_version: Literal["public-close-registry-suggestions-v1"]
    source: OriginalSource
    rules: Rules
    census: Census
    coverage: Coverage
    independent_source_check: IndependentSourceCheck
    limits: list[str]
    maximum_page_size: Literal[50] = 50
    alternative_order: str
    score_interpretation: str


class Pagination(Contract):
    page: int = Field(ge=1, le=100000)
    page_size: int = Field(ge=1, le=50)
    total: Count
    total_pages: Count
    has_more: bool


class GroupSummary(Contract):
    group_id: GroupID
    approved_name: str
    owner_type: OwnerType
    previous_states: list[PriorState]
    reason_codes: list[Reason]
    suggestion_state: SuggestionState
    exact_state: Literal["none", "single_candidate", "ambiguous_candidates"]
    close_state: Literal["none", "single_suggestion", "ambiguous_suggestions"]
    counts: AlternativeCounts
    next_evidence: str
    identity_accepted: Literal[False] = False


class GroupsResponse(Envelope):
    pagination: Pagination
    items: list[GroupSummary]
    coverage: Coverage


class GroupResponse(Envelope):
    group: GroupSummary


class AlternativesResponse(GroupResponse):
    kind: Kind
    pagination: Pagination
    items: list[AlternativeItem]
    score_interpretation: str
    status_interpretation: str


class ReleaseQuery(Contract):
    release_id: Digest


class IdentityQuery(ReleaseQuery):
    close_names_id: Digest


class PageQuery(IdentityQuery):
    page: int = Field(default=1, ge=1, le=100000)
    page_size: int = Field(default=25, ge=1, le=50)

    @field_validator("page", "page_size", mode="before")
    @classmethod
    def decimal_integer(cls, value):
        if type(value) is int:
            return value
        if not isinstance(value, str) or not value.isascii() or (not value.isdecimal()):
            raise ValueError("Use an unsigned decimal integer")
        return int(value)


class AlternativesQuery(PageQuery):
    kind: Kind = "all"


@dataclass(frozen=True)
class CloseNamesConfig:
    artifact_path: Path
    source_c_main_path: Path
    current_main_path: Path
    current_main_sha256: str
    release_id: str
    independent_source_gate_path: Path
    approved: bool = False


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def signature(value):
    return (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns)


def unavailable():
    return HTTPException(503, "Close-name data is unavailable or inconsistent")


def read_pinned(path, expected, *, keep=True):
    path = Path(path).absolute()
    if path.resolve() != path:
        raise ValueError("Symlink sources are not accepted")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("Regular sources required")
        digest = hashlib.sha256()
        chunks = []
        while chunk := os.read(fd, 1024 * 1024):
            digest.update(chunk)
            if keep:
                chunks.append(chunk)
        if digest.hexdigest() != expected or signature(before) != signature(os.fstat(fd)):
            raise ValueError("Source file changed or has an unexpected hash")
        if path.resolve() != path or signature(path.stat(follow_symlinks=False)) != signature(
            before
        ):
            raise ValueError("Source location changed during read")
        return b"".join(chunks)
    finally:
        os.close(fd)


def public_frame(groups):
    return {
        key: {name: group[name] for name in ("id", "name", "owner_type", "registry_statuses")}
        for key, group in groups.items()
    }


def expected_state(exact, close):
    return (
        "exact_ambiguous_candidates"
        if exact > 1
        else "exact_single_candidate"
        if exact
        else "close_ambiguous_suggestions"
        if close > 1
        else "close_single_suggestion"
        if close
        else "none_under_declared_rules"
    )


class CloseNamesStore:
    def __init__(self, config: CloseNamesConfig):
        if config.approved is not True:
            raise ValueError("Configuration must set approved=True")
        if (config.current_main_sha256, config.release_id) not in {
            (C_MAIN_SHA, C_RELEASE),
            (D2_MAIN_SHA, D2_RELEASE),
        }:
            raise ValueError("Unsupported main/release pair")
        self.config = config
        self._pins = {
            Path(config.artifact_path): ARTIFACT_SHA,
            Path(config.source_c_main_path): C_MAIN_SHA,
            Path(config.current_main_path): config.current_main_sha256,
            Path(config.independent_source_gate_path): SOURCE_GATE_SHA,
        }
        if len(self._pins) < 3:
            raise ValueError("Conflicting source paths")
        original = json.loads(read_pinned(config.source_c_main_path, C_MAIN_SHA))
        current = json.loads(read_pinned(config.current_main_path, config.current_main_sha256))
        self._validate_public_sources(original, current)
        document = CandidateDocument.model_validate_json(
            read_pinned(config.artifact_path, ARTIFACT_SHA)
        )
        gate = json.loads(read_pinned(config.independent_source_gate_path, SOURCE_GATE_SHA))
        self._document = document.model_dump()
        self._groups = {g["group_id"]: g for g in self._document["groups"]}
        self._validate_candidates(gate)
        self._main_hashes = {
            "investigation": config.current_main_sha256,
            "uncertainty": UNCERTAINTY_SHA,
            "workspace": WORKSPACE_SHA,
        }
        self._base = {
            "release_id": config.release_id,
            "close_names_id": CLOSE_NAMES_ID,
            "current_main_source_hashes": self._main_hashes,
            "compatibility": {
                "mode": "exact_source_C"
                if config.release_id == C_RELEASE
                else "C_public_group_frame_compatible_D2",
                "artifact_rebuilt_for_current_main": False,
                "source_C_release_id": C_RELEASE,
                "source_C_main_sha256": C_MAIN_SHA,
                "approved_public_groups_table_sha256": C_GROUP_TABLE_SHA,
                "original_independent_source_gate_sha256": SOURCE_GATE_SHA,
                "interpretation": "Name suggestions from the earlier data release, checked against "
                "the registry file and kept unchanged. Matching the current "
                "public owner groups does not mean the registry was refreshed, "
                "the matching was rerun, or any identity was confirmed.",
            },
        }
        self._ordered_groups = sorted(self._groups)
        ManifestResponse.model_validate(self.manifest())
        for gid in self._ordered_groups:
            GroupSummary.model_validate(self.summary(gid))

    def _validate_public_sources(self, original, current):
        if (
            fingerprint(self.config.current_main_sha256, UNCERTAINTY_SHA, WORKSPACE_SHA)
            != self.config.release_id
        ):
            raise ValueError("Main identity mismatch")
        for source in (original, current):
            if (
                source["schema_version"] != "investigation-v1"
                or source["meta"]["workspace_sha256"] != WORKSPACE_SHA
                or sha(canonical(source["groups"])) != C_GROUP_TABLE_SHA
            ):
                raise ValueError("Public group list changed")
        decoded = decode_table(original, "groups")
        groups = {g["id"]: g for g in decoded}
        if len(groups) != len(decoded) or len(groups) != 13241:
            raise ValueError("Public group set changed")
        self._public_frame = public_frame(groups)
        self._cohort = {
            gid: g for gid, g in groups.items() if set(g["registry_statuses"]) != {"unique"}
        }

    def _validate_candidates(self, gate):
        d = self._document
        if (
            len(d["groups"]) != len(self._groups)
            or set(self._groups) != set(self._cohort)
            or len(self._groups) != 2800
        ):
            raise ValueError("Incomplete or duplicate query groups")
        members = d["source"]["registry_members"]
        if set(members) != {f"cordata{i}.txt" for i in range(10)}:
            raise ValueError("Registry member set changed")
        rows = sum(v["rows"] for v in members.values())
        if any(v["uncompressed_bytes"] != v["rows"] * 1442 for v in members.values()):
            raise ValueError("Registry file sizes do not match the fixed record width")
        census = d["census"]
        if (
            rows != 12808196
            or census["registry_records"] != rows
            or census["distinct_corporate_ids"] != rows
            or (sum(census["status_counts"].values()) != rows)
        ):
            raise ValueError("Registry record counts do not match")
        states = Counter()
        methods = Counter()
        statuses = Counter()
        totals = Counter()
        for gid, g in self._groups.items():
            public = self._cohort[gid]
            if (
                g["approved_name"] != public["name"]
                or g["owner_type"] != public["owner_type"]
                or g["previous_states"] != sorted(public["registry_statuses"])
                or ("identity_unvalidated" not in g["reason_codes"])
            ):
                raise ValueError("Query names, types or earlier states changed")
            exact, close = (len(g["exact_candidates"]), len(g["close_suggestions"]))
            if g["suggestion_state"] != expected_state(exact, close):
                raise ValueError("State/count mismatch")
            states[g["suggestion_state"]] += 1
            seen = set()
            for kind in ("exact_candidates", "close_suggestions"):
                totals[kind] += len(g[kind])
                for alternative in g[kind]:
                    ref = alternative["source_ref"]
                    number = alternative["registry_number"]
                    if number in seen or ref["row"] > members[ref["member"]]["rows"]:
                        raise ValueError("Duplicate or out-of-source alternative")
                    seen.add(number)
                    if (alternative["method"] == "exact_normalized_name") != (
                        kind == "exact_candidates"
                    ):
                        raise ValueError("Exact/close method mismatch")
                    methods[alternative["method"]] += 1
                    statuses[alternative["registry_status"]] += 1
        if dict(states) != d["state_counts"] or totals != {
            "exact_candidates": 1421,
            "close_suggestions": 81238,
        }:
            raise ValueError("Overall match-state counts do not add up")
        if (
            gate["status"] != "passed"
            or gate["candidate_sha256"] != ARTIFACT_SHA
            or gate["unresolved_public_cohort"] != 2800
            or (gate["source_rows_scanned"] != rows)
            or (gate["state_counts"] != dict(states))
            or (gate["members"] != {key: value["rows"] for key, value in members.items()})
            or (gate["checks"]["exact_candidates"] != totals["exact_candidates"])
            or (gate["checks"]["close_suggestions"] != totals["close_suggestions"])
            or any(gate["checks"]["method/" + key] != count for key, count in methods.items())
        ):
            raise ValueError("Source check file does not match the suggestions file")
        self._source_check = {
            "receipt_sha256": SOURCE_GATE_SHA,
            "verified_alternative_count": sum(totals.values()),
            "distinct_source_rows_verified": gate["distinct_source_rows_verified"],
            "census_rows_counted": rows,
            "raw_registry_rechecked_for_this_api": False,
            "limits": list(gate["limits"]),
        }
        self._coverage = {
            "all_approved_public_groups": 13241,
            "query_groups": 2800,
            "groups_with_exact_candidates": sum(
                bool(g["exact_candidates"]) for g in self._groups.values()
            ),
            "groups_with_close_suggestions": sum(
                bool(g["close_suggestions"]) for g in self._groups.values()
            ),
            "largest_close_list": max(len(g["close_suggestions"]) for g in self._groups.values()),
            "alternatives": dict(totals, all_alternatives=sum(totals.values())),
            "alternatives_by_method": dict(methods),
            "alternative_status_counts": dict(statuses),
            "state_counts": dict(states),
            "scope": "All 2,800 public owner groups from the earlier data release that did not "
            "already have a single unique registry match. A group can have both exact and "
            "close lists; the register status does not count every group with close "
            "matches. These are not current register filters or confirmed identities.",
        }

    def checked(self, snapshot, query):
        if (
            query.release_id != self.config.release_id
            or snapshot.release_id != self.config.release_id
            or snapshot.source_hashes != self._main_hashes
        ):
            raise HTTPException(
                409, "Main release changed; reload the workspace and close-name manifest"
            )
        if isinstance(query, IdentityQuery) and query.close_names_id != CLOSE_NAMES_ID:
            raise HTTPException(409, "Close-name evidence changed; reload the close-name manifest")
        if public_frame(snapshot.groups) != self._public_frame:
            raise ValueError("Loaded public group list changed")
        for path, expected in self._pins.items():
            read_pinned(path, expected, keep=False)
        return self

    def base(self):
        return deepcopy(self._base)

    def manifest(self):
        d = self._document
        return self.base() | {
            "artifact_schema_version": d["schema_version"],
            "source": deepcopy(d["source"]),
            "rules": deepcopy(d["rules"]),
            "census": deepcopy(d["census"]),
            "coverage": deepcopy(self._coverage),
            "limits": list(d["limits"]),
            "independent_source_check": deepcopy(self._source_check),
            "maximum_page_size": 50,
            "alternative_order": "Exact matches first, then close matches. Within each list, "
            "highest similarity first, then by registry document number. "
            "Status is not used to break ties. All matches are listed.",
            "score_interpretation": "Text similarity score, not a probability, a confirmed "
            "identity, or proof of legal ownership or control.",
        }

    @staticmethod
    def pagination(total, page, size):
        if (
            type(page) is not int
            or type(size) is not int
            or (not 1 <= page <= 100000)
            or (not 1 <= size <= 50)
        ):
            raise ValueError("Invalid pagination")
        return {
            "page": page,
            "page_size": size,
            "total": total,
            "total_pages": math.ceil(total / size),
            "has_more": page * size < total,
        }

    def _known(self, gid):
        if gid not in self._groups:
            raise HTTPException(404, "Close-name group not available")
        return self._groups[gid]

    def summary(self, gid):
        g = self._known(gid)
        exact = len(g["exact_candidates"])
        close = len(g["close_suggestions"])
        return {
            **{
                k: deepcopy(g[k])
                for k in (
                    "group_id",
                    "approved_name",
                    "owner_type",
                    "previous_states",
                    "reason_codes",
                    "suggestion_state",
                    "next_evidence",
                )
            },
            "exact_state": "ambiguous_candidates"
            if exact > 1
            else "single_candidate"
            if exact
            else "none",
            "close_state": "ambiguous_suggestions"
            if close > 1
            else "single_suggestion"
            if close
            else "none",
            "counts": {
                "exact_candidates": exact,
                "close_suggestions": close,
                "all_alternatives": exact + close,
            },
            "identity_accepted": False,
        }

    def groups(self, page, size):
        pagination = self.pagination(len(self._ordered_groups), page, size)
        start = (page - 1) * size
        return self.base() | {
            "pagination": pagination,
            "items": [self.summary(gid) for gid in self._ordered_groups[start : start + size]],
            "coverage": deepcopy(self._coverage),
        }

    def detail(self, gid):
        return self.base() | {"group": self.summary(gid)}

    def alternatives(self, gid, page, size, kind="all"):
        g = self._known(gid)
        if kind not in ("all", "exact", "close"):
            raise ValueError("Unsupported alternative kind")
        rows = []
        for selected, key, label in (
            ("exact", "exact_candidates", "exact_candidate"),
            ("close", "close_suggestions", "close_suggestion"),
        ):
            if kind in ("all", selected):
                for item in sorted(g[key], key=lambda a: (-a["similarity"], a["registry_number"])):
                    rows.append(dict(item, kind=label))
        pagination = self.pagination(len(rows), page, size)
        start = (page - 1) * size
        return self.detail(gid) | {
            "kind": kind,
            "pagination": pagination,
            "items": deepcopy(rows[start : start + size]),
            "score_interpretation": "Text similarity score, not a probability or a confirmed "
            "identity. A score of 1 can still describe unrelated "
            "companies.",
            "status_interpretation": "A/I is the active/inactive letter from the July 10, 2026 "
            "quarterly registry file, not current status. Both are shown; "
            "status is not used to pick a match.",
        }


def default_config():
    return CloseNamesConfig(
        PROJECT / "api/data/close-names/candidates.json",
        PROJECT / "analysis/rebuild/reference/investigation-c.json",
        PROJECT / "app/data/investigation.json",
        D2_MAIN_SHA,
        D2_RELEASE,
        PROJECT / "api/data/close-names/source-verification.json",
        approved=False,
    )


def create_router(
    *,
    config: CloseNamesConfig | None = None,
    snapshot_getter: Callable = get_snapshot,
    store_getter: Callable | None = None,
):
    selected = config if config is not None else default_config()
    load = store_getter or lru_cache(maxsize=1)(lambda: CloseNamesStore(selected))
    routes = APIRouter(prefix=PREFIX, tags=["Possible registry name matches"])

    def respond(request, query, model, callback):
        if any(len(request.query_params.getlist(key)) != 1 for key in request.query_params):
            raise HTTPException(422, "Duplicate query parameters are not allowed")
        try:
            store = load().checked(snapshot_getter(), query)
            body = callback(store)
            privacy_check(body)
            return json_response(request, body, model)
        except HTTPException:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            raise unavailable() from None

    @routes.get("/manifest", response_model=ManifestResponse)
    def manifest(request: Request, query: Annotated[ReleaseQuery, Query()]):
        return respond(request, query, ManifestResponse, lambda s: s.manifest())

    @routes.get("/groups", response_model=GroupsResponse)
    def groups(request: Request, query: Annotated[PageQuery, Query()]):
        return respond(
            request, query, GroupsResponse, lambda s: s.groups(query.page, query.page_size)
        )

    @routes.get("/groups/{group_id}", response_model=GroupResponse)
    def group(
        request: Request,
        group_id: Annotated[str, PathParameter(pattern="^name_[a-f0-9]{24}$")],
        query: Annotated[IdentityQuery, Query()],
    ):
        return respond(request, query, GroupResponse, lambda s: s.detail(group_id))

    @routes.get("/groups/{group_id}/alternatives", response_model=AlternativesResponse)
    def alternatives(
        request: Request,
        group_id: Annotated[str, PathParameter(pattern="^name_[a-f0-9]{24}$")],
        query: Annotated[AlternativesQuery, Query()],
    ):
        return respond(
            request,
            query,
            AlternativesResponse,
            lambda s: s.alternatives(group_id, query.page, query.page_size, query.kind),
        )

    return routes


router = create_router()
