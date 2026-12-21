import { useState } from "react";
import { useWorkspace } from "../../workspace";
import { CHAPTERS } from "../../app/chapters";
import { Chapter } from "../../ui/Chapter";
import { cap, short } from "../../lib/analysis";
import type { ExportKind } from "../../lib/exportEvidence";
import "./downloads.css";

const EXPORTS: Array<{ kind: ExportKind; title: string; what: string; from: string }> = [
  {
    kind: "places",
    title: "The selected tract and the comparison",
    what: "The tract picked on the county map, the tracts in the comparison, the layer shown and the source dates.",
    from: "Compare places",
  },
  {
    kind: "ranking",
    title: "The ranking under five weight settings",
    what: "Every ranked tract's score and position under each of the five settings, with ties.",
    from: "Compare places",
  },
  {
    kind: "owners",
    title: "The selected organization name",
    what: "The name picked in the names tool, its parcels by tract and the company filing that shares its name.",
    from: "Follow the records",
  },
  {
    kind: "parcels",
    title: "Every matching parcel (CSV)",
    what: "The complete list of parcels that match the parcel tool's filters, as a spreadsheet.",
    from: "Follow the records",
  },
  {
    kind: "population",
    title: "Every recorded name, counted",
    what: "County totals, the ranking of all recorded names and the size rules.",
    from: "Follow the records",
  },
  {
    kind: "profiles",
    title: "Company-filing profiles",
    what: "The profiles for the county's largest organization names and the filings connected to them.",
    from: "Follow the records",
  },
  {
    kind: "transfers",
    title: "Recorded transfers",
    what: "Transfer counts by period and by the kind of name written on the transfer, with what was left out.",
    from: "Follow the records",
  },
];

export function DownloadsChapter() {
  const { state, exportFor, exportError } = useWorkspace();
  const [busy, setBusy] = useState<ExportKind | null>(null);
  async function run(kind: ExportKind) {
    setBusy(kind);
    try {
      await exportFor(kind, state);
    } finally {
      setBusy(null);
    }
  }
  return (
    <Chapter
      id="downloads"
      n={6}
      title="Downloads"
      lede={
        <p>
          You can download the data on this page. Each download uses the county, tract
          and name selected in the tools above, and we leave people's names and all
          addresses out of every file. A CSV file opens as a spreadsheet. A JSON file is
          plain text for programs to read.
        </p>
      }
    >
      <div className="wrap downloads">
        <section id="evidence-downloads" tabIndex={-1} aria-labelledby="downloads-data-title" className="anchor">
          <header className="downloads-head">
            <h3 className="display h-section" id="downloads-data-title">
              Download the data
            </h3>
            <p className="small">
              Using now: <b>{cap(state.county)} County</b>
              {state.tract ? ", tract " + short(state.tract) : ", no tract selected"}
              {state.group ? ", one name selected" : ""}.
            </p>
          </header>
          <ul className="downloads-list">
            {EXPORTS.map((item, i) => (
              <li key={item.kind}>
                <span className="downloads-n">{String(i + 1).padStart(2, "0")}</span>
                <div>
                  <p className="downloads-title">{item.title}</p>
                  <p className="small">{item.what}</p>
                  <p className="label">Uses the settings in “{item.from}”</p>
                </div>
                <button
                  type="button"
                  className="btn"
                  disabled={busy !== null}
                  onClick={() => void run(item.kind)}
                >
                  {busy === item.kind ? "Preparing…" : "Download ↓"}
                </button>
              </li>
            ))}
          </ul>
          {exportError && (
            <p className="state error" role="alert">
              {exportError}
            </p>
          )}
        </section>

        <section aria-labelledby="downloads-index-title">
          <header className="downloads-head">
            <h3 className="display h-section" id="downloads-index-title">
              Everything on this page
            </h3>
            <p className="small">
              A recap of the whole page. To go to any part, use the contents list that
              stays at the side of the page (or the Contents button at the top on a phone).
            </p>
          </header>
          <ol className="downloads-index">
            {CHAPTERS.slice(1).map((chapter, i) => (
              <li key={chapter.id}>
                <p className="downloads-index-chapter">
                  <span className="downloads-index-n">{i + 2}</span> {chapter.label}
                </p>
                {chapter.steps.length > 0 && (
                  <ul>
                    {chapter.steps.map((step) => (
                      <li key={step.id}>
                        {step.label}
                      </li>
                    ))}
                    {chapter.id === "search-records" && (
                      <>
                        <li>
                          Any parcel, by exact ID
                        </li>
                        <li>
                          Duval buyers
                        </li>
                      </>
                    )}
                    {chapter.id === "understand" && (
                      <li>
                        Property types, drawn
                      </li>
                    )}
                  </ul>
                )}
                {chapter.id === "downloads" && (
                  <ul>
                    <li>Download the data</li>
                  </ul>
                )}
              </li>
            ))}
          </ol>
        </section>
      </div>
      <footer className="wrap site-foot">
        <p>
          <b>FL-HOUSE</b> · A University of Maryland capstone project for the Southern Poverty
          Law Center · Fall 2026
        </p>
        <p className="small">
          Built from free public records. Names of people and all addresses are left out.{" "}
          <a href="#top">Back to the top of the page ↑</a>
        </p>
      </footer>
    </Chapter>
  );
}
