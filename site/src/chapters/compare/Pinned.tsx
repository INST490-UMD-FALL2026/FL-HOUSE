import { useState } from "react";
import { useWorkspace } from "../../workspace";
import { Figure } from "../../ui/Bits";
import { cap, fmt, short } from "../../lib/analysis";
import { comparisonEntries, comparisonMeasure } from "../../lib/compare";
import {
  comparisonBriefHTML,
  openComparisonBrief,
  saveComparisonBrief,
} from "../../lib/comparisonBrief";
import { useSize } from "../../hooks";
import { layerOf } from "../../lib/layers";
import { told } from "../../lib/failure";

export function Pinned() {
  const { data, rows, state, selectTract, pin } = useWorkspace();
  const [box, { width }] = useSize<HTMLDivElement>();
  const [notice, setNotice] = useState("");
  const layer = layerOf(state);

  const metric = layer === "share50_pct" || layer === "business_pct" ? layer : layer === "share30_pct" ? layer : state.metric === "business_pct" ? "share30_pct" : state.metric;
  const measure = comparisonMeasure(metric, state.ownershipDenominator);
  const entries = comparisonEntries(rows, data.uncertainty, state.pins, metric, state.ownershipDenominator);
  if (!state.pins.length)
    return (
      <div className="pinned-empty">
        <p className="label">Comparison · 0 of 3</p>
        <p className="small">
          Add up to three tracts with “Add to the comparison” to line them up here with
          their margins of error.
        </p>
      </div>
    );
  const narrow = width < 560;
  const left = narrow ? 6 : 150;
  const right = 64;
  const plot = Math.max(120, width - left - right);
  const x = (v: number) => left + (Math.min(100, Math.max(0, v)) / 100) * plot;
  const rowH = narrow ? 62 : 46;
  const height = 34 + entries.length * rowH;
  function brief(save: boolean) {
    setNotice("");
    try {
      const html = comparisonBriefHTML({
        entries,
        metric,
        measure,
        selection: state,
        capturedAt: typeof data.meta.captured_at === "string" ? data.meta.captured_at : undefined,
        origin: window.location.origin,
      });
      if (save) saveComparisonBrief(html);
      else if (!openComparisonBrief(html))
        setNotice("Your browser blocked the new tab. Use “Save as a file” instead.");
    } catch (e) {
      setNotice(told(e, "The comparison page"));
    }
  }
  return (
    <Figure
      className="pinned"
      label={`Comparison · ${state.pins.length} of 3 · ${measure.source}`}
      title={measure.title}
      tools={
        <>
          <button type="button" className="btn sm" onClick={() => brief(false)}>
            Open a printable one-page comparison
          </button>
          <button type="button" className="btn sm quiet" onClick={() => brief(true)}>
            Save as a file
          </button>
        </>
      }
      foot={
        measure.survey ? (
          <>
            The bar on each row is the 90% interval. When two intervals overlap, the
            survey can't say which tract is really higher. Changing the records filters
            further down doesn't change these values.
          </>
        ) : (
          <>These are counts from the property roll, so they have no survey interval.</>
        )
      }
    >
      <div ref={box}>
        {width > 0 && (
          <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={measure.title + " for the tracts in the comparison. The table below gives the same values."}>
            {[0, 25, 50, 75, 100].map((p) => (
              <g key={p}>
                <line x1={x(p)} x2={x(p)} y1={22} y2={height - 6} className="ax-line" />
                <text x={x(p)} y={14} textAnchor="middle" className="ax-text">
                  {p}%
                </text>
              </g>
            ))}
            {entries.map((e, i) => {
              const y = 34 + i * rowH + (narrow ? rowH - 18 : rowH / 2);
              return (
                <g key={e.id} className={e.id === state.tract ? "pinned-row is-selected" : "pinned-row"}>
                  <text x={0} y={narrow ? y - 20 : y + 4} className="an-text an-strong an-halo">
                    {e.label}
                  </text>
                  {e.low != null && e.high != null && (
                    <>
                      <line x1={x(e.low)} x2={x(e.high)} y1={y} y2={y} className="pinned-range" />
                      {e.low >= 0 && <line x1={x(e.low)} x2={x(e.low)} y1={y - 7} y2={y + 7} className="pinned-cap" />}
                      {e.high <= 100 && <line x1={x(e.high)} x2={x(e.high)} y1={y - 7} y2={y + 7} className="pinned-cap" />}
                    </>
                  )}
                  {e.estimate != null ? (
                    <>
                      <circle cx={x(e.estimate)} cy={y} r={6} className="pinned-dot" />
                      <text x={left + plot + 8} y={y + 4} className="an-text an-strong">
                        {fmt(e.estimate, 1)}%
                      </text>
                    </>
                  ) : (
                    <text x={left + 6} y={y + 4} className="ax-text">
                      no estimate
                    </text>
                  )}
                </g>
              );
            })}
          </svg>
        )}
      </div>
      <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Comparison values">
        <table className="tbl">
          <thead>
            <tr>
              <th>Tract</th>
              <th className="n">Value</th>
              <th className="n">Out of</th>
              <th>{measure.survey ? "90% interval" : "Interval"}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {entries.map((e) => (
              <tr key={e.id} aria-selected={e.id === state.tract}>
                <th>
                  <button type="button" className="linkish" onClick={() => selectTract(e.id)}>
                    {e.county} County, tract {short(e.id)}
                  </button>
                </th>
                <td className="n">{e.estimate == null ? "Unavailable" : fmt(e.estimate, 1) + "%"}</td>
                <td className="n">
                  {e.denominator == null ? "Unavailable" : fmt(e.denominator)} {measure.population}
                </td>
                <td>
                  {e.low != null && e.high != null
                    ? `${fmt(e.low, 1)}% to ${fmt(e.high, 1)}%` + (e.clipped ? " (runs past the 0–100% scale)" : "")
                    : e.reason}
                </td>
                <td className="n">
                  <button type="button" className="linkish" onClick={() => pin(e.id)} aria-label={"Remove tract " + short(e.id) + " from the comparison"}>
                    Remove
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {notice && (
        <p className="small" role="alert">
          {notice}
        </p>
      )}
      <p className="sr-only">{cap(state.county)} County is the county currently on the map.</p>
    </Figure>
  );
}
