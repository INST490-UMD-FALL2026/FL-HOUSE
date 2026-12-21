import { useWorkspace } from "../../workspace";
import { cap, short } from "../../lib/analysis";
import type { County } from "../../types";

export function ScopeBar() {
  const { state, set, rows } = useWorkspace();
  const tracts = rows.filter((r) => r.county === state.county).length;
  return (
    <div className="scope-bar" role="group" aria-label="Which records the tools below read">
      <label className="field">
        <span>County</span>
        <select
          value={state.county}
          onChange={(e) =>
            set({
              county: e.target.value as County,
              tract: null,
              group: null,
              local: false,
              parcelLookup: "",
              parcelBbox: "",
              page: 1,
            })
          }
        >
          <option value="leon">Leon</option>
          <option value="duval">Duval</option>
        </select>
      </label>
      <p className="scope-now">
        <span className="label">Reading now</span>
        <b>
          {cap(state.county)} County ·{" "}
          {state.tract ? "tract " + short(state.tract) + " selected" : "all " + tracts + " tracts"}
          {state.group ? " · one name selected" : ""}
        </b>
      </p>
      {(state.tract || state.group) && (
        <button
          type="button"
          className="btn sm quiet"
          onClick={() => set({ tract: null, group: null, local: false, page: 1 })}
        >
          Clear the tract and name
        </button>
      )}
      <p className="note scope-note">
        Changing the county clears the selected tract and name. The tract in chapter 3
        keeps its own settings.
      </p>
    </div>
  );
}
