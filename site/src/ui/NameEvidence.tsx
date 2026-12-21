import { cap, fmt, short } from "../lib/analysis";
import { evidenceDate, longDate } from "../lib/example";
import { useCodes } from "../lib/analysis";
import type { Bootstrap, OwnerDetail } from "../types";
import "./NameEvidence.css";

const STATUS: Record<string, string> = { A: "Active (A)", I: "Inactive (I)" };

export function NameEvidence({ data, detail }: { data: Bootstrap; detail: OwnerDetail }) {
  const scope = detail.scope;
  const assessment = evidenceDate(data.meta.source_snapshots, "dor-nal-" + String(scope.county));

  const registryDate = (snapshot?: unknown) =>
    evidenceDate(data.meta.source_snapshots, "sunbiz-corp", snapshot);
  const place =
    cap(String(scope.county)) +
    " County" +
    (scope.tract_geoid ? ", tract " + short(String(scope.tract_geoid)) : "");
  return (
    <div className="namev-box">
    <div className="namev">
      <article className="namev-side namev-roll">
        <p className="label">
          <i className="dot" style={{ ["--sw" as string]: "var(--src-roll)" }} /> Property roll ·
          assessed {longDate(assessment)}
        </p>
        <h5 className="namev-name">{detail.group.name}</h5>
        <dl className="kv">
          <dt>Where</dt>
          <dd>{place}</dd>
          <dt>Property type</dt>
          <dd>
            {scope.use_code
              ? (useCodes[String(scope.use_code)] ?? "Use code " + scope.use_code)
              : "All housing types"}
          </dd>
          <dt>Housing parcels</dt>
          <dd className="num">{fmt(detail.scoped_counts.housing_parcels)}</dd>
          <dt>Recorded homes</dt>
          <dd className="num">
            {fmt(detail.scoped_counts.housing_units_known_sum)}
            {detail.scoped_counts.housing_units_missing_parcels > 0 &&
              " · " +
                fmt(detail.scoped_counts.housing_units_missing_parcels) +
                " parcels have no count"}
            {detail.scoped_counts.housing_units_zero_parcels > 0 &&
              " · " +
                fmt(detail.scoped_counts.housing_units_zero_parcels) +
                " are recorded with zero homes"}
          </dd>
        </dl>
        <p className="note">
          This is the name as we cleaned it for grouping. The roll's original spelling
          on each parcel isn't shown.
        </p>
      </article>

      <div className="namev-link" role="note">
        <span className="namev-link-line" aria-hidden="true" />
        <p>
          {detail.relationships.length
            ? detail.relationships[0].method === "exact_normalized_name"
              ? "Same name after cleanup"
              : "Matched by rule: " + detail.relationships[0].method
            : "No match kept"}
        </p>
        <span className="tag warn">A lead to check</span>
      </div>

      <div className="namev-side namev-filing">
        {detail.relationships.length ? (
          detail.relationships.map((link, i) => (
            <article key={link.candidate.registry_number + ":" + i}>
              <p className="label">
                <i className="dot" style={{ ["--sw" as string]: "var(--src-sunbiz)" }} /> Sunbiz
                company registry · {longDate(registryDate(link.candidate.snapshot_id))}
              </p>
              <h5 className="namev-name">{link.candidate.name || "Name not supplied"}</h5>
              <dl className="kv">
                <dt>Document number</dt>
                <dd className="mono">{link.candidate.registry_number}</dd>
                <dt>Status</dt>
                <dd>
                  {STATUS[link.candidate.status] ?? (link.candidate.status || "Not supplied")}
                </dd>
                <dt>How it matched</dt>
                <dd>
                  {String(link.match_status) === "unique"
                    ? "The only company in the registry with this name"
                    : String(link.match_status) === "ambiguous"
                      ? "One of several companies with this name"
                      : "Name match"}
                </dd>
                <dt>Parcels under this name</dt>
                <dd className="num">{fmt(link.parcel_count)} in the two counties together</dd>
              </dl>
            </article>
          ))
        ) : (
          <article>
            <p className="label">
              <i className="dot" style={{ ["--sw" as string]: "var(--src-sunbiz)" }} /> Sunbiz
              company registry · {longDate(registryDate())}
            </p>
            <h5 className="namev-name">No company filing matched</h5>
            <p className="note">
              We found no filing with this exact name in the registry copy we used. That
              doesn't show that no filing exists.
            </p>
          </article>
        )}
      </div>
    </div>
    </div>
  );
}
