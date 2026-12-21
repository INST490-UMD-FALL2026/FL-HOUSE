import { useEffect, useMemo, useRef, useState } from "react";
import { hashKey, useQuery, type QueryKey } from "@tanstack/react-query";
import { useWorkspace } from "../../workspace";
import { Figure, State } from "../../ui/Bits";
import { NameEvidence } from "../../ui/NameEvidence";
import { NameFootprint } from "../../ui/NamePeek";
import { NameParcels } from "./NameParcels";
import { Pager, PageFailure, pagingState, usePagedEvidence } from "../../ui/Paged";
import { getJSON } from "../../lib/api";
import { cap, fmt, noHomeCount, short, useCodes } from "../../lib/analysis";
import { ramp, inkOn } from "../../lib/color";
import { samePageScope } from "../../lib/pagedEvidence";
import { gridOutside, gridShade, registerGrid } from "../../lib/register";
import { ownerParams } from "../../lib/selection";
import type { OwnerDetail, Owners, Selection } from "../../types";
import { failure } from "../../lib/failure";

const KIND: Record<string, string> = {
  business: "business",
  all: "organization",
  government: "government",
  other_organization: "other organization",
};
const TYPE: Record<string, string> = {
  business: "business",
  government: "government",
  other_organization: "other organization",
};

export function NameRegister() {
  const { data, state, set } = useWorkspace();
  const [search, setSearch] = useState(state.q);
  useEffect(() => setSearch(state.q), [state.q]);
  const listHead = useRef<HTMLHeadingElement>(null);

  const params = ownerParams(state, data.release_id);
  const key = params.toString();

  const scopeParams = new URLSearchParams(params);
  scopeParams.delete("page");
  const scope = scopeParams.toString();

  const register = usePagedEvidence({
    scope: ["owners", scope],
    page: state.page,
    fetchPage: (signal) => getJSON<Owners>("/owners?" + key, signal),
    pageOf: (value) => value.page,
  });
  const placeholder = useMemo(
    () => samePageScope<OwnerDetail>(hashKey(["owner", state.group, scope])),
    [state.group, scope],
  );
  const detailQuery = useQuery<OwnerDetail, Error, OwnerDetail, QueryKey>({
    queryKey: ["owner", state.group, scope, state.page],
    queryFn: ({ signal }) => getJSON<OwnerDetail>("/owners/" + state.group + "?" + key, signal),
    placeholderData: placeholder,
    enabled: !!state.group,
  });
  const result = register.data;
  const detail = detailQuery.data;
  const local = state.local && !!state.tract;
  const grid = useMemo(() => (result ? registerGrid(result, state.group) : null), [result, state.group]);
  const outside = result ? gridOutside(result.matrix) : null;

  const holdings = useMemo(
    () =>
      new Map(
        detail?.holdings
          .filter((h) => h.tract_geoid)
          .map((h) => [h.tract_geoid!, h.counts.housing_parcels]) ?? [],
      ),
    [detail],
  );
  const offMap = detail
    ? detail.holdings.filter((h) => h.tract_geoid === null).reduce((sum, h) => sum + h.counts.housing_parcels, 0)
    : 0;

  const reset: Partial<Selection> = {
    q: "",
    useCode: "",
    minParcels: "",
    maxParcels: "",
    minUnits: "",
    maxUnits: "",
    local: false,
    category: "business",
    page: 1,
  };

  return (
    <Figure
      className="register"
      label={
        <>
          <i className="dot" style={{ ["--sw" as string]: "var(--src-roll)" }} /> Statewide property
          roll · {cap(state.county)} County{local ? " · tract " + short(state.tract!) + " only" : ""}
        </>
      }
      title="Organization names on housing parcels"
      foot={
        <>
          Only names of organizations are listed. Parcels recorded to a person are still
          counted in the county totals elsewhere on this page, but their names are never
          shown. We group parcels by the name after cleanup (upper case, with punctuation and
          extra spaces removed), so two different owners with the same name would be
          grouped together.
        </>
      }
    >
      <form
        className="register-filters"
        onSubmit={(e) => {
          e.preventDefault();
          set({ q: search, page: 1 });
        }}
      >
        <label className="field register-search">
          <span>Search names</span>
          <div className="register-search-row">
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Part of a name as recorded"
            />
            <button className="btn solid" type="submit">
              Search
            </button>
          </div>
        </label>
        <label className="field">
          <span>Kind of organization</span>
          <select
            value={state.category}
            onChange={(e) => set({ category: e.target.value as Selection["category"], page: 1 })}
          >
            <option value="business">Businesses</option>
            <option value="all">All organizations</option>
            <option value="government">Governments</option>
            <option value="other_organization">Other organizations</option>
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
        <label className="field">
          <span>Order by</span>
          <select value={state.sort} onChange={(e) => set({ sort: e.target.value as Selection["sort"], page: 1 })}>
            <option value="parcels">Most housing parcels</option>
            <option value="units">Most recorded homes</option>
            <option value="name">Name</option>
          </select>
        </label>
        <div className="register-more">
          <label className="check">
            <input
              type="checkbox"
              disabled={!state.tract}
              checked={local}
              onChange={(e) => set({ local: e.target.checked, page: 1 })}
            />
            Only tract {state.tract ? short(state.tract) : "(select a tract on the map first)"}
          </label>
          <details className="register-size">
            <summary>Filter by size</summary>
            <div className="register-bounds">
              {(
                [
                  ["minParcels", "At least this many parcels"],
                  ["maxParcels", "At most this many parcels"],
                  ["minUnits", "At least this many homes"],
                  ["maxUnits", "At most this many homes"],
                ] as const
              ).map(([field, label]) => (
                <label className="field" key={field}>
                  <span>{label}</span>
                  <input
                    type="number"
                    min={field.includes("Parcels") ? 1 : 0}
                    value={state[field]}
                    onChange={(e) => set({ [field]: e.target.value, page: 1 })}
                  />
                </label>
              ))}
            </div>
          </details>
          <button
            type="button"
            className="btn sm quiet"
            onClick={() => {
              setSearch("");
              set(reset);
            }}
          >
            Reset the filters
          </button>
        </div>
      </form>

      {register.phase === "loading" || register.phase === "idle" ? (
        <State>Loading the names…</State>
      ) : register.phase === "error" || !result ? (
        <State error onRetry={register.retry}>
          {failure(register.error, "The list of names")}
        </State>
      ) : (
        <>
          <div className="register-summary">
            <p role="status">
              <b className="bignum">{fmt(result.total)}</b>
              <span>
                {KIND[state.category]} {result.total === 1 ? "name matches" : "names match"} in{" "}
                {cap(state.county)} County
                {local ? ", tract " + short(state.tract!) : ""}.
                {state.category === "business" && (
                  <> Governments and other organizations are under “Kind of organization”.</>
                )}
                {!local && state.tract && (
                  <> This list covers the whole county. Tick “Only tract {short(state.tract)}” to narrow it to the tract you picked.</>
                )}
              </span>
            </p>
            <a className="btn sm quiet" download href={"/api/investigation/exports/owners.csv?" + key}>
              Download all {fmt(result.total)} names (CSV)
            </a>
          </div>
          <div className="register-grid">
            <div className="register-list">
              <h4 className="label" ref={listHead} tabIndex={-1}>
                Names · housing parcels in{" "}
                {local ? "tract " + short(state.tract!) : cap(state.county) + " County"}
              </h4>
              {result.items.length ? (
                <ol {...pagingState(register)}>
                  {result.items.map((g) => (
                    <li key={g.id}>
                      <button
                        type="button"
                        aria-pressed={g.id === state.group}
                        onClick={() => set({ group: g.id })}
                      >
                        <span className="register-name">{g.name}</span>
                        <b className="num">{fmt(g.scoped_counts.housing_parcels)}</b>
                        <span className="register-sub">
                          {fmt(g.scoped_counts.housing_parcels)}{" "}
                          {g.scoped_counts.housing_parcels === 1 ? "parcel" : "parcels"} ·{" "}
                          {fmt(g.scoped_counts.housing_units_known_sum)} recorded{" "}
                          {g.scoped_counts.housing_units_known_sum === 1 ? "home" : "homes"} ·{" "}
                          {TYPE[g.owner_type] ?? g.owner_type.replaceAll("_", " ")}
                        </span>
                      </button>
                    </li>
                  ))}
                </ol>
              ) : (
                <State>
                  {result.total === 0 ? (
                    "No name matches these filters. Try a shorter search or reset the filters."
                  ) : (
                    <>
                      This page is past the end of the list.
                      <button type="button" className="btn sm" onClick={() => set({ page: 1 })}>
                        Back to the first page
                      </button>
                    </>
                  )}
                </State>
              )}
              <Pager
                frame={register}
                page={result.page}
                totalPages={result.total_pages}
                onPage={(page) => set({ page })}
                label="Pages of names"
              />
              <PageFailure frame={register} onStay={() => set({ page: result.page }, true)} />
            </div>

            <div className="register-detail" aria-live="polite">
              {state.group && !detail && detailQuery.isFetching ? (
                <State>Loading this name's records…</State>
              ) : state.group && !detail && detailQuery.error ? (
                <State error onRetry={() => void detailQuery.refetch()}>
                  {failure(detailQuery.error, "This name's record")}
                </State>
              ) : detail ? (
                <div className="named">
                  <div className="named-head">
                    <div>
                      <p className="label">Selected name</p>
                      <h4 className="named-name">{detail.group.name}</h4>
                    </div>
                    <button
                      type="button"
                      className="btn sm"
                      onClick={() => {
                        set({ group: null });
                        listHead.current?.focus();
                      }}
                    >
                      Close this name ✕
                    </button>
                  </div>
                  <dl className="named-stats">
                    <div>
                      <dt>housing parcels</dt>
                      <dd className="bignum">{fmt(detail.scoped_counts.housing_parcels)}</dd>
                    </div>
                    <div>
                      <dt>recorded homes</dt>
                      <dd className="bignum">{fmt(detail.scoped_counts.housing_units_known_sum)}</dd>
                    </div>
                    <div>
                      <dt>tracts</dt>
                      <dd className="bignum">{fmt(holdings.size)}</dd>
                    </div>
                  </dl>
                  <p className="small muted">
                    Counted inside the filters above.{" "}
                    {noHomeCount(detail.scoped_counts.housing_units_missing_parcels)}
                    {offMap > 0 && <> {fmt(offMap)} parcels have no tract and aren't on the map.</>}
                  </p>
                  {}
                  <NameFootprint
                    detail={detail}
                    county={state.county}
                    tract={state.tract}
                    tractLabel={state.tract ? "tract " + short(state.tract) + ", selected on the county map" : undefined}
                  />
                  <details className="more named-parcels">
                    <summary>
                      Every parcel under this name, five at a time
                    </summary>
                    <div className="more-body">
                      <NameParcels key={detail.group.id} group={detail.group.id} />
                    </div>
                  </details>
                  <p className="label named-filing">Does a company filing share this name?</p>
                  <NameEvidence data={data} detail={detail} />
                </div>
              ) : grid ? (
                <div className="rgrid">
                  <p className="label">Where the names on this page are recorded</p>
                  <p className="small muted">
                    Each cell counts one name's housing parcels in one tract. Choose a cell
                    or a name to see more.
                  </p>
                  <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Names by tracts" {...pagingState(register)}>
                    <table className="rgrid-table">
                      <thead>
                        <tr>
                          <th scope="col">Name · tract →</th>
                          {grid.columns.map((c) => (
                            <th key={c.tract} scope="col">
                              {c.label}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {grid.rows.map((row) => (
                          <tr key={row.id}>
                            <th scope="row">{row.name}</th>
                            {row.cells.map((cell) => {
                              const fill = cell.count ? ramp(0.12 + 0.88 * gridShade(cell.count, grid.max)) : "transparent";
                              return (
                                <td key={cell.tract}>
                                  {cell.count ? (
                                    <button
                                      type="button"
                                      style={{ background: fill, color: inkOn(fill) }}
                                      onClick={() => set({ group: row.id, tract: cell.tract })}
                                      aria-label={`${row.name}, tract ${short(cell.tract)}: ${fmt(cell.count)} parcels`}
                                    >
                                      {fmt(cell.count)}
                                    </button>
                                  ) : (
                                    <span aria-label="0 parcels">·</span>
                                  )}
                                </td>
                              );
                            })}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {outside && (
                    <p className="note">
                      The grid shows {fmt(result.matrix.displayed_tracts)} tracts: the ones with the
                      most parcels for the names on this page. {fmt(outside.otherTracts)} more
                      parcels are in other tracts
                      {outside.noTract > 0 && <>, and {fmt(outside.noTract)} have no tract</>}. A
                      dot means zero for that name and tract.
                    </p>
                  )}
                </div>
              ) : null}
            </div>
          </div>
        </>
      )}
    </Figure>
  );
}
