import type { Selection, Row } from "../types.ts";
import { parseBbox } from "./spatial.ts";
import { PAGE_ROWS } from "./paging.ts";
export function readSelection(q: URLSearchParams, rows: Row[]): Selection {
  const byId = new Map(rows.map((r) => [r.tract_geoid, r]));
  let county: Selection["county"] =
    q.get("county") === "leon" ? "leon" : "duval";
  const tract = byId.has(q.get("tract") || "") ? q.get("tract") : null;
  if (tract) county = byId.get(tract)!.county;
  const member = <T extends string>(
    name: string,
    allowed: readonly T[],
    fallback: T,
  ): T => (allowed.includes(q.get(name) as T) ? (q.get(name) as T) : fallback);
  const number = (name: string) => {
    const s = q.get(name) || "";
    const n = Number(s),
      parcels = name.endsWith("Parcels"),
      units = name.endsWith("Units");
    return /^\d{1,8}$/.test(s) &&
      n >= (parcels ? 1 : 0) &&
      n <= (parcels ? 1000000 : units ? 10000000 : 100000)
      ? String(n)
      : "";
  };
  return {
    county,
    tract,
    group: /^name_[a-f0-9]{24}$/.test(q.get("group") || "")
      ? q.get("group")
      : null,
    pins: [
      ...new Set((q.get("pins") || "").split(",").filter((id) => byId.has(id))),
    ].slice(0, 3),
    metric: member(
      "metric",
      ["share30_pct", "share50_pct", "business_pct"],
      "share30_pct",
    ),
    mapLayer: member(
      "mapLayer",
      ["measure", "index", "name_distribution"] as const,
      "measure",
    ),
    nameCohort: member(
      "nameCohort",
      ["all_public_organizations", "business_only"] as const,
      "all_public_organizations",
    ),
    q: (q.get("q") || "").slice(0, 160),
    category: member(
      "category",
      ["business", "all", "government", "other_organization"],
      "business",
    ),
    local: q.get("local") === "1" && !!tract,
    useCode: member("use", ["", "001", "002", "003", "004", "005", "008"], ""),
    minParcels: number("minParcels"),
    maxParcels: number("maxParcels"),
    minUnits: number("minUnits"),
    maxUnits: number("maxUnits"),
    sort: member("sort", ["parcels", "units", "name"], "parcels"),
    page: Math.max(1, Math.min(100000, Number(number("page")) || 1)),
    excludeStudents: q.get("students") === "excluded",
    explanation: member("explanation", ["forms", "space"], "forms"),
    holdingsView: member(
      "holdingsView",
      ["snapshot", "transfers", "profiles", "parcels"] as const,
      "snapshot",
    ),
    derivationView: member(
      "derivationView",
      ["closed", "open"] as const,
      "closed",
    ),
    derivationScenario: member(
      "derivationScenario",
      [
        "strict_evidence_only",
        "conditional_unchanged_parcel_assumption",
      ] as const,
      "strict_evidence_only",
    ),
    derivationScope: member(
      "derivationScope",
      ["all_uses", "retained_current_housing"] as const,
      "retained_current_housing",
    ),
    derivationCohort: member(
      "derivationCohort",
      [
        "all_recorded_event_keys",
        "documented_deed_candidates_qualification_unmapped",
        "sdf_2026_final_linked_01_05_deed_candidates",
      ] as const,
      "all_recorded_event_keys",
    ),
    derivationPeriod: member(
      "derivationPeriod",
      ["2012-2019", "2020-2022", "2023-2026 partial"] as const,
      "2023-2026 partial",
    ),
    snapshotPopulation: member(
      "snapshotPopulation",
      ["public", "all_counts"] as const,
      "public",
    ),
    populationHousing: member(
      "populationHousing",
      ["baseline_six_codes", "expanded_eight_codes"] as const,
      "baseline_six_codes",
    ),
    populationMetric: member(
      "populationMetric",
      ["parcels", "known_units"] as const,
      "parcels",
    ),
    populationRanking: member(
      "populationRanking",
      [
        "all_rankable_recorded_names",
        "without_unknown_owner_type",
        "reviewed_public_group_subset",
      ] as const,
      "all_rankable_recorded_names",
    ),
    populationThreshold: member(
      "populationThreshold",
      ["5", "10", "25", "50", "100"] as const,
      "10",
    ),
    ownershipDenominator: member(
      "ownershipDenominator",
      ["all", "classified"] as const,
      "all",
    ),
    parcelPeriod: member(
      "parcelPeriod",
      ["", "2012-2019", "2020-2022", "2023-2026 partial"] as const,
      "",
    ),
    parcelTransferCohort: [
      "2012-2019",
      "2020-2022",
      "2023-2026 partial",
    ].includes(q.get("parcelPeriod") || "")
      ? member(
          "parcelTransferCohort",
          ["all_recorded", "county_deed_candidates"] as const,
          "all_recorded",
        )
      : "all_recorded",
    parcelBbox: parseBbox(q.get("parcelBbox"))?.join(",") || "",
    parcelScope: member("parcelScope", ["county", "group"] as const, "county"),
    parcelTier: member("parcelTier", ["", "A", "B", "C", "D"] as const, ""),
    parcelMatch: member(
      "parcelMatch",
      [
        "",
        "unique",
        "ambiguous",
        "none",
        "not_observed",
        "conflicting",
      ] as const,
      "",
    ),
    parcelLookup: /^[A-Za-z0-9 ._/-]{1,80}$/.test(q.get("parcelLookup") || "")
      ? q.get("parcelLookup")!
      : "",
    transferScope: member(
      "transferScope",
      ["all_uses", "retained_current_housing"] as const,
      "all_uses",
    ),
    transferCohort: /^[A-Za-z0-9_]{1,100}$/.test(q.get("transferCohort") || "")
      ? q.get("transferCohort")!
      : "all_recorded_event_keys",
    transferDenominator: member(
      "transferDenominator",
      ["all", "classified"] as const,
      "all",
    ),
    transferMetric: member(
      "transferMetric",
      ["composition", "volume"] as const,
      county === "duval" ? "volume" : "composition",
    ),
  };
}
export function selectionParams(s: Selection) {
  const q = new URLSearchParams({ county: s.county });
  for (const k of [
    "tract",
    "group",
    "metric",
    "mapLayer",
    "nameCohort",
    "q",
    "category",
    "sort",
    "minParcels",
    "maxParcels",
    "minUnits",
    "maxUnits",
    "explanation",
    "holdingsView",
    "derivationView",
    "derivationScenario",
    "derivationScope",
    "derivationCohort",
    "derivationPeriod",
    "snapshotPopulation",
    "populationHousing",
    "populationMetric",
    "populationRanking",
    "populationThreshold",
    "ownershipDenominator",
    "parcelPeriod",
    "parcelTransferCohort",
    "parcelBbox",
    "parcelScope",
    "parcelTier",
    "parcelMatch",
    "parcelLookup",
    "transferScope",
    "transferCohort",
    "transferDenominator",
    "transferMetric",
  ] as const)
    if (s[k]) q.set(k, String(s[k]));
  if (s.pins.length) q.set("pins", s.pins.join(","));
  if (s.local) q.set("local", "1");
  if (s.useCode) q.set("use", s.useCode);
  if (s.page > 1) q.set("page", String(s.page));
  if (s.excludeStudents) q.set("students", "excluded");
  return q;
}
export function ownerParams(s: Selection, release: string) {
  const q = new URLSearchParams({
    release_id: release,
    county: s.county,
    q: s.q,
    category: s.category,
    sort: s.sort,
    page: String(s.page),
    page_size: String(PAGE_ROWS),
    matrix_columns: "12",
  });
  if (s.local && s.tract) q.set("tract_geoid", s.tract);
  else if (s.tract) q.set("focus_tract_geoid", s.tract);
  if (s.useCode) q.set("use_code", s.useCode);
  for (const [key, param] of [
    ["minParcels", "min_parcels"],
    ["maxParcels", "max_parcels"],
    ["minUnits", "min_units"],
    ["maxUnits", "max_units"],
  ] as const)
    if (s[key]) q.set(param, s[key]);
  return q;
}

export function notInOurFiles(q: URLSearchParams, rows: Row[]): string[] {
  const said: string[] = [];
  const tract = q.get("tract");
  const row = tract ? rows.find((r) => r.tract_geoid === tract) : undefined;
  const county = q.get("county");
  if (county && county !== "leon" && county !== "duval")
    said.push("This link names a county we don't cover. The page shows Duval County; Leon County is the other one we cover.");
  if (tract && !row) said.push(`This link names a tract (${tract.slice(0, 20)}) that isn't in our files, so no tract is selected.`);
  if (row && (county === "leon" || county === "duval") && row.county !== county)
    said.push(
      `This link names ${county === "leon" ? "Leon" : "Duval"} County and a tract in ${row.county === "leon" ? "Leon" : "Duval"} County. The page shows the tract's county.`,
    );
  const group = q.get("group");
  if (group && !/^name_[a-f0-9]{24}$/.test(group))
    said.push("This link names an organization in a form we don't recognize, so no name is selected.");
  return said;
}
