import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../../workspace";
import { Figure, State } from "../../ui/Bits";
import { Pager, PageFailure, pagingState, usePagedEvidence } from "../../ui/Paged";
import { cap, fmt, noHomeCount, short, useCodes } from "../../lib/analysis";
import { longDate } from "../../lib/example";
import { fitBounds, geometryPath, isGeometry, padBounds, type Geometry } from "../../lib/geo";
import {
  assertParcelPage,
  parcelJSON,
  parcelMeta,
  parcelParams,
  type ParcelMeta,
  type ParcelPage,
  type ParcelRow,
  type ParcelTransferEvidence,
} from "../../lib/parcels";
import { featureBounds } from "../../lib/spatial";
import { MapControls, usePanZoom } from "../../viz/usePanZoom";
import { useSize } from "../../hooks";
import type { Selection } from "../../types";
import { failure } from "../../lib/failure";
import { APIError } from "../../lib/api";
import { lookupOf } from "../../lib/parcels";
import { NamePeek, useNameRecord } from "../../ui/NamePeek";
import { Fragment } from "react";

const OWNER_TYPE: Record<string, string> = {
  business: "business",
  government: "government",
  other_organization: "other organization",
};
const MATCH: Record<string, string> = {
  unique: "One company has this name",
  ambiguous: "Several companies have this name",
  none: "No company has this name",
  not_observed: "Not compared with the registry",
  conflicting: "Our name checks disagree",
};
const TIER: Record<string, string> = {
  A: "The state roll's owner-type code",
  B: "A company filing has this exact name",
  C: "Only the form of the name (for example, it ends in LLC)",
  D: "Unclear",
};
const PERIOD: Record<string, string> = {
  "2012-2019": "2012 to 2019 (eight years)",
  "2020-2022": "2020 to 2022 (three years)",
  "2023-2026 partial": "2023 to 2026 (2026 is partial)",
};
const outline = (status: string) =>
  status.includes("reviewed") && !status.includes("unreviewed")
    ? "Outline checked"
    : status.includes("unavailable")
      ? "No outline"
      : "Outline not checked";

type GeometryPage = {
  release_id: string;
  parcel_release_id: string;
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
  scope: Record<string, unknown>;
  geo: {
    type: "FeatureCollection";
    features: Array<{ type: "Feature"; id: string; properties: ParcelRow; geometry: unknown }>;
  };
  geometry_coverage: {
    eligible_parcels: number;
    checked_polygons: number;
    not_shown_without_checked_geometry: number;
    page_features: number;
  };
  dates: Record<string, unknown>;
  limitations: string[];
};

function ParcelOutlines({ params, parcelRelease }: { params: URLSearchParams; parcelRelease: string }) {
  const { data, state, set } = useWorkspace();
  const [on, setOn] = useState(false);
  const [box, { width }] = useSize<HTMLDivElement>();
  const height = Math.min(520, Math.max(300, Math.round(width * 0.56)));
  const [hover, setHover] = useState<{ x: number; y: number; row: ParcelRow } | null>(null);
  const scopeParams = new URLSearchParams(params);
  scopeParams.delete("page");
  scopeParams.delete("page_size");
  const scope = scopeParams.toString();
  const pan = usePanZoom(width, height, 40, scope);

  const [paged, setPaged] = useState({ scope, page: 1 });
  const page = paged.scope === scope ? paged.page : 1;
  const setPage = (next: number) => setPaged({ scope, page: next });
  const q = new URLSearchParams(scopeParams);
  q.set("page", String(page));
  q.set("page_size", "100");
  const query = useQuery({
    queryKey: ["parcel-geometry", q.toString()],
    enabled: on,
    retry: 1,
    queryFn: async ({ signal }) => {
      const value = await parcelJSON<GeometryPage>("/geometry?" + q, signal);
      const expected = Math.min(100, Math.max(0, value.total - (page - 1) * 100));
      if (
        value.release_id !== data.release_id ||
        value.parcel_release_id !== parcelRelease ||
        value.page !== page ||
        value.page_size !== 100 ||
        value.total_pages !== Math.ceil(value.total / 100) ||
        value.geo.features.length !== expected ||
        value.geometry_coverage.page_features !== expected ||
        value.geometry_coverage.checked_polygons !== value.total ||
        value.geo.features.some((f) => f.properties.geometry_status !== "reviewed")
      )
        throw new Error("These outlines don't match the list they were asked for.");
      return value;
    },
  });
  const result = query.data;
  const drawn = useMemo(() => {
    if (!result || !width) return null;
    const features = result.geo.features.filter((f) => isGeometry(f.geometry));
    const bounds = featureBounds(features);
    if (!bounds) return null;
    const fit = fitBounds(padBounds(bounds, 0.06), width, height, 10);
    return {
      fit,
      parcels: features.map((f) => ({ row: f.properties, d: geometryPath(f.geometry as Geometry, fit, 2) })),
    };
  }, [result, width, height]);
  function filterToView() {
    if (!drawn) return;
    const { view } = pan;
    const [west, north] = drawn.fit.invert(-view.x / view.k, -view.y / view.k);
    const [east, south] = drawn.fit.invert((width - view.x) / view.k, (height - view.y) / view.k);
    set({ parcelBbox: [west, south, east, north].map((n) => n.toFixed(6)).join(","), page: 1 });
  }
  return (
    <div className="outlines">
      <div className="outlines-head">
        <div>
          <p className="label">Where these parcels are</p>
          <p className="small muted">
            Outlines load 100 at a time for the parcels in the list. We only draw outlines
            that passed our shape checks. A parcel without one isn't drawn, which doesn't
            mean the land is empty.
          </p>
        </div>
        <button type="button" className="btn sm" aria-expanded={on} onClick={() => setOn(!on)}>
          {on ? "Hide the outlines" : "Show the outlines"}
        </button>
      </div>
      {state.parcelBbox && (
        <p className="limit">
          <b>The list is limited to an area of the map.</b> Only parcels whose outline
          touches that area are listed.{" "}
          <button type="button" className="linkish" onClick={() => set({ parcelBbox: "", page: 1 })}>
            Remove the area filter
          </button>
        </p>
      )}
      {on &&
        (query.error ? (
          <State error onRetry={() => void query.refetch()}>
            {failure(query.error, "The parcel outlines")}
          </State>
        ) : !result ? (
          <State>Loading parcel outlines…</State>
        ) : (
          <>
            <div
              ref={box}
              className="choro outlines-map"
              style={{ minHeight: 300 }}
              role="group"
              aria-label="Map of parcel outlines you can zoom and move"
              {...pan.keys}
            >
              {drawn && (
                <svg
                  ref={pan.bind}
                  width={width}
                  height={height}
                  viewBox={`0 0 ${width} ${height}`}
                  role="img"
                  aria-label={`Outlines of ${fmt(result.geo.features.length)} parcels from the list. The table below lists the same parcels.`}
                  className={pan.view.k > 1 ? "is-zoomed" : undefined}
                  {...pan.handlers}
                  onPointerLeave={() => {
                    pan.handlers.onPointerLeave();
                    setHover(null);
                  }}
                >
                  <g transform={pan.transform}>
                    {drawn.parcels.map((p) => (
                      <path
                        key={p.row.county + p.row.parcel_id}
                        d={p.d}
                        className={"pmap-parcel" + (p.row.group_id === state.group ? " is-selected" : "")}
                        style={{ vectorEffect: "non-scaling-stroke" }}
                        onPointerMove={(e) => {
                          if (pan.dragging()) return;
                          const r = e.currentTarget.ownerSVGElement!.getBoundingClientRect();
                          setHover({ x: e.clientX - r.left, y: e.clientY - r.top, row: p.row });
                        }}
                        onClick={() => {
                          if (!pan.dragging()) set(lookupOf(p.row, state.county));
                        }}
                      />
                    ))}
                  </g>
                </svg>
              )}
              <MapControls pan={pan} what="area" />
              {hover && (
                <div className="tip" style={{ left: hover.x, top: hover.y }}>
                  <b className="mono pre">{hover.row.parcel_id}</b>
                  <span>{useCodes[hover.row.use_code] ?? "Use code " + hover.row.use_code}</span>
                  <span>{hover.row.units == null ? "No home count" : fmt(hover.row.units) + " recorded homes"}</span>
                </div>
              )}
            </div>
            <div className="row outlines-tools">
              <button type="button" className="btn sm quiet" onClick={filterToView}>
                Limit the list to the area in view
              </button>
              <span className="small muted">
                {fmt(result.geo.features.length)} of {fmt(result.total)} checked outlines ·{" "}
                {result.geometry_coverage.not_shown_without_checked_geometry === 1
                  ? "1 parcel in the list has none"
                  : fmt(result.geometry_coverage.not_shown_without_checked_geometry) + " parcels in the list have none"}
              </span>
            </div>
            {result.total_pages > 1 && (
              <nav className="pager" aria-label="Pages of outlines">
                <button type="button" className="btn sm quiet" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                  ← Previous 100
                </button>
                <p className="pager-where" role="status">
                  Outlines page {fmt(page)} of {fmt(result.total_pages)}
                </p>
                <button
                  type="button"
                  className="btn sm quiet"
                  disabled={page >= result.total_pages}
                  onClick={() => setPage(page + 1)}
                >
                  Next 100 →
                </button>
              </nav>
            )}
          </>
        ))}
    </div>
  );
}

function TransferFilter({ meta }: { meta: ParcelMeta }) {
  const { state, set } = useWorkspace();
  const transfers = meta.transfers;
  if (!transfers)
    return state.parcelPeriod ? (
      <p className="limit">
        This data doesn't include the transfer-period filter.{" "}
        <button
          type="button"
          className="linkish"
          onClick={() => set({ parcelPeriod: "", parcelTransferCohort: "all_recorded", page: 1 })}
        >
          Remove it
        </button>
      </p>
    ) : null;
  return (
    <details className="more parcels-history" open={!!state.parcelPeriod}>
      <summary>
        Only parcels with a recorded transfer in a period
        {state.parcelPeriod ? " · " + (PERIOD[state.parcelPeriod] ?? state.parcelPeriod) : " (optional)"}
      </summary>
      <div className="more-body">
        <div className="parcels-filters">
          <label className="field">
            <span>Period</span>
            <select
              value={state.parcelPeriod || ""}
              onChange={(e) =>
                set({
                  parcelPeriod: e.target.value as Selection["parcelPeriod"],
                  parcelTransferCohort: e.target.value ? state.parcelTransferCohort : "all_recorded",
                  page: 1,
                })
              }
            >
              <option value="">Any time (no period filter)</option>
              {transfers.periods.map((period) => (
                <option key={period} value={period}>
                  {PERIOD[period] ?? period}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Which transfers</span>
            <select
              disabled={!state.parcelPeriod}
              value={state.parcelTransferCohort || "all_recorded"}
              onChange={(e) =>
                set({
                  parcelTransferCohort: e.target.value as Selection["parcelTransferCohort"],
                  page: 1,
                })
              }
            >
              <option value="all_recorded">Every recorded transfer</option>
              <option value="county_deed_candidates">Only deeds that look like sales</option>
            </select>
          </label>
        </div>
        <p className="note">
          This keeps parcels that had a recorded transfer in the period. It doesn't mean
          the name on the parcel today bought it then. The three periods aren't the same
          length, and the two counties label deeds differently.
        </p>
      </div>
    </details>
  );
}

function TransferMeaning({ meta, evidence }: { meta: ParcelMeta; evidence?: ParcelTransferEvidence | null }) {
  const { state } = useWorkspace();
  if (!state.parcelPeriod || !evidence) return null;
  const counties =
    state.parcelScope === "group" && state.group && !state.local
      ? (["duval", "leon"] as const)
      : ([state.county] as const);
  return (
    <div className="parcels-meaning">
      <p>
        <b>{fmt(evidence.current_public_parcels_with_matching_event)}</b> of{" "}
        <b>{fmt(evidence.current_public_parcels_before_period_filter)}</b> parcels that
        match the other filters had a recorded transfer in{" "}
        {PERIOD[evidence.period] ?? evidence.period}:{" "}
        <b>{fmt(evidence.retained_event_keys)}</b> transfers in all. Parcels and transfers
        are counted separately because one parcel can change hands more than once.
      </p>
      <p className="note">
        The other{" "}
        {fmt(evidence.parcels_without_matching_retained_event_in_selected_period_and_cohort)}{" "}
        have no transfer on file for this period. That isn't proof nothing happened.
      </p>
      <details className="more">
        <summary>How complete the transfer history is</summary>
        <div className="more-body">
          {counties.map((county) => {
            const item = meta.transfers?.counties[county];
            return item ? (
              <p className="small" key={county}>
                <b>{cap(county)} County.</b>{" "}
                {fmt(item.coverage.public_parcels_with_no_retained_event_key)} listed parcels
                have no transfer on file at all, and{" "}
                {fmt(item.coverage.public_parcels_without_consistent_date_in_requested_periods)}{" "}
                have none with a usable date in these three periods. Transfer dates in the
                file run from {longDate(item.minimum_observed_consistent_event_date)} to{" "}
                {longDate(item.maximum_observed_consistent_event_date)}; the last date is the
                newest we saw, not a promise the file is complete up to it.
              </p>
            ) : null;
          })}
        </div>
      </details>
    </div>
  );
}

export function Parcels() {
  const { data, state, set } = useWorkspace();
  const [lookup, setLookup] = useState(state.parcelLookup || "");
  const found = useRef<HTMLDivElement>(null);
  useEffect(() => setLookup(state.parcelLookup || ""), [state.parcelLookup]);
  useEffect(() => {
    if (state.parcelLookup) found.current?.focus({ preventScroll: true });
  }, [state.parcelLookup]);

  const meta = useQuery({
    queryKey: ["parcel-meta", data.release_id],
    queryFn: ({ signal }) => parcelMeta(data.release_id, signal),
    retry: 1,
  });

  const scopeParams = new URLSearchParams(
    meta.data ? parcelParams(state, data.release_id, meta.data.parcel_release_id, 1) : undefined,
  );
  scopeParams.delete("page");
  const scopeKey = scopeParams.toString();
  const [paged, setPaged] = useState({ scope: scopeKey, page: 1 });
  const page = paged.scope === scopeKey ? paged.page : 1;
  const setPage = (next: number) => setPaged({ scope: scopeKey, page: next });
  const q = meta.data ? parcelParams(state, data.release_id, meta.data.parcel_release_id, page) : null;
  const key = q?.toString();

  const [peek, setPeek] = useState<{ at: string; id: string; county: ParcelRow["county"] } | null>(null);
  useEffect(() => setPeek(null), [scopeKey, page]);
  const list = usePagedEvidence({
    scope: ["parcels", scopeKey],
    page,
    enabled: !!q,
    fetchPage: async (signal) =>
      assertParcelPage(
        await parcelJSON<ParcelPage>("?" + key, signal),
        data.release_id,
        meta.data!.parcel_release_id,
        page,
        q!,
      ),
    pageOf: (value) => value.page,
  });
  const one = useQuery({
    queryKey: ["parcel-lookup", data.release_id, meta.data?.parcel_release_id, state.county, state.parcelLookup],
    enabled: !!meta.data && !!state.parcelLookup,
    retry: false,
    queryFn: async ({ signal }) => {
      const v = await parcelJSON<{ release_id: string; parcel_release_id: string; item: ParcelRow }>(
        "/lookup?" +
          new URLSearchParams({
            release_id: data.release_id,
            parcel_release_id: meta.data!.parcel_release_id,
            county: state.county,
            parcel_id: state.parcelLookup!,
          }),
        signal,
      );
      if (
        v.release_id !== data.release_id ||
        v.parcel_release_id !== meta.data!.parcel_release_id ||
        v.item.county !== state.county
      )
        throw new Error("That lookup didn't match this county and data.");
      return v.item;
    },
  });

  const foundName = useNameRecord(one.data?.group_id ?? null, one.data?.county ?? state.county);

  const sameName = (item: ParcelRow): Partial<Selection> => ({
    group: item.group_id,
    parcelScope: "group",
    parcelPeriod: "",
    parcelTransferCohort: "all_recorded",
    parcelBbox: "",
    parcelLookup: "",
    parcelTier: "",
    parcelMatch: "",
    local: false,
    useCode: "",
    page: 1,
  });
  const tier = (code: string) => TIER[code] ?? meta.data?.evidence_tier_labels[code] ?? code;
  const result = list.data;
  const byGroup = state.parcelScope === "group" && !!state.group;

  return (
    <Figure
      className="parcels"
      label={
        <>
          <i className="dot" style={{ ["--sw" as string]: "var(--src-roll)" }} /> Statewide property
          roll · parcels recorded to an organization
          {meta.data && " · assessed " + longDate(String((meta.data.dates as Record<string, string> | undefined)?.assessment_as_of ?? ""))}
        </>
      }
      title="Look up a parcel, or list the parcels under a name"
      foot={
        <>
          This list holds only housing parcels recorded to an organization. A parcel that
          isn't found here may be recorded to a person, kept confidential (Florida law
          lets some owners keep their records out of public view) or simply not housing.
          All three give the same “not found”, on purpose.
        </>
      }
    >
      <form
        className="parcels-lookup"
        onSubmit={(e) => {
          e.preventDefault();
          set({ parcelLookup: lookup.trim() });
        }}
      >
        <label className="field">
          <span>Exact parcel ID in {cap(state.county)} County</span>
          <input
            type="text"
            value={lookup}
            maxLength={80}
            pattern={String.raw`[A-Za-z0-9 ._\/\-]+`}
            onChange={(e) => setLookup(e.target.value)}
            placeholder="Type the ID exactly"
            aria-describedby="parcel-id-hint"
            required
          />
        </label>
        <button className="btn solid" type="submit" disabled={!lookup.trim()}>
          Look up
        </button>
        {state.parcelLookup && (
          <button
            type="button"
            className="btn quiet"
            onClick={() => {
              setLookup("");
              set({ parcelLookup: "" });
            }}
          >
            Clear
          </button>
        )}
      </form>
      <p className="note" id="parcel-id-hint">
        {state.county === "leon"
          ? "Type the ID as the county writes it. Leon County IDs can have two spaces in a row, and both count."
          : "Type the ID as the county writes it, with any spaces or dashes it has."}
      </p>
      {state.parcelLookup && meta.data && (
        <div className="parcels-found" ref={found} tabIndex={-1} aria-live="polite">
          {one.isPending ? (
            <State>Looking up this parcel…</State>
          ) : one.error ? (
            one.error instanceof APIError && one.error.status === 404 ? (
              <State>
                Not found among housing parcels recorded to an organization. That doesn't mean
                the parcel doesn't exist.
              </State>
            ) : (
              <State error onRetry={() => void one.refetch()}>
                {failure(one.error, "The lookup")}
              </State>
            )
          ) : one.data ? (
            <>
              <p className="label">Found</p>
              <p className="parcels-id mono pre">{one.data.parcel_id}</p>
              <dl className="kv">
                <dt>Recorded name</dt>
                <dd>
                  {foundName.data ? (
                    <>
                      <b className="mono">{foundName.data.group.name}</b>
                      <span className="tbl-sub">
                        Owner type: {OWNER_TYPE[foundName.data.group.owner_type] ?? "organization"}. We set
                        the type by rule from the records.
                      </span>
                    </>
                  ) : foundName.error ? (
                    "We couldn't load the name right now."
                  ) : (
                    "Loading the name…"
                  )}
                </dd>
                <dt>Where</dt>
                <dd>
                  {cap(one.data.county)} County,{" "}
                  {one.data.tract_geoid ? "tract " + short(one.data.tract_geoid) : "no tract on file"}
                </dd>
                <dt>Property type</dt>
                <dd>
                  {useCodes[one.data.use_code] ?? "Use code " + one.data.use_code} (code{" "}
                  {one.data.use_code})
                </dd>
                <dt>Recorded homes</dt>
                <dd>{one.data.units == null ? "No count recorded" : fmt(one.data.units)}</dd>
                <dt>How we decided the owner type</dt>
                <dd>{tier(one.data.tier)}</dd>
                <dt>Company filing</dt>
                <dd>{MATCH[one.data.match_status] ?? one.data.match_status}</dd>
              </dl>
              <div className="row">
                <button
                  type="button"
                  className="btn sm"
                  aria-expanded={peek?.at === "found"}
                  onClick={() =>
                    setPeek(
                      peek?.at === "found"
                        ? null
                        : { at: "found", id: one.data!.group_id, county: one.data!.county },
                    )
                  }
                >
                  {peek?.at === "found"
                    ? "Hide the name and owner type on this parcel"
                    : "Show the name and owner type on this parcel"}
                </button>
                <button type="button" className="btn sm quiet" onClick={() => set(sameName(one.data!))}>
                  List every parcel under that name
                </button>
              </div>
              {peek?.at === "found" && (
                <NamePeek id={peek.id} county={peek.county} onClose={() => setPeek(null)} />
              )}
            </>
          ) : null}
        </div>
      )}

      {meta.isPending ? (
        <State>Loading the parcel list…</State>
      ) : meta.error ? (
        <State error onRetry={() => void meta.refetch()}>
          {failure(meta.error, "The parcel list")}
        </State>
      ) : (
        <>
          <div className="parcels-filters">
            <label className="field">
              <span>List</span>
              <select
                value={byGroup ? "group" : "county"}
                onChange={(e) =>
                  set({
                    parcelScope: e.target.value as "county" | "group",
                    parcelBbox: "",
                    page: 1,
                  })
                }
              >
                <option value="county">All of {cap(state.county)} County</option>
                <option value="group" disabled={!state.group}>
                  Only the selected name{state.group ? "" : " (select a name first)"}
                </option>
              </select>
            </label>
            <label className="field">
              <span>How we decided the owner type</span>
              <select value={state.parcelTier || ""} onChange={(e) => set({ parcelTier: e.target.value, page: 1 })}>
                <option value="">Any</option>
                {Object.keys(meta.data.evidence_tier_labels).map((code) => (
                  <option key={code} value={code}>
                    {tier(code)}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Company filing</span>
              <select value={state.parcelMatch || ""} onChange={(e) => set({ parcelMatch: e.target.value, page: 1 })}>
                <option value="">Any</option>
                {Object.entries(MATCH).map(([code, label]) => (
                  <option key={code} value={code}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Property type</span>
              <select value={state.useCode} onChange={(e) => set({ useCode: e.target.value, page: 1 })}>
                <option value="">All housing types</option>
                {Object.entries(useCodes).map(([code, name]) => (
                  <option key={code} value={code}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <div className="parcels-filter-end">
              <label className="check">
                <input
                  type="checkbox"
                  disabled={!state.tract}
                  checked={state.local && !!state.tract}
                  onChange={(e) => set({ local: e.target.checked, page: 1 })}
                />
                Only tract {state.tract ? short(state.tract) : "(select a tract first)"}
              </label>
              <button
                type="button"
                className="btn sm quiet"
                onClick={() =>
                  set({
                    parcelScope: "county",
                    parcelPeriod: "",
                    parcelTransferCohort: "all_recorded",
                    parcelBbox: "",
                    parcelTier: "",
                    parcelMatch: "",
                    useCode: "",
                    local: false,
                    page: 1,
                  })
                }
              >
                Reset the parcel filters
              </button>
            </div>
          </div>
          <p className="note">
            Owner type is the kind of name on the record: a business, a government or another
            organization. “How we decided the owner type” filters by what that decision rested
            on.
          </p>
          <TransferFilter meta={meta.data} />
          {q && <ParcelOutlines params={q} parcelRelease={meta.data.parcel_release_id} />}

          {list.phase === "loading" || list.phase === "idle" ? (
            <State>Loading parcels…</State>
          ) : list.phase === "error" || !result ? (
            <State error onRetry={list.retry}>
              {failure(list.error, "The parcel list")}
            </State>
          ) : (
            <>
              <div className="register-summary">
                <p role="status">
                  <b className="bignum">{fmt(result.total)}</b>
                  <span>
                    {result.total === 1 ? "parcel matches" : "parcels match"}, recorded under{" "}
                    {fmt(result.counts.groups)} {result.counts.groups === 1 ? "name" : "names"}, with{" "}
                    {fmt(result.counts.known_units)} recorded homes.{" "}
                    {noHomeCount(result.counts.missing_unit_parcels)}
                    {byGroup && !state.local && " A name's parcels can be in both counties."}
                  </span>
                </p>
                <a className="btn sm quiet" download href={"/api/investigation/parcels/export.csv?" + key}>
                  Download all {fmt(result.total)} parcels (CSV)
                </a>
              </div>
              <TransferMeaning meta={meta.data} evidence={result.transfer_evidence} />
              <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Parcels" {...pagingState(list)}>
                <table className="tbl">
                  <thead>
                    <tr>
                      <th>Parcel ID</th>
                      <th>Tract</th>
                      <th>Property type</th>
                      <th className="n">Homes</th>
                      <th>How we decided the owner type</th>
                      <th>Company filing</th>
                      <th>Outline</th>
                      <th>Recorded name</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.items.map((item) => {
                      const at = item.county + item.parcel_id;
                      return (
                      <Fragment key={at}>
                      <tr aria-selected={peek?.at === at}>
                        <th>
                          <button
                            type="button"
                            className="linkish mono pre"
                            onClick={() => set(lookupOf(item, state.county))}
                          >
                            {item.parcel_id}
                          </button>
                          <span className="tbl-sub">{cap(item.county)}</span>
                        </th>
                        <td>{item.tract_geoid ? short(item.tract_geoid) : "None"}</td>
                        <td>{useCodes[item.use_code] ?? item.use_code}</td>
                        <td className="n">{item.units == null ? "—" : fmt(item.units)}</td>
                        <td>{tier(item.tier)}</td>
                        <td>{MATCH[item.match_status] ?? item.match_status}</td>
                        <td>{outline(item.geometry_status)}</td>
                        <td>
                          <button
                            type="button"
                            className="linkish"
                            aria-expanded={peek?.at === at}
                            onClick={() =>
                              setPeek(peek?.at === at ? null : { at, id: item.group_id, county: item.county })
                            }
                          >
                            {peek?.at === at ? "Hide the name" : "Show the name"}
                          </button>
                          {" · "}
                          <button type="button" className="linkish" onClick={() => set(sameName(item))}>
                            Only its parcels
                          </button>
                        </td>
                      </tr>
                      {peek?.at === at && (
                        <tr className="peek-row">
                          <td colSpan={8}>
                            <NamePeek id={peek.id} county={peek.county} onClose={() => setPeek(null)} />
                          </td>
                        </tr>
                      )}
                      </Fragment>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              {!result.items.length && (
                <State>
                  {result.total === 0 ? (
                    "No parcel matches these filters."
                  ) : (
                    <>
                      This page is past the end of the list.
                      <button type="button" className="btn sm" onClick={() => setPage(1)}>
                        Back to the first page
                      </button>
                    </>
                  )}
                </State>
              )}
              <Pager
                frame={list}
                page={result.page}
                totalPages={result.total_pages}
                onPage={setPage}
                label="Pages of parcels"
                note={fmt(result.total) + " parcels, five to a page"}
              />
              <PageFailure frame={list} onStay={() => setPage(result.page)} />
            </>
          )}
        </>
      )}
    </Figure>
  );
}
