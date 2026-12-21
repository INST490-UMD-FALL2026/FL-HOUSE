import type { Counts, County } from "../types.ts";
import { APIError, patient } from "./api.ts";

export type ResearchEnvelope = {
  schema_version: "research-api-v1";
  release_id: string;
  research_id: string;
};
export type ResearchManifest = ResearchEnvelope & {
  sales_status: Record<County, string>;
  counts: Record<string, unknown>;
  limits: string[];
};
export type Pagination = {
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
  has_more: boolean;
};
export type Rank = {
  ordinal: number;
  tie_first: number;
  tie_last: number;
  value: number;
  eligible_groups: number;
};
export type GraphSummary = {
  seed_registry_number: string | null;
  status: string;
  seed_identity: string;
  total_nodes: number;
  total_edges: number;
  total_paths: number;
  maximum_depth: 2;
  source_as_of: string;
};
export type Profile = {
  profile_id: string;
  county: County;
  group_id: string;
  recorded_name: string;
  owner_type: string;
  county_counts: Counts;
  parcel_rank: Rank;
  known_unit_rank: Rank;
  own_known_unit_count_incomplete: boolean;
  known_unit_comparison_incomplete: boolean;
  graph: GraphSummary;
};
export type ProfileList = ResearchEnvelope & {
  county: County;
  population: string;
  county_summary: Record<string, unknown>;
  items: Profile[];
  limits: string[];
};
export type ResearchNode = {
  id: string;
  name: string | null;
  registry_number: string;
  source_as_of: string;
  status_at_source: string;
  min_depth: number | null;
};
export type ResearchEdge = {
  id: string;
  left: string;
  right: string;
  mechanisms: string[];
  address_active_companies: number[];
  address_rule_maximum: 10 | null;
  filed_roles_differ: boolean;
  total_evidence: number;
  interpretation: string;
  min_depth: number;
};
export type GraphPage = ResearchEnvelope & {
  profile_id: string;
  summary: GraphSummary;
  pagination: Pagination;
  nodes: ResearchNode[];
  edges: ResearchEdge[];
  limits: string[];
};
export type PathPage = ResearchEnvelope & {
  profile_id: string;
  summary: GraphSummary;
  pagination: Pagination;
  items: { id: string; nodes: string[]; edge_ids: string[]; depth: 1 | 2 }[];
  limits: string[];
};
export type EdgeDetail = ResearchEnvelope & {
  edge: ResearchEdge;
  pagination: Pagination;
  items: Record<string, unknown>[];
  limits: string[];
};
export type ProfileDetail = ResearchEnvelope & {
  profile: Record<string, unknown> & {
    recorded_name: string;
    county_counts: Counts;
    provenance: Record<string, unknown>;
    limits: string[];
  };
  graph: GraphSummary;
  stops: unknown[];
  limits: string[];
};
export const categories = [
  "individual",
  "business",
  "trust_estate",
  "government",
  "other_organization",
  "mixed",
  "unknown",
] as const;
export type Category = (typeof categories)[number];
export type SalesCell = {
  scope: string;
  cohort: string;
  period: string;
  categories: Record<Category, number>;
  all: number;
  without_unknown: number;
  single_known: number;
  unknown: number;
  mixed: number;
};
export type SalesData = ResearchEnvelope & {
  county: County;
  status: string;
  reason?: string;
  buyer_status?: string;
  grouping?: string;
  party_grain?: string;
  cohort_definitions?: Record<string, string>;
  cohort_coverage?: Record<
    string,
    {
      available_periods: string[];
      historical_extrapolation_allowed?: boolean;
      retained_sdf_sale_month_start?: string;
      retained_sdf_sale_month_end?: string;
    }
  >;
  qualification_policy?: unknown;
  scope_definitions?: Record<string, string>;
  cohorts?: SalesCell[];
  limits?: string[];
  maximum_observed_sale_date?: string;
  partial_2026_dated_groups?: number;
  source_observations?: unknown;
  source_rows?: Record<string, number>;
  event_accounting?: Record<string, number>;
  protection_scope?: unknown;
};
export const periodOrder = ["2012-2019", "2020-2022", "2023-2026 partial"];
export const categoryLabels: Record<Category, string> = {
  individual: "Individual-pattern field",
  business: "Business-pattern field",
  trust_estate: "Trust / estate-pattern field",
  government: "Government-pattern field",
  other_organization: "Other organization-pattern field",
  mixed: "Mixed party categories",
  unknown: "Unknown / unclassified",
};

export async function researchJSON<T extends ResearchEnvelope>(
  path: string,
  release: string,
  research: string | null,
  signal?: AbortSignal,
): Promise<T> {
  const url = new URL("/api/research" + path, window.location.origin);
  url.searchParams.set("release_id", release);
  if (research) url.searchParams.set("research_id", research);
  const response = await fetch(url, {
    signal: patient(signal),
    headers: { Accept: "application/json" },
  });
  if (!response.ok)
    throw new APIError(
      response.status,
      response.status === 409
        ? "The data changed. Reload the page."
        : response.status === 404
          ? "There's no company-filing profile for this selection."
          : "The company-filing profiles didn't load. Try again.",
    );
  const value = (await response.json()) as T;
  if (
    value.schema_version !== "research-api-v1" ||
    value.release_id !== release ||
    !value.research_id ||
    (research && value.research_id !== research)
  )
    throw new APIError(
      409,
      "The data changed. Reload the page.",
    );
  return value;
}

export function salesComparison(
  cells: SalesCell[],
  scope: string,
  cohort: string,
  withoutUnknown = false,
) {
  return periodOrder.map((period) => {
    const found = cells.filter(
      (c) => c.scope === scope && c.cohort === cohort && c.period === period,
    );
    if (found.length > 1) throw new Error("Duplicate period evidence");
    const row = found[0];
    if (!row)
      return { period, row: null, denominator: null, businessShare: null };
    if (
      categories.some(
        (k) =>
          !Number.isSafeInteger(row.categories[k]) || row.categories[k] < 0,
      ) ||
      categories.reduce((n, k) => n + row.categories[k], 0) !== row.all ||
      row.unknown !== row.categories.unknown ||
      row.mixed !== row.categories.mixed ||
      row.without_unknown !== row.all - row.unknown ||
      row.single_known !== row.without_unknown - row.mixed
    )
      throw new Error("Recorded categories do not reconcile");
    const denominator = withoutUnknown ? row.without_unknown : row.all;
    return {
      period,
      row,
      denominator,
      businessShare:
        denominator > 0 ? (100 * row.categories.business) / denominator : null,
    };
  });
}

export function mechanismLabel(value: string) {
  return value === "shared_principal_filed_address"
    ? "Shared principal address"
    : value === "shared_filed_officer_observation"
      ? "Shared filed officer observation"
      : value.replaceAll("_", " ");
}

export function featuredProfile<T extends { group_id: string; graph: { total_paths: number } }>(
  items: T[],
  selectedGroup: string | null,
): T | null {
  if (selectedGroup) return null;
  return items.find((p) => p.graph.total_paths > 0) ?? null;
}
