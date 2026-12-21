import { useEffect, useMemo, useState } from "react";
import { SOURCES } from "../../content";
import { useWorkspace } from "../../workspace";
import { useNeighborhood } from "../../app/queries";
import { CHAPTERS } from "../../app/chapters";
import { ease, easeOut, span } from "../../lib/axo";
import { fmt } from "../../lib/analysis";
import { countWord } from "../../lib/sources";
import { buildStackModel } from "../../lib/stackModel";
import { ConnectionList, SourceStack, exampleLines } from "../../viz/SourceStack";
import { useMedia, useReducedMotion, useScrollProgress } from "../../hooks";
import { useStepTrack } from "../../app/stepScroll";
import "./Opening.css";

export const OPENING_STOPS = [0, 0.16, 0.44, 0.74, 0.97];

export function openingScene(p: number) {
  return {
    assemble: ease(span(p, 0.2, 0.42)),
    threads: [0, 1, 2, 3].map((k) => easeOut(span(p, 0.5 + k * 0.05, 0.57 + k * 0.05))),
    compress: ease(span(p, 0.8, 0.95)),
    chips: 1 - span(p, 0.78, 0.84),
    beat: p < 0.1 ? 0 : p < 0.3 ? 1 : p < 0.5 ? 2 : p < 0.78 ? 3 : 4,
  };
}

function useDrift(active: boolean) {
  const [time, setTime] = useState(0);
  useEffect(() => {
    if (!active) return;
    let frame = 0;
    let last = 0;
    const tick = (now: number) => {

      if (now - last > 32) {
        last = now;
        setTime(now / 1000);
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [active]);
  return active ? time : 0;
}

export function Opening() {
  const { data, rows } = useWorkspace();
  const reduced = useReducedMotion();
  const wide = useMedia("(min-width: 900px)");

  const tall = useMedia("(min-height: 620px)");
  const still = reduced || !tall;
  const [track, progress] = useScrollProgress<HTMLDivElement>(!still);
  const eg = SOURCES.workedExample;
  const parcels = useNeighborhood(data, eg.tractId);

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

  useStepTrack(() => {
    const node = track.current;
    if (!node) return [];
    const rect = node.getBoundingClientRect();
    const top = rect.top + window.scrollY;
    const travel = rect.height - window.innerHeight;
    return travel > 0 ? OPENING_STOPS.map((f) => Math.round(top + travel * f)) : [];
  }, !still);

  const scene = still
    ? { assemble: 1, threads: [1, 1, 1, 1], compress: 0, chips: 1, beat: -1 }
    : openingScene(progress);
  const time = useDrift(!still && scene.assemble < 1 && progress < 0.45);

  const offices = SOURCES.totals.publicOffices;
  const byCounty = (county: string) => rows.filter((r) => r.county === county).length;

  const beats = [
    {
      kicker: "1 · " + countWord(offices) + " public offices",
      title: "The records start out scattered.",
      body: (
        <p>
          {cap(countWord(offices))} public offices publish these records. Each one uses its
          own file format and its own schedule, and none of the files were made to work
          with the others.
        </p>
      ),
    },
    {
      kicker: "2 · One place",
      title: "They describe the same places.",
      body: (
        <p>
          Every sheet here is drawn over the same piece of {eg.county} County: Census
          tract {eg.tract}. A tract is a small area the Census uses for statistics,
          usually home to a few thousand people. Once the files are lined up, one parcel
          (a piece of land with its own ID) can be found in each of them.
        </p>
      ),
    },
    {
      kicker: "3 · Shared IDs",
      title: "Shared IDs connect them.",
      body: (
        <>
          <p>
            A parcel ID, a Census block (the smallest area the Census maps), a tract ID
            and an owner's name link one file to the next. The values on the lines are the real ones for a parcel recorded to{" "}
            {eg.recordedName}. The dashed line is a name comparison, which gives us a
            lead to check and not proof of who controls the property.
          </p>
          {!wide && (
            <ol className="open-values">
              {SOURCES.connections.map((c, i) => (
                <li key={c.id}>
                  <b>{String.fromCharCode(97 + i)}</b>
                  <span className="pre">{exampleLines(c.example).join("\n")}</span>
                </li>
              ))}
            </ol>
          )}
        </>
      ),
    },
    {
      kicker: "4 · One system",
      title: "One database ties them together.",
      body: (
        <p>
          The result is one database and this site, both built from free public files.
          The rest of this page walks through it.
        </p>
      ),
    },
  ];

  const stack = (
    <SourceStack
      content={SOURCES}
      model={model}
      pose={{ assemble: scene.assemble, compress: scene.compress, time }}
      threads={scene.threads}
      chips={scene.chips}
      dense={!wide}
      minHeight={wide ? 560 : 340}
      title={
        "The five public sources drawn as a stack of sheets over " +
        eg.county +
        " County tract " +
        eg.tract
      }
      description={
        "From top to bottom: " +
        ["sunbiz", "state-roll", "county", "acs", "tiger"]
          .map((id) => SOURCES.sources.find((s) => s.id === id)?.name)
          .join(", ") +
        ". Lines between sheets carry the shared values listed in the text."
      }
    />
  );

  const intro = (
    <>
      <p className="label open-eyebrow">
        FL-HOUSE · A capstone project for the Southern Poverty Law Center
      </p>
      <h1 className="display h-hero" id="top-title">
        What can public records tell us about renting in Leon and Duval counties?
      </h1>
      <p className="lede open-lede">
        Our team pulled free public records from {countWord(offices)} public offices into
        one system. This page shows where every number comes from, how the records
        connect and what they say about renting and ownership in the two counties.
      </p>
    </>
  );

  return (
    <section id="top" className="open" aria-labelledby="top-title" tabIndex={-1}>
      {still ? (
        <div className="plate open-still">
          <div className="wrap open-still-grid">
            <div className="open-still-text">
              {intro}
              <ol className="open-still-beats">
                {beats.map((b) => (
                  <li key={b.title}>
                    <p className="label">{b.kicker}</p>
                    <h2 className="display h-step">{b.title}</h2>
                    <div className="prose">{b.body}</div>
                  </li>
                ))}
              </ol>
            </div>
            <div className="open-still-figure">{stack}</div>
          </div>
        </div>
      ) : (
        <div className="open-track" ref={track}>
          <div className="plate open-stage">
            <div className="wrap open-grid">
              <div className="open-text">
                <div className={"open-beat open-title" + (scene.beat === 0 ? " is-on" : "")}>
                  {intro}
                  <p className="label open-cue" aria-hidden="true">
                    Scroll to put the pieces together
                    <span className="open-cue-line" />
                  </p>
                </div>
                {beats.map((b, i) => (
                  <div
                    key={b.title}
                    className={"open-beat" + (scene.beat === i + 1 ? " is-on" : "")}
                  >
                    <p className="label">{b.kicker}</p>
                    <h2 className="display h-section">{b.title}</h2>
                    <div className="prose">{b.body}</div>
                  </div>
                ))}
              </div>
              <div className="open-figure">{stack}</div>
            </div>
          </div>
        </div>
      )}

      <div className="wrap open-after">
        <dl className="open-totals">
          <div>
            <dt className="bignum">{offices}</dt>
            <dd>
              <b>public offices</b> publish everything on this page.
            </dd>
          </div>
          <div>
            <dt className="bignum">{fmt(data.tracts.length)}</dt>
            <dd>
              <b>Census tracts</b>: {fmt(byCounty("duval"))} in Duval County and{" "}
              {fmt(byCounty("leon"))} in Leon County.
            </dd>
          </div>
          <div>
            <dt className="bignum">{fmt(data.coverage.counts.housing_parcels)}</dt>
            <dd>
              <b>housing parcels</b>, out of {fmt(data.coverage.counts.all_parcels)} parcels
              on the two county rolls.
            </dd>
          </div>
          <div>
            <dt className="bignum">{fmt(data.coverage.public_group_count)}</dt>
            <dd>
              <b>organization names</b> recorded as owners. People's names are never
              shown.
            </dd>
          </div>
          <div>
            <dt className="bignum">${SOURCES.totals.feesPaid}</dt>
            <dd>
              <b>paid for data.</b> Every file is free to download.
            </dd>
          </div>
        </dl>

        <section className="open-contents" aria-labelledby="open-contents-title">
          <p className="label" id="open-contents-title">
            What you'll read, in order
          </p>
          <ol>
            {CHAPTERS.slice(1).map((chapter, i) => (
              <li key={chapter.id}>
                <span className="open-contents-n">{i + 2}</span>
                <span className="display open-contents-title">{chapter.label}</span>
                <span className="open-contents-what">{CONTENTS[chapter.id]}</span>
              </li>
            ))}
          </ol>
          <p className="note open-contents-how">
            Keep scrolling to read it in order. To go straight to a part, use the contents
            list that stays {wide ? "at the side of" : "at the top of"} the page; it also
            shows where you are and offers a way back.
          </p>
        </section>
      </div>
      {wide ? null : (
        <div className="wrap open-key">
          <p className="label">The shared values, in full</p>
          <ConnectionList content={SOURCES} lettered />
        </div>
      )}
    </section>
  );
}

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

const CONTENTS: Record<string, string> = {
  sources:
    "The five sources, what the raw files look like, how they connect and how to pull a newer copy.",
  understand:
    "One Census tract, step by step: the rent estimate, the property records and a company filing.",
  "compare-places":
    "Every tract on a map, with how sure the survey is about it, and how much a ranking depends on its formula.",
  "search-records":
    "Look up organization names, parcels, company filings and recorded transfers yourself.",
  downloads: "Every data export that goes with this site.",
};
