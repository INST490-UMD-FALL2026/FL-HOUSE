import { fmt, pct } from "./analysis.ts";
import { businessParcelBasis } from "./ownershipComparison.ts";
import type { Row, Selection } from "../types.ts";

export type LayerId = "share30_pct" | "share50_pct" | "business_pct" | "index" | "name_distribution";

export const LAYERS: Array<{
  id: LayerId;
  option: string;
  title: string;
  max: number;
  low: string;
  high: string;
  source: string;
  reads: string;

  say: (value: number) => string;
}> = [
  {
    id: "share30_pct",
    option: "Rent burden: at least 30% of income",
    title: "Renter households spending at least 30% of income on rent",
    max: 100,
    low: "0%",
    high: "100%",
    source: "Census survey (ACS 2020–2024)",
    reads:
      "Color shows the estimated share of renter households spending at least 30% of income on rent. Area on the map is land, not people.",
    say: (v) =>
      `Out of every 100 renter households here, about ${Math.round(v)} spend at least 30% of their income on rent and utilities.`,
  },
  {
    id: "share50_pct",
    option: "Severe burden: at least 50% of income",
    title: "Renter households spending at least 50% of income on rent",
    max: 100,
    low: "0%",
    high: "100%",
    source: "Census survey (ACS 2020–2024)",
    reads:
      "Color shows the estimated share of renter households spending at least 50% of income on rent. Area on the map is land, not people.",
    say: (v) =>
      `Out of every 100 renter households here, about ${Math.round(v)} spend at least half of their income on rent and utilities.`,
  },
  {
    id: "business_pct",
    option: "Housing parcels recorded to a business",
    title: "Housing parcels recorded to a business",
    max: 100,
    low: "0%",
    high: "100%",
    source: "Statewide property roll, assessed January 1, 2026",
    reads:
      "Color shows the share of housing parcels whose recorded owner we classified as a business. It doesn't show which homes are rented.",
    say: (v) =>
      `Out of every 100 housing parcels here, about ${Math.round(v)} are recorded to a name we classified as a business.`,
  },
  {
    id: "index",
    option: "Rent-burden index (our proposal)",
    title: "Rent-burden index, 0 to 100",
    max: 100,
    low: "0",
    high: "100",
    source: "Census survey (ACS 2020–2024), two measures ranked and averaged",
    reads:
      "The index averages two percentile ranks: the median share of income spent on rent, and the share of households at 30% or more. It is a score our team proposed, not a percentage.",
    say: (v) =>
      `A score, not a percentage. On our two rent-burden measures this tract ranks, on average, above about ${Math.round(v)} of every 100 tracts in the two counties.`,
  },
  {
    id: "name_distribution",
    option: "How concentrated the organization names are",
    title: "Concentration of organization names, 0 to 10,000",
    max: 10000,
    low: "0",
    high: "10,000",
    source: "Statewide property roll, organization names only",
    reads:
      "The score is low when a tract's organization-owned parcels are spread across many names, and reaches 10,000 when a single name holds all of them.",
    say: (v) =>
      v >= 10000
        ? "The highest possible score: one name holds every organization-owned housing parcel here."
        : "A score from 0 to 10,000. The closer to 10,000, the fewer names hold this tract's organization-owned housing parcels.",
  },
];

export const layerOf = (state: Pick<Selection, "mapLayer" | "metric">): LayerId =>
  state.mapLayer === "name_distribution"
    ? "name_distribution"
    : state.mapLayer === "index"
      ? "index"
      : state.metric;

export function layerPatch(id: LayerId): Partial<Selection> {
  if (id === "name_distribution") return { mapLayer: "name_distribution" };
  if (id === "index") return { mapLayer: "index" };
  return { mapLayer: "measure", metric: id };
}

export function layerValue(
  row: Row,
  id: Exclude<LayerId, "name_distribution">,
  denominator: Selection["ownershipDenominator"],
) {
  if (id === "business_pct") return businessParcelBasis(row, denominator).share;
  if (id === "index") return row.index_two_part;
  return row[id];
}

export const layerText = (id: LayerId, value: number | null | undefined) =>
  value == null
    ? "Unavailable"
    : id === "index"
      ? fmt(value, 1)
      : id === "name_distribution"
        ? fmt(value, 0)
        : pct(value);
