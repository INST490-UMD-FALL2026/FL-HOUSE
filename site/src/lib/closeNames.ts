import { APIError, patient } from "./api.ts";
import type { EvidencePage, SourceHashes } from "./concentration.ts";
export type AlternativeKind = "all" | "exact" | "close";
export type LexicalMethod =
  | "exact_normalized_name"
  | "bounded_core_levenshtein"
  | "same_core_suffix_variant"
  | "token_order_only";
export type CloseCompatibility = {
  mode: "exact_source_C" | "C_public_group_frame_compatible_D2";
  artifact_rebuilt_for_current_main: false;
  source_C_release_id: string;
  source_C_main_sha256: string;
  approved_public_groups_table_sha256: string;
  original_independent_source_gate_sha256: string;
  interpretation: string;
};
export type CloseEnvelope = {
  schema_version: "close-names-api-v1";
  release_id: string;
  close_names_id: string;
  current_main_source_hashes: SourceHashes;
  compatibility: CloseCompatibility;
};
export type AlternativeCounts = {
  exact_candidates: number;
  close_suggestions: number;
  all_alternatives: number;
};
export type CloseGroup = {
  group_id: string;
  approved_name: string;
  owner_type: "business" | "government" | "other_organization";
  previous_states: string[];
  reason_codes: string[];
  suggestion_state: string;
  exact_state: "none" | "single_candidate" | "ambiguous_candidates";
  close_state: "none" | "single_suggestion" | "ambiguous_suggestions";
  counts: AlternativeCounts;
  next_evidence: string;
  identity_accepted: false;
};
export type LexicalAlternative = {
  kind: "exact_candidate" | "close_suggestion";
  registry_number: string;
  registry_status: "A" | "I";
  source_ref: { member: string; row: number };
  method: LexicalMethod;
  similarity: number;
  edit_distance: number | null;
  similarity_is_probability: false;
  identity_accepted: false;
  numeric_guard_agreement: true;
  registry_name_at_field_limit: boolean;
};
export type CloseManifest = CloseEnvelope & {
  artifact_schema_version: "public-close-registry-suggestions-v1";
  source: {
    assessment_as_of: string;
    registry_as_of: string;
    public_projection_sha256: string;
    registry_archive_sha256: string;
    registry_members: Record<
      string,
      { rows: number; uncompressed_bytes: number }
    >;
    county_primary_sensitivity: string;
    protection: string;
    query_label_authorization: string;
  };
  rules: Record<string, unknown>;
  census: Record<string, unknown>;
  coverage: {
    all_approved_public_groups: number;
    query_groups: number;
    groups_with_exact_candidates: number;
    groups_with_close_suggestions: number;
    largest_close_list: number;
    alternatives: AlternativeCounts;
    alternatives_by_method: Record<LexicalMethod, number>;
    alternative_status_counts: { A: number; I: number };
    state_counts: Record<string, number>;
    scope: string;
  };
  independent_source_check: {
    receipt_sha256: string;
    verified_alternative_count: number;
    distinct_source_rows_verified: number;
    census_rows_counted: number;
    raw_registry_rechecked_for_this_api: false;
    limits: string[];
  };
  limits: string[];
  maximum_page_size: 50;
  alternative_order: string;
  score_interpretation: string;
};
export type CloseGroupResponse = CloseEnvelope & { group: CloseGroup };
export type CloseGroups = CloseEnvelope & {
  pagination: EvidencePage;
  items: CloseGroup[];
  coverage: CloseManifest["coverage"];
};
export type AlternativesPage = CloseGroupResponse & {
  kind: AlternativeKind;
  pagination: EvidencePage;
  items: LexicalAlternative[];
  score_interpretation: string;
  status_interpretation: string;
};
const HASH = /^[a-f0-9]{64}$/,
  GROUP = /^name_[a-f0-9]{24}$/,
  MEMBER = /^cordata[0-9]\.txt$/;
const envelopeKeys = [
  "schema_version",
  "release_id",
  "close_names_id",
  "current_main_source_hashes",
  "compatibility",
];
function bad(): never {
  throw new Error(
    "The similar-name list didn't match what was asked for, so it isn't shown.",
  );
}
function obj(v: unknown): v is Record<string, unknown> {
  return !!v && typeof v === "object" && !Array.isArray(v);
}
function closed(v: Record<string, unknown>, keys: string[]) {
  if (
    keys.some((k) => !(k in v)) ||
    Object.keys(v).some((k) => !keys.includes(k))
  )
    bad();
}
function integer(v: unknown): v is number {
  return typeof v === "number" && Number.isSafeInteger(v) && v >= 0;
}
function strings(v: unknown): v is string[] {
  return Array.isArray(v) && v.every((x) => typeof x === "string");
}
function counts(v: unknown): asserts v is AlternativeCounts {
  if (!obj(v)) bad();
  closed(v, ["exact_candidates", "close_suggestions", "all_alternatives"]);
  if (
    Object.values(v).some((n) => !integer(n)) ||
    Number(v.exact_candidates) + Number(v.close_suggestions) !==
      v.all_alternatives
  )
    bad();
}
function envelope(
  v: unknown,
  release: string,
  m?: CloseManifest,
): asserts v is Record<string, unknown> {
  if (
    !obj(v) ||
    v.schema_version !== "close-names-api-v1" ||
    v.release_id !== release ||
    !HASH.test(String(v.close_names_id)) ||
    !obj(v.current_main_source_hashes) ||
    !obj(v.compatibility)
  )
    bad();
  closed(v.current_main_source_hashes, [
    "investigation",
    "uncertainty",
    "workspace",
  ]);
  if (
    Object.values(v.current_main_source_hashes).some(
      (h) => typeof h !== "string" || !HASH.test(h),
    )
  )
    bad();
  const c = v.compatibility;
  closed(c, [
    "mode",
    "artifact_rebuilt_for_current_main",
    "source_C_release_id",
    "source_C_main_sha256",
    "approved_public_groups_table_sha256",
    "original_independent_source_gate_sha256",
    "interpretation",
  ]);
  if (
    !["exact_source_C", "C_public_group_frame_compatible_D2"].includes(
      String(c.mode),
    ) ||
    c.artifact_rebuilt_for_current_main !== false ||
    typeof c.interpretation !== "string"
  )
    bad();
  for (const key of [
    "source_C_release_id",
    "source_C_main_sha256",
    "approved_public_groups_table_sha256",
    "original_independent_source_gate_sha256",
  ])
    if (!HASH.test(String(c[key]))) bad();
  if (
    c.mode === "exact_source_C" &&
    (release !== c.source_C_release_id ||
      v.current_main_source_hashes.investigation !== c.source_C_main_sha256)
  )
    bad();
  if (
    m &&
    (v.close_names_id !== m.close_names_id ||
      Object.entries(m.current_main_source_hashes).some(
        ([k, h]) =>
          (v.current_main_source_hashes as Record<string, unknown>)[k] !== h,
      ) ||
      Object.entries(m.compatibility).some(
        ([k, value]) =>
          (v.compatibility as Record<string, unknown>)[k] !== value,
      ))
  )
    bad();
}
export function assertCloseManifest(
  v: unknown,
  release: string,
): CloseManifest {
  envelope(v, release);
  closed(v, [
    ...envelopeKeys,
    "artifact_schema_version",
    "source",
    "rules",
    "census",
    "coverage",
    "independent_source_check",
    "limits",
    "maximum_page_size",
    "alternative_order",
    "score_interpretation",
  ]);
  if (
    v.artifact_schema_version !== "public-close-registry-suggestions-v1" ||
    v.maximum_page_size !== 50 ||
    !obj(v.source) ||
    !obj(v.rules) ||
    !obj(v.census) ||
    !obj(v.coverage) ||
    !obj(v.independent_source_check) ||
    !strings(v.limits) ||
    typeof v.alternative_order !== "string" ||
    typeof v.score_interpretation !== "string"
  )
    bad();
  const rules = v.rules,
    census = v.census;
  closed(rules, [
    "acceptance",
    "all_statuses",
    "candidate_limit",
    "core",
    "maximum_edit_distance",
    "minimum_core_length_for_close",
    "minimum_similarity",
    "numeric_guard",
    "score",
  ]);
  if (
    v.rules.all_statuses !== true ||
    v.rules.candidate_limit !== null ||
    v.rules.maximum_edit_distance !== 2 ||
    v.rules.minimum_core_length_for_close !== 8 ||
    v.rules.minimum_similarity !== 0.875 ||
    ["acceptance", "core", "numeric_guard", "score"].some(
      (k) => typeof rules[k] !== "string",
    )
  )
    bad();
  const censusKeys = [
    "bounded_distance_pairs_evaluated",
    "distinct_corporate_ids",
    "largest_retrieval_query_pool",
    "normalized_empty_registry_names",
    "numeric_guard_pairs_rejected",
    "qgram_bound_pairs_rejected",
    "registry_ids_with_lowercase_preserved",
    "registry_records",
    "retrieval_query_record_pairs",
  ];
  closed(v.census, [...censusKeys, "status_counts"]);
  if (
    censusKeys.some((k) => !integer(census[k])) ||
    !obj(v.census.status_counts)
  )
    bad();
  closed(v.census.status_counts, ["A", "I"]);
  if (
    !integer(v.census.status_counts.A) ||
    !integer(v.census.status_counts.I) ||
    v.census.status_counts.A + v.census.status_counts.I !==
      v.census.registry_records
  )
    bad();
  const s = v.source;
  closed(s, [
    "assessment_as_of",
    "registry_as_of",
    "public_projection_sha256",
    "registry_archive_sha256",
    "registry_members",
    "county_primary_sensitivity",
    "protection",
    "query_label_authorization",
  ]);
  if (
    s.assessment_as_of !== "2026-01-01" ||
    s.registry_as_of !== "2026-07-10 quarterly" ||
    [
      "county_primary_sensitivity",
      "protection",
      "query_label_authorization",
    ].some((k) => typeof s[k] !== "string") ||
    s.public_projection_sha256 !==
      (v.compatibility as CloseCompatibility).source_C_main_sha256 ||
    !HASH.test(String(s.registry_archive_sha256)) ||
    !obj(s.registry_members)
  )
    bad();
  for (const [member, record] of Object.entries(s.registry_members)) {
    if (!MEMBER.test(member) || !obj(record)) bad();
    closed(record, ["rows", "uncompressed_bytes"]);
    if (
      !integer(record.rows) ||
      record.rows < 1 ||
      !integer(record.uncompressed_bytes) ||
      record.uncompressed_bytes < 1
    )
      bad();
  }
  const coverage = v.coverage;
  closed(coverage, [
    "all_approved_public_groups",
    "query_groups",
    "groups_with_exact_candidates",
    "groups_with_close_suggestions",
    "largest_close_list",
    "alternatives",
    "alternatives_by_method",
    "alternative_status_counts",
    "state_counts",
    "scope",
  ]);
  for (const k of [
    "all_approved_public_groups",
    "query_groups",
    "groups_with_exact_candidates",
    "groups_with_close_suggestions",
    "largest_close_list",
  ])
    if (!integer(coverage[k])) bad();
  if (
    coverage.query_groups !== 2800 ||
    !obj(coverage.alternatives_by_method) ||
    !obj(coverage.alternative_status_counts) ||
    !obj(coverage.state_counts) ||
    typeof coverage.scope !== "string"
  )
    bad();
  closed(coverage.alternatives_by_method, [
    "exact_normalized_name",
    "bounded_core_levenshtein",
    "same_core_suffix_variant",
    "token_order_only",
  ]);
  closed(coverage.alternative_status_counts, ["A", "I"]);
  closed(coverage.state_counts, [
    "exact_ambiguous_candidates",
    "exact_single_candidate",
    "close_ambiguous_suggestions",
    "close_single_suggestion",
    "none_under_declared_rules",
  ]);
  counts(coverage.alternatives);
  if (
    Object.values(coverage.alternatives_by_method).some((n) => !integer(n)) ||
    Object.values(coverage.alternative_status_counts).some(
      (n) => !integer(n),
    ) ||
    Object.values(coverage.state_counts).some((n) => !integer(n))
  )
    bad();
  const total = coverage.alternatives.all_alternatives;
  if (
    Object.values(coverage.alternatives_by_method).reduce(
      (s, n) => Number(s) + Number(n),
      0,
    ) !== total ||
    Object.values(coverage.alternative_status_counts).reduce(
      (s, n) => Number(s) + Number(n),
      0,
    ) !== total ||
    Object.values(coverage.state_counts).reduce(
      (s, n) => Number(s) + Number(n),
      0,
    ) !== coverage.query_groups
  )
    bad();
  const check = v.independent_source_check;
  closed(check, [
    "receipt_sha256",
    "verified_alternative_count",
    "distinct_source_rows_verified",
    "census_rows_counted",
    "raw_registry_rechecked_for_this_api",
    "limits",
  ]);
  if (
    check.verified_alternative_count !== total ||
    !integer(check.distinct_source_rows_verified) ||
    check.census_rows_counted !== v.census.registry_records ||
    check.raw_registry_rechecked_for_this_api !== false ||
    check.receipt_sha256 !==
      (v.compatibility as CloseCompatibility)
        .original_independent_source_gate_sha256 ||
    !strings(check.limits)
  )
    bad();
  return v as unknown as CloseManifest;
}
export function assertCloseGroup(v: unknown, expected?: string): CloseGroup {
  if (!obj(v)) bad();
  closed(v, [
    "group_id",
    "approved_name",
    "owner_type",
    "previous_states",
    "reason_codes",
    "suggestion_state",
    "exact_state",
    "close_state",
    "counts",
    "next_evidence",
    "identity_accepted",
  ]);
  if (
    typeof v.group_id !== "string" ||
    !GROUP.test(v.group_id) ||
    (expected && v.group_id !== expected) ||
    typeof v.approved_name !== "string" ||
    !v.approved_name ||
    !["business", "government", "other_organization"].includes(
      String(v.owner_type),
    ) ||
    !strings(v.previous_states) ||
    !strings(v.reason_codes) ||
    typeof v.next_evidence !== "string" ||
    v.identity_accepted !== false
  )
    bad();
  counts(v.counts);
  if (
    v.previous_states.some(
      (s) =>
        !["unique", "ambiguous", "none", "no_link_observation"].includes(s),
    )
  )
    bad();
  const exact = v.counts.exact_candidates,
    close = v.counts.close_suggestions;
  if (
    v.exact_state !==
      (exact === 0
        ? "none"
        : exact === 1
          ? "single_candidate"
          : "ambiguous_candidates") ||
    v.close_state !==
      (close === 0
        ? "none"
        : close === 1
          ? "single_suggestion"
          : "ambiguous_suggestions")
  )
    bad();
  const priority =
    exact > 1
      ? "exact_ambiguous_candidates"
      : exact === 1
        ? "exact_single_candidate"
        : close > 1
          ? "close_ambiguous_suggestions"
          : close === 1
            ? "close_single_suggestion"
            : "none_under_declared_rules";
  if (v.suggestion_state !== priority) bad();
  return v as unknown as CloseGroup;
}
function pagination(
  v: unknown,
  current: number,
  size: number,
  length: number,
): asserts v is EvidencePage {
  if (!obj(v)) bad();
  closed(v, ["page", "page_size", "total", "total_pages", "has_more"]);
  if (
    v.page !== current ||
    v.page_size !== size ||
    !integer(v.total) ||
    v.total_pages !== Math.ceil(v.total / size) ||
    v.has_more !== current < Number(v.total_pages) ||
    length !== Math.min(size, Math.max(0, v.total - (current - 1) * size))
  )
    bad();
}
export function assertCloseGroupResponse(
  v: unknown,
  m: CloseManifest,
  group: string,
): CloseGroupResponse {
  envelope(v, m.release_id, m);
  closed(v, [...envelopeKeys, "group"]);
  assertCloseGroup(v.group, group);
  return v as unknown as CloseGroupResponse;
}
export function assertCloseGroups(
  v: unknown,
  m: CloseManifest,
  current = 1,
  size = 50,
): CloseGroups {
  envelope(v, m.release_id, m);
  closed(v, [...envelopeKeys, "pagination", "items", "coverage"]);
  if (!Array.isArray(v.items)) bad();
  pagination(v.pagination, current, size, v.items.length);
  if (
    v.pagination.total !== m.coverage.query_groups ||
    JSON.stringify(v.coverage) !== JSON.stringify(m.coverage)
  )
    bad();
  const groups = v.items.map((row) => assertCloseGroup(row));
  if (new Set(groups.map((g) => g.group_id)).size !== groups.length) bad();
  return v as unknown as CloseGroups;
}
export function assertAlternativesPage(
  v: unknown,
  m: CloseManifest,
  group: string,
  kind: AlternativeKind,
  current = 1,
  size = 25,
): AlternativesPage {
  envelope(v, m.release_id, m);
  closed(v, [
    ...envelopeKeys,
    "group",
    "kind",
    "pagination",
    "items",
    "score_interpretation",
    "status_interpretation",
  ]);
  const g = assertCloseGroup(v.group, group);
  if (
    v.kind !== kind ||
    !Array.isArray(v.items) ||
    typeof v.score_interpretation !== "string" ||
    typeof v.status_interpretation !== "string"
  )
    bad();
  pagination(v.pagination, current, size, v.items.length);
  if (
    v.pagination.total !==
    (kind === "all"
      ? g.counts.all_alternatives
      : kind === "exact"
        ? g.counts.exact_candidates
        : g.counts.close_suggestions)
  )
    bad();
  for (const row of v.items) {
    if (!obj(row)) bad();
    closed(row, [
      "kind",
      "registry_number",
      "registry_status",
      "source_ref",
      "method",
      "similarity",
      "edit_distance",
      "similarity_is_probability",
      "identity_accepted",
      "numeric_guard_agreement",
      "registry_name_at_field_limit",
    ]);
    if (
      !["exact_candidate", "close_suggestion"].includes(String(row.kind)) ||
      (kind === "exact" && row.kind !== "exact_candidate") ||
      (kind === "close" && row.kind !== "close_suggestion") ||
      typeof row.registry_number !== "string" ||
      !/^[A-Za-z0-9]{1,12}$/.test(row.registry_number) ||
      !["A", "I"].includes(String(row.registry_status)) ||
      !obj(row.source_ref)
    )
      bad();
    closed(row.source_ref, ["member", "row"]);
    const member = m.source.registry_members[String(row.source_ref.member)];
    if (
      !member ||
      !integer(row.source_ref.row) ||
      row.source_ref.row < 1 ||
      row.source_ref.row > member.rows
    )
      bad();
    if (
      ![
        "exact_normalized_name",
        "bounded_core_levenshtein",
        "same_core_suffix_variant",
        "token_order_only",
      ].includes(String(row.method)) ||
      typeof row.similarity !== "number" ||
      !Number.isFinite(row.similarity) ||
      row.similarity < 0 ||
      row.similarity > 1 ||
      row.similarity_is_probability !== false ||
      row.identity_accepted !== false ||
      row.numeric_guard_agreement !== true ||
      typeof row.registry_name_at_field_limit !== "boolean"
    )
      bad();
    if (row.method === "bounded_core_levenshtein") {
      if (
        ![1, 2].includes(Number(row.edit_distance)) ||
        row.edit_distance === null ||
        row.similarity < 0.875
      )
        bad();
    } else if (row.edit_distance !== null || row.similarity !== 1) bad();
  }
  return v as unknown as AlternativesPage;
}
export async function closeNamesJSON(
  path: string,
  release: string,
  id: string | null,
  signal?: AbortSignal,
): Promise<unknown> {
  const [route, query = ""] = path.split("?"),
    q = new URLSearchParams(query);
  q.set("release_id", release);
  if (id) q.set("close_names_id", id);
  const response = await fetch("/api/research/close-names" + route + "?" + q, {
    signal: patient(signal),
    headers: { Accept: "application/json" },
  });
  if (!response.ok)
    throw new APIError(
      response.status,
      response.status === 404
        ? "We didn't check similar names for this name."
        : response.status === 409
          ? "The data changed. Reload the page."
          : "The similar-name list isn't available. The rest of the page still works.",
    );
  try {
    return await response.json();
  } catch {
    return bad();
  }
}
export async function loadAllAlternatives(
  m: CloseManifest,
  group: string,
  kind: AlternativeKind,
  signal?: AbortSignal,
) {
  const pages: AlternativesPage[] = [],
    items: LexicalAlternative[] = [],
    seen = new Set<string>();
  let summary: CloseGroup | null = null;
  for (let current = 1; ; current++) {
    const page = assertAlternativesPage(
      await closeNamesJSON(
        "/groups/" +
          group +
          "/alternatives?" +
          new URLSearchParams({ kind, page: String(current), page_size: "50" }),
        m.release_id,
        m.close_names_id,
        signal,
      ),
      m,
      group,
      kind,
      current,
      50,
    );
    if (summary && JSON.stringify(summary) !== JSON.stringify(page.group))
      bad();
    summary ??= page.group;
    pages.push(page);
    for (const row of page.items) {
      const key = JSON.stringify([
        row.kind,
        row.registry_number,
        row.source_ref.member,
        row.source_ref.row,
        row.method,
      ]);
      if (seen.has(key)) bad();
      seen.add(key);
      items.push(row);
    }
    if (!page.pagination.has_more) break;
  }
  return { manifest: m, group: summary, kind, pages, items };
}
