import type { ComparisonEntry } from "./compare.ts";

export type Standing = {

  ordered: ComparisonEntry[];

  mine: ComparisonEntry | null;

  position: number | null;

  tied: number;

  withoutEstimate: number;

  overlapping: number | null;

  comparable: number;
};

export const rangesOverlap = (
  a: { low: number; high: number },
  b: { low: number; high: number },
) => a.low <= b.high && b.low <= a.high;

export function standing(entries: readonly ComparisonEntry[], id: string): Standing {
  const ordered = entries
    .filter((e) => e.estimate != null)
    .sort((a, b) => b.estimate! - a.estimate! || a.id.localeCompare(b.id));
  const mine = ordered.find((e) => e.id === id) ?? null;
  const others = ordered.filter((e) => e.id !== id);
  const ranged = others.filter((e) => e.low != null && e.high != null);
  return {
    ordered,
    mine,
    position: mine ? 1 + ordered.filter((e) => e.estimate! > mine.estimate!).length : null,
    tied: mine ? others.filter((e) => e.estimate === mine.estimate).length : 0,
    withoutEstimate: entries.length - ordered.length,
    overlapping:
      mine && mine.low != null && mine.high != null
        ? ranged.filter((e) =>
            rangesOverlap(
              { low: mine.low!, high: mine.high! },
              { low: e.low!, high: e.high! },
            ),
          ).length
        : null,
    comparable: ranged.length,
  };
}

export function ordinal(n: number) {
  const tens = n % 100;
  if (tens >= 11 && tens <= 13) return n + "th";
  return n + (["th", "st", "nd", "rd"][n % 10] ?? "th");
}
