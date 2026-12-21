import { useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { State } from "../../ui/Bits";
import { Pager, PageFailure, pagingState, usePagedEvidence } from "../../ui/Paged";
import { PAGE_ROWS } from "../../lib/paging";
import { APIError } from "../../lib/api";
import { cap, csv, download, fmt } from "../../lib/analysis";
import { longDate } from "../../lib/example";
import {
  assertAssociationCounty,
  assertAssociationManifest,
  assertAssociationOverlaps,
  assertAssociationPaths,
  assertAssociationProfile,
  assertAssociationReferences,
  associationJSON,
  associationParams,
  associationQueryScope,
  countFields,
  footprintComparison,
  reasonText,
  type AssociationCounty,
  type AssociationManifest,
  type AssociationOverlapPage,
  type AssociationPathPage,
  type AssociationProfile,
  type AssociationProfileResponse,
  type AssociationReferencePage,
  type AssociationScope,
} from "../../lib/associations";
import type { Profile, ResearchManifest } from "../../lib/research";
import { failure } from "../../lib/failure";

const COUNT: Record<(typeof countFields)[number], string> = {
  parcels: "Housing parcels",
  known_units: "Recorded homes",
  missing_unit_parcels: "Parcels with no home count",
  zero_unit_parcels: "Parcels recorded with zero homes",
};
const SIZE = PAGE_ROWS;

function Reasons({ values }: { values: string[] }) {
  return values.length ? (
    <ul className="lookup-limits small">
      {values.map((s, i) => (
        <li key={i}>{reasonText(s)}</li>
      ))}
    </ul>
  ) : null;
}

function Lazy({ title, children }: { title: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="more" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>{title}</summary>
      {open && <div className="more-body">{children}</div>}
    </details>
  );
}

function Chains({
  m,
  p,
  renderLink,
}: {
  m: AssociationManifest;
  p: AssociationProfile;
  renderLink: (id: string) => ReactNode;
}) {
  const [page, setPage] = useState(1);
  const [link, setLink] = useState<{ id: string; page: number } | null>(null);
  const prefix = "/profiles/" + encodeURIComponent(p.profile_id);
  const decisions = usePagedEvidence({
    scope: ["association-paths", ...associationQueryScope(m), p.profile_id],
    page,
    retry: false,
    fetchPage: async (signal) =>
      assertAssociationPaths(
        await associationJSON<AssociationPathPage>(prefix + "/paths?" + associationParams(m, page, SIZE), signal),
        m,
        p.profile_id,
        page,
        SIZE,
      ),
    pageOf: (value) => value.pagination.page,
  });
  if (decisions.phase === "error")
    return (
      <State error onRetry={decisions.retry}>
        {failure(decisions.error, "The list of chains")}
      </State>
    );
  if (!decisions.data) return <State>Loading the chains…</State>;
  const v = decisions.data;

  if (link && link.page !== v.pagination.page) setLink(null);
  const open = link?.page === v.pagination.page ? link.id : null;
  return (
    <>
      <p className="small muted">
        Each chain was either counted toward the wider set or left out, with the reason.
        Counting a chain doesn't confirm that the companies are related.
      </p>
      <PageFailure frame={decisions} onStay={() => setPage(v.pagination.page)} />
      <ol className="fp-chains" start={(v.pagination.page - 1) * SIZE + 1} {...pagingState(decisions)}>
        {v.items.map((path) => (
          <li key={path.id}>
            <p>
              <span className={"tag " + (path.accepted_for_footprint ? "good" : "warn")}>
                {path.accepted_for_footprint ? "Counted" : "Left out"}
              </span>{" "}
              <span className="label">
                {path.depth} {path.depth === 1 ? "step" : "steps"}
              </span>
            </p>
            <ol className="fchain">
              {path.nodes.map((id, i) => (
                <li key={i}>
                  <span className="label">{i === 0 ? "Starts at" : "Reaches"}</span>
                  <b>{p.reached_node_mappings[id]?.approved_label || "A company whose name isn't shown here"}</b>
                  <span className="mono">{id}</span>
                </li>
              ))}
            </ol>
            <Reasons values={path.reasons} />
            <div className="row">
              {path.edge_ids.map((id, i) => (
                <button
                  key={id}
                  type="button"
                  className="btn sm quiet"
                  aria-pressed={open === id}
                  onClick={() => setLink(open === id ? null : { id, page: v.pagination.page })}
                >
                  {open === id ? "Hide" : "See"} what connects step {i + 1}
                </button>
              ))}
            </div>
          </li>
        ))}
      </ol>
      <Pager
        frame={decisions}
        page={v.pagination.page}
        totalPages={v.pagination.total_pages}
        onPage={setPage}
        label="Pages of chains"
        note={fmt(v.pagination.total) + " chains"}
      />
      {open && renderLink(open)}
    </>
  );
}

function Overlaps({ m, p, scope }: { m: AssociationManifest; p: AssociationProfile; scope: AssociationScope }) {
  const [page, setPage] = useState(1);
  const overlaps = usePagedEvidence({
    scope: ["association-overlaps", ...associationQueryScope(m), p.profile_id],
    page,
    retry: false,
    fetchPage: async (signal) =>
      assertAssociationOverlaps(
        await associationJSON<AssociationOverlapPage>(
          "/profiles/" + encodeURIComponent(p.profile_id) + "/overlaps?" + associationParams(m, page, SIZE),
          signal,
        ),
        m,
        p.profile_id,
        page,
        SIZE,
      ),
    pageOf: (value) => value.pagination.page,
  });
  const names = useQuery({
    queryKey: ["association-seed-labels", ...associationQueryScope(m)],
    retry: false,
    queryFn: async ({ signal }) =>
      Promise.all(
        (["duval", "leon"] as const).map(async (county) =>
          assertAssociationCounty(
            await associationJSON<AssociationCounty>("/profiles?" + associationParams(m) + "&county=" + county, signal),
            m,
            county,
          ),
        ),
      ),
  });
  if (overlaps.phase === "error")
    return (
      <State error onRetry={overlaps.retry}>
        {failure(overlaps.error, "The overlap list")}
      </State>
    );
  if (!overlaps.data) return <State>Loading the overlaps…</State>;
  const v = overlaps.data;
  const catalogue = new Map(
    names.data?.flatMap((c) => c.items.map((item) => [item.profile_id, item.seed_recorded_name] as const)),
  );
  return (
    <>
      <p className="small muted">
        Each row is the parcels this wider set shares with another profile's wider set,
        counted for {scope === "both_counties" ? "both counties" : cap(scope) + " County"}. Zero
        rows are kept so you can see where there is no overlap.
      </p>
      {names.error && (
        <State onRetry={() => void names.refetch()}>
          The other profiles' names didn't load, so their IDs are shown instead.
        </State>
      )}
      <PageFailure frame={overlaps} onStay={() => setPage(v.pagination.page)} />
      <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Overlap with other profiles" {...pagingState(overlaps)}>
        <table className="tbl">
          <thead>
            <tr>
              <th>Other profile</th>
              {countFields.map((f) => (
                <th className="n" key={f}>
                  {COUNT[f]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {v.items.map((pair) => {
              const peer = pair.left_profile_id === p.profile_id ? pair.right_profile_id : pair.left_profile_id;
              return (
                <tr key={peer}>
                  <th>
                    <span className="mono">{catalogue.get(peer) || (names.isPending ? "Loading…" : peer)}</span>
                    <span className="tbl-sub">{cap(peer.split(":")[0])} County</span>
                  </th>
                  {countFields.map((f) => (
                    <td className="n" key={f}>
                      {fmt(pair.intersection_counts[scope][f])}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <Pager
        frame={overlaps}
        page={v.pagination.page}
        totalPages={v.pagination.total_pages}
        onPage={setPage}
        label="Pages of overlaps"
      />
    </>
  );
}

function References({
  m,
  p,
  renderLink,
}: {
  m: AssociationManifest;
  p: AssociationProfile;
  renderLink: (id: string) => ReactNode;
}) {
  const [kind, setKind] = useState<"edges" | "evidence">("edges");
  const [page, setPage] = useState(1);
  const [link, setLink] = useState<{ id: string; page: number } | null>(null);

  const references = usePagedEvidence({
    scope: ["association-references", ...associationQueryScope(m), p.profile_id, kind],
    page,
    retry: false,
    fetchPage: async (signal) =>
      assertAssociationReferences(
        await associationJSON<AssociationReferencePage>(
          "/profiles/" +
            encodeURIComponent(p.profile_id) +
            "/references?" +
            associationParams(m, page, SIZE) +
            "&kind=" +
            kind,
          signal,
        ),
        m,
        p.profile_id,
        page,
        SIZE,
        kind,
      ),
    pageOf: (value) => value.pagination.page,
  });
  const v = references.data;
  if (link && v && link.page !== v.pagination.page) setLink(null);
  const open = v && link?.page === v.pagination.page ? link.id : null;
  return (
    <>
      <label className="field fp-kind">
        <span>Show</span>
        <select
          value={kind}
          onChange={(e) => {
            setKind(e.target.value as typeof kind);
            setPage(1);
            setLink(null);
          }}
        >
          <option value="edges">Links between two filings</option>
          <option value="evidence">The filing rows behind the links, with warnings</option>
        </select>
      </label>
      {references.phase === "error" ? (
        <State error onRetry={references.retry}>
          {failure(references.error, "The source list")}
        </State>
      ) : !v ? (
        <State>Loading…</State>
      ) : (
        <>
          <p className="small muted">
            This profile uses {fmt(v.selected_profile_edge_count)} links and{" "}
            {fmt(v.selected_profile_evidence_count)} filing rows. (Across every profile
            there are {fmt(v.artifact_wide_evidence_decision_counts.total)} filing rows.)
          </p>
          <PageFailure frame={references} onStay={() => setPage(v.pagination.page)} />
          <ul className="fp-refs" {...pagingState(references)}>
            {v.items.map((ref) => (
              <li key={ref.id}>
                <p>
                  <span className={"tag " + (ref.eligible ? "good" : "warn")}>
                    {ref.eligible ? "Used" : "Not used"}
                  </span>{" "}
                  <span title={"Record ID: " + ref.id}>
                    {ref.kind === "edge" ? "A link between two filings" : "A filing row"}
                  </span>
                </p>
                <Reasons values={ref.reasons} />
                {ref.kind === "evidence" && ref.warnings.length > 0 && (
                  <div className="fp-warn">
                    <p className="label">Warnings carried by this row</p>
                    <Reasons values={ref.warnings} />
                  </div>
                )}
                <div className="row">
                  {(ref.kind === "edge" ? [ref.id] : ref.edge_ids).map((id, i) => (
                    <button
                      key={id}
                      type="button"
                      className="btn sm quiet"
                      aria-pressed={open === id}
                      onClick={() => setLink(open === id ? null : { id, page: v.pagination.page })}
                    >
                      {open === id ? "Hide" : "See"} {ref.kind === "edge" ? "this link" : "link " + (i + 1)}
                    </button>
                  ))}
                </div>
              </li>
            ))}
          </ul>
          <Pager
            frame={references}
            page={v.pagination.page}
            totalPages={v.pagination.total_pages}
            onPage={setPage}
            label="Pages of references"
          />
          {open && renderLink(open)}
        </>
      )}
    </>
  );
}

export function Footprint({
  profile,
  manifest,
  renderLink,
}: {
  profile: Profile;
  manifest: ResearchManifest;
  renderLink: (id: string) => ReactNode;
}) {
  const [scope, setScope] = useState<AssociationScope>(profile.county);
  const metadata = useQuery({
    queryKey: ["association-manifest", manifest.release_id, manifest.research_id],
    retry: false,
    queryFn: async ({ signal }) =>
      assertAssociationManifest(
        await associationJSON<AssociationManifest>("/manifest?release_id=" + manifest.release_id, signal),
        manifest.release_id,
        manifest.research_id,
      ),
  });
  const m = metadata.data;
  const detail = useQuery({
    queryKey: [
      "association-profile",
      manifest.release_id,
      manifest.research_id,
      m?.association_id,
      m?.parcel_release_id,
      profile.profile_id,
    ],
    enabled: !!m && !metadata.error,
    retry: false,
    queryFn: async ({ signal }) =>
      assertAssociationProfile(
        await associationJSON<AssociationProfileResponse>(
          "/profiles/" + encodeURIComponent(profile.profile_id) + "?" + associationParams(m!),
          signal,
        ),
        m!,
        profile.profile_id,
        profile.group_id,
        profile.recorded_name,
      ),
  });
  const error = metadata.error || detail.error;
  if (error) {
    const missing = error instanceof APIError && error.status === 404;
    const changed = error instanceof APIError && error.status === 409;
    return (
      <div className="fp">
        <p className="h-fig">A wider set of parcels, through the filing chains</p>
        <State
          error={!missing}
          onRetry={
            changed
              ? () => window.location.reload()
              : () => void (metadata.error ? metadata.refetch() : detail.refetch())
          }
          retry={changed ? "Reload the page" : "Try again"}
        >
          {missing
            ? metadata.error
              ? "The wider-set comparison isn't available right now. The profile and its chains above still work."
              : "We didn't run the wider-set comparison for this name, so there is nothing to show here."
            : failure(error, "The wider-set comparison")}
        </State>
      </div>
    );
  }
  if (!m || !detail.data)
    return (
      <div className="fp">
        <p className="h-fig">A wider set of parcels, through the filing chains</p>
        <State>Checking the wider set for this name…</State>
      </div>
    );
  const p = detail.data.profile;
  const c = footprintComparison(p, scope);
  const where = scope === "both_counties" ? "Both counties" : cap(scope) + " County";
  const scale = 100 / Math.max(1, c.footprint.parcels);
  function exportCSV() {
    download(
      "flhouse-association-comparison-" + profile.profile_id.replace(":", "-") + "-" + scope + ".csv",
      csv(
        countFields.map((field) => ({
          release_id: m!.release_id,
          research_id: m!.research_id,
          parcel_release_id: m!.parcel_release_id,
          association_id: m!.association_id,
          artifact_main_release_id: m!.artifact_source.main_release_id,
          artifact_research_id: m!.artifact_source.research_id,
          artifact_parcel_release_id: m!.artifact_source.parcel_release_id,
          profile_id: p.profile_id,
          seed_recorded_name: p.seed_recorded_name,
          count_scope: scope,
          measure: field,
          recorded_name_baseline: c.baseline[field],
          conditional_filing_footprint: c.footprint[field],
          additional_included_records: c.additional[field],
          status: p.status,
          verified_operation: false,
          registry_source_as_of: m!.rules.source_as_of,
          association_rebuilt_for_current_main: false,
        })),
      ),
      "text/csv",
    );
  }
  return (
    <div className="fp">
      <div className="allnames-head">
        <div>
          <p className="h-fig">A wider set of parcels, through the filing chains</p>
          <p className="small muted">
            The first number is this name's own housing parcels. The second also counts
            parcels under other organization names reached through its filing chains, at
            most two steps away. Each link in those chains is a lead to check.
          </p>
        </div>
        <label className="field">
          <span>Count parcels in</span>
          <select value={scope} onChange={(e) => setScope(e.target.value as AssociationScope)}>
            <option value={profile.county}>{cap(profile.county)} County</option>
            <option value="both_counties">Both counties</option>
          </select>
        </label>
      </div>
      {c.expanded ? (
        <div className="fp-bars" role="img" aria-label={`This name: ${fmt(c.baseline.parcels)} housing parcels. Wider set: ${fmt(c.footprint.parcels)}, which is ${fmt(c.additional.parcels)} more.`}>
          <div>
            <span>This name</span>
            <i className="fp-bar" style={{ width: c.baseline.parcels * scale + "%" }} />
            <b>{fmt(c.baseline.parcels)}</b>
          </div>
          <div>
            <span>Wider set</span>
            <i className="fp-bar" style={{ width: c.baseline.parcels * scale + "%" }} />
            <i className="fp-bar is-more" style={{ width: c.additional.parcels * scale + "%" }} />
            <b>{fmt(c.footprint.parcels)}</b>
          </div>
        </div>
      ) : (
        <p className="limit">
          <b>The chains add no parcels in {where}.</b>{" "}
          {p.source_graph_status === "active_seed_no_eligible_paths"
            ? "No filing chain passed our rules."
            : p.source_graph_status === "active_seed_with_paths"
              ? "The chains exist, but they reach no other organization name with housing parcels here."
              : "No single active company matches this name, so there is no starting point for a chain."}{" "}
          That doesn't show this name has no connections.
          {c.expanded_any_county && " The chains do add parcels in the other county; choose “Both counties” to see them."}
        </p>
      )}
      <div className="tbl-scroll" tabIndex={0} role="region" aria-label="This name compared with the wider set">
        <table className="tbl">
          <caption>{where} · housing parcels recorded to organizations</caption>
          <thead>
            <tr>
              <th />
              <th className="n">This name</th>
              <th className="n">Wider set</th>
              <th className="n">Added by the chains</th>
            </tr>
          </thead>
          <tbody>
            {countFields.map((field) => (
              <tr key={field}>
                <th>{COUNT[field]}</th>
                <td className="n">{fmt(c.baseline[field])}</td>
                <td className="n">{fmt(c.footprint[field])}</td>
                <td className="n">
                  {c.additional[field] > 0 ? "+" : ""}
                  {fmt(c.additional[field])}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="limit">
        <b>Don't add wider sets together, because some of them share parcels.</b> This one
        shares parcels with{" "}
        {p.overlap_summary.nonzero_overlap_pair_count === 0
          ? "no other profile"
          : p.overlap_summary.nonzero_overlap_pair_count === 1
            ? "1 other profile"
            : fmt(p.overlap_summary.nonzero_overlap_pair_count) + " other profiles"}
        . A wider set is a list of records to read together. It doesn't show common ownership
        or a market share.
      </p>
      <p className="note">
        Registry copy dated {longDate(m.rules.source_as_of)}.{" "}
        {fmt(p.included_public_groups.length)} organization{" "}
        {p.included_public_groups.length === 1 ? "name is" : "names are"} in the wider set, and{" "}
        {fmt(p.unresolved_reached_nodes.length)} reached{" "}
        {p.unresolved_reached_nodes.length === 1 ? "company" : "companies"} couldn't be tied to a
        name on this site.
      </p>
      <div className="row">
        <button type="button" className="btn sm quiet" onClick={exportCSV}>
          Download this comparison (CSV)
        </button>
      </div>
      <Lazy title="The names in the wider set, and where the search stopped">
        <ul className="fp-names">
          {p.included_public_groups.map((g) => (
            <li key={g.group_id} className="mono">
              {g.approved_recorded_name}
              {g.group_id === p.seed_group_id ? " (this name)" : ""}
            </li>
          ))}
        </ul>
        {p.unresolved_reached_nodes.map((id) => (
          <div key={id} className="fp-warn">
            <p className="small">
              <span className="mono">{id}</span> was reached but couldn't be tied to a name on
              this site.
            </p>
            <Reasons values={p.reached_node_mappings[id]?.reasons || []} />
          </div>
        ))}
        <p className="label fp-sub">Where the search stopped</p>
        {p.source_stops.length ? (
          <ul className="lookup-limits small">
            {p.source_stops.map((stop, i) => (
              <li key={i}>
                {reasonText(stop.reason)}
                {stop.at && (
                  <span className="mono">
                    {" "}
                    · {stop.at}
                    {stop.peer ? " and " + stop.peer : ""}
                  </span>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="small">Nothing stopped the search for this name.</p>
        )}
      </Lazy>
      <Lazy title={`Every chain: ${fmt(p.path_counts.accepted)} counted, ${fmt(p.path_counts.excluded)} left out`}>
        <Chains m={m} p={p} renderLink={renderLink} />
      </Lazy>
      <Lazy title={`Profiles that share parcels with this one (${fmt(p.overlap_summary.nonzero_overlap_pair_count)})`}>
        <Overlaps m={m} p={p} scope={scope} />
      </Lazy>
      <Lazy title="The links and filing rows used, with their warnings">
        <References m={m} p={p} renderLink={renderLink} />
      </Lazy>
      <Lazy title="How this comparison was made, and its limits">
        <ul className="lookup-limits small">
          <li>
            A matching name and the linked filings are leads to check. None of this shows
            who owns, runs or controls a company.
          </li>
          <li>
            We only follow chains to organization names shown on this site. If a reached
            company can't be tied to one of those names, that doesn't mean it owns no
            property.
          </li>
          <li>“Active” means active in the registry copy we used.</li>
        </ul>
      </Lazy>
    </div>
  );
}
