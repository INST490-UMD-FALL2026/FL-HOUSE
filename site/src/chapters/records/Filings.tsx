import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../../workspace";
import { Figure, State } from "../../ui/Bits";
import { Pager, PageFailure, pagingState, usePagedEvidence } from "../../ui/Paged";
import { cap, fmt } from "../../lib/analysis";
import { longDate } from "../../lib/example";
import {
  featuredProfile,
  researchJSON,
  type EdgeDetail,
  type GraphPage,
  type PathPage,
  type Profile,
  type ProfileDetail,
  type ProfileList,
  type ResearchManifest,
} from "../../lib/research";
import { Footprint } from "./Footprint";
import { CloseNames } from "./CloseNames";
import { failure } from "../../lib/failure";
import { PAGE_ROWS } from "../../lib/paging";
import { NamePeek } from "../../ui/NamePeek";
import { RowPager, useRows } from "../../ui/Rows";

const LINK: Record<string, string> = {
  shared_principal_filed_address: "The two filings list the same principal address",
  shared_filed_officer_observation: "The two filings list an officer with the same name",
};
const linkText = (value: string) => LINK[value] ?? value.replaceAll("_", " ");

export function LinkEvidence({ id, manifest }: { id: string; manifest: ResearchManifest }) {

  const page = 1;
  const evidence = usePagedEvidence({
    scope: ["research-edge", manifest.release_id, manifest.research_id, id],
    page,
    fetchPage: (signal) =>
      researchJSON<EdgeDetail>(
        "/edges/" + id + "?page=" + page + "&page_size=" + PAGE_ROWS,
        manifest.release_id,
        manifest.research_id,
        signal,
      ),
    pageOf: (value) => value.pagination.page,
  });
  if (evidence.phase === "error")
    return (
      <State error onRetry={evidence.retry}>
        {failure(evidence.error, "This link")}
      </State>
    );
  if (!evidence.data) return <State>Loading what connects these two filings…</State>;
  const value = evidence.data;
  const edge = value.edge;
  return (
    <div className="flink">
      <p className="label">What connects them</p>
      <p className="flink-how">{edge.mechanisms.map(linkText).join(" · ")}</p>
      <p className="flink-pair mono">
        {edge.left} <span aria-hidden="true">—</span> {edge.right}
      </p>
      {edge.address_rule_maximum && (
        <p className="small">
          {edge.address_active_companies.join(", ")} active companies in the whole registry
          file under that address. We only follow an address shared by at most{" "}
          {edge.address_rule_maximum} companies, because a registered agent's office can be
          the address of thousands.
        </p>
      )}
      {edge.mechanisms.includes("shared_filed_officer_observation") && (
        <p className="small">
          Both filings list an officer with the same name, and their addresses don't conflict.
          {edge.filed_roles_differ ? " The officer's role differs between them." : ""} Two people
          can share a name, so this doesn't show it is the same person.
        </p>
      )}
      <p className="small muted">
        This link rests on {fmt(edge.total_evidence)} filing{" "}
        {edge.total_evidence === 1 ? "row" : "rows"} in the state's registry file.
      </p>
    </div>
  );
}

type PathItem = PathPage["items"][number];

function ProfileStudy({ profile, manifest }: { profile: Profile; manifest: ResearchManifest }) {
  const [page, setPage] = useState(1);
  const [peek, setPeek] = useState(false);
  const [chosen, choose] = useState<PathItem | null>(null);
  const [picking, setPicking] = useState(false);
  const prefix = "/profiles/" + encodeURIComponent(profile.profile_id);
  const detail = useQuery({
    queryKey: ["research-profile", manifest.release_id, manifest.research_id, profile.profile_id],
    queryFn: ({ signal }) =>
      researchJSON<ProfileDetail>(prefix, manifest.release_id, manifest.research_id, signal),
  });
  const graph = useQuery({
    queryKey: ["research-graph", manifest.release_id, manifest.research_id, profile.profile_id],
    queryFn: ({ signal }) =>
      researchJSON<GraphPage>(prefix + "/graph?page_size=50", manifest.release_id, manifest.research_id, signal),
  });
  const pathScope = ["research-paths", manifest.release_id, manifest.research_id, profile.profile_id];
  const pathPage = (n: number) => (signal: AbortSignal) =>
    researchJSON<PathPage>(
      prefix + "/paths?page=" + n + "&page_size=" + PAGE_ROWS,
      manifest.release_id,
      manifest.research_id,
      signal,
    );

  const firstPaths = useQuery({
    queryKey: [...pathScope, 1],
    queryFn: ({ signal }) => pathPage(1)(signal),
  });
  const options = usePagedEvidence({
    scope: pathScope,
    page,
    enabled: picking,
    fetchPage: pathPage(page),
    pageOf: (value) => value.pagination.page,
  });
  const path = chosen ?? firstPaths.data?.items[0];
  const totalPaths = firstPaths.data?.pagination.total;
  const nodes = new Map(graph.data?.nodes.map((n) => [n.id, n]));
  const rank = profile.parcel_rank;
  return (
    <div className="fprofile">
      <p className="label">
        {cap(profile.county)} County · number {fmt(rank.ordinal)} of {fmt(rank.eligible_groups)}{" "}
        organization names by housing parcels
        {rank.tie_first !== rank.tie_last && ` (tied, positions ${rank.tie_first}–${rank.tie_last})`}
      </p>
      <h4 className="named-name">{profile.recorded_name}</h4>
      <dl className="named-stats">
        <div>
          <dt>housing parcels</dt>
          <dd className="bignum">{fmt(profile.county_counts.housing_parcels)}</dd>
        </div>
        <div>
          <dt>recorded homes{profile.own_known_unit_count_incomplete ? " (incomplete)" : ""}</dt>
          <dd className="bignum">{fmt(profile.county_counts.housing_units_known_sum)}</dd>
        </div>
        <div>
          <dt>filing chains found</dt>
          <dd className="bignum">{fmt(profile.graph.total_paths)}</dd>
        </div>
      </dl>
      <div className="fmatch">
        <div>
          <p className="label">
            <i className="dot" style={{ ["--sw" as string]: "var(--src-roll)" }} /> On the property roll
          </p>
          <p className="mono">{profile.recorded_name}</p>
        </div>
        <p className="fmatch-how">name match</p>
        <div>
          <p className="label">
            <i className="dot" style={{ ["--sw" as string]: "var(--src-sunbiz)" }} /> In the company
            registry
          </p>
          <p className="mono">
            {profile.graph.seed_registry_number ?? "No single active company has this name"}
          </p>
        </div>
      </div>

      <div className="fchain-block">
        <p className="h-fig">Follow one chain of filings</p>
        <p className="small muted">
          Starting from the matched company, we follow filings that share an officer's
          name or a principal address, for at most two steps. A chain gives us the next
          thing to check. It doesn't add another company's parcels to this name. We show
          a company's name only when it is also an organization name on the property
          roll; otherwise we show its document number, which anyone can look up on
          Sunbiz.
        </p>
        {graph.isError && (
          <State error onRetry={() => void graph.refetch()}>
            {failure(graph.error, "The company names")} The document numbers still show; only the company names are
            missing.
          </State>
        )}
        {firstPaths.isPending ? (
          <State>Looking for filing chains…</State>
        ) : firstPaths.isError && !path ? (
          <State error onRetry={() => void firstPaths.refetch()}>
            {failure(firstPaths.error, "The filing chains")}
          </State>
        ) : !path ? (
          <State>
            We found no filing that shares an officer or address with this company under
            our rules. That doesn't show the company has no connections.{" "}
            {profile.graph.seed_registry_number
              ? "Company filing: " + profile.graph.seed_registry_number + "."
              : ""}
          </State>
        ) : (
          <>
            <p className="label">
              {chosen ? "The chain you chose" : "The first chain on file"} · {path.depth}{" "}
              {path.depth === 1 ? "step" : "steps"}
            </p>
            <ol className="fchain">
              {path.nodes.map((id, index) => (
                <li key={id + index}>
                  <span className="label">{index === 0 ? "Starts at" : "Step " + index}</span>
                  <b>{nodes.get(id)?.name || "Another company (name not shown here)"}</b>
                  <span className="mono">{id}</span>
                </li>
              ))}
            </ol>
            <div className="flinks">
              {path.edge_ids.map((id) => (
                <LinkEvidence key={id} id={id} manifest={manifest} />
              ))}
            </div>
            <details className="more" open={picking} onToggle={(e) => setPicking(e.currentTarget.open)}>
              <summary>Choose another chain ({fmt(totalPaths)} on file)</summary>
              <div className="more-body">
                <p className="small muted">
                  Chains overlap, so {fmt(totalPaths)} chains doesn't mean {fmt(totalPaths)} companies.
                </p>
                {options.phase === "error" ? (
                  <State error onRetry={options.retry}>
                    {failure(options.error, "The list of chains")}
                  </State>
                ) : !options.data ? (
                  <State>Loading chains…</State>
                ) : (
                  <>
                    <ul className="fchain-pick" {...pagingState(options)}>
                      {options.data.items.map((item) => (
                        <li key={item.id}>
                          <button type="button" aria-pressed={item.id === path.id} onClick={() => choose(item)}>
                            <span className="label">
                              {item.depth} {item.depth === 1 ? "step" : "steps"}
                            </span>
                            <span className="mono">{item.nodes.join(" → ")}</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                    <PageFailure frame={options} onStay={() => setPage(options.data!.pagination.page)} />
                    <Pager
                      frame={options}
                      page={options.data.pagination.page}
                      totalPages={options.data.pagination.total_pages}
                      onPage={setPage}
                      label="Pages of chains"
                    />
                  </>
                )}
              </div>
            </details>
          </>
        )}
        <p className="note">
          The {fmt(profile.graph.total_paths)} {profile.graph.total_paths === 1 ? "chain reaches" : "chains reach"}{" "}
          {fmt(profile.graph.total_nodes)} companies through {fmt(profile.graph.total_edges)} links.
          The counts differ because many chains pass through the same companies. Registry copy
          dated {longDate(profile.graph.source_as_of)}; a company marked active was active on
          that date.
        </p>
        <div>
          <button type="button" className="btn sm" aria-expanded={peek} onClick={() => setPeek(!peek)}>
            {peek ? "Hide this name's parcels and tracts" : "Show this name's parcels and tracts"}
          </button>
        </div>
        {peek && (
          <NamePeek id={profile.group_id} county={profile.county} filing={false} onClose={() => setPeek(false)} />
        )}
      </div>

      <Footprint
        profile={profile}
        manifest={manifest}
        renderLink={(id) => <LinkEvidence id={id} manifest={manifest} />}
      />

      {detail.isError && (
        <State error onRetry={() => void detail.refetch()}>
          {failure(detail.error, "This profile")}
        </State>
      )}
      {detail.data && (
        <details className="more">
          <summary>Limits of this profile</summary>
          <div className="more-body">
            <ul className="lookup-limits small">
              <li>
                This rank is among the organization names on this site, not among all owners.
                A name isn't the same thing as a company family.
              </li>
              <li>
                The names come from the state roll, which cuts names off at 30 characters,
                and we clean them before grouping. That can merge two owners who share a
                name, or split one owner whose name is spelled two ways.
              </li>
              <li>Recorded homes are the counts on the roll, not households or confirmed rentals.</li>
              <li>People, trusts and names we don't show still count in the county totals.</li>
            </ul>
          </div>
        </details>
      )}
    </div>
  );
}

export function Filings() {
  const { data, state, set } = useWorkspace();
  const manifest = useQuery({
    queryKey: ["research-manifest", data.release_id],
    queryFn: ({ signal }) => researchJSON<ResearchManifest>("/manifest", data.release_id, null, signal),
  });
  const query = useQuery({
    queryKey: ["research-profiles", manifest.data?.research_id, state.county],
    enabled: !!manifest.data,
    queryFn: ({ signal }) =>
      researchJSON<ProfileList>(
        "/profiles?county=" + state.county,
        data.release_id,
        manifest.data!.research_id,
        signal,
      ),
  });
  const error = manifest.error || query.error;
  const items = query.data?.items ?? [];
  const featured = featuredProfile(items, state.group);
  const selected = items.find((p) => p.group_id === state.group) || null;
  const shown = selected || featured;
  const list = useRows(items, {
    reset: state.county,
    show: items.findIndex((p) => p.group_id === shown?.group_id),
  });
  return (
    <Figure
      className="filings"
      label={
        <>
          <i className="dot" style={{ ["--sw" as string]: "var(--src-sunbiz)" }} /> Sunbiz company
          registry · {cap(state.county)} County · the {fmt(items.length)} organization names with the
          most housing parcels
        </>
      }
      title="From a name on the roll to the filings around it"
      foot={
        <>
          This list covers the whole county and ignores the tract and size filters above.
          People, trusts and names we don't show aren't on it. A company can appear in
          more than one profile, so profiles can't be added together.
        </>
      }
    >
      {error ? (
        <State error onRetry={() => void (manifest.error ? manifest.refetch() : query.refetch())}>
          {failure(error, "The company-filing profiles")}
        </State>
      ) : !query.data || !manifest.data ? (
        <State>Loading the company-filing profiles…</State>
      ) : (
        <div className="filings-grid">
          <div className="filings-pick">
          <ol className="filings-list" aria-label="Organization names, most parcels first" start={list.from}>
            {list.rows.map((p) => (
              <li key={p.profile_id}>
                <button
                  type="button"
                  aria-pressed={p.group_id === selected?.group_id}
                  className={!selected && p.group_id === featured?.group_id ? "is-featured" : undefined}
                  onClick={() => set({ group: p.group_id })}
                >
                  <span className="filings-n">{String(p.parcel_rank.ordinal).padStart(2, "0")}</span>
                  <span className="register-name">{p.recorded_name}</span>
                  <b className="num">{fmt(p.county_counts.housing_parcels)}</b>
                  <span className="register-sub">
                    {p.graph.total_paths > 0
                      ? fmt(p.graph.total_paths) + (p.graph.total_paths === 1 ? " filing chain" : " filing chains")
                      : "no filing chain found"}
                  </span>
                </button>
              </li>
            ))}
          </ol>
          <RowPager rows={list} label="Pages of organization names" unit="names" />
          </div>
          <div className="filings-detail">
            {!selected && featured && (
              <p className="limit">
                <b>No name is selected, so this shows {featured.recorded_name}.</b> It is the
                first name on the list with a filing chain. Choose any name on the left to
                see its own profile.
              </p>
            )}
            {state.group && !selected && (
              <p className="limit">
                The name selected in the tools above isn't one of these {fmt(items.length)}, so
                it has no profile here. Choose a name on the left.
              </p>
            )}
            {shown ? (
              <ProfileStudy key={shown.profile_id} profile={shown} manifest={manifest.data} />
            ) : state.group ? null : (
              <State>Choose a name on the left to see its company filing.</State>
            )}
          </div>
        </div>
      )}
      <details className="more filings-close">
        <summary>Other filings with the same or a similar name</summary>
        <div className="more-body">
          <CloseNames />
        </div>
      </details>
    </Figure>
  );
}
