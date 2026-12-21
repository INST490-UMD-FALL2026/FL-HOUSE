import { useMemo } from "react";
import { fmt } from "../../lib/analysis";
import {
  gridX,
  householdGrid,
  onePlace,
  thresholdEvidence,
  type Estimate,
  type Threshold,
} from "../../lib/example";
import { useSize } from "../../hooks";

function squares(from: number, to: number, rows: number, cell: number, offsetX = 0) {
  const size = Math.max(1, cell - 1);
  let d = "";
  for (let i = from; i < to; i++) {
    const x = offsetX + Math.floor(i / rows) * cell;
    const y = (i % rows) * cell;
    d += `M${x} ${y}h${size}v${size}h${-size}Z`;
  }
  return d;
}

export function HouseholdFigure({
  uncertainty,
  excluded,
  threshold,
  stage,
  fit,
}: {
  uncertainty: Estimate;
  excluded: number | null;
  threshold: Threshold;
  stage: number;

  fit?: number;
}) {
  const [box, { width }] = useSize<HTMLDivElement>();
  const values = thresholdEvidence(uncertainty, threshold);
  const v30 = values[0];
  const v50 = values[1];
  const active = threshold === 30 ? v30 : v50;
  const rows = width && width < 560 ? 36 : 26;
  const grid = useMemo(
    () =>
      householdGrid(
        uncertainty.denominator,
        v30.estimate == null ? 0 : v30.numerator,
        v50.estimate == null ? 0 : v50.numerator,
        excluded ?? 0,
        rows,
      ),
    [uncertainty.denominator, v30.estimate, v30.numerator, v50.estimate, v50.numerator, excluded, rows],
  );
  const excludedColumns = grid.excluded ? Math.ceil(grid.excluded / rows) + 2 : 0;
  const tallest = fit == null ? 10 : Math.max(4, Math.min(10, Math.floor(fit / rows)));
  const cell = width
    ? Math.max(3, Math.min(tallest, Math.floor((width - 4) / Math.max(1, grid.columns + excludedColumns))))
    : 0;
  const paths = useMemo(
    () =>
      cell
        ? {
            at50: squares(0, grid.at50, rows, cell),
            at30: squares(grid.at50, grid.at30, rows, cell),
            rest: squares(grid.at30, grid.total, rows, cell),
            excluded: squares(0, grid.excluded, rows, cell, (grid.columns + 2) * cell),
          }
        : null,
    [grid, rows, cell],
  );

  if (!uncertainty.denominator)
    return (
      <div ref={box} className="hh">
        <p className="state">
          The survey estimates no renter households with a computable rent-to-income
          ratio in this tract, so there is nothing to draw.
        </p>
      </div>
    );

  const gridW = (grid.total / rows) * cell;
  const gridH = rows * cell;
  const top = 92;
  const x = (pct: number) => gridX(grid, pct) * cell;
  const narrow = width < 560;
  const lines = [
    {
      show: true,
      y: 16,
      to: gridW,
      text: narrow
        ? `All ${fmt(uncertainty.denominator)} households in the calculation`
        : `All ${fmt(uncertainty.denominator)} renter households in the calculation`,
      end: "100%",
      strong: false,
    },
    {
      show: stage >= 1 && v30.estimate != null,
      y: 44,
      to: x(v30.estimate ?? 0),
      text: `At least 30% of income · ${fmt(v30.numerator)} households · ${onePlace(v30.estimate)}`,
      end: "",
      strong: threshold === 30,
    },
    {
      show: stage >= 2 && v50.estimate != null,
      y: 72,
      to: x(v50.estimate ?? 0),
      text: `At least 50% · ${fmt(v50.numerator)} households · ${onePlace(v50.estimate)}`,
      end: "",
      strong: threshold === 50,
    },
  ];
  const band =
    stage >= 3 && active.low != null && active.high != null
      ? {
          from: Math.max(0, x(Math.max(0, active.low))),
          to: Math.min(gridW, x(Math.min(100, active.high))),
        }
      : null;
  const height = top + gridH + 64;

  return (
    <div ref={box} className="hh">
      {paths && (
        <svg
          width={width}
          height={height}
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label={
            `Each square is ${grid.per === 1 ? "one household" : grid.per + " households"}. ` +
            `${fmt(uncertainty.denominator)} renter households are in the calculation. ` +
            (v30.estimate != null
              ? `${fmt(v30.numerator)} of them, ${onePlace(v30.estimate)}, spend at least 30% of income on rent. `
              : "") +
            (v50.estimate != null
              ? `${fmt(v50.numerator)}, ${onePlace(v50.estimate)}, spend at least 50%; they are part of the 30% group. `
              : "") +
            (active.low != null
              ? `The 90% interval for the selected threshold runs from ${onePlace(active.low)} to ${onePlace(active.high)}.`
              : "")
          }
        >
          {lines.map(
            (line, i) =>
              line.show && (
                <g key={i} className={"hh-dim" + (line.strong ? " is-strong" : "")}>
                  <line x1={0} x2={Math.max(2, line.to)} y1={line.y + 8} y2={line.y + 8} />
                  <line x1={0.5} x2={0.5} y1={line.y + 3} y2={line.y + 13} />
                  <line
                    x1={Math.max(2, line.to) - 0.5}
                    x2={Math.max(2, line.to) - 0.5}
                    y1={line.y + 3}
                    y2={line.y + 13}
                  />
                  <text x={0} y={line.y} className="an-text">
                    {line.text}
                  </text>
                  {line.end && !narrow && (
                    <text x={line.to} y={line.y} textAnchor="end" className="an-text an-strong">
                      {line.end}
                    </text>
                  )}
                </g>
              ),
          )}
          <g transform={`translate(0 ${top})`}>
            <path d={paths.rest} className="hh-rest" />
            <path d={paths.at30} className={"hh-30" + (stage >= 1 ? " is-on" : "")} />
            <path
              d={paths.at50}
              className={"hh-50" + (stage >= 2 ? " is-on" : stage >= 1 ? " is-30" : "")}
            />
            {grid.excluded > 0 && <path d={paths.excluded} className="hh-out" />}
            {band && (
              <g className="hh-band">
                <rect x={band.from} y={-4} width={Math.max(1, band.to - band.from)} height={gridH + 8} />
                <line x1={band.from} x2={band.from} y1={-4} y2={gridH + 4} />
                <line x1={band.to} x2={band.to} y1={-4} y2={gridH + 4} />
              </g>
            )}
            {}
            <g transform={`translate(0 ${gridH + 8})`}>
              <line x1={0} x2={gridW} y1={0} y2={0} className="ax-strong" />
              {[0, 25, 50, 75, 100].map((p) => (
                <g key={p} transform={`translate(${x(p)} 0)`}>
                  <line y1={0} y2={5} className="ax-strong" />
                  <text
                    y={18}
                    textAnchor={p === 0 ? "start" : p === 100 ? "end" : "middle"}
                    className="ax-text"
                  >
                    {p}%
                  </text>
                </g>
              ))}
              {band && (
                <text
                  x={Math.min(gridW, Math.max(0, (band.from + band.to) / 2))}
                  y={40}
                  textAnchor="middle"
                  className="an-text an-strong"
                >
                  90% interval · {onePlace(active.low)} to {onePlace(active.high)}
                </text>
              )}
            </g>
          </g>
        </svg>
      )}
      <ul className="legend hh-legend">
        <li>
          <i className="sw" style={{ ["--sw" as string]: "var(--data)" }} /> at least 50% of income
        </li>
        <li>
          <i className="sw" style={{ ["--sw" as string]: "var(--data-mid)" }} /> 30% to 50%
        </li>
        <li>
          <i className="sw sw-edge" style={{ ["--sw" as string]: "var(--data-light)" }} /> under 30%
        </li>
        {grid.excluded > 0 && (
          <li>
            <i className="sw hh-sw-out" /> {fmt(excluded ?? 0)} left out of the calculation
          </li>
        )}
        <li>
          <i className="sw hh-sw-band" /> 90% interval
        </li>
        <li className="muted">
          One square = {grid.per === 1 ? "1 estimated household" : grid.per + " estimated households"}
        </li>
      </ul>
    </div>
  );
}
