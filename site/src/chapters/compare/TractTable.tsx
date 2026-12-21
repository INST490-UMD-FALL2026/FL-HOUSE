import { useMemo } from "react";
import { useWorkspace } from "../../workspace";
import { cap, csv, download, fmt, pct, short } from "../../lib/analysis";
import { businessParcelBasis } from "../../lib/ownershipComparison";
import { LAYERS, layerOf, layerText, layerValue } from "../../lib/layers";
import { FillRows, RowPager, useRows } from "../../ui/Rows";

export function TractTable() {
  const { data, rows, state, selectTract, pin } = useWorkspace();
  const layer = layerOf(state);

  const tableLayer = layer === "name_distribution" ? state.metric : layer;
  const spec = LAYERS.find((l) => l.id === tableLayer)!;
  const county = useMemo(() => rows.filter((r) => r.county === state.county), [rows, state.county]);
  const value = (r: (typeof county)[number]) => layerValue(r, tableLayer, state.ownershipDenominator) ?? null;
  const ordered = useMemo(
    () =>
      [...county].sort(
        (a, b) => (value(b) ?? -1) - (value(a) ?? -1) || a.tract_geoid.localeCompare(b.tract_geoid),
      ),

    [county, tableLayer, state.ownershipDenominator],
  );
  const table = useRows(ordered, {
    reset: state.county + tableLayer + state.ownershipDenominator,
    show: ordered.findIndex((r) => r.tract_geoid === state.tract),
  });
  return (
    <details className="more tract-table">
      <summary>
        The exact value for every tract in {cap(state.county)} County ({fmt(county.length)} tracts,
        highest first)
      </summary>
      <div className="more-body">
        <button
          type="button"
          className="btn sm quiet"
          onClick={() =>
            download(
              `flhouse-${state.county}-${tableLayer === "index" ? "index_two_part" : tableLayer}.csv`,
              csv(
                ordered.map((r) => ({
                  release_id: data.release_id,
                  county: r.county,
                  tract_geoid: r.tract_geoid,
                  measure: tableLayer === "index" ? "index_two_part" : tableLayer,
                  value: value(r),
                  unit: tableLayer === "index" ? "proposed score out of 100" : "percent",
                  ownership_denominator: tableLayer === "business_pct" ? state.ownershipDenominator : undefined,
                  parcel_denominator:
                    tableLayer === "business_pct"
                      ? businessParcelBasis(r, state.ownershipDenominator).base
                      : undefined,
                  unknown_owner_type_parcels: r.owner_types.unknown || 0,
                  computable_households: r.b25070_denominator,
                  housing_parcels: r.counts.housing_parcels,
                  source: spec.source,
                })),
              ),
              "text/csv",
            )
          }
        >
          Download this table (CSV)
        </button>
        <div className="tbl-scroll tract-table-scroll" tabIndex={0} role="region" aria-label="Exact tract values">
          <table className="tbl">
            <caption>
              {spec.title}. “Unavailable” means the source has no value; it doesn't mean zero.
              {state.tract && " The page with the selected tract is shown first."}
            </caption>
            <thead>
              <tr>
                <th>Tract</th>
                <th className="n">{tableLayer === "index" ? "Index" : "Share"}</th>
                <th className="n">Renter households in the calculation</th>
                <th className="n">Housing parcels</th>
                <th className="n">Recorded to a business</th>
                <th>Comparison</th>
              </tr>
            </thead>
            <tbody>
              {table.rows.map((r) => {
                const pinned = state.pins.includes(r.tract_geoid);
                return (
                  <tr key={r.tract_geoid} aria-selected={r.tract_geoid === state.tract}>
                    <th>
                      <button type="button" className="linkish" onClick={() => selectTract(r.tract_geoid)}>
                        Tract {short(r.tract_geoid)}
                      </button>
                    </th>
                    <td className="n">{layerText(tableLayer, value(r))}</td>
                    <td className="n">{fmt(r.b25070_denominator)}</td>
                    <td className="n">{fmt(r.counts.housing_parcels)}</td>
                    <td className="n">{pct(businessParcelBasis(r, state.ownershipDenominator).share)}</td>
                    <td>
                      <button
                        type="button"
                        className="linkish"
                        disabled={!pinned && state.pins.length === 3}
                        aria-pressed={pinned}
                        aria-label={(pinned ? "Remove tract " : "Add tract ") + short(r.tract_geoid) + (pinned ? " from" : " to") + " the comparison"}
                        onClick={() => pin(r.tract_geoid)}
                      >
                        {pinned ? "Remove" : "Add"}
                      </button>
                    </td>
                  </tr>
                );
              })}
              <FillRows rows={table} cols={6} />
            </tbody>
          </table>
        </div>
        <RowPager rows={table} label="Pages of tracts" unit="tracts" />
      </div>
    </details>
  );
}
