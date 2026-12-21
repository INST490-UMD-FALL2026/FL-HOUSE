import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../../workspace";
import { State } from "../../ui/Bits";
import { NamePeek } from "../../ui/NamePeek";
import { FillRows, RowPager, useRows } from "../../ui/Rows";
import { fmt, short } from "../../lib/analysis";
import { loadTractNames } from "../../lib/example";
import { failure } from "../../lib/failure";
import { readSelection } from "../../lib/selection";
import type { Row } from "../../types";

function useTractNames(row: Row) {
  const { data, rows } = useWorkspace();
  const scope = useMemo(
    () =>
      readSelection(
        new URLSearchParams({ county: row.county, tract: row.tract_geoid, category: "all", local: "1" }),
        rows,
      ),
    [row.county, row.tract_geoid, rows],
  );
  return useQuery({

    queryKey: ["example-names", row.tract_geoid, data.release_id],
    staleTime: Infinity,
    queryFn: ({ signal }) => loadTractNames(scope, data.release_id, signal),
  });
}

export function TractRecords({
  row,
  opened,
  onName,
}: {
  row: Row;

  opened: string | null;
  onName: (id: string | null) => void;
}) {
  const names = useTractNames(row);
  const all = names.data ?? [];
  const recorded = all.reduce((sum, g) => sum + g.parcels, 0);
  const table = useRows(all, { reset: row.tract_geoid });
  return (
    <section className="trecords" aria-label={"Property records in tract " + short(row.tract_geoid)}>
      <div className="trecords-list">
      <div className="trecords-head">
        <p className="label">
          <i className="dot" style={{ ["--sw" as string]: "var(--src-roll)" }} /> Property roll · the
          records in tract {short(row.tract_geoid)}
        </p>
        <dl className="trecords-stats">
          <div>
            <dd className="bignum">{fmt(row.counts.housing_parcels)}</dd>
            <dt>housing parcels</dt>
          </div>
          <div>
            <dd className="bignum">{fmt(row.counts.housing_units_known_sum)}</dd>
            <dt>recorded homes</dt>
          </div>
          <div>
            <dd className="bignum">{names.data ? fmt(all.length) : "…"}</dd>
            <dt>organization names</dt>
          </div>
        </dl>
      </div>
      {names.error ? (
        <State error onRetry={() => void names.refetch()}>
          {failure(names.error, "The names in this tract")}
        </State>
      ) : !names.data ? (
        <State>Loading the organization names in this tract…</State>
      ) : !all.length ? (
        <State>
          No housing parcel in this tract is recorded to an organization. Parcels recorded to
          a person are counted above but never listed.
        </State>
      ) : (
        <>
          <p className="small">
            <b>
              {fmt(recorded)} of {fmt(row.counts.housing_parcels)}
            </b>{" "}
            housing parcels here are recorded to an organization. Choose a name to open its
            county record and company filing next to this list.
          </p>
          <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Organization names in this tract">
            <table className="tbl">
              <caption>Parcels and recorded homes are counted in this tract only.</caption>
              <thead>
                <tr>
                  <th>Organization name</th>
                  <th className="n">Parcels</th>
                  <th className="n">Homes</th>
                </tr>
              </thead>
              <tbody>
                {table.rows.map((g) => (
                  <tr key={g.id} aria-selected={g.id === opened}>
                    <th>
                      <button
                        type="button"
                        className="linkish mono"
                        aria-expanded={g.id === opened}
                        onClick={() => onName(g.id === opened ? null : g.id)}
                      >
                        {g.name}
                      </button>
                      {g.id === opened && <span className="tag trecords-open">Record open</span>}
                    </th>
                    <td className="n">{fmt(g.parcels)}</td>
                    <td className="n">{fmt(g.known_units)}</td>
                  </tr>
                ))}
                <FillRows rows={table} cols={3} />
              </tbody>
            </table>
          </div>
          <RowPager rows={table} label="Pages of organization names" unit="names" />
        </>
      )}
      </div>
      <div className="trecords-detail">
        {opened ? (
          <NamePeek id={opened} county={row.county} onClose={() => onName(null)} />
        ) : (
          <div className="trecords-hint">
            <p className="label">A name's record opens here</p>
            <p className="small">
              Choose an organization name in the list to see its parcels across the county
              and the company filing that shares its name. Nothing else on the page moves.
            </p>
          </div>
        )}
      </div>
    </section>
  );
}

export function useOpenedName(tract: string | null) {
  const [opened, setOpened] = useState<{ tract: string | null; id: string } | null>(null);
  return [
    opened && opened.tract === tract ? opened.id : null,
    (id: string | null) => setOpened(id ? { tract, id } : null),
  ] as const;
}
