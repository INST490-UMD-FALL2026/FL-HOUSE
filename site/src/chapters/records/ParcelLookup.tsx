import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../../workspace";
import { Figure, State } from "../../ui/Bits";
import { APIError } from "../../lib/api";
import { cap, fmt, short } from "../../lib/analysis";
import {
  assertMetadataManifest,
  assertMetadataResult,
  metadataJSON,
  normalizeMetadataIdentifier,
} from "../../lib/parcelMetadata";
import type { County } from "../../types";
import { failure } from "../../lib/failure";
import { NamePeek } from "../../ui/NamePeek";

function stateLabel(value: string) {
  const labels: Record<string, string> = {
    three_digit_000_099: "a state use code",
    four_digit_local: "a county use code",
    blank: "the field is blank",
    invalid_non_numeric: "not a valid code",
    invalid_numeric_width: "a code of the wrong length",
    outside_documented_000_099: "outside the documented range of state codes",
    invalid_format: "not in a valid format",
    not_in_source: "not in this file",
    positive: "a count above zero",
    zero: "a recorded zero",
    missing: "no count in the file",
    invalid: "not a valid count",
    unavailable_no_RM_observation: "no building record to count from",
    ambiguous_multiple_RM_per_building: "several building records, so no single count",
    invalid_RM_value: "the building record isn't valid",
    incomplete_blank_RM_value: "the building record is incomplete",
    unavailable_in_retained_county_fieldset: "this county file has no equivalent field",
    same_code: "the two files agree",
    different_code: "the two files disagree",
    unavailable_comparison: "the two files can't be compared",
    both: "in both the state file and the county file",
    nal_only: "in the state file only",
    county_only: "in the county file only",
  };
  return labels[value] ?? value.replaceAll("_", " ");
}

export function ParcelLookup() {
  const { data, state } = useWorkspace();
  const [county, setCounty] = useState<County>(state.county);
  const [input, setInput] = useState("");
  const [submitted, setSubmitted] = useState<{ county: County; id: string } | null>(null);
  const [inputError, setInputError] = useState("");
  const [peek, setPeek] = useState(false);

  useEffect(() => setPeek(false), [submitted]);
  useEffect(() => {
    setCounty(state.county);
    setInput("");
    setSubmitted(null);
    setInputError("");
  }, [state.county]);
  const manifest = useQuery({
    queryKey: ["parcel-metadata-manifest", data.release_id],
    retry: 1,
    queryFn: async ({ signal }) =>
      assertMetadataManifest(
        await metadataJSON("/meta?release_id=" + data.release_id, signal),
        data.release_id,
      ),
  });
  const query = useQuery({
    queryKey: [
      "parcel-exact-metadata",
      data.release_id,
      manifest.data?.lookup_release_id,
      manifest.data?.named_parcel_release_id,
      submitted?.county,
      submitted?.id,
    ],
    enabled: !!manifest.data && !!submitted,
    retry: false,
    queryFn: async ({ signal }) => {
      const m = manifest.data!;
      const s = submitted!;
      return assertMetadataResult(
        await metadataJSON(
          "/lookup?" +
            new URLSearchParams({
              release_id: data.release_id,
              lookup_release_id: m.lookup_release_id,
              county: s.county,
              parcel_id: s.id,
            }),
          signal,
        ),
        m,
        s.county,
        s.id,
      );
    },
  });
  const result = query.data;
  const row = result?.item;
  return (
    <Figure
      className="lookup"
      label="State roll and county file · one exact parcel ID at a time"
      title="What the two files say about any one parcel"
      foot={
        <>
          This lookup also works for parcels that aren't housing or aren't recorded to an
          organization. A parcel the county keeps private and a parcel that doesn't exist
          both come back “not found”.
        </>
      }
    >
      <form
        className="parcels-lookup"
        onSubmit={(e) => {
          e.preventDefault();
          try {
            setInputError("");
            setSubmitted({ county, id: normalizeMetadataIdentifier(county, input) });
          } catch (err) {
            setSubmitted(null);
            setInputError((err as Error).message);
          }
        }}
      >
        <label className="field lookup-county">
          <span>County</span>
          <select
            value={county}
            onChange={(e) => {
              setCounty(e.target.value as County);
              setInput("");
              setSubmitted(null);
              setInputError("");
            }}
          >
            <option value="leon">Leon</option>
            <option value="duval">Duval</option>
          </select>
        </label>
        <label className="field">
          <span>Exact parcel ID</span>
          <input
            type="text"
            value={input}
            maxLength={80}
            onChange={(e) => {
              setInput(e.target.value);
              setSubmitted(null);
              setInputError("");
            }}
            placeholder={county === "leon" ? "Type it with its spaces" : "Spaces are ignored"}
          />
        </label>
        <button className="btn solid" type="submit" disabled={!input.trim() || !manifest.data}>
          Look up
        </button>
      </form>
      {inputError && (
        <p className="small" role="alert">
          {inputError}
        </p>
      )}
      {manifest.isPending ? (
        <State>Getting the lookup ready…</State>
      ) : manifest.error ? (
        <State error onRetry={() => void manifest.refetch()}>
          {failure(manifest.error, "The lookup")}
        </State>
      ) : submitted && query.isPending ? (
        <State>Looking up this parcel…</State>
      ) : query.error ? (
        <State
          error
          onRetry={
            query.error instanceof APIError && query.error.status === 409
              ? () => window.location.reload()
              : query.error instanceof APIError && query.error.status === 404
                ? undefined
                : () => void query.refetch()
          }
          retry={query.error instanceof APIError && query.error.status === 409 ? "Reload the page" : "Try again"}
        >
          {query.error instanceof APIError && query.error.status === 404
            ? "No record for that exact ID. A parcel we hold back and a parcel that doesn't exist give the same answer."
            : failure(query.error, "The lookup")}
        </State>
      ) : row && result ? (
        <div className="lookup-result" aria-live="polite">
          <p className="label">
            {cap(row.county)} County · {stateLabel(row.source_presence)}
          </p>
          <p className="parcels-id mono pre">{row.parcel_id}</p>
          <p>
            Counted as housing on this site:{" "}
            <b>{row.housing_membership === "yes" ? "yes" : row.housing_membership === "no" ? "no" : "can't tell"}</b>
            .
            {row.public_name ? (
              <>
                {" "}
                Recorded to the organization <b className="mono">{row.public_name}</b>
                {row.public_tract_geoid ? " in tract " + short(row.public_tract_geoid) : ""}.
              </>
            ) : (
              " No organization name is shown for it. That doesn't mean the file has no owner."
            )}
          </p>
          {row.public_group_id && (
            <>
              <div>
                <button type="button" className="btn sm" aria-expanded={peek} onClick={() => setPeek(!peek)}>
                  {peek ? "Hide that organization's records" : "Show that organization's records"}
                </button>
              </div>
              {peek && (
                <NamePeek id={row.public_group_id} county={row.county} onClose={() => setPeek(false)} />
              )}
            </>
          )}
          <div className="tbl-scroll" tabIndex={0} role="region" aria-label="The two files side by side">
            <table className="tbl">
              <thead>
                <tr>
                  <th />
                  <th>State property roll</th>
                  <th>County file</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <th>Use code</th>
                  <td>
                    <span className="mono">{row.nal_use_code ?? "None"}</span>
                    <span className="tbl-sub">{stateLabel(row.nal_use_state)}</span>
                  </td>
                  <td>
                    <span className="mono">{row.county_use_code ?? "None"}</span>
                    <span className="tbl-sub">
                      {stateLabel(row.county_use_state)}
                      {row.county_crosswalk_code ? " · equals state code " + row.county_crosswalk_code : ""}
                    </span>
                  </td>
                </tr>
                <tr>
                  <th>Homes</th>
                  <td>
                    {row.nal_units == null ? "None" : fmt(row.nal_units)}
                    <span className="tbl-sub">{stateLabel(row.nal_unit_state)}</span>
                  </td>
                  <td>
                    {row.county_unit_proxy == null ? "None" : fmt(row.county_unit_proxy)}
                    <span className="tbl-sub">{stateLabel(row.county_unit_state)}</span>
                  </td>
                </tr>
                <tr className="total">
                  <th>Do the use codes agree?</th>
                  <td colSpan={2}>{cap(stateLabel(row.source_code_relation))}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <details className="more">
            <summary>Dates and limits of this lookup</summary>
            <div className="more-body">
              <p className="small">
                The dates of the state and county files are on their cards in chapter 2.
              </p>
              <ul className="lookup-limits small">
                <li>
                  This shows the files as we downloaded them, not who owns or lives at the
                  parcel today.
                </li>
                <li>
                  We hide a parcel when the county marks it private.
                </li>
                <li>
                  Leon's county file has no count of homes, so that column is blank for
                  Leon, not zero.
                </li>
              </ul>
            </div>
          </details>
        </div>
      ) : null}
    </Figure>
  );
}
