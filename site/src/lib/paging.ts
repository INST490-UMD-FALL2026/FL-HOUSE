export const PAGE_ROWS = 5;

export type RowWindow<T> = {

  page: number;
  pages: number;
  total: number;

  from: number;
  to: number;
  rows: T[];

  fill: number;
};

export function rowWindow<T>(all: readonly T[], page: number, size = PAGE_ROWS): RowWindow<T> {
  const pages = Math.max(1, Math.ceil(all.length / size));
  const current = Math.min(pages, Math.max(1, Math.floor(page) || 1));
  const start = (current - 1) * size;
  const rows = all.slice(start, start + size);
  return {
    page: current,
    pages,
    total: all.length,
    from: rows.length ? start + 1 : 0,
    to: start + rows.length,
    rows,
    fill: pages > 1 ? size - rows.length : 0,
  };
}

export const pageOfIndex = (index: number, size = PAGE_ROWS) =>
  index < 0 ? 1 : Math.floor(index / size) + 1;
