import { APIError, patient } from "./api.ts";
import type { County } from "../types.ts";
export type AssociationScope = County | "both_counties";
export const countFields = [
  "parcels",
  "known_units",
  "missing_unit_parcels",
  "zero_unit_parcels",
] as const;
export type FootprintCounts = Record<(typeof countFields)[number], number>;
export type ScopedCounts = Record<AssociationScope, FootprintCounts>;
export type AssociationEnvelope = {
  schema_version: "association-api-v1";
  release_id: string;
  association_id: string;
  research_id: string;
  parcel_release_id: string;
  current_main_source_hashes: Record<string, string>;
  artifact_source: {
    input_sha256: Record<string, string>;
    main_release_id: string;
    parcel_release_id: string;
    research_id: string;
    scope: string;
  };
  compatibility: {
    mode: "exact_source_C" | "C_public_frame_compatible_D2";
    association_rebuilt_for_current_main: false;
    interpretation: string;
    public_wire_sections_sha256: Record<string, string>;
    profile_frame_sha256: string;
    graph_sha256: string;
    paths_sha256: string;
    public_parcel_database_sha256: string;
  };
};
export type AssociationManifest = AssociationEnvelope & {
  artifact_schema_version: "bounded-filing-association-footprints-v1";
  interpretation: string;
  rules: {
    source_as_of: "2026-07-10";
    maximum_depth: 2;
    address_maximum_active_companies: 10;
    [key: string]: unknown;
  };
  limits: string[];
  accounting: {
    source_profile_count: number;
    source_paths: number;
    [key: string]: unknown;
  };
  overlap_summary: {
    footprints_are_not_additive: true;
    nonzero_overlap_pair_count: number;
    pairwise_pair_count: number;
    [key: string]: unknown;
  };
  maximum_page_size: 50;
  supported_counties: County[];
};
export type PathCounts = { source: number; accepted: number; excluded: number };
export type OverlapSummary = {
  pair_count: number;
  nonzero_overlap_pair_count: number;
  footprints_are_not_additive: true;
};
export type AssociationSummary = {
  profile_id: string;
  seed_recorded_name: string;
  seed_group_id: string;
  seed_registry_number: string | null;
  unambiguous_active_seed_mapping: boolean;
  source_graph_status:
    | "active_seed_with_paths"
    | "active_seed_no_eligible_paths"
    | "inactive_or_unavailable_seed"
    | "no_unambiguous_registry_seed";
  verified_operation: false;
  baseline_counts: ScopedCounts;
  footprint_counts: ScopedCounts;
  additional_counts: ScopedCounts;
  path_counts: PathCounts;
  overlap_summary: OverlapSummary;
};
export type AssociationProfile = AssociationSummary & {
  seed_profile_county: County;
  status: "unvalidated_filing_association_footprint";
  raw_group_membership_counts: ScopedCounts;
  within_footprint_duplicate_membership_excess: ScopedCounts;
  included_public_groups: {
    group_id: string;
    approved_recorded_name: string;
  }[];
  reached_company_nodes: string[];
  unresolved_reached_nodes: string[];
  reached_node_mappings: Record<
    string,
    {
      status: "unresolved" | "unambiguous_candidate_mapping";
      group_id: string | null;
      approved_label: string | null;
      reasons: string[];
      identity_verified: false;
    }
  >;
  source_stops: {
    reason: string;
    at?: string | null;
    peer?: string | null;
    slot?: number | null;
    active_companies?: number | null;
    agent_address_active_companies?: number | null;
    maildrop?: boolean | null;
  }[];
  baseline_scope: string;
  expansion_scope: string;
  limits: string[];
};
export type AssociationProfileResponse = AssociationEnvelope & {
  profile: AssociationProfile;
};
export type Pagination = {
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
  has_more: boolean;
};
export type DecisionPath = {
  id: string;
  nodes: string[];
  edge_ids: string[];
  depth: 1 | 2;
  accepted_for_footprint: boolean;
  reasons: string[];
};
export type AssociationPathPage = AssociationEnvelope & {
  profile_id: string;
  path_counts: PathCounts;
  pagination: Pagination;
  items: DecisionPath[];
};
export type AssociationOverlapPage = AssociationEnvelope & {
  profile_id: string | null;
  footprints_are_not_additive: true;
  pagination: Pagination;
  items: {
    left_profile_id: string;
    right_profile_id: string;
    intersection_counts: ScopedCounts;
  }[];
};
export type AssociationReference =
  | {
      kind: "edge";
      id: string;
      eligible: boolean;
      reasons: string[];
      evidence_id_count: number;
    }
  | {
      kind: "evidence";
      id: string;
      eligible: boolean;
      reasons: string[];
      warnings: string[];
      edge_ids: string[];
    };
export type AssociationReferencePage = AssociationEnvelope & {
  profile_id: string;
  kind: "edges" | "evidence";
  selected_profile_edge_count: number;
  selected_profile_evidence_count: number;
  artifact_wide_evidence_decision_counts: {
    eligible: number;
    excluded: number;
    total: number;
  };
  pagination: Pagination;
  items: AssociationReference[];
  resolution: string;
};
export type AssociationCounty = AssociationEnvelope & {
  county: County;
  count: number;
  items: AssociationSummary[];
  limits: string[];
};
const digest = /^[a-f0-9]{64}$/,
  pid = /^(duval|leon):name_[a-f0-9]{24}$/,
  gid = /^name_[a-f0-9]{24}$/;
function check(test: unknown): asserts test {
  if (!test)
    throw Error(
      "The company-filing data didn't match what was asked for. Reload the page.",
    );
}
function integer(n: unknown) {
  return typeof n === "number" && Number.isSafeInteger(n) && n >= 0;
}
function stable(v: unknown): string {
  return JSON.stringify(v, (_k, x) =>
    x && typeof x === "object" && !Array.isArray(x)
      ? Object.fromEntries(
          Object.entries(x).sort(([a], [b]) => a.localeCompare(b)),
        )
      : x,
  );
}
export function associationIdentity(v: AssociationEnvelope) {
  const {
    schema_version,
    release_id,
    association_id,
    research_id,
    parcel_release_id,
    current_main_source_hashes,
    artifact_source,
    compatibility,
  } = v;
  return {
    schema_version,
    release_id,
    association_id,
    research_id,
    parcel_release_id,
    current_main_source_hashes,
    artifact_source,
    compatibility,
  };
}
export function assertAssociationEnvelope<T extends AssociationEnvelope>(
  v: T,
  release: string,
  research: string,
  manifest?: AssociationManifest,
): T {
  check(
    v?.schema_version === "association-api-v1" &&
      v.release_id === release &&
      v.research_id === research,
  );
  for (const id of [
    v.release_id,
    v.research_id,
    v.parcel_release_id,
    v.association_id,
    v.artifact_source?.main_release_id,
    v.artifact_source?.research_id,
    v.artifact_source?.parcel_release_id,
  ])
    check(typeof id === "string" && digest.test(id));
  check(
    v.compatibility?.association_rebuilt_for_current_main === false &&
      ["exact_source_C", "C_public_frame_compatible_D2"].includes(
        v.compatibility.mode,
      ),
  );
  if (v.compatibility.mode === "exact_source_C")
    check(v.release_id === v.artifact_source.main_release_id);
  else check(v.release_id !== v.artifact_source.main_release_id);
  for (const [obj, keys] of [
    [
      v.artifact_source.input_sha256,
      [
        "graph",
        "parcel_manifest",
        "paths",
        "profiles",
        "public_C",
        "public_parcel_database",
        "research_manifest",
      ],
    ],
    [
      v.current_main_source_hashes,
      ["investigation", "uncertainty", "workspace"],
    ],
    [
      v.compatibility.public_wire_sections_sha256,
      [
        "groups",
        "holdings",
        "group_cells",
        "registry_candidates",
        "relationships",
      ],
    ],
  ] as const)
    for (const key of keys) check(digest.test(obj?.[key] || ""));
  if (manifest)
    check(
      stable(associationIdentity(v)) === stable(associationIdentity(manifest)),
    );
  return v;
}
export function assertAssociationManifest(
  v: AssociationManifest,
  release: string,
  research: string,
) {
  assertAssociationEnvelope(v, release, research);
  check(
    v.artifact_schema_version === "bounded-filing-association-footprints-v1" &&
      v.maximum_page_size === 50 &&
      v.accounting?.source_profile_count === 50 &&
      v.rules?.maximum_depth === 2 &&
      v.rules.source_as_of === "2026-07-10" &&
      v.rules.address_maximum_active_companies === 10 &&
      v.overlap_summary?.footprints_are_not_additive === true &&
      Array.isArray(v.limits),
  );
  return v;
}
export function assertScopedCounts(value: ScopedCounts) {
  for (const scope of ["duval", "leon", "both_counties"] as const) {
    const c = value?.[scope];
    check(
      c &&
        countFields.every((f) => integer(c[f])) &&
        c.missing_unit_parcels + c.zero_unit_parcels <= c.parcels,
    );
  }
  for (const f of countFields)
    check(value.both_counties[f] === value.duval[f] + value.leon[f]);
  return value;
}
function assertSummary(p: AssociationSummary) {
  check(
    pid.test(p?.profile_id || "") &&
      gid.test(p.seed_group_id) &&
      p.profile_id.endsWith(":" + p.seed_group_id) &&
      typeof p.seed_recorded_name === "string" &&
      p.verified_operation === false,
  );
  for (const c of [p.baseline_counts, p.footprint_counts, p.additional_counts])
    assertScopedCounts(c);
  for (const scope of ["duval", "leon", "both_counties"] as const)
    for (const f of countFields)
      check(
        p.footprint_counts[scope][f] - p.baseline_counts[scope][f] ===
          p.additional_counts[scope][f],
      );
  check(
    [
      "active_seed_with_paths",
      "active_seed_no_eligible_paths",
      "inactive_or_unavailable_seed",
      "no_unambiguous_registry_seed",
    ].includes(p.source_graph_status),
  );
  check(
    p.overlap_summary.pair_count === 49 &&
      integer(p.overlap_summary.nonzero_overlap_pair_count) &&
      p.overlap_summary.nonzero_overlap_pair_count <= 49,
  );
  check(
    p.path_counts &&
      integer(p.path_counts.source) &&
      integer(p.path_counts.accepted) &&
      integer(p.path_counts.excluded) &&
      p.path_counts.source ===
        p.path_counts.accepted + p.path_counts.excluded &&
      p.overlap_summary?.footprints_are_not_additive === true,
  );
  return p;
}
export function assertAssociationProfile(
  v: AssociationProfileResponse,
  m: AssociationManifest,
  profileId: string,
  groupId: string,
  name: string,
) {
  assertAssociationEnvelope(v, m.release_id, m.research_id, m);
  const p = assertSummary(v.profile) as AssociationProfile;
  check(
    p.profile_id === profileId &&
      p.seed_group_id === groupId &&
      p.seed_recorded_name === name &&
      p.seed_profile_county === profileId.split(":")[0] &&
      p.status === "unvalidated_filing_association_footprint",
  );
  assertScopedCounts(p.raw_group_membership_counts);
  assertScopedCounts(p.within_footprint_duplicate_membership_excess);
  for (const scope of ["duval", "leon", "both_counties"] as const)
    for (const f of countFields)
      check(
        p.raw_group_membership_counts[scope][f] -
          p.footprint_counts[scope][f] ===
          p.within_footprint_duplicate_membership_excess[scope][f],
      );
  check(
    Array.isArray(p.included_public_groups) &&
      p.included_public_groups.some(
        (g) => g.group_id === groupId && g.approved_recorded_name === name,
      ) &&
      new Set(p.included_public_groups.map((g) => g.group_id)).size ===
        p.included_public_groups.length &&
      Array.isArray(p.source_stops) &&
      Array.isArray(p.unresolved_reached_nodes),
  );
  check(
    p.included_public_groups.every(
      (g) =>
        gid.test(g.group_id) &&
        typeof g.approved_recorded_name === "string" &&
        g.approved_recorded_name.length > 0,
    ),
  );
  check(
    Object.values(p.reached_node_mappings).every(
      (n) => n.identity_verified === false,
    ),
  );
  return v;
}
export function assertAssociationPage<
  T extends AssociationEnvelope & {
    pagination: Pagination;
    items: unknown[];
    profile_id?: string | null;
  },
>(v: T, m: AssociationManifest, profileId: string, page: number, size: number) {
  assertAssociationEnvelope(v, m.release_id, m.research_id, m);
  const p = v.pagination;
  check(
    v.profile_id === profileId &&
      p &&
      p.page === page &&
      p.page_size === size &&
      integer(p.total) &&
      p.total_pages === Math.ceil(p.total / size) &&
      p.has_more === page * size < p.total &&
      Array.isArray(v.items) &&
      v.items.length ===
        Math.min(size, Math.max(0, p.total - (page - 1) * size)),
  );
  return v;
}
export function assertAssociationPaths(
  v: AssociationPathPage,
  m: AssociationManifest,
  id: string,
  page: number,
  size: number,
) {
  assertAssociationPage(v, m, id, page, size);
  check(v.path_counts.source === v.pagination.total);
  for (const p of v.items)
    check(
      /^rp_[a-f0-9]{64}$/.test(p.id) &&
        [1, 2].includes(p.depth) &&
        p.edge_ids.length === p.depth &&
        p.nodes.length === p.depth + 1 &&
        typeof p.accepted_for_footprint === "boolean" &&
        Array.isArray(p.reasons) &&
        p.edge_ids.every((e) => /^re_[a-f0-9]{64}$/.test(e)) &&
        p.nodes.every((n) => /^[A-Za-z0-9]{1,12}$/.test(n)),
    );
  return v;
}
export function assertAssociationOverlaps(
  v: AssociationOverlapPage,
  m: AssociationManifest,
  id: string,
  page: number,
  size: number,
) {
  assertAssociationPage(v, m, id, page, size);
  check(v.footprints_are_not_additive === true);
  for (const pair of v.items) {
    check(
      (pair.left_profile_id === id || pair.right_profile_id === id) &&
        pid.test(pair.left_profile_id) &&
        pid.test(pair.right_profile_id),
    );
    assertScopedCounts(pair.intersection_counts);
  }
  return v;
}
export function assertAssociationReferences(
  v: AssociationReferencePage,
  m: AssociationManifest,
  id: string,
  page: number,
  size: number,
  kind: "edges" | "evidence",
) {
  assertAssociationPage(v, m, id, page, size);
  check(
    v.kind === kind &&
      v.pagination.total ===
        (kind === "edges"
          ? v.selected_profile_edge_count
          : v.selected_profile_evidence_count),
  );
  for (const r of v.items)
    check(
      r.kind === (kind === "edges" ? "edge" : "evidence") &&
        typeof r.eligible === "boolean" &&
        Array.isArray(r.reasons) &&
        (r.kind === "edge" ? /^re_[a-f0-9]{64}$/ : /^rs_[a-f0-9]{64}$/).test(
          r.id,
        ) &&
        (r.kind !== "evidence" ||
          r.edge_ids.every((e) => /^re_[a-f0-9]{64}$/.test(e))),
    );
  return v;
}
export function assertAssociationCounty(
  v: AssociationCounty,
  m: AssociationManifest,
  county: County,
) {
  assertAssociationEnvelope(v, m.release_id, m.research_id, m);
  check(v.county === county && v.count === v.items.length && v.count === 25);
  for (const p of v.items) {
    assertSummary(p);
    check(p.profile_id.startsWith(county + ":"));
  }
  return v;
}
export function associationQueryScope(m: AssociationManifest) {
  return [
    m.release_id,
    m.association_id,
    m.research_id,
    m.parcel_release_id,
  ] as const;
}
export function associationParams(
  m: AssociationManifest,
  page?: number,
  size = 10,
) {
  const q = new URLSearchParams({
    release_id: m.release_id,
    association_id: m.association_id,
    research_id: m.research_id,
    parcel_release_id: m.parcel_release_id,
  });
  if (page !== undefined) {
    q.set("page", String(page));
    q.set("page_size", String(size));
  }
  return q;
}
export async function associationJSON<T>(
  path: string,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch("/api/research/associations" + path, {
    signal: patient(signal),
    headers: { Accept: "application/json" },
  });
  if (!response.ok)
    throw new APIError(
      response.status,
      response.status === 409
        ? "The data changed. Reload the page."
        : response.status === 404
          ? "We didn't run this comparison for this name."
          : "This comparison isn't available. The profile above still works.",
    );
  return response.json() as Promise<T>;
}
export function footprintComparison(
  p: AssociationProfile,
  scope: AssociationScope,
) {
  return {
    scope,
    baseline: p.baseline_counts[scope],
    footprint: p.footprint_counts[scope],
    additional: p.additional_counts[scope],
    expanded: p.additional_counts[scope].parcels > 0,
    expanded_any_county: p.additional_counts.both_counties.parcels > 0,
  };
}
export function footprintExport(
  m: AssociationManifest,
  response: AssociationProfileResponse,
  scope: AssociationScope,
) {
  return {
    schema: "flhouse-association-comparison-v1",
    exported_at: new Date().toISOString(),
    identity: associationIdentity(m),
    source_date: m.rules.source_as_of,
    selected_count_scope: scope,
    comparison: footprintComparison(response.profile, scope),
    profile: response.profile,
    rules: m.rules,
    limits: m.limits,
    scope_note:
      "Company-filing profiles built by rule from the registry. They cover the whole county and the six housing types, and ignore the tract, type and size filters. This summary leaves out the full pages of chains, shared parcels and filing rows. Profiles share parcels, so adding them up doesn't give what anyone owns.",
  };
}
export const reasonText = (code: string) =>
  ({
    no_active_registry_seed_observation:
      "No active company in the registry copy we used has this exact name.",
    no_eligible_edges_under_declared_rules_and_snapshot:
      "No filing shares an officer or address with this one under our rules.",
    "officer_name_at_field_limit; identity_not_verified":
      "The officer's name fills the whole field in the registry file, so it may be cut off.",
    officer_observation_missing_role_or_address_or_supported_type:
      "The filing is missing an officer's role or address, so we couldn't use it.",
    principal_address_candidate_safeguard:
      "Stopped: this address is shared by too many companies to be a useful link (often a registered agent's office).",
    principal_country_conflict: "The filing's country fields disagree with each other.",
    missing_or_ambiguous_public_candidate_mapping:
      "This company doesn't match exactly one organization name on this site.",
    "source_reports_more_than_six_officers; additional_officers_not_supplied":
      "This company has more officers than the registry file lists, so some links may be missing.",

  })[code] || "Stopped by one of our rules.";
