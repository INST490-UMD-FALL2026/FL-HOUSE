import type { Bootstrap, County, Row } from "../types.ts";
export const finite = (v: unknown): v is number =>
  typeof v === "number" && Number.isFinite(v);
export const percent = (n: number, d: number) =>
  finite(n) && finite(d) && d > 0 ? (100 * n) / d : null;
export const fmt = (v: unknown, d = 0) =>
  finite(v)
    ? v.toLocaleString("en-US", {
        minimumFractionDigits: d,
        maximumFractionDigits: d,
      })
    : "—";
export const pct = (v: unknown) =>
  finite(v) ? fmt(v, 1) + "%" : "Unavailable";
export const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
export const short = (id: string) => {
  const s = id.slice(-6);
  return (
    String(Number(s.slice(0, 4))) +
    (s.slice(4) === "00" ? "" : "." + s.slice(4))
  );
};
export function tractRows(data: Bootstrap): Row[] {
  return data.tracts.map((t) => ({
    ...t,
    ...t.context,
    business_pct: percent(
      t.owner_types.business || 0,
      t.counts.housing_parcels,
    ),
    unknown_pct: percent(
      t.rental_statuses.unknown || 0,
      t.counts.housing_parcels,
    ),
  }));
}
export function median(values: Array<number | null>) {
  const a = values.filter(finite).sort((a, b) => a - b),
    n = a.length;
  return n ? (a[(n - 1) >> 1] + a[n >> 1]) / 2 : null;
}
export function scenarios(
  rows: Row[],
  county: County,
  excludeStudents = false,
) {
  const all = rows.filter(
    (r) => finite(r.rank_grapi) && finite(r.rank_share30),
  );
  const eligible = all.filter(
    (r) => r.county === county && (!excludeStudents || !r.flag_student25),
  );
  const halfRank = (v: number) => {
    const n = Math.round((v * all.length) / 50);
    if (Math.abs((n * 50) / all.length - v) > 1e-8)
      throw Error("Unsupported component-rank precision");
    return n;
  };
  const sets = Array.from({ length: 5 }, (_, step) => {
    const sorted = eligible
      .map((r) => ({
        id: r.tract_geoid,
        county: r.county,
        scoreKey:
          (4 - step) * halfRank(r.rank_grapi!) +
          step * halfRank(r.rank_share30!),
      }))
      .sort((a, b) => b.scoreKey - a.scoreKey || a.id.localeCompare(b.id));
    const k = Math.ceil(sorted.length / 10),
      cutoff = k ? sorted[k - 1].scoreKey : null;
    return {
      step,
      weight_grapi: 1 - step / 4,
      k,
      rows: sorted.map((r, i) => ({
        ...r,
        rank: i + 1,
        score: (r.scoreKey * 50) / all.length / 4,
      })),
      cutoff,
      ties: sorted.filter((r) => r.scoreKey === cutoff).map((r) => r.id),
      top: sorted.slice(0, k).map((r) => r.id),
      inclusive: sorted
        .filter((r) => cutoff !== null && r.scoreKey >= cutoff)
        .map((r) => r.id),
    };
  });
  return {
    eligible: eligible.length,
    excluded: rows.filter((r) => r.county === county).length - eligible.length,
    sets,
  };
}
export function csv(records: Record<string, unknown>[]) {
  if (!records.length) return "";
  const keys = Object.keys(records[0]);
  const cell = (v: unknown) => {
    let s = v == null ? "" : String(v);

    if (!finite(v) && /^[=+\-@\t\r\n]/.test(s)) s = "'" + s;
    return '"' + s.replaceAll('"', '""') + '"';
  };
  return (
    [
      keys.map(cell).join(","),
      ...records.map((r) => keys.map((k) => cell(r[k])).join(",")),
    ].join("\r\n") + "\r\n"
  );
}
export function download(
  name: string,
  content: string,
  type = "application/json",
) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export const useCodes: Record<string, string> = {
  "001": "Single family",
  "002": "Manufactured / mobile home",
  "003": "Multifamily · 10+ units",
  "004": "Condominium",
  "005": "Cooperative",
  "008": "Multifamily · fewer than 10 units",
};

export function noHomeCount(n: number): string {
  if (n === 0) return "Every parcel here has a home count.";
  return (
    (n === 1 ? "1 parcel has" : n.toLocaleString("en-US") + " parcels have") +
    " no home count. We leave those blank instead of counting them as zero."
  );
}
