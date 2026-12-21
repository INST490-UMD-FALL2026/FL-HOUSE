import { useEffect, useMemo, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../workspace";
import { State } from "./Bits";
import { NameEvidence } from "./NameEvidence";
import { FillRows, RowPager, useRows } from "./Rows";
import { Choropleth } from "../viz/Choropleth";
import { getJSON } from "../lib/api";
import { cap, fmt, noHomeCount, short } from "../lib/analysis";
import { ramp } from "../lib/color";
import { failure } from "../lib/failure";
import { gridShade } from "../lib/register";
import { ownerParams, readSelection } from "../lib/selection";
import type { County, OwnerDetail } from "../types";
import "./NamePeek.css";

export function NameFootprint({
  detail,
  county,
  tract,
  onTract,
  tractLabel = "the selected tract",
}: {
  detail: OwnerDetail;
  county: County;

  tract?: string | null;

  onTract?: (id: string) => void;

  tractLabel?: string;
}) {
  const { data, rows } = useWorkspace();
  const features = useMemo(() => {
    const ids = new Set(rows.filter((r) => r.county === county).map((r) => r.tract_geoid));
    return data.geo.features.filter((f) => ids.has(f.properties.geoid));
  }, [data, rows, county]);
  const held = useMemo(
    () =>
      detail.holdings
        .filter((h) => h.tract_geoid && h.county === county)
        .sort(
          (a, b) =>
            b.counts.housing_parcels - a.counts.housing_parcels ||
            a.tract_geoid!.localeCompare(b.tract_geoid!),
        ),
    [detail, county],
  );
  const byTract = useMemo(
    () => new Map(held.map((h) => [h.tract_geoid!, h.counts.housing_parcels])),
    [held],
  );
  const most = Math.max(1, ...byTract.values());
  const marked = tract && byTract.has(tract) ? tract : null;
  const table = useRows(held, {
    reset: detail.group.id + county,
    show: marked ? held.findIndex((h) => h.tract_geoid === marked) : -1,
  });
  return (
    <div className="named-where">
      <div className="named-map">
        <p className="label">Where its parcels are · darker = more parcels</p>
        <Choropleth
          features={features}
          color={(id) => {
            const n = byTract.get(id);

            return n ? ramp(0.5 + 0.5 * gridShade(n, most)) : "#e2e2de";
          }}
          selected={marked}
          onSelect={onTract}
          tip={(id) => {
            const n = byTract.get(id) ?? 0;
            return [
              n === 0
                ? "No housing parcels under this name"
                : fmt(n) + (n === 1 ? " housing parcel" : " housing parcels") + " under this name",
            ];
          }}
          label={"Tracts where " + detail.group.name + " is recorded on housing parcels"}
          ratio={0.66}
          minHeight={220}
          maxHeight={360}
        />
        <ul className="legend named-key">
          <li>
            <i className="sw" style={{ ["--sw" as string]: ramp(1) }} /> parcels under this
            name (darker = more)
          </li>
          <li>
            <i className="sw sw-edge" style={{ ["--sw" as string]: "#e2e2de" }} /> none under this name
          </li>
          {marked && (
            <li>
              <i className="ramp-selected" /> {tractLabel}
            </li>
          )}
        </ul>
      </div>
      <div>
        <div className="tbl-scroll" tabIndex={0} role="region" aria-label="This name's parcels by tract">
          <table className="tbl">
            <thead>
              <tr>
                <th>Tract</th>
                <th className="n">Parcels</th>
                <th className="n">Homes</th>
              </tr>
            </thead>
            <tbody>
              {table.rows.map((h) => (
                <tr key={h.tract_geoid} aria-selected={h.tract_geoid === marked}>
                  <th>
                    {onTract ? (
                      <button type="button" className="linkish" onClick={() => onTract(h.tract_geoid!)}>
                        {short(h.tract_geoid!)}
                      </button>
                    ) : (
                      short(h.tract_geoid!)
                    )}
                  </th>
                  <td className="n">{fmt(h.counts.housing_parcels)}</td>
                  <td className="n">{fmt(h.counts.housing_units_known_sum)}</td>
                </tr>
              ))}
              <FillRows rows={table} cols={3} />
            </tbody>
          </table>
        </div>
        <RowPager rows={table} label="Pages of tracts" unit="tracts" />
      </div>
    </div>
  );
}

export function useNameRecord(id: string | null, county: County) {
  const { data, rows } = useWorkspace();
  const scope = useMemo(
    () => readSelection(new URLSearchParams({ county, category: "all" }), rows),
    [county, rows],
  );
  return useQuery({
    queryKey: ["name-record", id, county, data.release_id],
    enabled: !!id,
    queryFn: async ({ signal }) => {
      const value = await getJSON<OwnerDetail>(
        "/owners/" + id + "?" + ownerParams({ ...scope, group: id }, data.release_id),
        signal,
      );
      if (
        value.release_id !== data.release_id ||
        value.group.id !== id ||
        value.scope.county !== county ||
        value.scope.category !== "all"
      )
        throw new Error("These name records don't match this county and data.");
      return value;
    },
  });
}

export function NameTotals({ detail, county }: { detail: OwnerDetail; county: County }) {
  const tracts = new Set(
    detail.holdings.filter((h) => h.tract_geoid && h.county === county).map((h) => h.tract_geoid),
  ).size;
  return (
    <dl className="named-stats">
      <div>
        <dt>housing parcels in {cap(county)} County</dt>
        <dd className="bignum">{fmt(detail.scoped_counts.housing_parcels)}</dd>
      </div>
      <div>
        <dt>recorded homes</dt>
        <dd className="bignum">{fmt(detail.scoped_counts.housing_units_known_sum)}</dd>
      </div>
      <div>
        <dt>{tracts === 1 ? "tract" : "tracts"}</dt>
        <dd className="bignum">{fmt(tracts)}</dd>
      </div>
    </dl>
  );
}

export function NamePeek({
  id,
  county,
  onClose,
  filing = true,
}: {
  id: string;
  county: County;
  onClose: () => void;

  filing?: boolean;
}) {
  const { data } = useWorkspace();
  const record = useNameRecord(id, county);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    box.current?.focus({ preventScroll: true });
  }, [id]);
  const detail = record.data;
  return (
    <div className="peek" ref={box} tabIndex={-1} role="region" aria-label="The organization name you opened">
      <div className="peek-head">
        <div>
          <p className="label">
            <i className="dot" style={{ ["--sw" as string]: "var(--src-roll)" }} /> Opened here · organization
            name · {cap(county)} County
          </p>
          <p className="named-name">{detail ? detail.group.name : "Loading…"}</p>
        </div>
        <button type="button" className="btn sm" onClick={onClose}>
          Close ✕
        </button>
      </div>
      {record.error ? (
        <State error onRetry={() => void record.refetch()}>
          {failure(record.error, "This name's record")}
        </State>
      ) : !detail ? (
        <State>Loading this name's records…</State>
      ) : (
        <>
          <NameTotals detail={detail} county={county} />
          <p className="small muted">
            Counted across the whole county, with no tract or size filter.{" "}
            {noHomeCount(detail.scoped_counts.housing_units_missing_parcels)}
          </p>
          <NameFootprint detail={detail} county={county} />
          {filing && (
            <>
              <p className="label named-filing">Does a company filing share this name?</p>
              <NameEvidence data={data} detail={detail} />
            </>
          )}
        </>
      )}
    </div>
  );
}
