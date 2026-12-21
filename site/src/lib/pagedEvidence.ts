import { hashKey, type Query, type QueryKey } from "@tanstack/react-query";

export function pageScope(queryKey: QueryKey): string {
  return hashKey(queryKey.slice(0, -1));
}

export function samePageScope<T>(scope: string) {
  return function retainSamePageScope(
    previous: T | undefined,
    previousQuery: Query<any, any, any, any> | undefined,
  ): T | undefined {
    return previous !== undefined &&
      previousQuery !== undefined &&
      pageScope(previousQuery.queryKey) === scope
      ? previous
      : undefined;
  };
}

export type PagedPhase =
  | "idle"
  | "loading"
  | "ready"
  | "paging"
  | "page-error"
  | "error";

export type PagedFrame<T> = {

  phase: PagedPhase;

  data: T | undefined;
  requestedPage: number;

  displayedPage: number | null;
  error: Error | null;

  busy: boolean;
};

export function pagedFrame<T>({
  requestedPage,
  enabled = true,
  status,
  data,
  isPlaceholderData,
  error,
  retained,
  pageOf,
}: {
  requestedPage: number;
  enabled?: boolean;
  status: "pending" | "success" | "error";
  data: T | undefined;
  isPlaceholderData: boolean;
  error: Error | null;

  retained: T | undefined;
  pageOf: (value: T) => number;
}): PagedFrame<T> {
  const frame = (
    phase: PagedPhase,
    value: T | undefined,
    failure: Error | null = null,
  ): PagedFrame<T> => ({
    phase,
    data: value,
    requestedPage,
    displayedPage: value === undefined ? null : pageOf(value),
    error: failure,
    busy: phase === "paging",
  });
  if (status === "success" && data !== undefined)
    return frame(isPlaceholderData ? "paging" : "ready", data);
  if (status === "error")
    return retained !== undefined
      ? frame("page-error", retained, error)
      : frame("error", undefined, error);
  return frame(enabled ? "loading" : "idle", undefined);
}

export function pagingNote(
  frame: Pick<PagedFrame<unknown>, "busy" | "requestedPage" | "displayedPage">,
) {
  return frame.busy && frame.requestedPage !== frame.displayedPage
    ? ` · loading page ${frame.requestedPage}…`
    : "";
}

export function pageRange(page: number, pageSize: number, total: number) {
  const first = total ? (page - 1) * pageSize + 1 : 0;
  return { first, last: Math.min(page * pageSize, total) };
}
