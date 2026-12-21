import { Fragment, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useWorkspace } from "../../workspace";
import { Figure, State } from "../../ui/Bits";
import { cap, fmt, noHomeCount } from "../../lib/analysis";
import { longDate } from "../../lib/example";
import {
  assertPopulationCounty,
  populationJSON,
  type HousingScope,
  type PopulationCounty,
  type PopulationManifest,
  type PopulationMetric,
  type RankingPopulation,
} from "../../lib/population";
import { failure } from "../../lib/failure";
import { NamePeek } from "../../ui/NamePeek";
import { FillRows, RowPager, useRows } from "../../ui/Rows";

const RANKED: Record<RankingPopulation, string> = {
  all_rankable_recorded_names: "Every recorded name",
  without_unknown_owner_type: "Leave out names with an unknown owner type",
  reviewed_public_group_subset: "Only organization names shown on this site",
};
const OWNER: Record<string, string> = {
  business: "business",
  government: "government",
  other_organization: "other organization",
  individual: "person",
  trust_estate: "trust or estate",
  unknown: "unknown",
};
const share = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v.toFixed(2) + "%" : "Unavailable");

export function AllNames() {
  const { data, state, set } = useWorkspace();
  const cache = useQueryClient();
  const housing = state.populationHousing || "baseline_six_codes";
  const metric = state.populationMetric || "parcels";
  const cohort = state.populationRanking || "all_rankable_recorded_names";
  const manifest = useQuery({
    queryKey: ["population-manifest", data.release_id],
    retry: 1,
    queryFn: ({ signal }) => populationJSON<PopulationManifest>("/manifest", data.release_id, null, signal),
  });
  const query = useQuery({
    queryKey: ["population", data.release_id, manifest.data?.population_id, state.county, housing],
    enabled: !!manifest.data,
    retry: 1,
    queryFn: async ({ signal }) =>
      assertPopulationCounty(
        await populationJSON<PopulationCounty>(
          "/county?" + new URLSearchParams({ county: state.county, housing_scope: housing }),
          data.release_id,
          manifest.data!.population_id,
          signal,
        ),
        state.county,
        housing,
      ),
  });
  const summary = query.data?.summary;
  const ranking = summary?.rankings[metric][cohort];
  const threshold = summary?.threshold_sensitivity.find(
    (t) => String(t.minimum_group_parcels) === (state.populationThreshold || "10"),
  );
  const counts = summary?.all_included_counts;
  const unknown = summary?.owner_type_counts.unknown;
  const classified = state.ownershipDenominator === "classified";
  const denominator = summary
    ? Number(summary.denominators[classified ? "without_unknown_owner_type_parcels" : "all_included_housing_parcels"])
    : 0;
  const business = summary?.owner_type_counts.business?.parcels || 0;
  const rankingParams = manifest.data
    ? new URLSearchParams({
        release_id: data.release_id,
        population_id: manifest.data.population_id,
        county: state.county,
        housing_scope: housing,
        metric,
        ranking_population: cohort,
      })
    : null;
  async function retry() {
    const fresh = await manifest.refetch();
    if (fresh.data && !fresh.error)
      await cache.invalidateQueries({
        queryKey: ["population", data.release_id, fresh.data.population_id, state.county, housing],
      });
  }
  const error = manifest.error || query.error;
  const top = ranking?.items[0]?.counts[metric] || 1;
  const listKey = [state.county, housing, metric, cohort].join("|");
  const table = useRows(ranking?.items ?? [], { reset: listKey });

  const [peek, setPeek] = useState<{ list: string; page: number; id: string } | null>(null);
  const opened = peek && peek.list === listKey && peek.page === table.page ? peek.id : null;
  return (
    <Figure
      className="allnames"
      label={
        <>
          <i className="dot" style={{ ["--sw" as string]: "var(--src-roll)" }} /> Statewide property
          roll · every recorded name in {cap(state.county)} County
          {query.data && " · assessed " + longDate(query.data.source_periods.assessment)}
        </>
      }
      title="How the organization names compare with all recorded names"
      tools={
        <>
          <label className="field">
            <span>Housing definition</span>
            <select value={housing} onChange={(e) => set({ populationHousing: e.target.value as HousingScope })}>
              <option value="baseline_six_codes">Six property types (used on this site)</option>
              <option value="expanded_eight_codes">Eight property types</option>
            </select>
          </label>
          <label className="field">
            <span>Rank by</span>
            <select value={metric} onChange={(e) => set({ populationMetric: e.target.value as PopulationMetric })}>
              <option value="parcels">Housing parcels</option>
              <option value="known_units">Recorded homes</option>
            </select>
          </label>
          <label className="field">
            <span>Names ranked</span>
            <select value={cohort} onChange={(e) => set({ populationRanking: e.target.value as RankingPopulation })}>
              {(Object.keys(RANKED) as RankingPopulation[]).map((key) => (
                <option key={key} value={key}>
                  {RANKED[key]}
                </option>
              ))}
            </select>
          </label>
        </>
      }
      foot={
        <>
          These counts cover the whole county and ignore the tract, search and size
          filters used in the tools above. An organization's name opens its record under
          its row. Where a line says “Name not shown”, the owner
          is a person, a trust or another name we don't publish. Its rank only marks its
          place in this list and can't be used to work out who it is.
        </>
      }
    >
      {error ? (
        <State error onRetry={() => void retry()}>
          {failure(error, "The county count")}
        </State>
      ) : !summary || !counts || !ranking ? (
        <State>Counting every recorded name in {cap(state.county)} County…</State>
      ) : (
        <>
          <dl className="allnames-stats">
            <div>
              <dt>housing parcels</dt>
              <dd className="bignum">{fmt(counts.parcels)}</dd>
              <dd className="small muted">
                use codes {query.data!.included_use_codes.join(", ")}
              </dd>
            </div>
            <div>
              <dt>recorded homes</dt>
              <dd className="bignum">{fmt(counts.known_units)}</dd>
              <dd className="small muted">
                {noHomeCount(counts.missing_units_parcels)}
              </dd>
            </div>
            <div>
              <dt>parcels with no usable name</dt>
              <dd className="bignum">{fmt(summary.unrankable_grouping_counts.parcels)}</dd>
              <dd className="small muted">
                blank or protected, so they can't be ranked. They still count in the totals.
              </dd>
            </div>
          </dl>

          <p className="note allnames-sum">
            {fmt(summary.rankable_group_totals.parcels)} parcels have a name that can be ranked +{" "}
            {fmt(summary.unrankable_grouping_counts.parcels)} that don't = {fmt(counts.parcels)} housing
            parcels.
          </p>
          <div className="allnames-grid">
            <div>
              <div className="allnames-head">
                <div>
                  <p className="h-fig">
                    The {fmt(ranking.selected_count)} names with the most{" "}
                    {metric === "parcels" ? "housing parcels" : "recorded homes"}
                  </p>
                  <p className="small muted">
                    Out of {fmt(ranking.eligible_recorded_name_groups)} names that can be ranked.
                  </p>
                </div>
                {rankingParams && (
                  <a className="btn sm quiet" href={"/api/research/population/rankings.csv?" + rankingParams}>
                    Download this ranking (CSV)
                  </a>
                )}
              </div>
              <div className="tbl-scroll allnames-table" tabIndex={0} role="region" aria-label="Ranked recorded names">
                <table className="tbl">
                  <thead>
                    <tr>
                      <th className="n">Rank</th>
                      <th>Name</th>
                      <th className="n">{metric === "parcels" ? "Housing parcels" : "Recorded homes"}</th>
                      <th className="n">{metric === "parcels" ? "Recorded homes" : "Housing parcels"}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {table.rows.map((row) => (
                      <Fragment key={row.ordinal_rank}>
                      <tr aria-selected={!!row.public_group_id && row.public_group_id === opened}>
                        <td className="n">
                          <b>{row.competition_rank}</b>
                          {row.tie_first !== row.tie_last && (
                            <span className="tbl-sub">
                              tied {row.tie_first}–{row.tie_last}
                            </span>
                          )}
                        </td>
                        <th>
                          {row.public_group_id ? (
                            <button
                              type="button"
                              className="linkish mono"
                              aria-expanded={row.public_group_id === opened}
                              onClick={() =>
                                setPeek(
                                  row.public_group_id === opened
                                    ? null
                                    : { list: listKey, page: table.page, id: row.public_group_id! },
                                )
                              }
                            >
                              {row.recorded_public_name ?? row.name_display}
                            </button>
                          ) : (
                            <span className="allnames-hidden">Name not shown</span>
                          )}
                          <span className="tbl-sub">
                            {OWNER[row.owner_type] ?? row.owner_type.replaceAll("_", " ")}
                          </span>
                        </th>
                        <td className="n">
                          {fmt(row.counts[metric])}
                          <span className="allnames-bar" aria-hidden="true">
                            <i style={{ width: (100 * row.counts[metric]) / Math.max(1, top) + "%" }} />
                          </span>
                        </td>
                        <td className="n">
                          {fmt(row.counts[metric === "parcels" ? "known_units" : "parcels"])}
                        </td>
                      </tr>
                      {row.public_group_id && row.public_group_id === opened && (
                        <tr className="peek-row">
                          <td colSpan={4}>
                            <NamePeek id={opened} county={state.county} onClose={() => setPeek(null)} />
                          </td>
                        </tr>
                      )}
                      </Fragment>
                    ))}
                    <FillRows rows={table} cols={4} />
                  </tbody>
                </table>
              </div>
              <RowPager rows={table} label="Pages of ranked names" unit="names" />
              <p className="note">
                We show the top {fmt(ranking.requested_fixed_count)}. The last name on the list
                has {fmt(ranking.cutoff)} {metric === "parcels" ? "housing parcels" : "recorded homes"}
                {ranking.tie_inclusive_selected_count !== ranking.selected_count &&
                  `; keeping every name tied with it would list ${fmt(ranking.tie_inclusive_selected_count)}`}
                . Names with the same count share a rank, and their order inside a tie means
                nothing.
              </p>
            </div>

            <aside className="allnames-side">
              <div>
                <p className="h-fig">Housing parcels recorded to a business</p>
                <label className="field">
                  <span>Out of</span>
                  <select
                    value={state.ownershipDenominator || "all"}
                    onChange={(e) => set({ ownershipDenominator: e.target.value as "all" | "classified" })}
                  >
                    <option value="all">All housing parcels</option>
                    <option value="classified">Parcels with a known owner type</option>
                  </select>
                </label>
                <p className="bignum allnames-share">
                  {denominator > 0 ? ((100 * business) / denominator).toFixed(2) + "%" : "Unavailable"}
                </p>
                <p className="small">
                  <b>
                    {fmt(business)} of {fmt(denominator)}
                  </b>{" "}
                  {classified ? "housing parcels with a known owner type" : "housing parcels"}.
                </p>
                <dl className="kv">
                  <dt>Owner type unknown</dt>
                  <dd>
                    {fmt(unknown?.parcels || 0)} of {fmt(counts.parcels)} parcels
                  </dd>
                  <dt>Out of all housing parcels</dt>
                  <dd>{share(summary.denominators.business_parcel_share_all_pct)}</dd>
                  <dt>Leaving out unknowns</dt>
                  <dd>{share(summary.denominators.business_parcel_share_without_unknown_type_pct)}</dd>
                </dl>
                <p className="note">
                  The two shares differ because they are out of different totals. Leaving the
                  unknowns in is the cautious choice, and it is what the rest of this site
                  does.
                </p>
              </div>
              <details className="more">
                <summary>What the two extra property types would add</summary>
                <div className="more-body">
                  <dl className="kv">
                    {Object.entries(query.data!.additional_residential_code_review).map(([code, value]) => (
                      <div key={code} style={{ display: "contents" }}>
                        <dt>Use code {code}</dt>
                        <dd>
                          {fmt(value.all.parcels)} parcels · {fmt(value.all.known_units)} recorded homes
                        </dd>
                      </div>
                    ))}
                  </dl>
                </div>
              </details>
            </aside>
          </div>

          {threshold && (
            <div className="allnames-size">
              <div className="allnames-head">
                <div>
                  <p className="h-fig">What counts as a “large” owner?</p>
                  <p className="small muted">
                    There is no official line, so we show the result at several. A size rule
                    counts parcels under one recorded name. It doesn't make that name an
                    institution, a legal owner or a corporate family.
                  </p>
                </div>
                <label className="field">
                  <span>Count a name as large at</span>
                  <select
                    value={state.populationThreshold || "10"}
                    onChange={(e) => set({ populationThreshold: e.target.value })}
                  >
                    {summary.threshold_sensitivity.map((t) => (
                      <option key={t.minimum_group_parcels} value={String(t.minimum_group_parcels)}>
                        {t.minimum_group_parcels} or more parcels
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <dl className="allnames-stats">
                <div>
                  <dt>names with {fmt(threshold.minimum_group_parcels)}+ parcels</dt>
                  <dd className="bignum">{fmt(threshold.recorded_name_groups)}</dd>
                  <dd className="small muted">people and trusts included</dd>
                </div>
                <div>
                  <dt>parcels under business names that large</dt>
                  <dd className="bignum">{fmt(threshold.business_counts.parcels)}</dd>
                  <dd className="small muted">{fmt(threshold.business_counts.known_units)} recorded homes</dd>
                </div>
                <div>
                  <dt>share of the county's housing parcels</dt>
                  <dd className="bignum">
                    {share(
                      classified
                        ? threshold.business_parcel_share_without_unknown_type_pct
                        : threshold.business_parcel_share_all_included_pct,
                    )}
                  </dd>
                  <dd className="small muted">
                    out of {fmt(denominator)} {classified ? "parcels with a known owner type" : "housing parcels"}
                  </dd>
                </div>
              </dl>
              <details className="more">
                <summary>All five size rules side by side</summary>
                <div className="more-body">
                  <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Size rules compared">
                    <table className="tbl">
                      <thead>
                        <tr>
                          <th className="n">At least</th>
                          <th className="n">Names</th>
                          <th className="n">Their parcels</th>
                          <th className="n">Business parcels</th>
                          <th className="n">Share of all parcels</th>
                          <th className="n">Share, unknowns left out</th>
                        </tr>
                      </thead>
                      <tbody>
                        {summary.threshold_sensitivity.map((t) => (
                          <tr key={t.minimum_group_parcels}>
                            <th className="n">{fmt(t.minimum_group_parcels)} parcels</th>
                            <td className="n">{fmt(t.recorded_name_groups)}</td>
                            <td className="n">{fmt(t.all_grouped_counts.parcels)}</td>
                            <td className="n">{fmt(t.business_counts.parcels)}</td>
                            <td className="n">{share(t.business_parcel_share_all_included_pct)}</td>
                            <td className="n">{share(t.business_parcel_share_without_unknown_type_pct)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </details>
            </div>
          )}
        </>
      )}
    </Figure>
  );
}
