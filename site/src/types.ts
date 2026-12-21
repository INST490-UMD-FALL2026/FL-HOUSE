export type County = "duval" | "leon";
export type Counts = {
  all_parcels: number;
  housing_parcels: number;
  housing_units_known_sum: number;
  housing_units_missing_parcels: number;
  housing_units_zero_parcels: number;
  nonhousing_parcels: number;
  unknown_membership_parcels: number;
};
export type TractContext = {
  tract_geoid: string;
  county: County;
  share30_pct: number | null;
  share50_pct: number | null;
  b25070_denominator: number | null;
  rank_grapi: number | null;
  rank_share30: number | null;
  index_two_part: number | null;
  flag_cv_share30: boolean;
  flag_cv_grapi: boolean;
  flag_student25: boolean;
  flag_low_renter_units: boolean;
  median_grapi: number | null;
  [key: string]: unknown;
};
export type Tract = {
  tract_geoid: string;
  county: County;
  context: TractContext;
  counts: Counts;
  owner_types: Record<string, number>;
  rental_statuses: Record<string, number>;
  public_group_count: number;
  use_code_counts: Record<string, number>;
  tier_counts: Record<string, number>;
  historical_uncertainty?: unknown;
};
export type Row = Tract &
  TractContext & { business_pct: number | null; unknown_pct: number | null };
export type Share = {
  estimate_pct: number | null;
  numerator: number;
  se_pp: number | null;
  moe90_pp: number | null;
  method: string | null;
  availability: string;
  reason?: string | null;
};
export type Uncertainty = {
  tracts: Record<
    string,
    { denominator: number; share30: Share; share50: Share }
  >;
  method: Record<string, unknown>;
  sources: unknown[];
  frozen_workspace_sha256: string;
};
export type GeoFeature = {
  type: "Feature";
  geometry: unknown;
  properties: {
    geoid: string;
    name: string;
    cx: number;
    cy: number;
    [key: string]: unknown;
  };
};
export type Bootstrap = {
  schema_version: string;
  release_id: string;
  meta: {
    build_id: string;
    workspace_sha256: string;
    source_snapshots: unknown[];
    [key: string]: unknown;
  };
  counties: Array<{
    county: County;
    counts: Counts;
    owner_types: Record<string, number>;
    rental_statuses: Record<string, number>;
  }>;
  tracts: Tract[];
  geo: { type: "FeatureCollection"; features: GeoFeature[] };
  coverage: {
    counts: Counts;
    mapped_housing_parcels: number;
    public_group_count: number;
    [key: string]: unknown;
  };
  uncertainty: Uncertainty;
};
export type Group = {
  id: string;
  name: string;
  owner_type: string;
  counts: Counts;
  counties: Partial<Record<County, Counts>>;
  scoped_counts: Counts;
  scopeCount: number;
  unmapped_housing_parcels: number;
  registry_statuses: Record<string, number>;
  [key: string]: unknown;
};
export type Owners = {
  release_id: string;
  scope: Record<string, unknown>;
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  items: Group[];
  matrix: {
    columns: Array<{ tract_geoid: string; label: string; counts: Counts }>;
    cells: Array<{ group_id: string; tract_geoid: string; counts: Counts }>;
    total_tracts: number;
    displayed_tracts: number;
    omitted_counts: Counts;
    unmapped_counts: Counts;
  };
};
export type OwnerDetail = {
  release_id: string;
  scope: Record<string, unknown>;
  group: Group;
  scoped_counts: Counts;
  holdings: Array<{
    group_id: string;
    county: County;
    tract_geoid: string | null;
    counts: Counts;
  }>;
  relationships: Array<{
    candidate: {
      name: string | null;
      registry_number: string;
      status: string;
      [key: string]: unknown;
    };
    parcel_count: number;
    method: string;
    rules_version: string;
    [key: string]: unknown;
  }>;
  relationship_scope: string;
};
export type Selection = {
  county: County;
  tract: string | null;
  group: string | null;
  pins: string[];
  metric: "share30_pct" | "share50_pct" | "business_pct";
  mapLayer?: "measure" | "index" | "name_distribution";
  nameCohort?: "all_public_organizations" | "business_only";
  q: string;
  category: "business" | "all" | "government" | "other_organization";
  local: boolean;
  useCode: string;
  minParcels: string;
  maxParcels: string;
  minUnits: string;
  maxUnits: string;
  sort: "parcels" | "units" | "name";
  page: number;
  excludeStudents: boolean;
  explanation: "forms" | "space";
  holdingsView?: "snapshot" | "transfers" | "profiles" | "parcels";
  derivationView?: "closed" | "open";
  derivationScenario?:
    "strict_evidence_only" | "conditional_unchanged_parcel_assumption";
  derivationScope?: "all_uses" | "retained_current_housing";
  derivationCohort?: string;
  derivationPeriod?: string;
  snapshotPopulation?: "public" | "all_counts";
  populationHousing?: "baseline_six_codes" | "expanded_eight_codes";
  populationMetric?: "parcels" | "known_units";
  populationRanking?:
    | "all_rankable_recorded_names"
    | "without_unknown_owner_type"
    | "reviewed_public_group_subset";
  populationThreshold?: string;
  ownershipDenominator?: "all" | "classified";
  parcelPeriod?: "" | "2012-2019" | "2020-2022" | "2023-2026 partial";
  parcelTransferCohort?: "all_recorded" | "county_deed_candidates";
  parcelBbox?: string;
  parcelScope?: "county" | "group";
  parcelTier?: string;
  parcelMatch?: string;
  parcelLookup?: string;
  transferScope?: "all_uses" | "retained_current_housing";
  transferCohort?: string;
  transferDenominator?: "all" | "classified";
  transferMetric?: "composition" | "volume";
};
