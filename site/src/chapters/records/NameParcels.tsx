import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../../workspace";
import { State } from "../../ui/Bits";
import { Pager, PageFailure, pagingState, usePagedEvidence } from "../../ui/Paged";
import { cap, fmt, noHomeCount, short, useCodes } from "../../lib/analysis";
import { failure } from "../../lib/failure";
import { assertParcelPage, parcelJSON, parcelMeta, parcelParams, type ParcelPage } from "../../lib/parcels";
import { readSelection } from "../../lib/selection";

export function NameParcels({ group }: { group: string }) {
  const { data, rows } = useWorkspace();
  const [page, setPage] = useState(1);
  const meta = useQuery({
    queryKey: ["parcel-meta", data.release_id],
    queryFn: ({ signal }) => parcelMeta(data.release_id, signal),
    retry: 1,
  });

  const scope = useMemo(
    () => ({
      ...readSelection(new URLSearchParams(), rows),
      group,
      parcelScope: "group" as const,
    }),
    [group, rows],
  );
  const q = meta.data ? parcelParams(scope, data.release_id, meta.data.parcel_release_id, page) : null;
  const list = usePagedEvidence({
    scope: ["name-parcels", group, data.release_id, meta.data?.parcel_release_id],
    page,
    enabled: !!q,
    fetchPage: async (signal) =>
      assertParcelPage(
        await parcelJSON<ParcelPage>("?" + q, signal),
        data.release_id,
        meta.data!.parcel_release_id,
        page,
        q!,
      ),
    pageOf: (value) => value.page,
  });
  const result = list.data;
  if (meta.error || list.phase === "error")
    return (
      <State error onRetry={() => void (meta.error ? meta.refetch() : list.retry())}>
        {failure(meta.error ?? list.error, "This name's parcels")}
      </State>
    );
  if (!result) return <State>Loading this name's parcels…</State>;
  return (
    <div className="name-parcels">
      <p className="small">
        <b>{fmt(result.total)}</b> housing {result.total === 1 ? "parcel is" : "parcels are"} recorded
        under this name in the two counties together, with {fmt(result.counts.known_units)} recorded
        homes.{" "}
        {noHomeCount(result.counts.missing_unit_parcels)}
      </p>
      <PageFailure frame={list} onStay={() => setPage(result.page)} />
      <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Parcels under this name" {...pagingState(list)}>
        <table className="tbl">
          <thead>
            <tr>
              <th>Parcel ID</th>
              <th>County</th>
              <th>Tract</th>
              <th>Property type</th>
              <th className="n">Homes</th>
            </tr>
          </thead>
          <tbody>
            {result.items.map((item) => (
              <tr key={item.county + item.parcel_id}>
                <th className="mono pre">{item.parcel_id}</th>
                <td>{cap(item.county)}</td>
                <td>{item.tract_geoid ? short(item.tract_geoid) : "None"}</td>
                <td>{useCodes[item.use_code] ?? item.use_code}</td>
                <td className="n">{item.units == null ? "—" : fmt(item.units)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pager
        frame={list}
        page={result.page}
        totalPages={result.total_pages}
        onPage={setPage}
        label="Pages of this name's parcels"
      />
      <p className="note">
        <a download href={"/api/investigation/parcels/export.csv?" + q}>Download all {fmt(result.total)} (CSV)</a>. Tool 2,
        just below, lists the same parcels with filters and outlines.
      </p>
    </div>
  );
}
