import type { Row, Selection } from "../types.ts";
import { percent } from "./analysis.ts";

export function businessParcelBasis(
  r: Row,
  denominator: "all" | "classified" = "all",
) {
  const housing = r.counts.housing_parcels,
    unknown = r.owner_types.unknown || 0;
  const base = denominator === "classified" ? housing - unknown : housing;
  return {
    housing,
    unknown,
    base,
    business: r.owner_types.business || 0,
    share: percent(r.owner_types.business || 0, base),
  };
}

export function ownershipComparison(
  rows: readonly Row[],
  county: string,
  denominator: "all" | "classified",
) {
  return rows
    .filter((r) => r.county === county)
    .map((r) => {
      const housing = r.counts.housing_parcels;
      const unknown = r.owner_types.unknown || 0;
      const classified = housing - unknown;
      const base = denominator === "classified" ? classified : housing;
      const business = r.owner_types.business || 0;
      return {
        id: r.tract_geoid,
        index: r.index_two_part,
        business,
        businessShare: percent(business, base),
        housing,
        unknown,
        classified,
        base,
        households: r.b25070_denominator,
      };
    });
}

export function ownerTypeSensitivity(
  rows: readonly Row[],
  selection: Pick<Selection, "county" | "tract" | "ownershipDenominator">,
) {
  const basis = selection.ownershipDenominator || "all";
  const selected = rows.find((r) => r.tract_geoid === selection.tract);
  return {
    denominator_basis: basis,
    source_scope:
      "Counts of housing parcels by owner type, by tract, for the six housing types. The eight-type version has its own download.",
    applies_to: [
      "Places business-classified map",
      "Pinned business-share comparison",
      "Linked ownership/index comparison",
    ],
    fixed_basis_figures: [
      "The three-measure view always divides by all housing parcels.",
      "Survey estimates, index scores and the counts under each name don't change with this setting.",
    ],
    selected_tract: selected ? businessParcelBasis(selected, basis) : null,
    county_comparison: ownershipComparison(rows, selection.county, basis),
    scope_note:
      "Parcels with an unknown owner type are left out only when you choose that; this says nothing about whether a home is rented. Parcels whose names we don't show are still counted. Our index is a score, not a percentage.",
  };
}
