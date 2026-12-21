import { APIError, patient } from "./api.ts";
export type DerivationScenario =
  "strict_evidence_only" | "conditional_unchanged_parcel_assumption";
export type DerivationRow = {
  scenario: DerivationScenario;
  scope: string;
  cohort: string;
  period: string;
  all: number;
  usable_recorded_fields: number;
  assumption_based_fields: number;
  without_unknown: number;
  verified_buyers: 0;
  categories: Record<string, number>;
  business_share_all: number | null;
  business_share_without_unknown: number | null;
  stop_reasons_overlapping: Record<string, number>;
};
export type Derivation = {
  schema_version: "derivation-api-v1";
  release_id: string;
  derivation_id: string;
  county: "duval";
  verified_buyers: 0;
  rows: DerivationRow[];
  meaning: string;
  denominator: string;
  population_limit: string;
  method_version: string;
  stop_count_meaning: string;
  limits: string[];
  source_coverage: Record<string, number>;
  analytical_cutoff: { analytical_date: string; basis: string };
  chronology: Record<string, number>;
};
export function assertDerivation(value: Derivation, release: string) {
  const keys = new Set<string>();
  if (
    value.schema_version !== "derivation-api-v1" ||
    value.release_id !== release ||
    !/^[a-f0-9]{64}$/.test(value.derivation_id) ||
    value.county !== "duval" ||
    value.verified_buyers !== 0
  )
    throw new Error(
      "The Duval buyer check doesn't match the rest of the data.",
    );
  for (const row of value.rows) {
    const key = [row.scenario, row.scope, row.cohort, row.period].join("|");
    if (
      keys.has(key) ||
      row.verified_buyers !== 0 ||
      Object.values(row.categories).some(
        (n) => !Number.isSafeInteger(n) || n < 0,
      ) ||
      Object.values(row.categories).reduce((n, v) => n + v, 0) !== row.all ||
      row.without_unknown !== row.all - row.categories.unknown ||
      row.usable_recorded_fields < row.without_unknown ||
      row.usable_recorded_fields > row.all ||
      row.assumption_based_fields !== row.usable_recorded_fields
    )
      throw new Error(
        "The Duval buyer counts don't add up.",
      );
    if (
      row.scenario === "strict_evidence_only" &&
      (row.without_unknown !== 0 || row.usable_recorded_fields !== 0)
    )
      throw new Error(
        "The file lists confirmed buyers where there should be none.",
      );
    keys.add(key);
  }
  return value;
}
export async function derivationJSON(release: string, signal?: AbortSignal) {
  const response = await fetch(
    "/api/research/derivation/duval?" +
      new URLSearchParams({ release_id: release }),
    { signal: patient(signal), headers: { Accept: "application/json" } },
  );
  if (!response.ok)
    throw new APIError(
      response.status,
      response.status === 409
        ? "The data changed. Reload the page."
        : "The Duval buyer check didn't load. Try again.",
    );
  return assertDerivation(await response.json(), release);
}
export function derivationRows(
  value: Derivation,
  scenario: DerivationScenario,
  scope: string,
  cohort: string,
) {
  return ["2012-2019", "2020-2022", "2023-2026 partial"].map((period) => ({
    period,
    row:
      value.rows.find(
        (r) =>
          r.scenario === scenario &&
          r.scope === scope &&
          r.cohort === cohort &&
          r.period === period,
      ) || null,
  }));
}
