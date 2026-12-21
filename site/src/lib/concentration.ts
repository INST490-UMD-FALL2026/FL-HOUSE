import { APIError, patient } from "./api.ts";
import type { County } from "../types.ts";
export type NameCohort = "all_public_organizations" | "business_only";
export type SourceHashes = {
  investigation: string;
  uncertainty: string;
  workspace: string;
};
export type ConcentrationEnvelope = {
  schema_version: "recorded-name-concentration-api-v1";
  release_id: string;
  concentration_id: string;
  source_hashes: SourceHashes;
  method_version: "recorded-name-concentration-v1";
};
export type AllocationBounds = {
  status: "undefined_no_housing_parcels" | "available_allocation_bounds";
  lower_sum_squared_counts: number | null;
  upper_sum_squared_counts: number | null;
  denominator: number;
  lower_hhi_10000: number | null;
  upper_hhi_10000: number | null;
};
export type NameDistribution = {
  tract_geoid: string;
  county: County;
  cohort: NameCohort;
  status:
    "no_housing_parcels" | "no_displayed_public_name_groups" | "available";
  all_housing_n: number;
  public_n: number;
  outside_displayed_n: number;
  public_group_count: number;
  public_coverage_pct: number | null;
  public_sum_squared_counts: number;
  public_hhi_denominator: number;
  public_name_hhi_10000: number | null;
  largest_name_parcels: number;
  largest_name_share_public_pct: number | null;
  largest_name_share_all_housing_pct: number | null;
  largest_group_ids: string[];
  largest_tie_count: number;
  wider_universe_allocation_bounds: AllocationBounds;
};
export type NameCount = {
  group_id: string;
  approved_recorded_name: string;
  owner_type: "business" | "government" | "other_organization";
  parcels: number;
  share_public_pct: number;
  share_all_housing_pct: number;
  tied_for_largest: boolean;
};
export type EvidencePage = {
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
  has_more: boolean;
};
export type ConcentrationManifest = ConcentrationEnvelope & {
  kernel_sha256: string;
  api_sha256: string;
  tract_count: number;
  source_public_group_count: number;
  source_public_cell_count: number;
  source_dates: Array<{ source_id: string; source_as_of_date: string }>;
  county_coverage: Record<
    NameCohort,
    Record<
      County,
      {
        all_housing_n: number;
        mapped_all_housing_n: number;
        unmapped_all_housing_n: number;
        public_n: number;
        mapped_public_n: number;
        unmapped_public_n: number;
        outside_displayed_n: number;
      }
    >
  >;
  method: {
    observation: string;
    housing_scope: string;
    supported_use_codes: string[];
    cohorts: NameCohort[];
    public_hhi: string;
    largest_share: string;
    coverage: string;
    allocation_bounds: string;
    zero_and_missing: string;
    legal_thresholds_applied: false;
  };
  limits: string[];
};
export type ConcentrationTracts = ConcentrationEnvelope & {
  cohort: NameCohort;
  county: County | null;
  pagination: EvidencePage;
  items: NameDistribution[];
};
export type ConcentrationDetail = ConcentrationEnvelope & {
  summary: NameDistribution;
  pagination: EvidencePage;
  groups: NameCount[];
  group_order: string;
};
const HASH = /^[a-f0-9]{64}$/,
  GROUP = /^name_[a-f0-9]{24}$/;
const envelopeKeys = [
  "schema_version",
  "release_id",
  "concentration_id",
  "source_hashes",
  "method_version",
];
const summaryKeys = [
  "tract_geoid",
  "county",
  "cohort",
  "status",
  "all_housing_n",
  "public_n",
  "outside_displayed_n",
  "public_group_count",
  "public_coverage_pct",
  "public_sum_squared_counts",
  "public_hhi_denominator",
  "public_name_hhi_10000",
  "largest_name_parcels",
  "largest_name_share_public_pct",
  "largest_name_share_all_housing_pct",
  "largest_group_ids",
  "largest_tie_count",
  "wider_universe_allocation_bounds",
];
function bad(): never {
  throw new Error(
    "The name counts didn't match what was asked for, so they aren't shown.",
  );
}
function obj(v: unknown): v is Record<string, unknown> {
  return !!v && typeof v === "object" && !Array.isArray(v);
}
function keys(v: Record<string, unknown>, list: string[]) {
  if (
    Object.keys(v).some((k) => !list.includes(k)) ||
    list.some((k) => !(k in v))
  )
    bad();
}
function count(v: unknown): v is number {
  return typeof v === "number" && Number.isSafeInteger(v) && v >= 0;
}
function numeric(v: unknown, max: number, nullable = true) {
  if (v === null && nullable) return;
  if (typeof v !== "number" || !Number.isFinite(v) || v < 0 || v > max) bad();
}
function strings(v: unknown): v is string[] {
  return Array.isArray(v) && v.every((x) => typeof x === "string");
}
function envelope(
  v: unknown,
  release: string,
  manifest?: ConcentrationManifest,
): asserts v is Record<string, unknown> {
  if (
    !obj(v) ||
    v.schema_version !== "recorded-name-concentration-api-v1" ||
    v.method_version !== "recorded-name-concentration-v1" ||
    v.release_id !== release ||
    !HASH.test(String(v.concentration_id)) ||
    !obj(v.source_hashes)
  )
    bad();
  keys(v.source_hashes, ["investigation", "uncertainty", "workspace"]);
  if (
    Object.values(v.source_hashes).some(
      (x) => typeof x !== "string" || !HASH.test(x),
    )
  )
    bad();
  if (
    manifest &&
    (v.concentration_id !== manifest.concentration_id ||
      Object.entries(manifest.source_hashes).some(
        ([k, hash]) => (v.source_hashes as Record<string, unknown>)[k] !== hash,
      ))
  )
    bad();
}
export function assertConcentrationManifest(
  v: unknown,
  release: string,
): ConcentrationManifest {
  envelope(v, release);
  keys(v, [
    ...envelopeKeys,
    "kernel_sha256",
    "api_sha256",
    "tract_count",
    "source_public_group_count",
    "source_public_cell_count",
    "source_dates",
    "county_coverage",
    "method",
    "limits",
  ]);
  if (
    !HASH.test(String(v.kernel_sha256)) ||
    !HASH.test(String(v.api_sha256)) ||
    v.tract_count !== 298 ||
    !count(v.source_public_group_count) ||
    !count(v.source_public_cell_count) ||
    !strings(v.limits) ||
    !Array.isArray(v.source_dates) ||
    !obj(v.method) ||
    !obj(v.county_coverage)
  )
    bad();
  for (const date of v.source_dates) {
    if (!obj(date)) bad();
    keys(date, ["source_id", "source_as_of_date"]);
    if (
      typeof date.source_id !== "string" ||
      typeof date.source_as_of_date !== "string"
    )
      bad();
  }
  keys(v.method, [
    "observation",
    "housing_scope",
    "supported_use_codes",
    "cohorts",
    "public_hhi",
    "largest_share",
    "coverage",
    "allocation_bounds",
    "zero_and_missing",
    "legal_thresholds_applied",
  ]);
  if (
    v.method.legal_thresholds_applied !== false ||
    !strings(v.method.supported_use_codes) ||
    !Array.isArray(v.method.cohorts) ||
    v.method.cohorts.length !== 2 ||
    !v.method.cohorts.includes("all_public_organizations") ||
    !v.method.cohorts.includes("business_only")
  )
    bad();
  keys(v.county_coverage, ["all_public_organizations", "business_only"]);
  for (const cohort of ["all_public_organizations", "business_only"]) {
    const counties = v.county_coverage[cohort];
    if (!obj(counties)) bad();
    keys(counties, ["duval", "leon"]);
    for (const county of ["duval", "leon"]) {
      const c = counties[county];
      if (!obj(c)) bad();
      keys(c, [
        "all_housing_n",
        "mapped_all_housing_n",
        "unmapped_all_housing_n",
        "public_n",
        "mapped_public_n",
        "unmapped_public_n",
        "outside_displayed_n",
      ]);
      if (
        Object.values(c).some((n) => !count(n)) ||
        Number(c.public_n) + Number(c.outside_displayed_n) !==
          c.all_housing_n ||
        Number(c.mapped_all_housing_n) + Number(c.unmapped_all_housing_n) !==
          c.all_housing_n ||
        Number(c.mapped_public_n) + Number(c.unmapped_public_n) !== c.public_n
      )
        bad();
    }
  }
  return v as unknown as ConcentrationManifest;
}
export function assertNameDistribution(
  v: unknown,
  county: County,
  cohort: NameCohort,
): NameDistribution {
  if (!obj(v)) bad();
  keys(v, summaryKeys);
  if (
    v.county !== county ||
    v.cohort !== cohort ||
    typeof v.tract_geoid !== "string" ||
    !/^\d{11}$/.test(v.tract_geoid)
  )
    bad();
  for (const key of [
    "all_housing_n",
    "public_n",
    "outside_displayed_n",
    "public_group_count",
    "public_sum_squared_counts",
    "public_hhi_denominator",
    "largest_name_parcels",
    "largest_tie_count",
  ])
    if (!count(v[key])) bad();
  const n = Number(v.all_housing_n),
    p = Number(v.public_n);
  if (
    p + Number(v.outside_displayed_n) !== n ||
    v.public_hhi_denominator !== p * p ||
    !strings(v.largest_group_ids) ||
    v.largest_group_ids.some((id) => !GROUP.test(id)) ||
    new Set(v.largest_group_ids).size !== v.largest_group_ids.length ||
    v.largest_group_ids.length !== v.largest_tie_count
  )
    bad();
  numeric(v.public_name_hhi_10000, 10000);
  for (const key of [
    "public_coverage_pct",
    "largest_name_share_public_pct",
    "largest_name_share_all_housing_pct",
  ])
    numeric(v[key], 100);
  const status =
    n === 0
      ? "no_housing_parcels"
      : p === 0
        ? "no_displayed_public_name_groups"
        : "available";
  if (v.status !== status) bad();
  if (n === 0 && v.public_coverage_pct !== null) bad();
  if (
    n > 0 &&
    (v.public_coverage_pct === null ||
      Math.abs(Number(v.public_coverage_pct) - (100 * p) / n) > 1e-8)
  )
    bad();
  if (
    !p &&
    (v.public_name_hhi_10000 !== null ||
      v.largest_name_share_public_pct !== null ||
      v.largest_name_share_all_housing_pct !== null ||
      v.public_group_count !== 0 ||
      v.largest_name_parcels !== 0 ||
      v.largest_tie_count !== 0)
  )
    bad();
  if (
    p &&
    (v.public_name_hhi_10000 === null ||
      Number(v.public_group_count) < 1 ||
      Number(v.public_group_count) > p ||
      Number(v.largest_name_parcels) < 1 ||
      Number(v.largest_name_parcels) > p ||
      Number(v.largest_tie_count) < 1)
  )
    bad();
  const squares = Number(v.public_sum_squared_counts),
    largest = Number(v.largest_name_parcels),
    outside = n - p;
  const same = (a: unknown, b: number) =>
    typeof a === "number" && Math.abs(a - b) <= 1e-8;
  if (
    (p === 0 && squares !== 0) ||
    (p > 0 &&
      (squares < p ||
        squares > p * p ||
        !same(v.public_name_hhi_10000, (10000 * squares) / (p * p)) ||
        !same(v.largest_name_share_public_pct, (100 * largest) / p) ||
        !same(v.largest_name_share_all_housing_pct, (100 * largest) / n)))
  )
    bad();
  const bounds = v.wider_universe_allocation_bounds;
  if (!obj(bounds)) bad();
  keys(bounds, [
    "status",
    "lower_sum_squared_counts",
    "upper_sum_squared_counts",
    "denominator",
    "lower_hhi_10000",
    "upper_hhi_10000",
  ]);
  if (
    bounds.denominator !== n * n ||
    bounds.status !==
      (n ? "available_allocation_bounds" : "undefined_no_housing_parcels")
  )
    bad();
  for (const key of ["lower_sum_squared_counts", "upper_sum_squared_counts"])
    if (bounds[key] !== null && !count(bounds[key])) bad();
  numeric(bounds.lower_hhi_10000, 10000);
  numeric(bounds.upper_hhi_10000, 10000);
  if (
    n === 0 &&
    (bounds.lower_sum_squared_counts !== null ||
      bounds.upper_sum_squared_counts !== null ||
      bounds.lower_hhi_10000 !== null ||
      bounds.upper_hhi_10000 !== null)
  )
    bad();
  if (
    n > 0 &&
    (bounds.lower_hhi_10000 === null ||
      bounds.upper_hhi_10000 === null ||
      Number(bounds.lower_hhi_10000) > Number(bounds.upper_hhi_10000))
  )
    bad();
  if (
    n > 0 &&
    (bounds.lower_sum_squared_counts !== squares + outside ||
      bounds.upper_sum_squared_counts !==
        squares + 2 * largest * outside + outside * outside ||
      !same(
        bounds.lower_hhi_10000,
        (10000 * Number(bounds.lower_sum_squared_counts)) / (n * n),
      ) ||
      !same(
        bounds.upper_hhi_10000,
        (10000 * Number(bounds.upper_sum_squared_counts)) / (n * n),
      ))
  )
    bad();
  return v as unknown as NameDistribution;
}
function page(
  v: unknown,
  requested: number,
  size: number,
  length: number,
): asserts v is EvidencePage {
  if (!obj(v)) bad();
  keys(v, ["page", "page_size", "total", "total_pages", "has_more"]);
  if (
    v.page !== requested ||
    v.page_size !== size ||
    !count(v.total) ||
    v.total_pages !== Math.ceil(v.total / size) ||
    v.has_more !== requested < Number(v.total_pages) ||
    length !== Math.min(size, Math.max(0, v.total - (requested - 1) * size))
  )
    bad();
}
export function assertConcentrationTracts(
  v: unknown,
  m: ConcentrationManifest,
  county: County,
  cohort: NameCohort,
  requested = 1,
  size = 50,
): ConcentrationTracts {
  envelope(v, m.release_id, m);
  keys(v, [...envelopeKeys, "cohort", "county", "pagination", "items"]);
  if (v.cohort !== cohort || v.county !== county || !Array.isArray(v.items))
    bad();
  page(v.pagination, requested, size, v.items.length);
  if (v.pagination.total > m.tract_count) bad();
  const rows = v.items.map((row) =>
    assertNameDistribution(row, county, cohort),
  );
  if (new Set(rows.map((r) => r.tract_geoid)).size !== rows.length) bad();
  return v as unknown as ConcentrationTracts;
}
export function assertConcentrationDetail(
  v: unknown,
  m: ConcentrationManifest,
  tract: string,
  county: County,
  cohort: NameCohort,
  requested = 1,
  size = 25,
): ConcentrationDetail {
  envelope(v, m.release_id, m);
  keys(v, [...envelopeKeys, "summary", "pagination", "groups", "group_order"]);
  const summary = assertNameDistribution(v.summary, county, cohort);
  if (
    summary.tract_geoid !== tract ||
    !Array.isArray(v.groups) ||
    typeof v.group_order !== "string"
  )
    bad();
  page(v.pagination, requested, size, v.groups.length);
  if (v.pagination.total !== summary.public_group_count) bad();
  for (const row of v.groups) {
    if (!obj(row)) bad();
    keys(row, [
      "group_id",
      "approved_recorded_name",
      "owner_type",
      "parcels",
      "share_public_pct",
      "share_all_housing_pct",
      "tied_for_largest",
    ]);
    if (
      typeof row.group_id !== "string" ||
      !GROUP.test(row.group_id) ||
      typeof row.approved_recorded_name !== "string" ||
      !row.approved_recorded_name ||
      !["business", "government", "other_organization"].includes(
        String(row.owner_type),
      ) ||
      !count(row.parcels) ||
      row.parcels === 0 ||
      typeof row.tied_for_largest !== "boolean"
    )
      bad();
    numeric(row.share_public_pct, 100, false);
    numeric(row.share_all_housing_pct, 100, false);
    if (
      !Number.isFinite(row.share_public_pct) ||
      Math.abs(
        Number(row.share_public_pct) -
          (100 * Number(row.parcels)) / summary.public_n,
      ) > 1e-8 ||
      Math.abs(
        Number(row.share_all_housing_pct) -
          (100 * Number(row.parcels)) / summary.all_housing_n,
      ) > 1e-8 ||
      row.tied_for_largest !== summary.largest_group_ids.includes(row.group_id)
    )
      bad();
  }
  if (
    new Set(v.groups.map((row) => (row as NameCount).group_id)).size !==
    v.groups.length
  )
    bad();
  return v as unknown as ConcentrationDetail;
}
export async function concentrationJSON(
  path: string,
  release: string,
  id: string | null,
  signal?: AbortSignal,
): Promise<unknown> {
  const [route, query = ""] = path.split("?"),
    q = new URLSearchParams(query);
  q.set("release_id", release);
  if (id) q.set("concentration_id", id);
  const response = await fetch(
    "/api/research/name-concentration" + route + "?" + q,
    { signal: patient(signal), headers: { Accept: "application/json" } },
  );
  if (!response.ok)
    throw new APIError(
      response.status,
      response.status === 409
        ? "The data changed. Reload the page."
        : response.status === 404
          ? "No recorded-name distribution is available for this tract."
          : "The name counts didn't load. Try again.",
    );
  try {
    return await response.json();
  } catch {
    return bad();
  }
}
export async function loadConcentrationCounty(
  m: ConcentrationManifest,
  county: County,
  cohort: NameCohort,
  signal?: AbortSignal,
) {
  const items: NameDistribution[] = [],
    pages: ConcentrationTracts[] = [],
    seen = new Set<string>();
  let total: number | null = null;
  for (let current = 1; ; current++) {
    const value = assertConcentrationTracts(
      await concentrationJSON(
        "/tracts?" +
          new URLSearchParams({
            county,
            cohort,
            page: String(current),
            page_size: "50",
          }),
        m.release_id,
        m.concentration_id,
        signal,
      ),
      m,
      county,
      cohort,
      current,
      50,
    );
    pages.push(value);
    if (total !== null && total !== value.pagination.total) bad();
    total = value.pagination.total;
    for (const row of value.items) {
      if (seen.has(row.tract_geoid)) bad();
      seen.add(row.tract_geoid);
      items.push(row);
    }
    if (!value.pagination.has_more) break;
  }
  if (items.length !== total) bad();
  return { items, pages, manifest: m, county, cohort };
}
export async function loadConcentrationGroups(
  m: ConcentrationManifest,
  tract: string,
  county: County,
  cohort: NameCohort,
  signal?: AbortSignal,
) {
  const groups: NameCount[] = [],
    pages: ConcentrationDetail[] = [],
    seen = new Set<string>();
  let first: ConcentrationDetail | null = null;
  for (let current = 1; ; current++) {
    const value = assertConcentrationDetail(
      await concentrationJSON(
        "/tracts/" +
          tract +
          "?" +
          new URLSearchParams({
            cohort,
            page: String(current),
            page_size: "50",
          }),
        m.release_id,
        m.concentration_id,
        signal,
      ),
      m,
      tract,
      county,
      cohort,
      current,
      50,
    );
    if (
      first &&
      JSON.stringify(value.summary) !== JSON.stringify(first.summary)
    )
      bad();
    first ??= value;
    pages.push(value);
    for (const row of value.groups) {
      if (seen.has(row.group_id)) bad();
      seen.add(row.group_id);
      groups.push(row);
    }
    if (!value.pagination.has_more) break;
  }
  if (
    !first ||
    groups.length !== first.summary.public_group_count ||
    groups.reduce((s, g) => s + g.parcels, 0) !== first.summary.public_n
  )
    bad();
  return {
    summary: first.summary,
    groups,
    pages,
    manifest: m,
    tract,
    county,
    cohort,
  };
}
