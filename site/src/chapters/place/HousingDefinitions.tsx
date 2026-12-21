import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../../workspace";
import { cap, fmt } from "../../lib/analysis";
import {
  populationJSON,
  type HousingScope,
  type PopulationCounts,
  type PopulationCounty,
  type PopulationManifest,
} from "../../lib/population";
import { longDate } from "../../lib/example";
import { Figure, State } from "../../ui/Bits";
import type { County } from "../../types";
import { FORMS, HousingForm } from "./HousingForms";
import { failure } from "../../lib/failure";

type HousingResponse = PopulationCounty & {
  housing_type_counts: Array<{ use_code: string; label: string; counts: PopulationCounts }>;
};

const SHAPE_NOTE: Record<string, string> = {
  "001": "One parcel, one home.",
  "002": "One parcel, one manufactured home.",
  "008": "One parcel, a few homes.",
  "003": "One parcel, many homes.",
  "004": "Each home is its own parcel.",
  "005": "One parcel, owned in shares.",
  "006": "One parcel, many residents. Only in the eight-type view.",
  "007": "Boarding homes and similar. Only in the eight-type view.",
};

export function HousingDefinitions({
  county,
  housing,
  onChange,
}: {
  county: County;
  housing: HousingScope;
  onChange: (value: HousingScope) => void;
}) {
  const { data } = useWorkspace();
  const manifest = useQuery({
    queryKey: ["population-manifest", data.release_id],
    queryFn: ({ signal }) =>
      populationJSON<PopulationManifest>("/manifest", data.release_id, null, signal),
  });
  const query = useQuery({
    queryKey: ["housing-types", data.release_id, manifest.data?.population_id, county, housing],
    enabled: !!manifest.data,
    queryFn: async ({ signal }) => {
      const response = await populationJSON<HousingResponse>(
        "/county?" + new URLSearchParams({ county, housing_scope: housing }),
        data.release_id,
        manifest.data!.population_id,
        signal,
      );
      if (
        response.county !== county ||
        response.housing_scope !== housing ||
        !Array.isArray(response.housing_type_counts)
      )
        throw new Error("The housing counts don't match this county and definition.");
      for (const key of [
        "parcels",
        "known_units",
        "missing_units_parcels",
        "zero_units_parcels",
        "unmapped_parcels",
      ] as const)
        if (
          response.housing_type_counts.reduce((sum, row) => sum + row.counts[key], 0) !==
          response.summary.all_included_counts[key]
        )
          throw new Error("The housing type counts don't add up to the county total.");
      return response;
    },
  });
  const error = manifest.error || query.error;
  const rows = query.data?.housing_type_counts ?? [];
  const total = query.data?.summary.all_included_counts;
  return (
    <Figure
      label={
        <>
          <i className="dot" style={{ ["--sw" as string]: "var(--src-roll)" }} /> Statewide
          property roll · {cap(county)} County
          {query.data && " · assessed " + longDate(query.data.source_periods.assessment)}
        </>
      }
      title="Parcels and recorded homes, by property type"
      tools={
        <div className="seg" role="group" aria-label="Housing definition">
          <button
            type="button"
            aria-pressed={housing === "baseline_six_codes"}
            onClick={() => onChange("baseline_six_codes")}
          >
            Six types
          </button>
          <button
            type="button"
            aria-pressed={housing === "expanded_eight_codes"}
            onClick={() => onChange("expanded_eight_codes")}
          >
            Eight types
          </button>
        </div>
      }
      foot={
        <>
          The site uses the six-type definition everywhere. The eight-type view adds two
          more residential codes, 006 (retirement homes) and 007 (other residential, such
          as boarding homes), so you can see how much the totals would move. It changes
          only this table.
        </>
      }
    >
      {error ? (
        <State
          error
          onRetry={() => void (manifest.error ? manifest.refetch() : query.refetch())}
        >
          {failure(error, "The table of property types")}
        </State>
      ) : !query.data ? (
        <State>Checking the housing counts for {cap(county)} County…</State>
      ) : (
        <>
          <ul className="hforms" id="housing-forms">
            {rows.map((row) => (
              <li key={row.use_code}>
                {FORMS[row.use_code] ? (
                  <HousingForm code={row.use_code} />
                ) : (
                  <div className="hform hform-none" aria-hidden="true" />
                )}
                <p className="label">Use code {row.use_code}</p>
                <p className="hforms-name">{row.label}</p>
                <p className="small muted">
                  {SHAPE_NOTE[row.use_code] ?? "Added in the eight-type view."}
                </p>
                <p className="hforms-count num">
                  <b>{fmt(row.counts.parcels)}</b> parcels
                  <br />
                  <b>{fmt(row.counts.known_units)}</b> recorded homes
                </p>
                {row.counts.parcels > 0 && (
                  <p className="small muted num">
                    {(row.counts.known_units / row.counts.parcels).toFixed(1)} homes per parcel
                  </p>
                )}
              </li>
            ))}
          </ul>
          <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Housing counts by property type">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Use code · property type</th>
                  <th className="n">Parcels</th>
                  <th className="n">Recorded homes</th>
                  <th className="n">Parcels with no home count</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.use_code}>
                    <th>
                      <span className="mono">{row.use_code}</span> · {row.label}
                    </th>
                    <td className="n">{fmt(row.counts.parcels)}</td>
                    <td className="n">{fmt(row.counts.known_units)}</td>
                    <td className="n">{fmt(row.counts.missing_units_parcels)}</td>
                  </tr>
                ))}
                {total && (
                  <tr className="total">
                    <th>All housing parcels</th>
                    <td className="n">{fmt(total.parcels)}</td>
                    <td className="n">{fmt(total.known_units)}</td>
                    <td className="n">{fmt(total.missing_units_parcels)}</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Figure>
  );
}
