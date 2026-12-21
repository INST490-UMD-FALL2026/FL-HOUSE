import { useState } from "react";
import { PAGE_ROWS, pageOfIndex, rowWindow, type RowWindow } from "../lib/paging";
import { holdPagerFocus } from "./Paged";

export type Rows<T> = RowWindow<T> & { go: (page: number) => void };

export function useRows<T>(
  all: readonly T[],
  { size = PAGE_ROWS, reset, show = -1 }: { size?: number; reset?: unknown; show?: number } = {},
): Rows<T> {

  const [held, hold] = useState(() => ({ reset, show, size, page: pageOfIndex(show, size) }));
  let page = held.page;
  if (!Object.is(held.reset, reset) || held.show !== show || held.size !== size) {
    page = pageOfIndex(show, size);
    hold({ reset, show, size, page });
  }
  return { ...rowWindow(all, page, size), go: (next: number) => hold({ reset, show, size, page: next }) };
}

export function FillRows({ rows, cols }: { rows: Pick<RowWindow<unknown>, "fill">; cols: number }) {
  return (
    <>
      {Array.from({ length: rows.fill }, (_, i) => (
        <tr key={"fill" + i} className="tbl-fill" aria-hidden="true">
          <td colSpan={cols}>&nbsp;</td>
        </tr>
      ))}
    </>
  );
}

export function RowPager({
  rows,
  label,
  unit = "rows",
}: {
  rows: Rows<unknown>;

  label: string;

  unit?: string;
}) {
  if (rows.pages <= 1) return null;
  const { page, pages, go } = rows;
  return (
    <nav className="pager" aria-label={label} data-pager onBlur={holdPagerFocus}>
      <div className="pager-in">
      <span className="pager-side">
        {pages > 2 && (
          <button type="button" className="btn sm quiet" disabled={page <= 1} onClick={() => go(1)}>
            First
          </button>
        )}
        <button type="button" className="btn sm quiet" disabled={page <= 1} onClick={() => go(page - 1)}>
          ← Previous
        </button>
      </span>
      <p className="pager-where" role="status">
        <b>
          {rows.from.toLocaleString("en-US")}–{rows.to.toLocaleString("en-US")}
        </b>{" "}
        of {rows.total.toLocaleString("en-US")} {unit} · page {page.toLocaleString("en-US")} of{" "}
        {pages.toLocaleString("en-US")}
      </p>
      <span className="pager-side">
        <button type="button" className="btn sm quiet" disabled={page >= pages} onClick={() => go(page + 1)}>
          Next →
        </button>
        {pages > 2 && (
          <button type="button" className="btn sm quiet" disabled={page >= pages} onClick={() => go(pages)}>
            Last
          </button>
        )}
      </span>
      </div>
    </nav>
  );
}
