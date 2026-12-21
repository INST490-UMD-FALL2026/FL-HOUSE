import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../../workspace";
import { Figure, State } from "../../ui/Bits";
import { cap, fmt, pct } from "../../lib/analysis";
import { longDate } from "../../lib/example";
import {
  categories,
  researchJSON,
  salesComparison,
  type Category,
  type ResearchManifest,
  type SalesData,
} from "../../lib/research";
import { useSize } from "../../hooks";
import { failure } from "../../lib/failure";

const COHORT: Record<string, string> = {
  all_recorded_event_keys: "Every recorded transfer",
  documented_01_05_deed_candidates: "Deeds the county marks as sales (codes 01–05)",
  documented_01_02_deed_candidates: "Deeds the county marks as arm's-length sales (codes 01–02)",
  legacy_Q_deed_candidates_separate: "Older deeds marked “Q” (qualified)",
  documented_deed_candidates_qualification_unmapped: "Deeds, with no sale marking available",
  sdf_2026_final_linked_01_02_deed_candidates: "State sales file, final (codes 01–02)",
  sdf_2026_final_linked_01_05_deed_candidates: "State sales file, final (codes 01–05)",
  sdf_2026_preliminary_linked_01_02_deed_candidates: "State sales file, preliminary (codes 01–02)",
  sdf_2026_preliminary_linked_01_05_deed_candidates: "State sales file, preliminary (codes 01–05)",
};
const PARTY: Record<Category, string> = {
  individual: "Looks like a person",
  business: "Looks like a business",
  trust_estate: "Looks like a trust or estate",
  government: "Looks like a government",
  other_organization: "Looks like another organization",
  mixed: "More than one kind of party",
  unknown: "Can't be classified",
};
const PERIOD: Record<string, string> = {
  "2012-2019": "2012–2019",
  "2020-2022": "2020–2022",
  "2023-2026 partial": "2023–2026 (partial)",
};

export function Transfers() {
  const { data, state, set } = useWorkspace();
  const [box, { width }] = useSize<HTMLDivElement>();
  const manifest = useQuery({
    queryKey: ["research-manifest", data.release_id],
    queryFn: ({ signal }) => researchJSON<ResearchManifest>("/manifest", data.release_id, null, signal),
  });
  const query = useQuery({
    queryKey: ["research-sales", manifest.data?.research_id, state.county],
    enabled: !!manifest.data,
    queryFn: ({ signal }) =>
      researchJSON<SalesData>("/sales/" + state.county, data.release_id, manifest.data!.research_id, signal),
  });
  const scope = state.transferScope || "all_uses";
  const cohort = state.transferCohort || "all_recorded_event_keys";
  const denominator = state.transferDenominator || "all";
  const metric = state.transferMetric || (state.county === "duval" ? "volume" : "composition");
  const sales = query.data;
  const available = Object.keys(sales?.cohort_definitions || {});
  const active = available.includes(cohort) ? cohort : "all_recorded_event_keys";
  const comparison = useMemo(
    () => (sales?.cohorts ? salesComparison(sales.cohorts, scope, active, denominator === "classified") : []),
    [sales, scope, active, denominator],
  );
  const error = manifest.error || query.error;
  if (error)
    return (
      <State error onRetry={() => void (manifest.error ? manifest.refetch() : query.refetch())}>
        {failure(error, "The recorded transfers")}
      </State>
    );
  if (!sales) return <State>Loading the recorded transfers for {cap(state.county)} County…</State>;
  if (!sales.cohorts)

    return <State>There are no recorded transfers to show for this county.</State>;

  const total = comparison.reduce((n, x) => n + (x.row?.all || 0), 0);
  const unknown = comparison.reduce((n, x) => n + (x.row?.unknown || 0), 0);
  const missing = comparison.filter((x) => !x.row).map((x) => PERIOD[x.period] ?? x.period);
  const sellersOnly = sales.buyer_status === "unassessed_all_categories_unknown";
  const most = Math.max(1, ...comparison.map((x) => x.row?.all || 0));
  const narrow = width < 560;
  const left = narrow ? 0 : 132;
  const plot = Math.max(120, width - left - (narrow ? 62 : 70));
  const rowH = narrow ? 66 : 52;
  const barY = narrow ? 22 : 4;
  const height = 30 + comparison.length * rowH;
  const parts = (x: (typeof comparison)[number]) =>
    x.row
      ? [
          { key: "business", label: "Looks like a business", n: x.row.categories.business, cls: "is-business" },
          { key: "known", label: "Another known kind", n: x.row.without_unknown - x.row.categories.business, cls: "is-known" },
          ...(denominator === "all" || metric === "volume"
            ? [{ key: "unknown", label: "Can't be classified", n: x.row.unknown, cls: "is-unknown" }]
            : []),
        ]
      : [];
  return (
    <Figure
      className="transfers"
      label={
        <>
          <i className="dot" style={{ ["--sw" as string]: "var(--src-county)" }} /> County property
          appraiser · recorded transfers · {cap(state.county)} County, countywide
        </>
      }
      title={
        metric === "volume"
          ? "How many transfers were recorded in each period"
          : "What kind of name is on the recorded transfers"
      }
      tools={
        <>
          <label className="field">
            <span>Properties</span>
            <select value={scope} onChange={(e) => set({ transferScope: e.target.value as typeof scope })}>
              <option value="all_uses">Every property type</option>
              <option value="retained_current_housing">Only what is housing today</option>
            </select>
          </label>
          <label className="field">
            <span>Transfers</span>
            <select value={active} onChange={(e) => set({ transferCohort: e.target.value })}>
              {available.map((c) => (
                <option key={c} value={c}>
                  {COHORT[c] ?? c.replaceAll("_", " ")}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Shares are out of</span>
            <select
              value={denominator}
              onChange={(e) => set({ transferDenominator: e.target.value as "all" | "classified" })}
            >
              <option value="all">All transfers, unknowns included</option>
              <option value="classified">Only transfers we could classify</option>
            </select>
          </label>
          <div className="seg" role="group" aria-label="What the bars show">
            <button type="button" aria-pressed={metric === "composition"} onClick={() => set({ transferMetric: "composition" })}>
              Shares
            </button>
            <button type="button" aria-pressed={metric === "volume"} onClick={() => set({ transferMetric: "volume" })}>
              Counts
            </button>
          </div>
        </>
      }
      foot={
        <>
          The three periods aren't the same length (eight years, three years, and a period
          that ends partway through 2026), so compare their make-up and not their totals.
          These counts cover the whole county and ignore the tract and name filters above.
          {scope === "retained_current_housing" &&
            " “Housing today” uses the current roll; it doesn't show what a property was when it changed hands."}
        </>
      }
    >
      <p className="limit">
        <b>A recorded transfer, a sale and a verified buyer are three different things.</b>{" "}
        {sellersOnly
          ? "Duval's file records the seller on each transfer and has no buyer column, so this county's buyers can't be classified at all."
          : "We sort each transfer by what the receiving name looks like (a person, a business and so on)."}
      </p>
      {missing.length > 0 && (
        <p className="note">
          No transfers of this kind are on file for {missing.join(" or ")}. A period that
          isn't covered is left blank, not counted as zero.
        </p>
      )}
      <div className="transfers-grid">
        <div ref={box} className="transfers-plot">
          {width > 0 && (
            <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Recorded transfers by period. The table below gives the same values.">
              {(metric === "composition" ? [0, 25, 50, 75, 100] : [0, 0.25, 0.5, 0.75, 1]).map((t) => {
                const px = left + (metric === "composition" ? t / 100 : t) * plot;
                return (
                  <g key={t}>
                    <line x1={px} x2={px} y1={20} y2={height - 4} className="ax-line" />
                    <text x={px} y={12} textAnchor="middle" className="ax-text">
                      {metric === "composition" ? t + "%" : fmt(Math.round(most * t))}
                    </text>
                  </g>
                );
              })}
              {comparison.map((x, i) => {
                const y = 30 + i * rowH;
                let at = left;
                const scale = metric === "composition" ? (x.denominator ? plot / x.denominator : 0) : plot / most;
                return (
                  <g key={x.period}>
                    <text x={0} y={narrow ? y + 14 : y + 22} className="an-text an-strong">
                      {PERIOD[x.period] ?? x.period}
                    </text>
                    {!x.row ? (
                      <text x={left + 6} y={y + barY + 18} className="ax-text">
                        not covered
                      </text>
                    ) : (
                      parts(x).map((p) => {
                        const w = Math.max(0, p.n * scale - 2);
                        const rect = <rect key={p.key} x={at} y={y + barY} width={w} height={28} className={"transfers-bar " + p.cls} />;
                        const label =
                          w > 54 ? (
                            <text key={p.key + "t"} x={at + 6} y={y + barY + 19} className={"transfers-in " + p.cls}>
                              {metric === "composition" && x.denominator ? pct((100 * p.n) / x.denominator) : fmt(p.n)}
                            </text>
                          ) : null;
                        at += p.n * scale;
                        return [rect, label];
                      })
                    )}
                    {x.row && metric === "volume" && (
                      <text x={at + 6} y={y + barY + 19} className="an-text an-strong">
                        {fmt(x.row.all)}
                      </text>
                    )}
                  </g>
                );
              })}
            </svg>
          )}
          <ul className="legend">
            <li>
              <i className="sw" style={{ ["--sw" as string]: "var(--data)" }} /> looks like a business
            </li>
            <li>
              <i className="sw" style={{ ["--sw" as string]: "#b5b5b1" }} /> another known kind
            </li>
            {(denominator === "all" || metric === "volume") && (
              <li>
                <i className="sw sw-edge" style={{ ["--sw" as string]: "var(--data-wash)" }} /> can't be classified
              </li>
            )}
          </ul>
        </div>
        <aside className="transfers-side">
          <p className="label">In these three periods</p>
          <p className="bignum transfers-total">{fmt(total)}</p>
          <p className="small">
            recorded transfers. One deed can cover several parcels, and one parcel can
            appear on several deeds, so this isn't a count of sales.
          </p>
          <dl className="kv">
            <dt>Can't be classified</dt>
            <dd>
              {fmt(unknown)} ({pct(total ? (100 * unknown) / total : null)})
            </dd>
            <dt>Newest transfer on file</dt>
            <dd>{sales.maximum_observed_sale_date ? longDate(sales.maximum_observed_sale_date) : "Unknown"}</dd>
            <dt>Buyers verified?</dt>
            <dd>No</dd>
          </dl>
        </aside>
      </div>
      {}
      <details className="more transfers-exact">
        <summary>The exact counts behind the bars</summary>
        <div className="more-body">
      <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Exact transfer counts">
        <table className="tbl">
          <caption>
            Every row for {cap(state.county)} County. The rows by name add up to “All transfers”,
            so the table is shown whole and not in pages.
          </caption>
          <thead>
            <tr>
              <th>The name on the transfer</th>
              {comparison.map((x) => (
                <th className="n" key={x.period}>
                  {PERIOD[x.period] ?? x.period}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {categories.map((category) => (
              <tr key={category}>
                <th>{PARTY[category]}</th>
                {comparison.map((x) => (
                  <td className="n" key={x.period}>
                    {x.row ? fmt(x.row.categories[category]) : "Not covered"}
                  </td>
                ))}
              </tr>
            ))}
            <tr className="total">
              <th>All transfers</th>
              {comparison.map((x) => (
                <td className="n" key={x.period}>
                  {x.row ? fmt(x.row.all) : "Not covered"}
                </td>
              ))}
            </tr>
            <tr>
              <th>{denominator === "all" ? "Shares are out of all transfers" : "Shares are out of classified transfers"}</th>
              {comparison.map((x) => (
                <td className="n" key={x.period}>
                  {fmt(x.denominator)}
                </td>
              ))}
            </tr>
            <tr>
              <th>
                Share that looks like a business
                {sellersOnly && <span className="tbl-sub">Duval's file has no buyer names</span>}
              </th>
              {comparison.map((x) => (
                <td className="n" key={x.period}>
                  {sellersOnly ? "Can't say" : pct(x.businessShare)}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
        </div>
      </details>
      <details className="more">
        <summary>How transfers are grouped, and what was left out</summary>
        <div className="more-body">
          <ul className="lookup-limits small">
            <li>
              We count one transfer for each parcel and book-and-page number in the
              county's sales file, including transfers that weren't sales. A deed that
              covers several parcels is counted once for each parcel.
            </li>
            {sellersOnly ? (
              <li>
                Duval's file lists sellers, not buyers, so we can't sort Duval's transfers
                by who received the property.
              </li>
            ) : (
              <li>
                We sort each transfer by the name of whoever received the property, using
                the same name rules as the rest of the site.
              </li>
            )}
            <li>
              “Housing today” uses the current roll, so a parcel counts as housing if it is
              housing now, whatever it was when it changed hands.
            </li>
            <li>
              The periods are different lengths and the last one is only partway done, so
              these counts can't show the effect of any one event.
            </li>
          </ul>
        </div>
      </details>
    </Figure>
  );
}
