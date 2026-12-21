import { useMemo, useState } from "react";
import { useWorkspace } from "../../workspace";
import { Figure } from "../../ui/Bits";
import { cap, csv, download, fmt, pct, short } from "../../lib/analysis";
import { ownershipComparison } from "../../lib/ownershipComparison";
import { useSize } from "../../hooks";
import { FillRows, RowPager, useRows } from "../../ui/Rows";

export function IndexScatter() {
  const { data, rows, state, set, selectTract } = useWorkspace();
  const [box, { width }] = useSize<HTMLDivElement>();
  const [hover, setHover] = useState<string | null>(null);
  const denominator = state.ownershipDenominator || "all";
  const points = useMemo(
    () => ownershipComparison(rows, state.county, denominator),
    [rows, state.county, denominator],
  );
  const plotted = points.filter((p) => p.index !== null && p.businessShare !== null);
  const table = useRows(points, {
    reset: state.county + denominator,
    show: points.findIndex((p) => p.id === state.tract),
  });
  const height = Math.min(460, Math.max(300, Math.round(width * 0.58)));
  const m = { l: 52, r: 16, t: 14, b: 44 };
  const x = (v: number) => m.l + (v / 100) * (width - m.l - m.r);
  const y = (v: number) => height - m.b - (v / 100) * (height - m.t - m.b);
  const focus = plotted.find((p) => p.id === (hover ?? state.tract));
  return (
    <Figure
      className="scatter"
      label={`${cap(state.county)} County · Census survey and property roll, side by side`}
      title="Are rent burden and business-recorded parcels high in the same tracts?"
      tools={
        <label className="field">
          <span>Business share is out of</span>
          <select
            value={denominator}
            onChange={(e) => set({ ownershipDenominator: e.target.value as "all" | "classified" })}
          >
            <option value="all">All housing parcels</option>
            <option value="classified">Parcels with a known owner type</option>
          </select>
        </label>
      }
      foot={
        <>
          Across is our rent-burden index, a 0-to-100 score that averages where a tract
          ranks on two rent-burden measures; the next part explains it.{" "}
          {fmt(plotted.length)} of {fmt(points.length)} tracts are plotted;{" "}
          {fmt(points.length - plotted.length)} are missing one of the two values. A
          pattern here shows where the two measures line up. It can't show that one
          causes the other, and no trend line is drawn.
        </>
      }
    >
      <div ref={box} className="scatter-plot">
        {width > 0 && (
          <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Scatter plot of the rent-burden index against the share of housing parcels recorded to a business. The table below lists every tract.">
            <rect x={m.l} y={m.t} width={Math.max(0, width - m.l - m.r)} height={height - m.t - m.b} className="plot-well" />
            {[0, 25, 50, 75, 100].map((t) => (
              <g key={t}>
                <line x1={x(t)} x2={x(t)} y1={m.t} y2={height - m.b} className="ax-line" />
                <line x1={m.l} x2={width - m.r} y1={y(t)} y2={y(t)} className="ax-line" />
                <text x={x(t)} y={height - m.b + 16} textAnchor="middle" className="ax-text">
                  {t}
                </text>
                <text x={m.l - 8} y={y(t) + 4} textAnchor="end" className="ax-text">
                  {t}%
                </text>
              </g>
            ))}
            <text x={m.l} y={height - 6} className="ax-text">
              Rent-burden index (0 to 100) →
            </text>
            <text x={m.l - 44} y={m.t + 2} className="ax-text" transform={`rotate(-90 ${m.l - 44} ${m.t + 2})`} textAnchor="end">
              Parcels recorded to a business ↑
            </text>
            {plotted.map((p) => (
              <circle
                key={p.id}
                cx={x(p.index!)}
                cy={y(p.businessShare!)}
                r={p.id === state.tract ? 7 : 5}
                className={"scatter-dot" + (p.id === state.tract ? " is-selected" : "")}
                onMouseEnter={() => setHover(p.id)}
                onMouseLeave={() => setHover(null)}
                onClick={() => selectTract(p.id)}
              />
            ))}
            {focus && (
              <g pointerEvents="none">
                <text
                  x={x(focus.index!) + (focus.index! > 70 ? -10 : 10)}
                  y={y(focus.businessShare!) - 10}
                  textAnchor={focus.index! > 70 ? "end" : "start"}
                  className="an-text an-strong an-halo"
                >
                  Tract {short(focus.id)} · index {fmt(focus.index, 1)} · {pct(focus.businessShare)}
                </text>
              </g>
            )}
          </svg>
        )}
      </div>
      <details className="more">
        <summary>Every tract's pair of values, and the missing ones ({fmt(points.length)} tracts)</summary>
        <div className="more-body">
          <button
            type="button"
            className="btn sm quiet"
            onClick={() =>
              download(
                `flhouse-${state.county}-index-business-share.csv`,
                csv(
                  points.map((p) => ({
                    release_id: data.release_id,
                    county: state.county,
                    tract_geoid: p.id,
                    index_score: p.index,
                    business_parcels: p.business,
                    parcel_denominator: p.base,
                    denominator_basis: denominator,
                    business_share_pct: p.businessShare,
                    unknown_owner_type_parcels: p.unknown,
                    computable_households: p.households,
                  })),
                ),
                "text/csv",
              )
            }
          >
            Download these pairs (CSV)
          </button>
          <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Index and business share by tract">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Tract</th>
                  <th className="n">Index</th>
                  <th className="n">Business parcels</th>
                  <th className="n">Out of</th>
                  <th className="n">Share</th>
                </tr>
              </thead>
              <tbody>
                {table.rows.map((p) => (
                  <tr key={p.id} aria-selected={p.id === state.tract}>
                    <th>
                      <button type="button" className="linkish" onClick={() => selectTract(p.id)}>
                        Tract {short(p.id)}
                      </button>
                    </th>
                    <td className="n">{p.index == null ? "Unavailable" : fmt(p.index, 1)}</td>
                    <td className="n">{fmt(p.business)}</td>
                    <td className="n">{fmt(p.base)}</td>
                    <td className="n">{pct(p.businessShare)}</td>
                  </tr>
                ))}
                <FillRows rows={table} cols={5} />
              </tbody>
            </table>
          </div>
          <RowPager rows={table} label="Pages of tracts" unit="tracts" />
        </div>
      </details>
    </Figure>
  );
}
