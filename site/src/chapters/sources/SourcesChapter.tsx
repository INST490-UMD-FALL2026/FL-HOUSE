import { useMemo, useState } from "react";
import { SOURCES } from "../../content";
import { useWorkspace } from "../../workspace";
import { useNeighborhood } from "../../app/queries";
import { Chapter, Section } from "../../ui/Chapter";
import { fmt } from "../../lib/analysis";
import {
  SOURCE_COLOR,
  SOURCE_ORDER,
  countWord,
  sourceById,
  type AlsoChecked,
  type HandedId,
  type SourceId,
} from "../../lib/sources";
import { buildStackModel } from "../../lib/stackModel";
import { ConnectionList, SourceStack } from "../../viz/SourceStack";
import { useMedia } from "../../hooks";
import { LinkList, SourcePanel, type PanelTab } from "./SourcePanel";
import { RecordStory } from "./RecordStory";
import "./sources.css";

const STATUS_ORDER = ["next lead", "for expanding", "cost", "dead end"];
const STATUS_TEXT: Record<string, { title: string; note: string; tone: string }> = {
  "next lead": {
    title: "Next leads",
    note: "Free public data that would add something this site doesn't have yet.",
    tone: "good",
  },
  "for expanding": {
    title: "For expanding to other counties",
    note: "What we learned about doing this somewhere else in Florida.",
    tone: "",
  },
  cost: {
    title: "Available, but it costs money",
    note: "The records exist. Getting them in bulk means paying for them.",
    tone: "warn",
  },
  "dead end": {
    title: "Dead end",
    note: "As the clients told us, no data is still data. This is what the public record can't show.",
    tone: "stop",
  },
};

function AlsoRow({ item }: { item: AlsoChecked }) {
  const tone = STATUS_TEXT[item.status]?.tone ?? "";
  return (
    <li className="also-row">
      <div className="also-name">
        <p className="also-title">{item.name}</p>
        <p className="label">{item.custodian}</p>
        <span className={"tag " + tone}>{item.status}</span>
      </div>
      <div className="also-what">
        <p>{item.whatItIs}</p>
        <ul className="also-found">
          {item.catches.map((c) => (
            <li key={c.fact}>{c.fact}</li>
          ))}
        </ul>
        <LinkList links={item.links} label={"Pages about " + item.name} />
      </div>
    </li>
  );
}

export function SourcesChapter() {
  const { data, rows } = useWorkspace();
  const wide = useMedia("(min-width: 900px)");
  const eg = SOURCES.workedExample;
  const [selected, setSelected] = useState<SourceId>("state-roll");
  const [tab, setTab] = useState<PanelTab>("got");
  const [step, setStep] = useState<HandedId>("downloads");
  const parcels = useNeighborhood(data, eg.tractId);
  const feature = useMemo(
    () => data.geo.features.find((f) => f.properties.geoid === eg.tractId) ?? null,
    [data, eg.tractId],
  );
  const model = useMemo(
    () =>
      buildStackModel({
        tractId: eg.tractId,
        parcelId: eg.parcelId,
        tracts: data.geo.features.filter(
          (f) => rows.find((r) => r.tract_geoid === f.properties.geoid)?.county === "leon",
        ),
        values: new Map(rows.map((r) => [r.tract_geoid, r.share30_pct])),
        parcels: parcels.data?.geo.features ?? null,
      }),
    [data, rows, parcels.data, eg.tractId, eg.parcelId],
  );
  const source = sourceById(SOURCES, selected);

  const handed = SOURCES.handedSteps.filter((s) => s.id !== "code");
  const active = handed.find((s) => s.id === step) ?? handed[0];
  const groups = STATUS_ORDER.map((status) => ({
    status,
    items: SOURCES.alsoChecked.filter((a) => a.status === status),
  })).filter((g) => g.items.length);
  const other = SOURCES.alsoChecked.filter((a) => !STATUS_ORDER.includes(a.status));

  return (
    <Chapter
      id="sources"
      n={2}
      title="Where this data comes from"
      lede={
        <p>
          Everything on this page comes from free public records. We downloaded each
          file ourselves, kept an exact copy and connected the files by the IDs they
          share. We didn't buy any of it. Where we calculated something ourselves, like
          the range around an estimate or our ranking score, the page says so.
        </p>
      }
    >
      <Section
        id="source-explorer"
        kicker={`${countWord(SOURCES.totals.coreSources)} sources · pick one`}
        title={`The ${countWord(SOURCES.totals.coreSources)} sources, and the values that connect them`}
        intro={
          <p>
            Each sheet is one office's file. Choose a sheet, or the label beside it, and
            its card opens on the right: how we got that file, what the raw data looks
            like and when the office posts a new one. The card also links to the office's own
            pages and says what each link leads to. The lines carry the values the files
            share for one parcel in {eg.county} County tract {eg.tract}.
          </p>
        }
      >
        <div className="explorer">
          <figure className="explorer-map">
            <SourceStack
              content={SOURCES}
              model={model}
              pose={{ assemble: 1, compress: 0 }}
              threads={SOURCES.connections.map(() => 1)}
              selected={selected}
              onSelect={setSelected}
              dense={!wide}
              minHeight={wide ? 640 : 400}
              title="The five public sources as a stack of sheets. Choose one to see its details."
              description="Lines between the sheets carry the shared values listed below the figure."
            />
            <figcaption className="explorer-key">
              <span>
                <i className="key-line" /> the same ID appears in both files
              </span>
              <span>
                <i className="key-line is-lead" /> names compared
              </span>
            </figcaption>
          </figure>
          <SourcePanel source={source} tab={tab} onTab={setTab} feature={feature} />
        </div>
        <details className="more explorer-values" open={!wide}>
          <summary>
            The {countWord(SOURCES.connections.length)} connections, written out
          </summary>
          <div className="more-body">
            <ConnectionList content={SOURCES} lettered={!wide} />
          </div>
        </details>
      </Section>

      <section id="one-record" className="story-section" aria-labelledby="one-record-title" tabIndex={-1}>
        <header className="wrap section-head">
          <div>
            <p className="label section-kicker">
              <span className="section-part">Part 2 of 4</span>
              From raw file to this page
            </p>
            <h3 className="display h-section" id="one-record-title">
              Follow one record through all {countWord(SOURCES.totals.coreSources)} files
            </h3>
          </div>
          <div className="prose section-intro">
            <p>
              We picked one parcel in tract {eg.tract}, recorded to {eg.recordedName},
              and traced it through every source. Scroll to see each raw file, the
              fields we keep and the value that leads to the next file.
            </p>
          </div>
        </header>
        <RecordStory feature={feature} />
      </section>

      <Section
        id="handed"
        kicker="What we're giving SPLC"
        title={`From downloaded files to this page, in ${countWord(handed.length)} steps`}
        intro={
          <p>
            Along with this site, we are giving SPLC the code and files behind it, so
            SPLC can check the numbers, rerun most of the steps or extend them to another
            county.
          </p>
        }
      >
        <div className="handed">
          <div className="handed-follow">
            <span className="label">Follow one source through the steps</span>
            <div className="handed-chips" role="group" aria-label="Source to follow">
              {SOURCE_ORDER.map((id) => {
                const s = sourceById(SOURCES, id);
                return (
                  <button
                    key={id}
                    type="button"
                    aria-pressed={selected === id}
                    onClick={() => setSelected(id)}
                    style={{ ["--src" as string]: SOURCE_COLOR[id] }}
                  >
                    <i className="dot" style={{ ["--sw" as string]: SOURCE_COLOR[id] }} />
                    {s.name}
                  </button>
                );
              })}
            </div>
          </div>
          <div
            className="handed-steps"
            role="tablist"
            aria-label="What we're giving SPLC"
            style={{ ["--src" as string]: SOURCE_COLOR[selected] }}
          >
            {handed.map((h, i) => (
              <button
                key={h.id}
                role="tab"
                type="button"
                id={"handed-tab-" + h.id}
                aria-selected={step === h.id}
                aria-controls="handed-panel"
                onClick={() => setStep(h.id)}
              >
                <span className="handed-n">{i + 1}</span>
                <span className="handed-title">{h.title}</span>
                <span className="handed-short">{h.short}</span>
                <span className="handed-uses">
                  <i className="dot" style={{ ["--sw" as string]: SOURCE_COLOR[selected] }} />
                  {source.handed[h.id]}
                </span>
              </button>
            ))}
          </div>
          <div
            className="handed-panel"
            role="tabpanel"
            id="handed-panel"
            aria-labelledby={"handed-tab-" + active.id}
          >
            <div className="prose">
              <p>{active.plain}</p>
              <p>
                For the source you picked ({source.name}), this step uses:{" "}
                <b>{source.handed[active.id]}</b>.
              </p>
            </div>
          </div>
        </div>
      </Section>

      <Section
        id="also-checked"
        kicker={`${fmt(SOURCES.totals.alsoChecked)} more sources we evaluated`}
        title="Other public data we checked: leads and dead ends"
        intro={
          <p>
            We looked at more than we used. Some of it is the natural next step for
            this project, some only matters when it grows to other counties, and one
            answers a question people often ask: who really owns an LLC?
          </p>
        }
      >
        <div className="also">
          {groups.map((group) => (
            <section key={group.status} className="also-group" aria-label={STATUS_TEXT[group.status].title}>
              <header>
                <h4 className="h-fig">
                  {STATUS_TEXT[group.status].title}
                  <span className="mono also-count">{group.items.length}</span>
                </h4>
                <p className="small muted">{STATUS_TEXT[group.status].note}</p>
              </header>
              <ul>
                {group.items.map((item) => (
                  <AlsoRow key={item.id} item={item} />
                ))}
              </ul>
            </section>
          ))}
          {other.length > 0 && (
            <section className="also-group" aria-label="Also evaluated">
              <header>
                <h4 className="h-fig">Also evaluated</h4>
              </header>
              <ul>
                {other.map((item) => (
                  <AlsoRow key={item.id} item={item} />
                ))}
              </ul>
            </section>
          )}
        </div>
      </Section>
    </Chapter>
  );
}
