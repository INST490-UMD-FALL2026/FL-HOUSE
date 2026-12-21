import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../../workspace";
import { State } from "../../ui/Bits";
import { Pager, PageFailure, pagingState, usePagedEvidence } from "../../ui/Paged";
import { APIError } from "../../lib/api";
import { csv, download, fmt } from "../../lib/analysis";
import { longDate } from "../../lib/example";
import {
  assertAlternativesPage,
  assertCloseGroupResponse,
  assertCloseGroups,
  assertCloseManifest,
  closeNamesJSON,
  loadAllAlternatives,
  type AlternativeKind,
  type CloseManifest,
} from "../../lib/closeNames";
import { failure } from "../../lib/failure";
import { PAGE_ROWS } from "../../lib/paging";

const STATE: Record<string, string> = {
  none_under_declared_rules: "No filing with the same or a similar name",
  exact_single_candidate: "One filing with exactly this name",
  exact_ambiguous_candidates: "Several filings with exactly this name",
  close_single_suggestion: "One filing with a similar name",
  close_ambiguous_suggestions: "Several filings with similar names",
};
const METHOD: Record<string, string> = {
  exact_normalized_name: "The same name after cleanup",
  bounded_core_levenshtein: "A small spelling difference",
  same_core_suffix_variant: "The same name with a different ending (LLC, INC…)",
  token_order_only: "The same words in a different order",
};
const stateText = (s: string) => STATE[s] ?? s.replaceAll("_", " ");

function AllQueries({ m, choose }: { m: CloseManifest; choose: (id: string) => void }) {
  const [page, setPage] = useState(1);
  const list = usePagedEvidence({
    scope: ["lexical-query-groups", m.release_id, m.close_names_id],
    page,
    retry: false,
    fetchPage: async (signal) =>
      assertCloseGroups(
        await closeNamesJSON(
          "/groups?" + new URLSearchParams({ page: String(page), page_size: String(PAGE_ROWS) }),
          m.release_id,
          m.close_names_id,
          signal,
        ),
        m,
        page,
        PAGE_ROWS,
      ),
    pageOf: (value) => value.pagination.page,
  });
  const v = list.data;
  if (list.phase === "error")
    return (
      <State error onRetry={list.retry}>
        {failure(list.error, "The list of names")}
      </State>
    );
  if (!v) return <State>Loading names…</State>;
  return (
    <>
      <p className="small muted">
        We ran this check for {fmt(m.coverage.query_groups)} of the organization names on
        this site, in both counties, including the ones where nothing turned up. Picking a
        name here doesn't change the name selected in the other tools.
      </p>
      <PageFailure frame={list} onStay={() => setPage(v.pagination.page)} />
      <div className="tbl-scroll close-table" tabIndex={0} role="region" aria-label="Names we checked" {...pagingState(list)}>
        <table className="tbl">
          <thead>
            <tr>
              <th>Organization name</th>
              <th>What we found</th>
              <th className="n">Same name</th>
              <th className="n">Similar name</th>
            </tr>
          </thead>
          <tbody>
            {v.items.map((g) => (
              <tr key={g.group_id}>
                <th>
                  <button type="button" className="linkish mono" onClick={() => choose(g.group_id)}>
                    {g.approved_name}
                  </button>
                </th>
                <td>{stateText(g.suggestion_state)}</td>
                <td className="n">{fmt(g.counts.exact_candidates)}</td>
                <td className="n">{fmt(g.counts.close_suggestions)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pager
        frame={list}
        page={v.pagination.page}
        totalPages={v.pagination.total_pages}
        onPage={setPage}
        label="Pages of names"
      />
    </>
  );
}

function Alternatives({ m, id }: { m: CloseManifest; id: string }) {
  const [kind, setKind] = useState<AlternativeKind>("all");
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const group = useQuery({
    queryKey: ["lexical-query", m.release_id, m.close_names_id, id],
    retry: false,
    queryFn: async ({ signal }) =>
      assertCloseGroupResponse(
        await closeNamesJSON("/groups/" + id, m.release_id, m.close_names_id, signal),
        m,
        id,
      ),
  });

  const alternatives = usePagedEvidence({
    scope: ["lexical-alternatives", m.release_id, m.close_names_id, id, kind],
    page,
    enabled: !!group.data && !group.isError,
    retry: false,
    fetchPage: async (signal) =>
      assertAlternativesPage(
        await closeNamesJSON(
          "/groups/" + id + "/alternatives?" + new URLSearchParams({ kind, page: String(page), page_size: String(PAGE_ROWS) }),
          m.release_id,
          m.close_names_id,
          signal,
        ),
        m,
        id,
        kind,
        page,
        PAGE_ROWS,
      ),
    pageOf: (value) => value.pagination.page,
  });
  const v = alternatives.data;
  async function exportAll() {
    setBusy(true);
    setError("");
    try {
      const evidence = await loadAllAlternatives(m, id, kind);
      download(
          "flhouse-close-names-" + id + ".csv",
          csv(
            evidence.items.map((r) => ({
              release_id: m.release_id,
              close_names_id: m.close_names_id,
              current_main_sha256: m.current_main_source_hashes.investigation,
              query_group_id: id,
              approved_query_name: evidence.group?.approved_name,
              kind: r.kind,
              registry_number: r.registry_number,
              registry_status: r.registry_status,
              member: r.source_ref.member,
              source_row: r.source_ref.row,
              method: r.method,
              similarity: r.similarity,
              edit_distance: r.edit_distance,
              similarity_is_probability: false,
              identity_accepted: false,
              numeric_guard_agreement: r.numeric_guard_agreement,
              registry_name_at_field_limit: r.registry_name_at_field_limit,
            })),
          ),
          "text/csv",
        );
    } catch (e) {
      setError(failure(e, "The download"));
    } finally {
      setBusy(false);
    }
  }

  if (group.error instanceof APIError && group.error.status === 404)
    return (
      <State>
        We didn't run this check for the selected name. You can pick one of the names we did
        check below.
      </State>
    );
  if (group.isError)
    return (
      <State error onRetry={() => void group.refetch()}>
        {failure(group.error, "This check")}
      </State>
    );
  if (group.isPending) return <State>Checking the selected name…</State>;
  const g = group.data.group;
  return (
    <div className="close">
      <p className="label">Organization name</p>
      <p className="named-name">{g.approved_name}</p>
      <p className="small">
        {stateText(g.suggestion_state)}: {fmt(g.counts.exact_candidates)} with the same name and{" "}
        {fmt(g.counts.close_suggestions)} with a similar name. Even an exact name match doesn't
        show it is the same company.
      </p>
      <label className="field fp-kind">
        <span>Show</span>
        <select
          value={kind}
          onChange={(e) => {
            setKind(e.target.value as AlternativeKind);
            setPage(1);
          }}
        >
          <option value="all">Same and similar names</option>
          <option value="exact">Same name only</option>
          <option value="close">Similar names only</option>
        </select>
      </label>
      {alternatives.phase === "error" ? (
        <State error onRetry={alternatives.retry}>
          {failure(alternatives.error, "The list of filings")}
        </State>
      ) : !v ? (
        <State>Loading filings…</State>
      ) : (
        <>
          {v.pagination.total === 0 ? (
            <State>
              {g.counts.all_alternatives === 0
                ? "No filing with the same or a similar name is in the registry copy we used. That doesn't show the company doesn't exist."
                : "Nothing of this kind. Choose another kind above."}
            </State>
          ) : (
            <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Filings with the same or a similar name" {...pagingState(alternatives)}>
              <table className="tbl">
                <caption>
                  {fmt(v.pagination.total)} filings, active and inactive. The similarity
                  figure compares spelling on a 0-to-1 scale; it isn't a probability.
                </caption>
                <thead>
                  <tr>
                    <th>Document number</th>
                    <th>Status</th>
                    <th>How the names compare</th>
                    <th className="n">Similarity</th>
                    <th>Where in the registry file</th>
                  </tr>
                </thead>
                <tbody>
                  {v.items.map((r, i) => (
                    <tr key={[r.registry_number, r.source_ref.member, r.source_ref.row, r.method, i].join(":")}>
                      <th>
                        <span className="mono">{r.registry_number}</span>
                        <span className="tbl-sub">{r.kind === "exact_candidate" ? "same name" : "similar name"}</span>
                      </th>
                      <td>{r.registry_status === "A" ? "Active (A)" : "Inactive (I)"}</td>
                      <td>
                        {METHOD[r.method] ?? r.method}
                        {r.edit_distance !== null && <span className="tbl-sub">{r.edit_distance} letters differ</span>}
                        {r.registry_name_at_field_limit && (
                          <span className="tbl-sub">the registry name fills its field, so it may be cut off</span>
                        )}
                      </td>
                      <td className="n">{r.similarity}</td>
                      <td className="mono">
                        {r.source_ref.member}:{r.source_ref.row}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <PageFailure frame={alternatives} onStay={() => setPage(v.pagination.page)} />
          {v.pagination.total_pages > 1 && (
            <Pager
              frame={alternatives}
              page={v.pagination.page}
              totalPages={v.pagination.total_pages}
              onPage={setPage}
              label="Pages of filings"
            />
          )}
          <div className="row">
            <button type="button" className="btn sm quiet" disabled={busy} onClick={() => void exportAll()}>
              Download all of these (CSV)
            </button>
            {busy && (
              <span className="small muted" role="status">
                Collecting every page…
              </span>
            )}
          </div>
        </>
      )}
      {error && (
        <p className="small" role="alert">
          {error}
        </p>
      )}
      <details className="more">
        <summary>Why this stays a lead</summary>
        <div className="more-body">
          <p className="small">{g.next_evidence}</p>
          <p className="small">
            We show document numbers and where each row sits in the registry file, so the
            next check can be repeated. We don't show the other companies' names, and
            nothing here picks a winner.
          </p>
        </div>
      </details>
    </div>
  );
}

export function CloseNames() {
  const { data, state } = useWorkspace();
  const [local, setLocal] = useState<string | null>(null);
  const [browse, setBrowse] = useState(false);
  const manifest = useQuery({
    queryKey: ["lexical-manifest", data.release_id],
    retry: false,
    queryFn: async ({ signal }) =>
      assertCloseManifest(await closeNamesJSON("/manifest", data.release_id, null, signal), data.release_id),
  });
  const id = local || state.group;
  if (manifest.isError)
    return (
      <State error onRetry={() => void manifest.refetch()}>
        {failure(manifest.error, "This check")}
      </State>
    );
  if (manifest.isPending) return <State>Loading the name comparison…</State>;
  const m = manifest.data;
  return (
    <div className="stack">
      <p className="small">
        The profile above uses one name match. Here we list every filing with the same
        name or a close one, so you can see the other possible matches before trusting
        one. Property roll as of {longDate(m.source.assessment_as_of)}; registry copy from{" "}
        {longDate(m.source.registry_as_of)}.
      </p>
      {local && (
        <p className="small">
          You're looking at a name picked from the list below. The name selected in the
          other tools hasn't changed.{" "}
          <button type="button" className="linkish" onClick={() => setLocal(null)}>
            Go back to the selected name
          </button>
        </p>
      )}
      {id ? (
        <Alternatives key={m.close_names_id + id} m={m} id={id} />
      ) : (
        <State>Select an organization name in the tools above, or pick one from the list below.</State>
      )}
      <details className="more" open={browse} onToggle={(e) => setBrowse(e.currentTarget.open)}>
        <summary>All {fmt(m.coverage.query_groups)} names we checked</summary>
        {browse && (
          <div className="more-body">
            <AllQueries m={m} choose={setLocal} />
          </div>
        )}
      </details>
      <details className="more">
        <summary>How many filings turned up, and the rules we used</summary>
        <div className="more-body">
          <p className="small">
            {fmt(m.coverage.alternatives.all_alternatives)} filings turned up in all. That
            counts rows in the registry file, so it isn't a count of separate companies.
            Inactive companies are included.
          </p>
        </div>
      </details>
    </div>
  );
}
