import { useMemo, useState } from "react";
import { useWorkspace } from "../../workspace";
import { Figure } from "../../ui/Bits";
import { cap, csv, download, fmt, scenarios, short } from "../../lib/analysis";
import { scenarioExportRows, sensitivityModel, stableTop } from "../../lib/ranking";
import { useSize } from "../../hooks";

const WEIGHTS = ["100 / 0", "75 / 25", "50 / 50", "25 / 75", "0 / 100"];

const PLAIN = [
  "Only the typical rent share",
  "Mostly the typical rent share",
  "Half and half (our index)",
  "Mostly the share paying 30%+",
  "Only the share paying 30%+",
];

export function Ranking() {
  const { data, rows, state, set, selectTract } = useWorkspace();
  const [box, { width }] = useSize<HTMLDivElement>();
  const [hover, setHover] = useState<string | null>(null);
  const model = useMemo(
    () => sensitivityModel(rows, state.county, state.tract, state.excludeStudents),
    [rows, state.county, state.tract, state.excludeStudents],
  );
  const stable = stableTop(model);
  const k = model.sets[0].k;
  const county = useMemo(
    () => rows.filter((r) => r.county === state.county).sort((a, b) => a.tract_geoid.localeCompare(b.tract_geoid)),
    [rows, state.county],
  );
  const maxRank = Math.max(k + 2, ...model.lines.map((l) => l.rank));
  const narrow = width < 560;
  const m = { l: 34, r: narrow ? 52 : 96, t: 30, b: narrow ? 30 : 64 };
  const height = Math.min(560, Math.max(340, 28 + maxRank * 15));
  const x = (step: number) => m.l + (step / 4) * (width - m.l - m.r);
  const y = (rank: number) => m.t + ((rank - 1) / Math.max(1, maxRank - 1)) * (height - m.t - m.b);
  const spacing = (height - m.t - m.b) / Math.max(1, maxRank - 1);
  const ids = model.visibleIds;
  const focus = hover ?? state.tract;
  const path = (id: string) =>
    model.lines
      .filter((l) => l.id === id)
      .sort((a, b) => a.step - b.step)
      .map((l, i) => (i ? "L" : "M") + x(l.step).toFixed(1) + " " + y(l.rank).toFixed(1))
      .join("");
  const status =
    model.status === "retained"
      ? null
      : model.status === "missing_ranks"
        ? "This tract is missing one of the two measures, so it can't be ranked."
        : model.status === "student_excluded"
          ? "This tract is left out because the student checkbox above is ticked."
          : model.status === "other_county"
            ? "The selected tract is in the other county."
            : null;
  return (
    <>
      <Figure
        className="ranking"
        label={`${cap(state.county)} County · ${fmt(model.eligible)} of ${fmt(model.cohort.total)} tracts can be ranked`}
        title="Where the top tracts land when the two measures are weighed five ways"
        tools={
          <>
            <label className="field">
              <span>Follow a tract</span>
              <select
                value={state.tract && county.some((r) => r.tract_geoid === state.tract) ? state.tract : ""}
                onChange={(e) => (e.target.value ? selectTract(e.target.value) : set({ tract: null }))}
              >
                <option value="">None</option>
                {county.map((r) => (
                  <option key={r.tract_geoid} value={r.tract_geoid}>
                    Tract {short(r.tract_geoid)}
                  </option>
                ))}
              </select>
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={state.excludeStudents}
                onChange={(e) => set({ excludeStudents: e.target.checked })}
              />
              Leave out tracts where a quarter or more of residents are students
            </label>
          </>
        }
        foot={
          <>
            Each column is one way of weighing the two measures, and position 1 is the
            highest score. The top tenth is {fmt(k)} tracts under each setting, and the
            dashed line marks where it ends: a tract above the dashed line is in the top
            tenth for that column. We draw a line for every tract that reaches it under at least one setting, plus the
            tract you follow. A flat line means the tract's place doesn't depend on the
            weights. A line that climbs or drops shows that the formula changed, not that
            the tract is statistically different from its neighbors.
          </>
        }
      >
        <div ref={box} className="ranking-plot">
          {width > 0 && (
            <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Rank of each top tract under five weight settings. The tables below give the same information.">
              <rect
                x={x(0)}
                y={m.t - 6}
                width={Math.max(0, x(4) - x(0))}
                height={height - m.b - m.t + 6}
                className="plot-well"
              />
              {WEIGHTS.map((w, i) => (
                <g key={w}>
                  <line x1={x(i)} x2={x(i)} y1={m.t - 6} y2={height - m.b} className="ax-line" />
                  {(!narrow || i % 2 === 0) && (
                    <text x={x(i)} y={height - m.b + 18} textAnchor="middle" className="ax-text">
                      {narrow ? w.replace(/ /g, "") : w}
                    </text>
                  )}
                  {!narrow && (
                    <text
                      x={x(i)}
                      y={height - m.b + 33}
                      textAnchor={i === 0 ? "start" : i === 4 ? "end" : "middle"}
                      className="ax-text ranking-plain"
                    >
                      {PLAIN[i]}
                    </text>
                  )}
                </g>
              ))}
              {!narrow && (
                <text x={m.l} y={height - 6} className="ax-text">
                  The numbers are the weight on the typical rent share / the weight on the share paying 30% or more
                </text>
              )}
              <line x1={m.l - 10} x2={width - m.r + 6} y1={y(k) + spacing / 2} y2={y(k) + spacing / 2} className="ranking-cut" />
              {[1, k]

                .filter((r) => !model.selected.length || Math.abs(model.selected[0].rank - r) > 1)
                .map((r) => (
                  <text key={r} x={m.l - 14} y={y(r) + 4} textAnchor="end" className="ax-text">
                    {r}
                  </text>
                ))}
              {ids
                .filter((id) => id !== focus)
                .map((id) => (
                  <path
                    key={id}
                    d={path(id)}
                    className="ranking-line"
                    onMouseEnter={() => setHover(id)}
                    onMouseLeave={() => setHover(null)}
                    onClick={() => selectTract(id)}
                  />
                ))}
              {focus && ids.includes(focus) && (
                <g>
                  <path d={path(focus)} className={"ranking-line is-focus" + (focus === state.tract ? " is-selected" : "")} />
                  {model.lines
                    .filter((l) => l.id === focus)
                    .map((l) => (
                      <g key={l.step}>
                        <circle cx={x(l.step)} cy={y(l.rank)} r={4.5} className={"ranking-dot" + (focus === state.tract ? " is-selected" : "")} />
                        <text x={x(l.step)} y={y(l.rank) - 9} textAnchor="middle" className="an-text an-strong an-halo">
                          {l.readout}
                        </text>
                      </g>
                    ))}
                </g>
              )}
              {model.lines
                .filter((l) => l.step === 4 && (spacing >= 12 || l.id === focus))
                .map((l) => (
                  <text
                    key={l.id}
                    x={x(4) + 10}
                    y={y(l.rank) + 4}
                    className={"ax-text ranking-label" + (l.id === focus ? " is-focus" : "")}
                    onMouseEnter={() => setHover(l.id)}
                    onMouseLeave={() => setHover(null)}
                    onClick={() => selectTract(l.id)}
                  >
                    {narrow ? l.label.replace("Tract ", "") : l.label}
                  </text>
                ))}
            </svg>
          )}
        </div>
        {status && <p className="limit">{status}</p>}
        {model.selected.length > 0 && (
          <div className="tbl-scroll" tabIndex={0} role="region" aria-label="The followed tract under each setting">
            <table className="tbl">
              <caption>
                Tract {short(state.tract!)} under each setting. Position 1 is the highest score in
                the county. The score runs from 0 to 100: the higher it is, the more tracts this
                one outranks on the measures being weighed. An asterisk in the chart marks a tie.
              </caption>
              <thead>
                <tr>
                  <th>How the two are weighed</th>
                  <th className="n">Position</th>
                  <th className="n">Score</th>
                  <th>Tied with</th>
                  <th>In the top tenth?</th>
                </tr>
              </thead>
              <tbody>
                {model.selected.map((s) => (
                  <tr key={s.step}>
                    <th>
                      {PLAIN[s.step]}
                      <span className="tbl-sub">{WEIGHTS[s.step]}</span>
                    </th>
                    <td className="n">{fmt(s.rank)}</td>
                    <td className="n">{fmt(s.score, 2)}</td>
                    <td>
                      {s.tieCount > 1
                        ? `${fmt(s.tieCount - 1)} other${s.tieCount > 2 ? "s" : ""} (positions ${s.tieStart}–${s.tieEnd})`
                        : "No one"}
                    </td>
                    <td>{s.fixed ? "Yes" : s.inclusive ? "Only if ties are kept" : "No"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Figure>

      <div className="ranking-facts">
        <div>
          <p className="label">Which tracts are on the list</p>
          <p>
            <b>{fmt(model.cohort.retained.length)}</b> of {cap(state.county)} County's{" "}
            <b>{fmt(model.cohort.total)}</b> tracts have both measures, so they can be ranked.
            {model.cohort.missingRanks.length > 0 && (
              <>
                {" "}
                <b>{fmt(model.cohort.missingRanks.length)}</b>{" "}
                {model.cohort.missingRanks.length === 1 ? "is missing one and has" : "are missing one and have"}{" "}
                no rank.
              </>
            )}
            {model.cohort.studentExcluded.length > 0 && (
              <>
                {" "}
                <b>{fmt(model.cohort.studentExcluded.length)}</b>{" "}
                {model.cohort.studentExcluded.length === 1 ? "is" : "are"} left out by the student
                checkbox above.
              </>
            )}
          </p>
          {[
            { title: "Ranked", list: model.cohort.retained, ids: false },

            { title: "Missing a measure, so not ranked", list: model.cohort.missingRanks, ids: true },
            { title: "Left out by the student checkbox above", list: model.cohort.studentExcluded, ids: true },
          ]
            .filter((group) => group.list.length > 0)
            .map((group) => (
              <details key={group.title} className="more">
                <summary>
                  {group.title} ({fmt(group.list.length)})
                </summary>
                <div className="more-body chips">
                  {group.list.map((row) => (
                    <button
                      key={row.tract_geoid}
                      type="button"
                      className="chip"
                      title={"GEOID " + row.tract_geoid}
                      aria-pressed={state.tract === row.tract_geoid}
                      onClick={() => selectTract(row.tract_geoid)}
                    >
                      {short(row.tract_geoid)}
                      {group.ids && <span className="chip-id"> · ID {row.tract_geoid}</span>}
                    </button>
                  ))}
                </div>
              </details>
            ))}
        </div>
        <div>
          <p className="label">The result</p>
          <p className="ranking-result">
            <b className="bignum">{fmt(stable.length)}</b>
            <span>
              of the top {fmt(k)} tracts {stable.length === 1 ? "stays" : "stay"} in the top{" "}
              {fmt(k)} all five ways.
            </span>
          </p>
          <p className="small">
            A tenth of the {fmt(model.eligible)} ranked tracts is {(model.eligible / 10).toFixed(1)},
            which we round up to {fmt(k)} tracts.{" "}
            {stable.length
              ? "The ones below make it however the two measures are weighed, so their place doesn't depend on our formula. Choose one to follow it in the chart."
              : "No tract makes it under all five settings."}
          </p>
          <div className="chips">
            {stable.map((id) => (
              <button key={id} type="button" className="chip" aria-pressed={state.tract === id} onClick={() => selectTract(id)}>
                Tract {short(id)}
              </button>
            ))}
          </div>
          {model.selected.length > 0 && (

            <p className="small ranking-following" role="status">
              <b>Following tract {short(state.tract!)}.</b> Its position under the five ways, from
              “{PLAIN[0].toLowerCase()}” to “{PLAIN[PLAIN.length - 1].toLowerCase()}”:{" "}
              {model.selected.map((s) => fmt(s.rank)).join(", ")}. The chart and the table above show
              the same tract.
            </p>
          )}
          <p className="note">
            Staying on the list under five weightings shows the result doesn't hinge on
            our choice of weights.
          </p>
          <details className="more">
            <summary>The fine print: ties at the cutoff</summary>
            <div className="more-body">
              <p className="small">
                When several tracts have exactly the same score at the cutoff, nothing says
                which of them is number {fmt(k)}. The table shows how many tracts the top
                tenth would hold if every tied tract were kept, and which tracts are tied.
              </p>
              <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Top tenth under each setting">
                <table className="tbl tbl-tight">
                  <thead>
                    <tr>
                      <th>How the two are weighed</th>
                      <th className="n">Top tenth</th>
                      <th className="n">If ties are kept</th>
                      <th>Tied at the cutoff</th>
                    </tr>
                  </thead>
                  <tbody>
                    {model.sets.map((set_) => (
                      <tr key={set_.step}>
                        <th>
                          {PLAIN[set_.step]}
                          <span className="tbl-sub">{WEIGHTS[set_.step]}</span>
                        </th>
                        <td className="n">{fmt(set_.top.length)}</td>
                        <td className="n">{fmt(set_.inclusive.length)}</td>
                        <td className="chips">
                          {set_.ties.length
                            ? set_.ties.map((id) => (
                                <button key={id} type="button" className="chip" onClick={() => selectTract(id)}>
                                  {short(id)}
                                </button>
                              ))
                            : "None"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </details>
          <div className="row">
            <button
              type="button"
              className="btn sm quiet"
              onClick={() =>
                download(
                  "flhouse-" + state.county + "-scenarios.csv",
                  csv(
                    scenarioExportRows(
                      scenarios(rows, state.county, state.excludeStudents),
                      data.release_id,
                      state.county,
                      state.excludeStudents,
                    ),
                  ),
                  "text/csv",
                )
              }
            >
              Download every tract's score under every setting (CSV)
            </button>
          </div>
        </div>
      </div>
    </>
  );
}
