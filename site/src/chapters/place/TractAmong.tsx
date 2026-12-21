import { useMemo } from "react";
import { useWorkspace } from "../../workspace";
import { Figure } from "../../ui/Bits";
import { FillRows, RowPager, useRows } from "../../ui/Rows";
import { cap, fmt, short } from "../../lib/analysis";
import { comparisonEntries } from "../../lib/compare";
import { onePlace } from "../../lib/example";
import { ordinal, standing } from "../../lib/standing";
import { useSize } from "../../hooks";
import type { Example } from "./useExample";

export function TractAmong({ ex }: { ex: Example }) {
  const { data, rows } = useWorkspace();
  const [box, { width }] = useSize<HTMLDivElement>();
  const tract = ex.tract!;
  const metric = ex.eg.threshold === 50 ? "share50_pct" : "share30_pct";
  const county = useMemo(() => rows.filter((r) => r.county === tract.county), [rows, tract.county]);
  const place = useMemo(
    () =>
      standing(
        comparisonEntries(rows, data.uncertainty, county.map((r) => r.tract_geoid), metric),
        tract.tract_geoid,
      ),
    [rows, data.uncertainty, county, metric, tract.tract_geoid],
  );
  const mine = place.mine;
  const table = useRows(place.ordered, {
    reset: tract.tract_geoid + metric,
    show: place.ordered.findIndex((e) => e.id === tract.tract_geoid),
  });
  const period =
    typeof tract.context.acs_vintage === "string"
      ? tract.context.acs_vintage.replace("-", "–")
      : "period unavailable";

  const m = { l: 10, r: 10 };
  const height = 104;
  const x = (v: number) => m.l + (Math.min(100, Math.max(0, v)) / 100) * (width - m.l - m.r);
  const base = 66;
  const labelLeft = mine ? x(mine.estimate!) > width - 150 : false;

  return (
    <Figure
      className="among"
      label={
        <>
          <i className="dot" style={{ ["--sw" as string]: "var(--src-acs)" }} /> Census survey · ACS{" "}
          {period} · {cap(tract.county)} County
        </>
      }
      title={`Tract ${short(tract.tract_geoid)} beside the county's other tracts`}
      foot={
        <>
          Chapter 4, Compare places, puts every tract on a map with four more measures.
          You'll reach it by scrolling on.
        </>
      }
    >
      {!mine ? (
        <p className="small">
          The survey has no estimate at {ex.eg.threshold}% for this tract, so it can't be placed
          among the others.
        </p>
      ) : (
        <>
          <p className="among-say">
            Tract {short(tract.tract_geoid)} has the <b>{ordinal(place.position!)}-highest</b> share
            of renter households spending at least {ex.eg.threshold}% of income on rent, out of{" "}
            <b>{fmt(place.ordered.length)}</b> {cap(tract.county)} County tracts with an estimate
            {place.tied > 0 && ` (tied with ${fmt(place.tied)} other${place.tied === 1 ? "" : "s"})`}
            .
          </p>
          <div ref={box} className="among-plot">
            {width > 0 && (
              <svg
                width={width}
                height={height}
                viewBox={`0 0 ${width} ${height}`}
                role="img"
                aria-label={`Each mark is one tract's estimate on a line from 0 to 100 percent. Tract ${short(tract.tract_geoid)} is at ${onePlace(mine.estimate)}. The table below lists every tract.`}
              >
                {mine.low != null && mine.high != null && (
                  <rect
                    x={x(mine.low)}
                    y={base - 30}
                    width={Math.max(1, x(mine.high) - x(mine.low))}
                    height={30}
                    className="among-band"
                  />
                )}
                <line x1={m.l} x2={width - m.r} y1={base} y2={base} className="ax-strong" />
                {[0, 25, 50, 75, 100].map((p) => (
                  <g key={p}>
                    <line x1={x(p)} x2={x(p)} y1={base} y2={base + 6} className="ax-strong" />
                    <text
                      x={x(p)}
                      y={base + 20}
                      textAnchor={p === 0 ? "start" : p === 100 ? "end" : "middle"}
                      className="ax-text"
                    >
                      {p}%
                    </text>
                  </g>
                ))}
                {place.ordered
                  .filter((e) => e.id !== mine.id)
                  .map((e) => (
                    <line
                      key={e.id}
                      x1={x(e.estimate!)}
                      x2={x(e.estimate!)}
                      y1={base - 20}
                      y2={base}
                      className="among-tick"
                    />
                  ))}
                <line x1={x(mine.estimate!)} x2={x(mine.estimate!)} y1={base - 40} y2={base} className="among-mine" />
                <circle cx={x(mine.estimate!)} cy={base - 40} r={4.5} className="among-mine-dot" />
                <text
                  x={x(mine.estimate!) + (labelLeft ? -9 : 9)}
                  y={base - 44}
                  textAnchor={labelLeft ? "end" : "start"}
                  className="an-text an-strong an-halo"
                >
                  Tract {short(tract.tract_geoid)} · {onePlace(mine.estimate)}
                </text>
              </svg>
            )}
          </div>
          <ul className="legend among-legend">
            <li>
              <i className="among-key-tick" /> one tract's estimate
            </li>
            <li>
              <i className="among-key-mine" /> this tract
            </li>
            {mine.low != null && (
              <li>
                <i className="sw among-key-band" /> this tract's 90% interval
              </li>
            )}
          </ul>
          {place.overlapping != null && (
            <p className="limit">
              <b>What the position can't tell us.</b> This tract's range ({onePlace(mine.low)} to{" "}
              {onePlace(mine.high)}) overlaps the range of {fmt(place.overlapping)} of the{" "}
              {fmt(place.comparable)} other tracts that have one. Between this tract and any
              of those, the survey can't say which is really higher.
            </p>
          )}
          <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Every tract's estimate, highest first">
            <table className="tbl">
              <caption>
                Every {cap(tract.county)} County tract with an estimate, highest first. The page
                with tract {short(tract.tract_geoid)} is shown first.
              </caption>
              <thead>
                <tr>
                  <th className="n">Position</th>
                  <th>Tract</th>
                  <th className="n">Share</th>
                  <th className="n">90% interval</th>
                </tr>
              </thead>
              <tbody>
                {table.rows.map((e) => (
                  <tr key={e.id} aria-selected={e.id === mine.id}>
                    <td className="n">
                      {1 + place.ordered.filter((o) => o.estimate! > e.estimate!).length}
                    </td>
                    <th>
                      Tract {short(e.id)}
                      {e.id === mine.id && <span className="tbl-sub">this example</span>}
                    </th>
                    <td className="n">{onePlace(e.estimate)}</td>
                    <td className="n">
                      {e.low != null && e.high != null
                        ? onePlace(e.low) + " to " + onePlace(e.high)
                        : "None published"}
                    </td>
                  </tr>
                ))}
                <FillRows rows={table} cols={4} />
              </tbody>
            </table>
          </div>
          <RowPager rows={table} label="Pages of tracts" unit="tracts" />
          {place.withoutEstimate > 0 && (
            <p className="note">
              {fmt(place.withoutEstimate)} more {place.withoutEstimate === 1 ? "tract has" : "tracts have"}{" "}
              no estimate at this threshold and {place.withoutEstimate === 1 ? "isn't" : "aren't"} placed.
            </p>
          )}
        </>
      )}
    </Figure>
  );
}
