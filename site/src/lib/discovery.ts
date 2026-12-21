import type { Selection } from "../types.ts";
export const CHAPTERS = [
  { id: "understand", label: "Start", title: "What can these data tell us?" },
  {
    id: "what-is-counted",
    label: "Counts",
    title: "What is counted—and what is left out?",
  },
  {
    id: "neighborhood-records",
    label: "Neighborhood",
    title: "What is actually recorded in this neighborhood?",
  },
  {
    id: "follow-records",
    label: "Names",
    title: "What does a matching recorded name establish?",
  },
  {
    id: "search-records",
    label: "Search records",
    title: "Which records can I investigate myself?",
  },
  {
    id: "compare-places",
    label: "Compare places",
    title: "Where do patterns differ, and how sensitive is the ranking?",
  },
  {
    id: "transfer-records",
    label: "Transfers",
    title: "What can retained transfer records tell us?",
  },
  {
    id: "downloads",
    label: "Use evidence",
    title: "What can I conclude—and how can I use the evidence?",
  },
] as const;
export const EXAMPLES = [
  { id: "12073002008", county: "leon" as const, label: "Leon tract 20.08" },
  { id: "12031014428", county: "duval" as const, label: "Duval tract 144.28" },
];
export type ExampleSelection = {
  tract: string;
  threshold: 30 | 50;
  group: string | null;
  extent: "full" | "selected";
  housing: "baseline_six_codes" | "expanded_eight_codes";
};
export function readExample(q: URLSearchParams): ExampleSelection {
  return {
    tract: EXAMPLES.some((e) => e.id === q.get("egTract"))
      ? q.get("egTract")!
      : "12073002008",
    threshold: q.get("egThreshold") === "50" ? 50 : 30,
    group: /^name_[a-f0-9]{24}$/.test(q.get("egGroup") || "")
      ? q.get("egGroup")
      : null,
    extent: q.get("egExtent") === "selected" ? "selected" : "full",
    housing:
      q.get("egHousing") === "expanded_eight_codes"
        ? "expanded_eight_codes"
        : "baseline_six_codes",
  };
}
export function analyticalQuery(query: URLSearchParams) {
  const q = new URLSearchParams(query);
  if (!q.has("county")) q.set("county", "leon");
  return q;
}
export function mergeAnalyticalQuery(
  current: URLSearchParams,
  next: URLSearchParams,
) {
  const q = new URLSearchParams(next);
  for (const [key, value] of current)
    if (key.startsWith("eg") || (key === "flow" && value === "analysis"))
      q.set(key, value);
  return q;
}
export function anchorFor(view: string, patch: Partial<Selection> = {}) {
  if (view === "holdings")
    return patch.holdingsView === "parcels"
      ? "parcel-records"
      : patch.holdingsView === "transfers"
        ? "transfer-records"
        : patch.holdingsView === "profiles"
          ? "filing-paths"
          : patch.snapshotPopulation === "all_counts"
            ? "name-population"
            : "public-name-register";
  if (view === "robustness") return "ranking-sensitivity";
  if (view === "explain")
    return patch.explanation === "space" ? "data-space" : "housing-forms";
  return "compare-places";
}
export function legacyDiscoveryTarget(
  path: string,
  query: URLSearchParams,
  hash = "",
) {
  const q = new URLSearchParams(query);
  const view = path.split("/").filter(Boolean).at(-1) || "";
  let anchor = "understand";
  if (q.get("experience") === "guide") {
    const step = Math.max(
      0,
      Math.min(3, Math.floor(Number(q.get("step"))) || 0),
    );
    anchor = CHAPTERS[step].id;
    if (EXAMPLES.some((e) => e.id === q.get("tract")))
      q.set("egTract", q.get("tract")!);
    if (q.get("metric") === "share50_pct") q.set("egThreshold", "50");
    else q.set("egThreshold", "30");
    if (/^name_[a-f0-9]{24}$/.test(q.get("group") || ""))
      q.set("egGroup", q.get("group")!);
    if (q.get("extent") === "selected") q.set("egExtent", "selected");
  } else if (["places", "holdings", "robustness", "explain"].includes(view)) {
    if (!q.has("county")) q.set("county", "duval");
    const retiredFilm = view === "explain" && q.get("explanation") === "film";
    if (retiredFilm) q.delete("explanation");
    anchor = retiredFilm
      ? "downloads"
      : anchorFor(view, {
          holdingsView: q.get("holdingsView") as Selection["holdingsView"],
          snapshotPopulation: q.get(
            "snapshotPopulation",
          ) as Selection["snapshotPopulation"],
          explanation: q.get("explanation") as Selection["explanation"],
        });
  }
  q.delete("experience");
  q.delete("step");
  q.delete("extent");
  return {
    pathname: "/workspace/",
    search: q.size ? "?" + q : "",
    hash:
      hash === "#methodology-film"
        ? "#downloads"
        : hash || "#" + anchor,
  };
}
