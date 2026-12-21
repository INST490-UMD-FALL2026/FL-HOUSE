import type { Row, Selection, Share, Uncertainty } from "../types.ts";
import { businessParcelBasis } from "./ownershipComparison.ts";
import { cap, finite, short } from "./analysis.ts";

type Metric = Selection["metric"];
export type ComparisonEntry = {
  id: string;
  label: string;
  county: string;
  estimate: number | null;
  denominator: number | null;
  margin: number | null;
  low: number | null;
  high: number | null;
  clipped: boolean;
  reason: string;
};

export function comparisonMeasure(
  metric: Metric,
  denominatorBasis: "all" | "classified" = "all",
) {
  if (metric === "business_pct") {
    return {
      title: "Housing parcels recorded to a business",
      description:
        denominatorBasis === "classified"
          ? "Housing parcels whose owner we classified as a business, out of housing parcels with a known owner type."
          : "Housing parcels whose owner we classified as a business, out of all housing parcels.",
      population:
        denominatorBasis === "classified"
          ? "housing parcels with a known owner type"
          : "housing parcels",
      source: "Statewide property roll, assessed January 1, 2026",
      survey: false,
    };
  }
  const threshold = metric === "share50_pct" ? "50" : "30";
  return {
    title: `Renter households spending at least ${threshold}% of income on rent`,
    description: `Renter households spending at least ${threshold}% of their income on rent, out of renter households in the calculation.`,
    population: "renter households in the calculation",
    source: "Census survey (ACS 2020–2024), table B25070",
    survey: true,
  };
}

export function comparisonEntries(
  rows: readonly Row[],
  uncertainty: Uncertainty,
  pins: readonly string[],
  metric: Metric,
  denominatorBasis: "all" | "classified" = "all",
): ComparisonEntry[] {
  const byId = new Map(rows.map((row) => [row.tract_geoid, row]));
  return pins.map((id) => {
    const row = byId.get(id);
    const survey = metric !== "business_pct";
    const estimate = row
      ? survey
        ? finite(row[metric])
          ? row[metric]
          : null
        : businessParcelBasis(row, denominatorBasis).share
      : null;
    const rawDenominator = survey
      ? row?.b25070_denominator
      : row
        ? businessParcelBasis(row, denominatorBasis).base
        : null;
    const denominator = finite(rawDenominator) ? rawDenominator : null;
    const record = uncertainty.tracts[id];
    const share = record?.[metric === "share50_pct" ? "share50" : "share30"];
    let margin: number | null = null;
    let reason =
      "Counted from property records, so no survey interval applies.";
    if (survey) {
      reason =
        estimate === null
          ? denominator === 0
            ? "No renter households in the calculation, so there is no estimate."
            : "The survey has no estimate for this tract."
          : "The survey has no margin of error for this estimate.";
      if (estimate !== null && share) {
        const aligned =
          finite(share.estimate_pct) &&
          Math.abs(share.estimate_pct - estimate) < 1e-8 &&
          denominator !== null &&
          record.denominator === denominator;
        if (!aligned) {
          reason =
            "The estimate and its margin of error don't line up, so no interval is shown.";
        } else if (
          share.availability === "available" &&
          finite(share.moe90_pp) &&
          share.moe90_pp >= 0
        ) {
          margin = share.moe90_pp;
          reason = "90% interval, from the Census's replicate tables.";
        } else if (
          share.reason === "boundary_percentage_requires_special_model"
        ) {
          reason = "The Census gives no interval for an estimate of exactly 0% or 100%.";
        }
      }
    }
    if (!row)
      reason = "This tract isn't in the current data.";
    const low = estimate !== null && margin !== null ? estimate - margin : null;
    const high =
      estimate !== null && margin !== null ? estimate + margin : null;
    return {
      id,
      label: row ? `${cap(row.county)} · ${short(id)}` : short(id),
      county: row ? cap(row.county) : "County unavailable",
      estimate,
      denominator,
      margin,
      low,
      high,
      clipped: low !== null && high !== null && (low < 0 || high > 100),
      reason,
    };
  });
}

type PrecisionShare = Share & {
  cv_pct?: number | null;
  cv_over_30?: boolean | null;
};

export function measureReliability(
  metric: Selection["metric"],
  share?: PrecisionShare | null,
) {
  if (metric === "business_pct")
    return { status: "not-applicable", cv: null } as const;
  if (
    share?.availability !== "available" ||
    typeof share.cv_over_30 !== "boolean" ||
    typeof share.cv_pct !== "number" ||
    !Number.isFinite(share.cv_pct) ||
    share.cv_pct < 0 ||
    share.estimate_pct == null ||
    share.estimate_pct <= 0
  ) {
    return { status: "unavailable", cv: null } as const;
  }
  return {
    status: share.cv_over_30 ? "flagged" : "below-threshold",
    cv: share.cv_pct,
  } as const;
}
