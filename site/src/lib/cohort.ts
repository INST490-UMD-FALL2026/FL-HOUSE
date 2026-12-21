import type { County, TractContext } from "../types.ts";
import { finite } from "./analysis.ts";

export type CohortTract = Pick<
  TractContext,
  "tract_geoid" | "county" | "rank_grapi" | "rank_share30" | "flag_student25"
>;
export type CohortStatus = "retained" | "missing_ranks" | "student_excluded";

export function comparisonCohort<T extends CohortTract>(
  rows: readonly T[],
  county: County,
  excludeStudents: boolean,
  selectedId: string | null = null,
) {
  const countyRows = rows
    .filter((row) => row.county === county)
    .sort((a, b) => a.tract_geoid.localeCompare(b.tract_geoid));
  const retained: T[] = [],
    missingRanks: T[] = [],
    studentExcluded: T[] = [];
  const status = (row: T): CohortStatus =>
    !finite(row.rank_grapi) || !finite(row.rank_share30)
      ? "missing_ranks"
      : excludeStudents && row.flag_student25
        ? "student_excluded"
        : "retained";
  for (const row of countyRows) {
    const reason = status(row);
    if (reason === "missing_ranks") missingRanks.push(row);
    else if (reason === "student_excluded") studentExcluded.push(row);
    else retained.push(row);
  }
  const selectedRow = countyRows.find((row) => row.tract_geoid === selectedId);
  return {
    total: countyRows.length,
    retained,
    missingRanks,
    studentExcluded,
    selected: selectedRow
      ? { row: selectedRow, status: status(selectedRow) }
      : null,
  };
}
