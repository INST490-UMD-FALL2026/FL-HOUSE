import type { County, Row } from "../types.ts";
import { scenarios, short } from "./analysis.ts";
import { comparisonCohort } from "./cohort.ts";

export function sensitivityModel(
  rows: readonly Row[],
  county: County,
  selectedTract: string | null,
  excludeStudents: boolean,
) {
  const result = scenarios([...rows], county, excludeStudents);
  const cohort = comparisonCohort(rows, county, excludeStudents, selectedTract);
  const source = rows.find((row) => row.tract_geoid === selectedTract) ?? null;
  const status = !selectedTract
    ? "unselected"
    : !source
      ? "unavailable"
      : source.county !== county
        ? "other_county"
        : cohort.selected!.status;
  const selected = result.sets.flatMap((set) => {
    const row = set.rows.find((r) => r.id === selectedTract);
    if (!row) return [];
    const tied = set.rows.filter((r) => r.scoreKey === row.scoreKey);
    return [
      {
        ...row,
        step: set.step,
        medianWeight: set.weight_grapi * 100,
        shareWeight: (1 - set.weight_grapi) * 100,
        tieStart: tied[0].rank,
        tieEnd: tied[tied.length - 1].rank,
        tieCount: tied.length,
        fixed: set.top.includes(row.id),
        inclusive: set.inclusive.includes(row.id),
      },
    ];
  });
  const visibleIds = new Set(result.sets.flatMap((set) => set.top));
  if (selected.length && selectedTract) visibleIds.add(selectedTract);
  const lines = result.sets.flatMap((set) =>
    set.rows
      .filter((row) => visibleIds.has(row.id))
      .map((row) => ({
        ...row,
        step: set.step,
        selected: row.id === selectedTract,
        label: `Tract ${short(row.id)}`,
        readout:
          String(row.rank) +
          (set.rows.filter((other) => other.scoreKey === row.scoreKey).length >
          1
            ? "*"
            : ""),
      })),
  );
  return {
    ...result,
    cohort,
    source,
    status,
    selected,
    lines,
    visibleIds: [...visibleIds],
  };
}

export function stableTop(model: ReturnType<typeof scenarios>) {
  return model.sets[0].top.filter((id) => model.sets.every((set) => set.top.includes(id)));
}

export function scenarioExportRows(
  model: ReturnType<typeof scenarios>,
  releaseId: string,
  county: County,
  excludeStudents: boolean,
) {
  return model.sets.flatMap((x) =>
    x.rows.map((r) => {
      const tied = x.rows.filter((other) => other.scoreKey === r.scoreKey);
      return {
        release_id: releaseId,
        county,
        exclude_students: excludeStudents,
        median_weight: x.weight_grapi,
        share30_weight: 1 - x.weight_grapi,
        tract_geoid: r.id,
        rank: r.rank,
        score: r.score,
        equal_score_first_position: tied[0].rank,
        equal_score_last_position: tied[tied.length - 1].rank,
        equal_score_count: tied.length,
        ordering_rule: "Highest score first; tied tracts in tract ID order",
        in_fixed_top: x.top.includes(r.id),
        in_inclusive_top: x.inclusive.includes(r.id),
      };
    }),
  );
}
