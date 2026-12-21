import { APIError, patient } from "./api.ts";
import type { County } from "../types.ts";
export type HousingScope = "baseline_six_codes" | "expanded_eight_codes";
export type PopulationMetric = "parcels" | "known_units";
export type RankingPopulation =
  | "all_rankable_recorded_names"
  | "without_unknown_owner_type"
  | "reviewed_public_group_subset";
export type PopulationCounts = {
  parcels: number;
  known_units: number;
  missing_units_parcels: number;
  zero_units_parcels: number;
  unmapped_parcels: number;
};
export type RankedName = {
  ordinal_rank: number;
  competition_rank: number;
  tie_first: number;
  tie_last: number;
  owner_type: string;
  public_group_id: string | null;
  recorded_public_name: string | null;
  name_display: string;
  counts: PopulationCounts;
};
export type PopulationRanking = {
  items: RankedName[];
  eligible_recorded_name_groups: number;
  requested_fixed_count: number;
  selected_count: number;
  tie_inclusive_selected_count: number;
  cutoff: number;
  cutoff_tie_first: number;
  cutoff_tie_last: number;
  rank_basis: string;
  unit_limit: string;
  selected_totals: PopulationCounts;
};
export type Threshold = {
  minimum_group_parcels: number;
  recorded_name_groups: number;
  all_grouped_counts: PopulationCounts;
  business_counts: PopulationCounts;
  without_unknown_grouped_counts: PopulationCounts;
  business_parcel_share_all_included_pct: number | null;
  business_parcel_share_without_unknown_type_pct: number | null;
};
export type PopulationSummary = {
  all_included_counts: PopulationCounts;
  rankable_group_totals: PopulationCounts;
  unrankable_grouping_counts: PopulationCounts;
  unrankable_reason_counts: Record<string, number>;
  owner_type_counts: Record<string, PopulationCounts>;
  denominators: Record<string, number | string | null>;
  rankings: Record<
    PopulationMetric,
    Record<RankingPopulation, PopulationRanking>
  >;
  size_bands: Array<{
    minimum_parcels_inclusive: number;
    maximum_parcels_exclusive: number | null;
    recorded_name_groups: number;
    all_grouped_counts: PopulationCounts;
    business_grouped_counts: PopulationCounts;
    unknown_owner_type_grouped_counts: PopulationCounts;
  }>;
  threshold_sensitivity: Threshold[];
  size_meaning: string;
};
type Envelope = {
  schema_version: "population-api-v1";
  release_id: string;
  population_id: string;
  scope_kind: "county_recorded_name_population_not_current_register_filters";
};
export type PopulationManifest = Envelope & {
  source_periods: Record<string, string>;
  scopes: Record<HousingScope, string[]>;
  grouping: string;
  limits: string[];
  rank_populations: RankingPopulation[];
};
export type PopulationCounty = Envelope & {
  county: County;
  housing_scope: HousingScope;
  included_use_codes: string[];
  summary: PopulationSummary;
  source_periods: Record<string, string>;
  additional_residential_code_review: Record<string, { all: PopulationCounts }>;
  limits: string[];
};
export const rankingLabels: Record<RankingPopulation, string> = {
  all_rankable_recorded_names: "All rankable recorded names",
  without_unknown_owner_type: "Exclude unknown owner type",
  reviewed_public_group_subset: "Reviewed public-name subset",
};
export async function populationJSON<T extends Envelope>(
  path: string,
  release: string,
  population: string | null,
  signal?: AbortSignal,
): Promise<T> {
  const q = new URL("/api/research/population" + path, window.location.origin);
  q.searchParams.set("release_id", release);
  if (population) q.searchParams.set("population_id", population);
  const response = await fetch(q, {
    signal: patient(signal),
    headers: { Accept: "application/json" },
  });
  if (!response.ok)
    throw new APIError(
      response.status,
      response.status === 409
        ? "The data changed. Reload the page."
        : "The name counts didn't load. Try again.",
    );
  const value = (await response.json()) as T;
  if (
    value.schema_version !== "population-api-v1" ||
    value.release_id !== release ||
    !/^[a-f0-9]{64}$/.test(value.population_id) ||
    (population && value.population_id !== population) ||
    value.scope_kind !==
      "county_recorded_name_population_not_current_register_filters"
  )
    throw new APIError(
      409,
      "The name counts don't match the rest of the data.",
    );
  return value;
}
export function assertPopulationCounty(
  value: PopulationCounty,
  county: County,
  scope: HousingScope,
) {
  if (value.county !== county || value.housing_scope !== scope)
    throw new Error(
      "Recorded-name population does not match the selected county and housing definition.",
    );
  const s = value.summary;
  if (
    s.rankable_group_totals.parcels + s.unrankable_grouping_counts.parcels !==
    s.all_included_counts.parcels
  )
    throw new Error("Rankable and unrankable parcel counts do not reconcile.");
  for (const metric of ["parcels", "known_units"] as const)
    for (const table of Object.values(s.rankings[metric])) {
      if (
        table.items.length !== table.selected_count ||
        table.selected_count > table.requested_fixed_count ||
        table.items.some(
          (r, i) =>
            r.ordinal_rank !== i + 1 ||
            r.tie_first > r.ordinal_rank ||
            r.tie_last < r.ordinal_rank ||
            (!r.public_group_id && r.recorded_public_name),
        )
      )
        throw new Error(
          "Ranking counts, tie spans or public-name policy do not reconcile.",
        );
    }
  return value;
}
