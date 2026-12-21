import type { Selection } from "../types.ts";
import { parseBbox } from "./spatial.ts";
import { APIError, patient } from "./api.ts";
import { PAGE_ROWS } from "./paging.ts";
export type ParcelRow = {
  county: "duval" | "leon";
  parcel_id: string;
  group_id: string;
  tract_geoid: string | null;
  use_code: string;
  units: number | null;
  tier: string;
  match_status: string;
  geometry_status: string;
};
export type ParcelTransfers = {
  version: "public-parcel-transfer-membership-v1";
  periods: string[];
  cohorts: Record<string, string>;
  counties: Record<
    string,
    {
      coverage: Record<string, number>;
      minimum_observed_consistent_event_date: string;
      maximum_observed_consistent_event_date: string;
    }
  >;
  basis: string;
  limitations: string[];
};
export type ParcelTransferEvidence = {
  period: string;
  cohort: string;
  current_public_parcels_before_period_filter: number;
  current_public_parcels_with_matching_event: number;
  parcels_without_matching_retained_event_in_selected_period_and_cohort: number;
  retained_event_keys: number;
  basis: string;
  limitations: string[];
};
export type ParcelMeta = {
  release_id: string;
  parcel_release_id: string;
  scope_kind: "public_named_housing_only";
  evidence_tier_labels: Record<string, string>;
  human_review_status: string;
  transfers?: ParcelTransfers;
  [key: string]: unknown;
};
export type ParcelPage = {
  release_id: string;
  parcel_release_id: string;
  scope: Record<string, unknown>;
  transfer_evidence?: ParcelTransferEvidence | null;
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  counts: {
    parcels: number;
    known_units: number;
    missing_unit_parcels: number;
    groups: number;
  };
  items: ParcelRow[];
};

export function parcelParams(
  state: Selection,
  release: string,
  parcelRelease: string,
  page = 1,
) {
  const q = new URLSearchParams({
    release_id: release,
    parcel_release_id: parcelRelease,
    page: String(page),
    page_size: String(PAGE_ROWS),
  });
  if (state.parcelScope === "group" && state.group)
    q.set("group_id", state.group);
  else q.set("county", state.county);
  if (parseBbox(state.parcelBbox)) q.set("bbox", state.parcelBbox!);
  if (state.parcelPeriod) {
    q.set("transfer_period", state.parcelPeriod);
    q.set("transfer_cohort", state.parcelTransferCohort || "all_recorded");
  }
  if (state.parcelTier) q.set("tier", state.parcelTier);
  if (state.parcelMatch) q.set("match_status", state.parcelMatch);
  if (state.useCode) q.set("use_code", state.useCode);
  if (state.local && state.tract) {
    q.set("tract_geoid", state.tract);
    if (!q.has("county")) q.set("county", state.county);
  }
  return q;
}
export async function parcelJSON<T>(
  path: string,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch("/api/investigation/parcels" + path, {
    signal: patient(signal),
    headers: { Accept: "application/json" },
  });
  if (!response.ok)
    throw new APIError(
      response.status,
      response.status === 409
        ? "The data changed. Reload the page."
        : response.status === 404
          ? "No parcel found. Private, protected and missing parcels give the same answer."
          : response.status === 422
            ? "These parcel filters are not a valid combination. Check county, group, tract and identifier."
            : "The parcel list didn't load. Try again.",
    );
  return response.json() as Promise<T>;
}
export async function parcelMeta(release: string, signal?: AbortSignal) {
  const m = await parcelJSON<ParcelMeta>("/meta?release_id=" + release, signal);
  if (
    m.release_id !== release ||
    !/^[a-f0-9]{64}$/.test(m.parcel_release_id) ||
    m.scope_kind !== "public_named_housing_only"
  )
    throw new Error("The parcel data doesn't match the rest of the site.");
  return m;
}
export function assertParcelPage(
  p: ParcelPage,
  release: string,
  parcelRelease: string,
  page: number,
  expected?: URLSearchParams,
) {
  if (
    p.release_id !== release ||
    p.parcel_release_id !== parcelRelease ||
    p.page !== page ||
    p.page_size !== PAGE_ROWS ||
    !Number.isSafeInteger(p.total) ||
    p.total < 0 ||
    p.total_pages !== Math.ceil(p.total / PAGE_ROWS) ||
    p.items.length !== Math.min(PAGE_ROWS, Math.max(0, p.total - (page - 1) * PAGE_ROWS)) ||
    p.counts.parcels !== p.total
  )
    throw new Error(
      "The parcel list didn't match what was asked for.",
    );
  if (expected) {
    for (const key of [
      "county",
      "group_id",
      "tract_geoid",
      "use_code",
      "transfer_period",
      "transfer_cohort",
    ])
      if (expected.has(key) && p.scope[key] !== expected.get(key))
        throw new Error(
          "Parcel response does not match its requested " + key + " filter.",
        );
    for (const key of ["tier", "match_status"])
      if (
        expected.has(key) &&
        JSON.stringify(p.scope[key]) !==
          JSON.stringify([...new Set(expected.getAll(key))].sort())
      )
        throw new Error("Parcel evidence categories do not match the request.");
    if (
      expected.has("bbox") &&
      JSON.stringify(p.scope.bbox) !==
        JSON.stringify(parseBbox(expected.get("bbox")))
    )
      throw new Error(
        "Parcel spatial scope does not match the requested bounds.",
      );
  }
  return p;
}

export const lookupOf = (row: Pick<ParcelRow, "county" | "parcel_id">, county: string) =>
  row.county === county
    ? { parcelLookup: row.parcel_id }
    : { county: row.county, parcelLookup: row.parcel_id, tract: null, local: false, parcelBbox: "", page: 1 };
