import type { Owners } from "../types.ts";
import { short } from "./analysis.ts";

export type RegisterGrid = {
  columns: Array<{ tract: string; label: string }>;
  rows: Array<{
    id: string;
    name: string;
    selected: boolean;
    cells: Array<{ tract: string; count: number }>;
  }>;

  max: number;
};

export function registerGrid(
  result: Pick<Owners, "items" | "matrix">,
  selectedGroup: string | null,
): RegisterGrid {
  const columns = result.matrix.columns.map((c) => ({
    tract: c.tract_geoid,
    label: short(c.tract_geoid),
  }));
  const rows = result.items.map((g) => ({
    id: g.id,
    name: g.name,
    selected: selectedGroup === g.id,
    cells: columns.map((col) => ({
      tract: col.tract,
      count:
        result.matrix.cells.find(
          (c) => c.group_id === g.id && c.tract_geoid === col.tract,
        )?.counts.housing_parcels || 0,
    })),
  }));
  return {
    columns,
    rows,
    max: Math.max(1, ...rows.flatMap((r) => r.cells.map((c) => c.count))),
  };
}

export const gridShade = (count: number, max: number) =>
  count <= 0 ? 0 : Math.sqrt(count / Math.max(1, max));

export function gridOutside(matrix: Owners["matrix"]) {
  return {
    otherTracts:
      matrix.omitted_counts.housing_parcels - matrix.unmapped_counts.housing_parcels,
    noTract: matrix.unmapped_counts.housing_parcels,
  };
}
