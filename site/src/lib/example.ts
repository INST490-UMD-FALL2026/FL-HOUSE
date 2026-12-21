import { getJSON } from "./api.ts";
import { ownerParams } from "./selection.ts";
import type { Bootstrap, Owners, Row, Selection, Uncertainty } from "../types.ts";

export type Threshold = 30 | 50;
export type Estimate = Uncertainty["tracts"][string];

export function thresholdEvidence(uncertainty: Estimate, selected: Threshold) {
  return ([30, 50] as const).map((threshold) => {
    const share = threshold === 30 ? uncertainty.share30 : uncertainty.share50;
    const interval = share.estimate_pct != null && share.moe90_pp != null;
    return {
      threshold,
      selected: threshold === selected,
      estimate: share.estimate_pct,
      numerator: share.numerator,
      denominator: uncertainty.denominator,
      low: interval ? share.estimate_pct! - share.moe90_pp! : null,
      high: interval ? share.estimate_pct! + share.moe90_pp! : null,
    };
  });
}

export function highRelativeError(uncertainty: Estimate, threshold: Threshold) {
  const share = (threshold === 30 ? uncertainty.share30 : uncertainty.share50) as {
    cv_over_30?: unknown;
  };
  return share.cv_over_30 === true;
}

export const onePlace = (n: number | null) => (n == null ? "Unavailable" : n.toFixed(1) + "%");

export type HouseholdGrid = {

  per: number;
  rows: number;
  columns: number;

  total: number;
  at50: number;
  at30: number;

  excluded: number;
};

export function householdGrid(
  denominator: number,
  at30: number,
  at50: number,
  excluded: number,
  rows = 26,
  limit = 2200,
): HouseholdGrid {
  const per = [1, 2, 5, 10, 20, 50].find((n) => denominator / n <= limit) ?? 100;
  const total = Math.max(0, Math.round(denominator / per));
  return {
    per,
    rows,
    columns: Math.ceil(total / rows),
    total,
    at50: Math.min(total, Math.max(0, Math.round(at50 / per))),
    at30: Math.min(total, Math.max(0, Math.round(at30 / per))),
    excluded: Math.max(0, Math.round(excluded / per)),
  };
}

export const gridX = (grid: HouseholdGrid, pct: number) =>
  ((pct / 100) * grid.total) / grid.rows;

export function excludedHouseholds(tract: Row, uncertainty: Estimate) {
  const renters = tract.context.renter_units;
  return typeof renters === "number" && Number.isFinite(renters)
    ? Math.max(0, renters - uncertainty.denominator)
    : null;
}

type Snapshot = { source_id?: string; snapshot_id?: string; source_as_of_date?: string };

export function evidenceDate(sources: unknown[], sourceId: string, snapshotId?: unknown) {
  const source = sources.find(
    (item): item is Snapshot =>
      !!item &&
      typeof item === "object" &&
      (typeof snapshotId === "string"
        ? (item as Snapshot).snapshot_id === snapshotId
        : (item as Snapshot).source_id === sourceId),
  );
  return typeof source?.source_as_of_date === "string"
    ? (source.source_as_of_date.match(/^\d{4}-\d{2}-\d{2}$/)?.[0] ?? "date unavailable")
    : "date unavailable";
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

export function longDate(iso: string | null | undefined) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso ?? "");
  return m ? MONTHS[+m[2] - 1] + " " + +m[3] + ", " + m[1] : (iso ?? "date unavailable");
}

export function tractCounts(
  data: Bootstrap,
  tract: Row,
  publicParcels: number | null,
  geometryDate: string | null,
) {
  return {
    households: data.uncertainty.tracts[tract.tract_geoid]?.denominator ?? null,
    units: tract.counts.housing_units_known_sum,
    missingUnitParcels: tract.counts.housing_units_missing_parcels,
    zeroUnitParcels: tract.counts.housing_units_zero_parcels,
    parcels: tract.counts.housing_parcels,
    publicParcels,
    assessmentDate: evidenceDate(data.meta.source_snapshots, "dor-nal-" + tract.county),
    surveyPeriod:
      typeof tract.context.acs_vintage === "string"
        ? tract.context.acs_vintage.replace("-", "–")
        : "period unavailable",
    geometryDate,
  };
}

export type TractName = { id: string; name: string; parcels: number; known_units: number };

export async function loadTractNames(
  scope: Selection,
  release: string,
  signal?: AbortSignal,
): Promise<TractName[]> {
  const params = ownerParams(scope, release);
  params.set("page_size", "100");
  const items: Owners["items"] = [];
  let expectedTotal: number | null = null;
  let expectedPages: number | null = null;
  for (let page = 1; ; page++) {
    params.set("page", String(page));
    const result = await getJSON<Owners>("/owners?" + params, signal);
    if (
      result.release_id !== release ||
      result.page !== page ||
      result.scope.tract_geoid !== scope.tract ||
      result.scope.county !== scope.county ||
      result.scope.category !== "all"
    )
      throw new Error("These records don't match this place and data release.");
    if (
      !Number.isSafeInteger(result.total) ||
      result.total < 0 ||
      result.page_size !== 100 ||
      result.total_pages !== Math.ceil(result.total / 100)
    )
      throw new Error("The record page counts are invalid.");
    if (result.items.length !== Math.min(100, Math.max(0, result.total - (page - 1) * 100)))
      throw new Error("A page of records came back incomplete. Try again.");
    if (
      expectedTotal !== null &&
      (expectedTotal !== result.total || expectedPages !== result.total_pages)
    )
      throw new Error("The records changed while loading. Try again.");
    expectedTotal = result.total;
    expectedPages = result.total_pages;
    items.push(...result.items);
    if (page >= result.total_pages) break;
    if (!result.items.length) throw new Error("The records ended before the last page.");
  }
  if (items.length !== expectedTotal || new Set(items.map((item) => item.id)).size !== items.length)
    throw new Error("The record list is incomplete or duplicated. Try again.");
  return items.map((item) => ({
    id: item.id,
    name: item.name,
    parcels: item.scoped_counts.housing_parcels,
    known_units: item.scoped_counts.housing_units_known_sum,
  }));
}
