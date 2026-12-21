import type { ConcentrationManifest, NameDistribution } from "./concentration.ts";

export function distributionTableRows(
  m: ConcentrationManifest,
  rows: NameDistribution[],
) {
  return rows.map((r) => ({
    release_id: m.release_id,
    concentration_id: m.concentration_id,
    method_version: m.method_version,
    kernel_sha256: m.kernel_sha256,
    api_sha256: m.api_sha256,
    ...m.source_hashes,
    county: r.county,
    tract_geoid: r.tract_geoid,
    cohort: r.cohort,
    status: r.status,
    score_0_10000: r.public_name_hhi_10000,
    displayed_name_parcels: r.public_n,
    all_housing_parcels: r.all_housing_n,
    outside_displayed_name_cohort: r.outside_displayed_n,
    coverage_pct: r.public_coverage_pct,
    public_group_count: r.public_group_count,
    largest_name_parcels: r.largest_name_parcels,
    largest_share_public_pct: r.largest_name_share_public_pct,
    largest_share_all_housing_pct: r.largest_name_share_all_housing_pct,
    all_largest_tie_ids: r.largest_group_ids.join("|"),
    allocation_lower_hhi: r.wider_universe_allocation_bounds.lower_hhi_10000,
    allocation_upper_hhi: r.wider_universe_allocation_bounds.upper_hhi_10000,
    allocation_interpretation:
      "The lowest and highest the measure could be, depending on how the parcels whose names we don't show are split up. These are arithmetic limits, not a margin of error, and they don't show who controls anything.",
  }));
}
