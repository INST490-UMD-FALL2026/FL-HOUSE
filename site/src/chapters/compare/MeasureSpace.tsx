import { useMemo, useState } from "react";
import { useWorkspace } from "../../workspace";
import { Figure } from "../../ui/Bits";
import { cap, fmt, pct, short } from "../../lib/analysis";
import { depth, project, type Camera } from "../../lib/axo";
import { useSize } from "../../hooks";
import { FillRows, RowPager, useRows } from "../../ui/Rows";

const SIZE = 100;

export function MeasureSpace() {
  const { rows, state, selectTract } = useWorkspace();
  const [box, { width }] = useSize<HTMLDivElement>();
  const [turn, setTurn] = useState(-35);
  const [hover, setHover] = useState<string | null>(null);
  const county = useMemo(() => rows.filter((r) => r.county === state.county), [rows, state.county]);
  const points = useMemo(
    () =>
      county.filter(
        (r) => r.share30_pct != null && r.business_pct != null && r.b25070_denominator != null,
      ),
    [county],
  );
  const most = Math.max(1, ...points.map((r) => r.b25070_denominator!));
  const table = useRows(points, {
    reset: state.county,
    show: points.findIndex((r) => r.tract_geoid === state.tract),
  });
  const height = Math.min(600, Math.max(320, Math.round(width * 0.74)));

  const angle = { yaw: (turn * Math.PI) / 180, pitch: (24 * Math.PI) / 180 };
  const unit: Camera = { ...angle, scale: 1, ox: 0, oy: 0 };
  const corners = [0, SIZE].flatMap((x) =>
    [0, SIZE].flatMap((y) => [0, SIZE].map((z) => project(unit, [x - SIZE / 2, y - SIZE / 2, z]))),
  );
  const xs = corners.map((c) => c[0]);
  const ys = corners.map((c) => c[1]);
  const room = { side: width < 520 ? 56 : 96, top: 34, bottom: 44 };
  const spanX = Math.max(...xs) - Math.min(...xs);
  const spanY = Math.max(...ys) - Math.min(...ys);
  const scale = Math.max(
    0.5,
    Math.min((width - room.side * 2) / spanX, (height - room.top - room.bottom) / spanY),
  );
  const camera: Camera = {
    ...angle,
    scale,
    ox: width / 2 - ((Math.max(...xs) + Math.min(...xs)) / 2) * scale,
    oy: room.top + (height - room.top - room.bottom) / 2 - ((Math.max(...ys) + Math.min(...ys)) / 2) * scale,
  };

  const at = (x: number, y: number, z: number) => project(camera, [x - SIZE / 2, y - SIZE / 2, z]);
  const line = (a: [number, number, number], b: [number, number, number], cls: string, key: string) => {
    const p = at(...a);
    const q = at(...b);
    return <line key={key} x1={p[0]} y1={p[1]} x2={q[0]} y2={q[1]} className={cls} />;
  };
  const drawn = points
    .map((r) => {
      const x = r.share30_pct!;
      const y = (r.b25070_denominator! / most) * SIZE;
      const z = r.business_pct!;
      return { r, top: at(x, y, z), foot: at(x, y, 0), d: depth(camera, [x - SIZE / 2, y - SIZE / 2, z]) };
    })
    .sort((a, b) => a.d - b.d);
  const focus = drawn.find((p) => p.r.tract_geoid === (hover ?? state.tract));

  const nearY = at(SIZE / 2, SIZE, 0)[1] > at(SIZE / 2, 0, 0)[1] ? SIZE : 0;
  const nearX = at(SIZE, SIZE / 2, 0)[1] > at(0, SIZE / 2, 0)[1] ? SIZE : 0;
  const out = (edge: number, by: number) => (edge === 0 ? -by : SIZE + by);
  const label = (text: string, p: [number, number, number], anchor?: "start" | "middle" | "end") => {
    let [x, y] = at(...p);
    let side = anchor ?? (x < camera.ox - 4 ? "end" : x > camera.ox + 4 ? "start" : "middle");

    const long = text.length * 6.4;
    if (side === "end" && x - long < 2) [side, x] = ["start", 2];
    if (side === "start" && x + long > width - 2) [side, x] = ["end", width - 2];
    return (
      <text x={x} y={y + 4} textAnchor={side} className="ax-text">
        {text}
      </text>
    );
  };

  const chosen = county.find((r) => r.tract_geoid === (hover ?? state.tract));
  return (
    <Figure
      className="space"
      label={`${cap(state.county)} County · ${fmt(points.length)} of ${fmt(county.length)} tracts have all three values`}
      title="Three measures for every tract, in one view you can turn"
      tools={
        <div className="seg" role="group" aria-label="Turn the view">
          <button type="button" onClick={() => setTurn((t) => t - 15)} aria-label="Turn left">
            ⟲ Turn
          </button>
          <button type="button" onClick={() => setTurn(-35)}>
            Reset
          </button>
          <button type="button" onClick={() => setTurn((t) => t + 15)} aria-label="Turn right">
            Turn ⟳
          </button>
        </div>
      }
      foot={
        <>
          One dot is one tract. Each measure starts at zero in the corner where the three
          dark lines meet. A view with depth makes exact comparison harder, so use
          it to spot groups and outliers, then read the values in the table. The business
          share here is always out of all housing parcels.
        </>
      }
    >
      <div className="space-grid">
      <div ref={box} className="space-plot">
        {width > 0 && (
          <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label="A three-dimensional view of rent burden, business-recorded parcels and renter households for each tract. The table below lists every value.">
            {[0, 25, 50, 75, 100].flatMap((t) => [
              line([t, 0, 0], [t, SIZE, 0], "ax-line", "gx" + t),
              line([0, t, 0], [SIZE, t, 0], "ax-line", "gy" + t),
            ])}
            {line([0, 0, 0], [0, 0, SIZE], "ax-strong", "z0")}
            {line([0, SIZE, 0], [0, SIZE, SIZE], "ax-line", "z1")}
            {line([SIZE, 0, 0], [SIZE, 0, SIZE], "ax-line", "z2")}
            {line([0, 0, 0], [SIZE, 0, 0], "ax-strong", "x0")}
            {line([0, 0, 0], [0, SIZE, 0], "ax-strong", "y0")}
            {label("Rent burden", [SIZE / 2, out(nearY, 16), 0])}
            {label("100%", [SIZE, out(nearY, 6), 0])}
            {label("Renter households", [out(nearX, 16), SIZE / 2, 0])}
            {label(fmt(most), [out(nearX, 6), SIZE, 0])}
            {label("Business share", [0, 0, SIZE + 9], "middle")}
            {label("100%", [0, 0, SIZE], "end")}
            {drawn.map(({ r, top, foot }) => {
              const selected = r.tract_geoid === state.tract;
              return (
                <g
                  key={r.tract_geoid}
                  className={"space-point" + (selected ? " is-selected" : "")}
                  onMouseEnter={() => setHover(r.tract_geoid)}
                  onMouseLeave={() => setHover(null)}
                  onClick={() => selectTract(r.tract_geoid)}
                >
                  <line x1={foot[0]} y1={foot[1]} x2={top[0]} y2={top[1]} className="space-stem" />
                  <circle cx={top[0]} cy={top[1]} r={selected ? 6.5 : 4.5} />
                </g>
              );
            })}
            {focus && (
              <text x={focus.top[0] + 10} y={focus.top[1] - 10} className="an-text an-strong an-halo" pointerEvents="none">
                Tract {short(focus.r.tract_geoid)}
              </text>
            )}
          </svg>
        )}
      </div>
      <div className="space-key">
        <p className="label">How to read the box</p>
        <dl className="kv">
          <dt>Across</dt>
          <dd>Rent burden: the share of renter households spending 30% or more of income on rent.</dd>
          <dt>Up</dt>
          <dd>Business share: the share of housing parcels recorded to a business.</dd>
          <dt>Front to back</dt>
          <dd>
            Renter households the rent estimate is based on, from 0 to {fmt(most)}. Fewer households
            means a shakier estimate.
          </dd>
        </dl>
        {chosen && (
          <>
            <p className="label space-key-tract">
              <i
                className="dot"
                style={{ ["--sw" as string]: chosen.tract_geoid === state.tract ? "var(--signal)" : "var(--src-acs)" }}
              />{" "}
              Tract {short(chosen.tract_geoid)}
              {chosen.tract_geoid === state.tract ? " · selected" : ""}
            </p>
            <dl className="kv">
              <dt>Rent burden</dt>
              <dd className="num">{pct(chosen.share30_pct)}</dd>
              <dt>Business share</dt>
              <dd className="num">{pct(chosen.business_pct)}</dd>
              <dt>Renter households</dt>
              <dd className="num">{fmt(chosen.b25070_denominator)}</dd>
            </dl>
            {!points.includes(chosen) && (
              <p className="note">This tract is missing one of the three values, so it has no dot.</p>
            )}
          </>
        )}
      </div>
      </div>
      <details className="more">
        <summary>The three values for each tract ({fmt(points.length)} tracts)</summary>
        <div className="more-body">
          <div className="tbl-scroll tract-table-scroll" tabIndex={0} role="region" aria-label="Three measures by tract">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Tract</th>
                  <th className="n">Rent burden at 30% or more</th>
                  <th className="n">Recorded to a business</th>
                  <th className="n">Renter households in the calculation</th>
                </tr>
              </thead>
              <tbody>
                {table.rows.map((r) => (
                  <tr key={r.tract_geoid} aria-selected={r.tract_geoid === state.tract}>
                    <th>
                      <button type="button" className="linkish" onClick={() => selectTract(r.tract_geoid)}>
                        Tract {short(r.tract_geoid)}
                      </button>
                    </th>
                    <td className="n">{pct(r.share30_pct)}</td>
                    <td className="n">{pct(r.business_pct)}</td>
                    <td className="n">{fmt(r.b25070_denominator)}</td>
                  </tr>
                ))}
                <FillRows rows={table} cols={4} />
              </tbody>
            </table>
          </div>
          <RowPager rows={table} label="Pages of tracts" unit="tracts" />
        </div>
      </details>
    </Figure>
  );
}
