import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../../workspace";
import { Figure, State } from "../../ui/Bits";
import { csv, download, fmt, pct } from "../../lib/analysis";
import { derivationJSON, derivationRows, type DerivationScenario } from "../../lib/derivation";
import { failure } from "../../lib/failure";
import { longDate } from "../../lib/example";
import { FillRows, RowPager, useRows } from "../../ui/Rows";

const PERIODS = ["2012-2019", "2020-2022", "2023-2026 partial"];
const PERIOD: Record<string, string> = {
  "2012-2019": "2012–2019",
  "2020-2022": "2020–2022",
  "2023-2026 partial": "2023–2026 (partial)",
};
const COHORTS: Record<string, string> = {
  all_recorded_event_keys: "Every recorded transfer",
  documented_deed_candidates_qualification_unmapped: "Deeds, with no sale marking available",
  sdf_2026_final_linked_01_05_deed_candidates: "Recent transfers also in the state sales file (codes 01–05)",
};
const REASONS: Record<string, string> = {
  parcel_lineage_unassessed: "We couldn't confirm the parcel stayed the same parcel in between",
  source_parcel_chronology_incomplete: "The parcel's history in the file is incomplete",
  no_immediate_successor: "No later transfer is on file",
  target_not_documented_deed_candidate: "This transfer isn't a deed that looks like a sale",
  immediate_successor_not_documented_deed_candidate: "The next transfer isn't a deed that looks like a sale",
  target_protected: "This transfer is protected and withheld",
  successor_protected: "The next transfer is protected and withheld",
  target_same_day_collision: "Several transfers on the same day, so the order is unclear",
  successor_same_day_collision: "Several next transfers on the same day, so the order is unclear",
  parcel_chronology_unorderable: "The parcel's transfers can't be put in order",
  successor_recorded_field_conflict: "The next transfer's seller field conflicts",
  successor_recorded_field_unavailable: "The next transfer has no seller field",
  target_unassessed: "This transfer's status wasn't assessed",
};

export function DuvalBuyers() {
  const { data, state, set } = useWorkspace();
  const query = useQuery({
    queryKey: ["duval-derivation", data.release_id],
    queryFn: ({ signal }) => derivationJSON(data.release_id, signal),
    retry: 1,
  });
  const scenario: DerivationScenario = state.derivationScenario || "strict_evidence_only";
  const scope = state.derivationScope || "retained_current_housing";
  const cohort = state.derivationCohort || "all_recorded_event_keys";
  const period = state.derivationPeriod || "2023-2026 partial";
  const packet = query.data;
  const rows = packet ? derivationRows(packet, scenario, scope, cohort) : [];
  const selected = rows.find((r) => r.period === period)?.row;
  const reasons = selected
    ? Object.entries(selected.stop_reasons_overlapping).sort((a, b) => b[1] - a[1])
    : [];
  const stops = useRows(reasons, { reset: [scenario, scope, cohort, period].join("|") });
  const guessing = scenario === "conditional_unchanged_parcel_assumption";
  return (
    <Figure
      className="duval"
      label={
        <>
          <i className="dot" style={{ ["--sw" as string]: "var(--src-county)" }} /> Duval County
          property appraiser · sales file · Duval only
        </>
      }
      title="How far a guess about Duval's buyers can go"
      tools={
        <>
          <label className="field">
            <span>Rule</span>
            <select
              value={scenario}
              onChange={(e) => set({ derivationScenario: e.target.value as DerivationScenario, derivationView: "open" })}
            >
              <option value="strict_evidence_only">Only what the file states</option>
              <option value="conditional_unchanged_parcel_assumption">Assume the next seller was the buyer</option>
            </select>
          </label>
          <label className="field">
            <span>Properties</span>
            <select
              value={scope}
              onChange={(e) => set({ derivationScope: e.target.value as typeof scope, derivationView: "open" })}
            >
              <option value="retained_current_housing">Only what is housing today</option>
              <option value="all_uses">Every property type</option>
            </select>
          </label>
          <label className="field">
            <span>Transfers</span>
            <select value={cohort} onChange={(e) => set({ derivationCohort: e.target.value, derivationView: "open" })}>
              {Object.entries(COHORTS).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        </>
      }
      foot={
        <>
          This is a check on Duval County only. It doesn't change the county chosen in
          the other tools or the tract in chapter 3.
        </>
      }
    >
      <p className="limit">
        {guessing ? (
          <>
            <b>This is a guess, and it is labeled as one.</b> It assumes a parcel wasn't
            split, merged or passed on without a recorded transfer in between. The
            verified-buyer column stays at zero because nothing here confirms a buyer.
          </>
        ) : (
          <>
            <b>Going only by what the file states, zero buyers can be classified.</b>{" "}
            Duval's file lists only the seller on each transfer. The next time a parcel
            changes hands, that seller was probably the earlier buyer. Switch the rule to
            “assume the next seller was the buyer” to see how many transfers that guess
            would cover.
          </>
        )}
      </p>
      {query.error ? (
        <State error onRetry={() => void query.refetch()}>
          {failure(query.error, "The Duval buyer check")}
        </State>
      ) : !packet ? (
        <State>Checking Duval's transfer history…</State>
      ) : (
        <>
          <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Duval transfers under the chosen rule">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Period</th>
                  <th className="n">Transfers</th>
                  <th className="n">With a usable next seller</th>
                  <th className="n">Could be classified</th>
                  <th className="n">Look like a business</th>
                  <th className="n">Share of all transfers</th>
                  <th className="n">Share of classified</th>
                  <th className="n">Verified buyers</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(({ period: label, row }) => (
                  <tr key={label} aria-selected={period === label}>
                    <th>
                      <button type="button" className="linkish" onClick={() => set({ derivationPeriod: label, derivationView: "open" })}>
                        {PERIOD[label] ?? label}
                      </button>
                    </th>
                    {row ? (
                      <>
                        <td className="n">{fmt(row.all)}</td>
                        <td className="n">{fmt(row.usable_recorded_fields)}</td>
                        <td className="n">{fmt(row.without_unknown)}</td>
                        <td className="n">{fmt(row.categories.business)}</td>
                        <td className="n">{row.without_unknown > 0 ? pct(row.business_share_all) : "Can't say"}</td>
                        <td className="n">{row.without_unknown > 0 ? pct(row.business_share_without_unknown) : "Can't say"}</td>
                        <td className="n">{fmt(row.verified_buyers)}</td>
                      </>
                    ) : (
                      <td colSpan={7}>No transfers of this kind are on file for this period.</td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="note">
            Changing the properties or the transfers picks a different set of records, so
            results from different settings can't be added together.
          </p>
          <div className="duval-stops">
            <div className="allnames-head">
              <div>
                <p className="h-fig">Why the guess stops · {PERIOD[period] ?? period}</p>
                <p className="small muted">
                  One transfer can have several reasons, so these counts overlap and don't
                  add up to the total.
                </p>
              </div>
              <label className="field">
                <span>Period</span>
                <select value={period} onChange={(e) => set({ derivationPeriod: e.target.value, derivationView: "open" })}>
                  {PERIODS.map((p) => (
                    <option key={p} value={p}>
                      {PERIOD[p]}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {selected ? (
              <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Reasons the guess stops">
                <table className="tbl">
                  <thead>
                    <tr>
                      <th>Reason</th>
                      <th className="n">Transfers</th>
                    </tr>
                  </thead>
                  <tbody>
                    {stops.rows.map(([reason, count]) => (
                      <tr key={reason}>
                        <th>{REASONS[reason] ?? reason.replaceAll("_", " ")}</th>
                        <td className="n">{fmt(count)}</td>
                      </tr>
                    ))}
                    <FillRows rows={stops} cols={2} />
                  </tbody>
                </table>
                <RowPager rows={stops} label="Pages of reasons" unit="reasons" />
              </div>
            ) : (
              <State>No transfers of this kind are on file for this period.</State>
            )}
          </div>
          <details className="more">
            <summary>How complete the file is, and the limits of this check</summary>
            <div className="more-body">
              <p className="small">
                The check uses Duval's sales file through{" "}
                {longDate(packet.analytical_cutoff.analytical_date)}. That is where we
                stopped, not proof the county's file is complete to that date.
              </p>
              <ul className="lookup-limits small">
                <li>
                  Nothing here confirms a buyer. The guess assumes a parcel wasn't split or
                  merged between two transfers.
                </li>
                <li>
                  If any transfer on a parcel is private or broken in the file, we skip that
                  parcel's whole history.
                </li>
                <li>The file cuts off the seller field, so it may not list every seller.</li>
                <li>Only counts are shown here: no names, addresses or parcel IDs.</li>
              </ul>
              <div className="row">
                <button
                  type="button"
                  className="btn sm quiet"
                  onClick={() =>
                    download(
                      "flhouse-duval-next-recorded-seller-40-rows.csv",
                      csv(
                        packet.rows.map((row) => ({
                          release_id: packet.release_id,
                          derivation_id: packet.derivation_id,
                          method_version: packet.method_version,
                          classification_role:
                            "Guess from the next recorded seller; buyer not confirmed",
                          ...row,
                          categories: JSON.stringify(row.categories),
                          stop_reasons_overlapping: JSON.stringify(row.stop_reasons_overlapping),
                          stop_count_meaning: packet.stop_count_meaning,
                          population_limit: packet.population_limit,
                          latest_observed_event_date: packet.analytical_cutoff.analytical_date,
                        })),
                      ),
                      "text/csv",
                    )
                  }
                >
                  Download all {fmt(packet.rows.length)} rows (CSV)
                </button>
              </div>
            </div>
          </details>
        </>
      )}
    </Figure>
  );
}
