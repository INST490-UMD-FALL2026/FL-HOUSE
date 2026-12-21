import { useMemo, useState, type FocusEvent } from "react";
import { hashKey, useQuery, type QueryKey } from "@tanstack/react-query";
import {
  pagedFrame,
  pagingNote,
  samePageScope,
  type PagedFrame,
} from "../lib/pagedEvidence";

export type PagedEvidence<T> = PagedFrame<T> & { retry: () => void };

export function usePagedEvidence<T>({
  scope,
  page,
  fetchPage,
  pageOf,
  enabled = true,
  retry,
}: {
  scope: QueryKey;
  page: number;
  fetchPage: (signal: AbortSignal) => Promise<T>;
  pageOf: (value: T) => number;
  enabled?: boolean;
  retry?: boolean | number;
}): PagedEvidence<T> {
  const identity = hashKey(scope);

  const placeholderData = useMemo(() => samePageScope<T>(identity), [identity]);
  const query = useQuery<T, Error, T, QueryKey>({
    queryKey: [...scope, page],
    queryFn: ({ signal }) => fetchPage(signal),

    placeholderData: placeholderData as never,
    enabled,
    ...(retry === undefined ? {} : { retry }),
  });

  const [kept, keep] = useState<{ identity: string; data: T } | null>(null);
  if (
    query.status === "success" &&
    !query.isPlaceholderData &&
    (kept?.identity !== identity || kept.data !== query.data)
  )
    keep({ identity, data: query.data });
  const frame = pagedFrame<T>({
    requestedPage: page,
    enabled,
    status: query.status,
    data: query.data,
    isPlaceholderData: query.isPlaceholderData,
    error: query.error,
    retained: kept?.identity === identity ? kept.data : undefined,
    pageOf,
  });
  return { ...frame, retry: () => void query.refetch() };
}

export function pageButton(
  frame: Pick<PagedEvidence<unknown>, "busy" | "phase" | "requestedPage" | "retry">,
  target: number,
  available: boolean,
  go: (page: number) => void,
) {
  return {
    type: "button" as const,
    disabled: !available,
    "aria-disabled": frame.busy || undefined,
    onClick: () => {
      if (frame.busy) return;
      if (frame.phase === "page-error" && target === frame.requestedPage)
        frame.retry();
      else go(target);
    },
  };
}

export function pagingState(frame: Pick<PagedFrame<unknown>, "busy">) {
  return frame.busy
    ? ({ "aria-busy": true, "data-paging": "busy" } as const)
    : {};
}

export function holdPagerFocus(event: FocusEvent<HTMLElement>) {
  const left = event.target;
  if (
    event.relatedTarget ||
    !(left instanceof HTMLButtonElement) ||
    !left.disabled
  )
    return;
  const pager = event.currentTarget;
  requestAnimationFrame(() => {
    const active = document.activeElement;
    if (active && active !== document.body) return;
    pager
      .querySelector<HTMLElement>(
        "button:not(:disabled):not([aria-disabled='true']), input:not(:disabled)",
      )
      ?.focus();
  });
}

function returnToPager(from: HTMLElement) {
  let node: HTMLElement | null = from;
  for (let level = 0; node && level < 4; level++, node = node.parentElement) {
    const control = node.querySelector<HTMLElement>(
      "[data-pager] button:not(:disabled), [data-pager] input:not(:disabled)",
    );
    if (control) {
      control.focus();
      return;
    }
  }
}

export function PageFailure({
  frame,
  onStay,
}: {
  frame: Pick<
    PagedEvidence<unknown>,
    "phase" | "requestedPage" | "displayedPage" | "error" | "retry"
  >;
  onStay: () => void;
}) {
  if (frame.phase !== "page-error" || frame.displayedPage == null) return null;
  return (
    <div className="state error" role="alert">
      <p>
        Page {frame.requestedPage} didn't load. Page {frame.displayedPage} is still shown.
      </p>
      <p>
        <button
          type="button"
          className="btn sm"
          style={{ marginLeft: 0 }}
          onClick={(e) => {
            returnToPager(e.currentTarget);
            frame.retry();
          }}
        >
          Try page {frame.requestedPage} again
        </button>
        <button
          type="button"
          className="btn sm quiet"
          onClick={(e) => {
            returnToPager(e.currentTarget);
            onStay();
          }}
        >
          Stay on page {frame.displayedPage}
        </button>
      </p>
    </div>
  );
}

export function Pager({
  frame,
  page,
  totalPages,
  onPage,
  label,
  note,
}: {
  frame: Pick<PagedEvidence<unknown>, "busy" | "phase" | "requestedPage" | "displayedPage" | "retry">;

  page: number;
  totalPages: number;
  onPage: (page: number) => void;
  label: string;
  note?: string;
}) {
  const last = Math.max(1, totalPages);
  return (
    <nav className="pager" aria-label={label} data-pager onBlur={holdPagerFocus}>
      <div className="pager-in">
      <span className="pager-side">
        {last > 2 && (
          <button className="btn sm quiet" {...pageButton(frame, 1, page > 1, onPage)}>
            First
          </button>
        )}
        <button className="btn sm quiet" {...pageButton(frame, page - 1, page > 1, onPage)}>
          ← Previous
        </button>
      </span>
      <p className="pager-where" role="status">
        Page <b>{page.toLocaleString("en-US")}</b> of {last.toLocaleString("en-US")}
        {note ? " · " + note : ""}
        {pagingNote(frame)}
      </p>
      <span className="pager-side">
        <button className="btn sm quiet" {...pageButton(frame, page + 1, page < last, onPage)}>
          Next →
        </button>
        {last > 2 && (
          <button className="btn sm quiet" {...pageButton(frame, last, page < last, onPage)}>
            Last
          </button>
        )}
      </span>
      </div>
    </nav>
  );
}
