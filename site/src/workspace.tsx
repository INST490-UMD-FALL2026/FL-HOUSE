import { createContext, useContext, useMemo, useState, type ReactNode } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import type { Bootstrap, Row, Selection } from "./types";
import { tractRows } from "./lib/analysis";
import { readSelection, selectionParams } from "./lib/selection";
import { mergeAnalyticalQuery, analyticalQuery } from "./lib/discovery";
import { exportEvidence, type ExportKind } from "./lib/exportEvidence";
import { told } from "./lib/failure";
export type Workspace = {
  data: Bootstrap;
  rows: Row[];
  state: Selection;
  set: (patch: Partial<Selection>, replace?: boolean) => void;
  selectTract: (id: string) => void;
  pin: (id: string) => void;

  exportFor: (kind: ExportKind, selection?: Selection) => Promise<string | null>;
  exportError: string | null;
};
const Context = createContext<Workspace | null>(null);
export function WorkspaceProvider({
  data,
  children,
}: {
  data: Bootstrap;
  children: ReactNode;
}) {
  const [q] = useSearchParams(),
    navigate = useNavigate(),
    location = useLocation();
  const rows = useMemo(() => tractRows(data), [data]);
  const state = useMemo(() => {
    const params = analyticalQuery(q);
    return readSelection(params, rows);
  }, [q, rows]);
  const [exportError, setExportError] = useState<string | null>(null);

  function set(patch: Partial<Selection>, replace = false) {
    const next = { ...state, ...patch };
    const search = mergeAnalyticalQuery(q, selectionParams(next));
    navigate(
      { pathname: "/workspace/", search: "?" + search, hash: location.hash },
      { replace, preventScrollReset: true },
    );
  }
  const selectTract = (id: string) => {
    const t = rows.find((r) => r.tract_geoid === id);
    if (t) set({ tract: id, county: t.county, page: 1 });
  };
  const pin = (id: string) =>
    set({
      pins: state.pins.includes(id)
        ? state.pins.filter((p) => p !== id)
        : state.pins.length < 3
          ? [...state.pins, id]
          : state.pins,
    });
  async function exportFor(kind: ExportKind, selection: Selection = state) {
    setExportError(null);
    const captured = { ...selection, pins: [...selection.pins] };
    try {
      await exportEvidence(kind, { data, rows, selection: captured });
      return null;
    } catch (error) {

      console.error("FL-HOUSE: a download failed.", { kind }, error);
      const said = told(error, "This file");
      setExportError(said);
      return said;
    }
  }
  return (
    <Context.Provider
      value={{
        data,
        rows,
        state,
        set,
        selectTract,
        pin,
        exportFor,
        exportError,
      }}
    >
      {children}
    </Context.Provider>
  );
}
export function useWorkspace() {
  const c = useContext(Context);
  if (!c) throw Error("Workspace provider missing");
  return c;
}
