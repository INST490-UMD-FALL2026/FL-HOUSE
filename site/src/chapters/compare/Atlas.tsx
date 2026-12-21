import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../../workspace";
import { Figure, State } from "../../ui/Bits";
import { Pager, PageFailure, pagingState, usePagedEvidence } from "../../ui/Paged";
import { Choropleth } from "../../viz/Choropleth";
import { cap, csv, download, fmt, pct, short } from "../../lib/analysis";
import { ramp } from "../../lib/color";
import { comparisonEntries, measureReliability } from "../../lib/compare";
import {
  assertConcentrationDetail,
  assertConcentrationManifest,
  concentrationJSON,
  loadConcentrationCounty,
  type ConcentrationManifest,
  type NameCohort,
  type NameDistribution,
} from "../../lib/concentration";
import { distributionTableRows } from "../../lib/nameSpread";
import { businessParcelBasis } from "../../lib/ownershipComparison";
import type { County, Row } from "../../types";
import { LAYERS, layerOf, layerPatch, layerText, layerValue, type LayerId } from "../../lib/layers";
import { failure } from "../../lib/failure";
import { PAGE_ROWS } from "../../lib/paging";
import { TractRecords, useOpenedName } from "./TractRecords";
import { LinkNotice } from "../../ui/LinkNotice";

export function AtlasTools({ county }: { county: Row[] }) {
  const { state, set, selectTract } = useWorkspace();
  const layer = layerOf(state);
  return (
    <>
      <label className="field">
        <span>County</span>
        <select
          value={state.county}
          onChange={(e) =>
            set({
              county: e.target.value as County,
              tract: null,
              group: null,
              local: false,
              parcelLookup: "",
              parcelBbox: "",
              page: 1,
            })
          }
        >
          <option value="leon">Leon</option>
          <option value="duval">Duval</option>
        </select>
      </label>
      <label className="field atlas-layer">
        <span>The map shows</span>
        <select value={layer} onChange={(e) => set(layerPatch(e.target.value as LayerId))}>
          {LAYERS.map((l) => (
            <option key={l.id} value={l.id}>
              {l.option}
            </option>
          ))}
        </select>
      </label>
      {layer === "business_pct" && (
        <label className="field">
          <span>Out of</span>
          <select
            value={state.ownershipDenominator || "all"}
            onChange={(e) =>
              set({ ownershipDenominator: e.target.value as "all" | "classified" })
            }
          >
            <option value="all">All housing parcels</option>
            <option value="classified">Parcels with a known owner type</option>
          </select>
        </label>
      )}
      {layer === "name_distribution" && (
        <label className="field">
          <span>Names counted</span>
          <select
            value={state.nameCohort || "all_public_organizations"}
            onChange={(e) => set({ nameCohort: e.target.value as NameCohort })}
          >
            <option value="all_public_organizations">All organization names</option>
            <option value="business_only">Business names only</option>
          </select>
        </label>
      )}
      <label className="field">
        <span>Find a tract</span>
        <select
          value={state.tract || ""}
          onChange={(e) => (e.target.value ? selectTract(e.target.value) : set({ tract: null }))}
        >
          <option value="">Whole county</option>
          {county.map((r) => (
            <option key={r.tract_geoid} value={r.tract_geoid}>
              Tract {short(r.tract_geoid)}
            </option>
          ))}
        </select>
      </label>
    </>
  );
}

function IntervalBar({ low, high, estimate }: { low: number; high: number; estimate: number }) {
  const x = (v: number) => Math.min(100, Math.max(0, v));
  return (
    <svg viewBox="0 0 260 34" className="ibar" role="img" aria-label={`90% interval from ${fmt(low, 1)}% to ${fmt(high, 1)}%`}>
      <line x1={10} x2={250} y1={14} y2={14} className="ax-line" />
      {[0, 50, 100].map((p) => (
        <g key={p} transform={`translate(${10 + 2.4 * p} 0)`}>
          <line y1={10} y2={18} className="ax-line" />
          <text
            x={p === 0 ? -8 : p === 100 ? 8 : 0}
            y={31}
            textAnchor={p === 0 ? "start" : p === 100 ? "end" : "middle"}
            className="ax-text"
          >
            {p}%
          </text>
        </g>
      ))}
      <line x1={10 + 2.4 * x(low)} x2={10 + 2.4 * x(high)} y1={14} y2={14} className="ibar-range" />
      {low >= 0 && <line x1={10 + 2.4 * low} x2={10 + 2.4 * low} y1={8} y2={20} className="ibar-cap" />}
      {high <= 100 && <line x1={10 + 2.4 * high} x2={10 + 2.4 * high} y1={8} y2={20} className="ibar-cap" />}
      {low < 0 && <path d="M10 14l7 -5v10z" className="ibar-arrow" />}
      {high > 100 && <path d="M250 14l-7 -5v10z" className="ibar-arrow" />}
      <circle cx={10 + 2.4 * x(estimate)} cy={14} r={4.5} className="ibar-dot" />
    </svg>
  );
}

function SpreadNames({
  manifest,
  row,
  opened,
  onName,
}: {
  manifest: ConcentrationManifest;
  row: NameDistribution;
  opened: string | null;
  onName: (id: string | null) => void;
}) {
  const [page, setPage] = useState(1);
  const names = usePagedEvidence({
    scope: ["name-distribution-detail", manifest.release_id, manifest.concentration_id, row.tract_geoid, row.cohort],
    page,
    fetchPage: async (signal) =>
      assertConcentrationDetail(
        await concentrationJSON(
          "/tracts/" +
            row.tract_geoid +
            "?" +
            new URLSearchParams({ cohort: row.cohort, page: String(page), page_size: String(PAGE_ROWS) }),
          manifest.release_id,
          manifest.concentration_id,
          signal,
        ),
        manifest,
        row.tract_geoid,
        row.county,
        row.cohort,
        page,
        PAGE_ROWS,
      ),
    pageOf: (value) => value.pagination.page,
    retry: false,
  });
  const v = names.data;
  return (
    <div className="spread-names">
      <p className="label">The names behind this score</p>
      {names.phase === "error" ? (
        <State error onRetry={names.retry}>
          {failure(names.error, "The list of names")}
        </State>
      ) : !v ? (
        <State>Loading this tract's organization names…</State>
      ) : (
        <>
          <PageFailure frame={names} onStay={() => setPage(names.displayedPage ?? 1)} />
          <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Names behind the score" {...pagingState(names)}>
            <table className="tbl">
              <thead>
                <tr>
                  <th>Organization name</th>
                  <th className="n">Parcels</th>
                  <th className="n">Share of counted names</th>
                </tr>
              </thead>
              <tbody>
                {v.groups.map((g) => (
                  <tr key={g.group_id} aria-selected={g.group_id === opened}>
                    <th>
                      <button
                        type="button"
                        className="linkish mono"
                        aria-expanded={g.group_id === opened}
                        onClick={() => onName(g.group_id === opened ? null : g.group_id)}
                      >
                        {g.approved_recorded_name}
                      </button>
                    </th>
                    <td className="n">{fmt(g.parcels)}</td>
                    <td className="n">{pct(g.share_public_pct)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager
            frame={names}
            page={v.pagination.page}
            totalPages={v.pagination.total_pages}
            onPage={setPage}
            label="Pages of names"
            note={fmt(v.pagination.total) + " names"}
          />
        </>
      )}
      <details className="more">
        <summary>What could the parcels we don't count change?</summary>
        <div className="more-body">
          <p className="small">
            The score only uses parcels recorded to the names counted here. If every
            other housing parcel had its own separate owner, the score across all{" "}
            {fmt(row.all_housing_n)} housing parcels would be{" "}
            <b>{layerText("name_distribution", row.wider_universe_allocation_bounds.lower_hhi_10000)}</b>.
            If they all belonged to the largest name, it would be{" "}
            <b>{layerText("name_distribution", row.wider_universe_allocation_bounds.upper_hhi_10000)}</b>.
            These are the two extremes of the arithmetic, not a margin of error.
          </p>
        </div>
      </details>
    </div>
  );
}

export function Atlas() {
  const { data, rows, state, set, selectTract, pin } = useWorkspace();
  const layer = layerOf(state);
  const spec = LAYERS.find((l) => l.id === layer)!;
  const county = useMemo(() => rows.filter((r) => r.county === state.county), [rows, state.county]);
  const features = useMemo(() => {
    const ids = new Set(county.map((r) => r.tract_geoid));
    return data.geo.features.filter((f) => ids.has(f.properties.geoid));
  }, [data, county]);
  const byId = useMemo(() => new Map(rows.map((r) => [r.tract_geoid, r])), [rows]);
  const cohort = state.nameCohort || "all_public_organizations";

  const manifest = useQuery({
    queryKey: ["name-concentration-manifest", data.release_id],
    enabled: layer === "name_distribution",
    queryFn: async ({ signal }) =>
      assertConcentrationManifest(
        await concentrationJSON("/manifest", data.release_id, null, signal),
        data.release_id,
      ),
  });
  const spread = useQuery({
    queryKey: ["name-concentration", data.release_id, manifest.data?.concentration_id, state.county, cohort],
    enabled: layer === "name_distribution" && !!manifest.data,
    queryFn: ({ signal }) => loadConcentrationCounty(manifest.data!, state.county, cohort, signal),
  });
  const spreadById = useMemo(
    () => new Map((spread.data?.items ?? []).map((item) => [item.tract_geoid, item])),
    [spread.data],
  );

  const value = (id: string): number | null => {
    if (layer === "name_distribution") return spreadById.get(id)?.public_name_hhi_10000 ?? null;
    const row = byId.get(id);
    return row ? (layerValue(row, layer, state.ownershipDenominator) ?? null) : null;
  };
  const available = county.filter((r) => value(r.tract_geoid) != null).length;
  const t = state.tract ? byId.get(state.tract) : undefined;
  const selected = t && t.county === state.county ? t : undefined;
  const spreadRow = selected ? spreadById.get(selected.tract_geoid) : undefined;
  const survey = layer === "share30_pct" || layer === "share50_pct";
  const entry =
    selected && (survey || layer === "business_pct")
      ? comparisonEntries(rows, data.uncertainty, [selected.tract_geoid], layer, state.ownershipDenominator)[0]
      : null;
  const share = selected && survey
    ? data.uncertainty.tracts[selected.tract_geoid]?.[layer === "share50_pct" ? "share50" : "share30"]
    : null;
  const precision = survey ? measureReliability(layer, share) : null;
  const basis = selected ? businessParcelBasis(selected, state.ownershipDenominator) : null;
  const pinned = selected ? state.pins.includes(selected.tract_geoid) : false;

  const [opened, setOpened] = useOpenedName(selected?.tract_geoid ?? null);
  const layerError = layer === "name_distribution" ? manifest.error || spread.error : null;

  return (
    <Figure
      className="atlas"
      label={
        <>
          {cap(state.county)} County · {fmt(county.length)} Census tracts · {spec.source}
        </>
      }
      title={spec.title}
      tools={<AtlasTools county={county} />}
      foot={
        <>
          {spec.reads} {fmt(available)} of {fmt(county.length)} tracts have a value on this
          layer. A hatched tract has none, which is different from zero.
        </>
      }
    >
      <div className="atlas-grid">
        <div className="atlas-map">
          <div className="ramp">
            <span className="ramp-scale">
              {spec.low}
              <i
                style={{
                  background: `linear-gradient(90deg, ${[0, 0.25, 0.5, 0.75, 1]
                    .map((s) => ramp(s))
                    .join(",")})`,
                }}
              />
              {spec.high}
            </span>
            <span className="ramp-key">
              <i className="ramp-none" /> no value
            </span>
            <span className="ramp-key">
              <i className="ramp-selected" /> selected
            </span>
            <span className="ramp-key">
              <i className="ramp-pinned" /> in the comparison
            </span>
          </div>
          {layerError ? (
            <State error onRetry={() => void (manifest.error ? manifest.refetch() : spread.refetch())}>
              {failure(layerError, "This map layer")}
            </State>
          ) : (
            <Choropleth
              features={features}
              color={(id) => {
                const v = value(id);
                return v == null ? null : ramp(v / spec.max);
              }}
              selected={selected?.tract_geoid ?? null}
              pins={state.pins}
              onSelect={selectTract}
              tip={(id) => [spec.option, layerText(layer, value(id))]}
              label={`Map of ${cap(state.county)} County tracts shaded by: ${spec.title}. The table below lists every value.`}
              fitKey={state.county}
            />
          )}
          <div className="row atlas-export">
            {layer === "name_distribution" && spread.data && manifest.data && (
              <button
                type="button"
                className="btn sm quiet"
                onClick={() =>
                  download(
                    `flhouse-${state.county}-recorded-name-distribution.csv`,
                    csv(distributionTableRows(manifest.data!, spread.data!.items)),
                    "text/csv",
                  )
                }
              >
                Download this layer for every tract (CSV)
              </button>
            )}
          </div>
        </div>

        <aside className="atlas-read" aria-label="The selected tract" aria-live="polite">
          {!selected ? (
            <div className="atlas-empty">
              <LinkNotice />
              <p className="label">No tract selected</p>
              <p className="display h-step">Choose a tract on the map.</p>
              <p className="small">
                Its value, what the value is out of and its margin of error will appear
                here, and its property records will open below the map. You can also pick
                one from the “Find a tract” list or the table below.
              </p>
            </div>
          ) : (
            <>
              <p className="label">Selected · tract ID {selected.tract_geoid}</p>
              <p className="display h-step">
                {cap(selected.county)} County, tract {short(selected.tract_geoid)}
              </p>
              <p className="bignum atlas-value">{layerText(layer, value(selected.tract_geoid))}</p>
              <p className="atlas-value-what">{spec.title}</p>
              {value(selected.tract_geoid) != null && (
                <p className="atlas-plain">
                  <b>In plain words.</b> {spec.say(value(selected.tract_geoid)!)}
                </p>
              )}
              <dl className="kv atlas-kv">
                {survey && entry && (
                  <>
                    <dt>The count</dt>
                    <dd>
                      {share?.estimate_pct != null && <>About {fmt(share.numerator)} of </>}
                      {fmt(entry.denominator)} renter households in the calculation
                    </dd>
                    <dt>
                      Likely range
                      <span className="atlas-term">the 90% interval</span>
                    </dt>
                    <dd>
                      {entry.low != null && entry.high != null ? (
                        <>
                          <b>
                            {fmt(entry.low, 1)}% to {fmt(entry.high, 1)}%
                          </b>
                          <IntervalBar low={entry.low} high={entry.high} estimate={entry.estimate!} />
                          <span className="atlas-gloss">
                            The survey asked some households, not all of them, so the true
                            share is probably somewhere in this range.
                          </span>
                        </>
                      ) : (
                        entry.reason
                      )}
                    </dd>
                    <dt>How solid it is</dt>
                    <dd>
                      {precision?.cv == null ? (
                        "The survey gives no reliability figure for this estimate."
                      ) : (
                        <>
                          <b>{precision.status === "flagged" ? "Shaky." : "Solid enough to compare."}</b>{" "}
                          {precision.status === "flagged"
                            ? "The range is wide next to the number, so read it as a rough indication."
                            : "The range is narrow enough, compared with the estimate, to compare this tract with others."}
                          <span className="atlas-gloss">
                            Our rule: the survey reports how far each estimate could be off
                            (its standard error). When that is more than 30% of the estimate
                            itself, we call the estimate shaky. For this one it is{" "}
                            {precision.cv.toFixed(1)}% of the estimate.
                          </span>
                        </>
                      )}
                    </dd>
                  </>
                )}
                {layer === "business_pct" && basis && (
                  <>
                    <dt>Count</dt>
                    <dd>
                      {fmt(basis.business)} of {fmt(basis.base)}{" "}
                      {state.ownershipDenominator === "classified"
                        ? "housing parcels with a known owner type"
                        : "housing parcels"}
                    </dd>
                    <dt>Owner type unknown</dt>
                    <dd>
                      {fmt(basis.unknown)} of {fmt(basis.housing)} housing parcels
                    </dd>
                  </>
                )}
                {layer === "index" && (
                  <>
                    <dt>Built from</dt>
                    <dd>
                      {Number(selected.rank_grapi != null) + Number(selected.rank_share30 != null)} of 2
                      ranked measures available
                    </dd>
                    <dt>Households</dt>
                    <dd>{fmt(selected.b25070_denominator)} renter households in the calculation</dd>
                  </>
                )}
                {layer === "name_distribution" && spreadRow && (
                  <>
                    <dt>Parcels counted</dt>
                    <dd>
                      {fmt(spreadRow.public_n)} of {fmt(spreadRow.all_housing_n)} housing parcels (
                      {pct(spreadRow.public_coverage_pct)}) are recorded to the names counted here
                    </dd>
                    <dt>Names</dt>
                    <dd>{fmt(spreadRow.public_group_count)}</dd>
                    <dt>Largest name</dt>
                    <dd>
                      {fmt(spreadRow.largest_name_parcels)} parcels,{" "}
                      {pct(spreadRow.largest_name_share_public_pct)} of the counted parcels
                    </dd>
                  </>
                )}
              </dl>
              {(selected.flag_student25 || selected.flag_low_renter_units) && (
                <p className="limit">
                  {selected.flag_student25 &&
                    "At least a quarter of this tract's residents are college or graduate students, which pushes rent burden up. "}
                  {selected.flag_low_renter_units && "This tract has few renter households, so its estimates move easily. "}
                </p>
              )}
              <p className="note">
                {survey
                  ? "This describes the tract as a whole. It isn't a fact about any one household or property."
                  : layer === "business_pct"
                    ? "We classify owners from the recorded name alone."
                    : layer === "index"
                      ? "A higher score reflects the formula we chose. It isn't a statistical test that two tracts differ."
                      : "A high score means few names hold the organization-owned parcels. It doesn't show that those names are related or that the homes are rented."}
              </p>
              <div className="atlas-actions">
                <button
                  type="button"
                  className="btn solid"
                  aria-pressed={pinned}
                  disabled={!pinned && state.pins.length === 3}
                  onClick={() => pin(selected.tract_geoid)}
                >
                  {pinned ? "Remove from the comparison" : "Add to the comparison"}
                </button>
                <button type="button" className="btn quiet" onClick={() => set({ tract: null })}>
                  Clear
                </button>
              </div>
              {layer === "name_distribution" && spreadRow && manifest.data && spreadRow.status === "available" && (
                <SpreadNames

                  key={spreadRow.tract_geoid + ":" + spreadRow.cohort}
                  manifest={manifest.data}
                  row={spreadRow}
                  opened={opened}
                  onName={setOpened}
                />
              )}
            </>
          )}
        </aside>
      </div>
      {selected && <TractRecords row={selected} opened={opened} onName={setOpened} />}
    </Figure>
  );
}
