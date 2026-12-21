import { useRef, type ReactNode } from "react";
import { SOURCES } from "../../content";
import { fmt } from "../../lib/analysis";
import {
  SOURCE_COLOR,
  countWord,
  fileSize,
  isDelimited,
  refreshStatus,
  sourceById,
  type Connection,
  type Source,
  type SourceId,
} from "../../lib/sources";
import type { GeoFeature } from "../../types";
import { useActiveIndex, useMedia, useReducedMotion } from "../../hooks";
import { exampleLines } from "../../viz/SourceStack";
import { BlockToTract, RawRecord, keptFields, rawCaption } from "./Raw";
import { SEEN_AT } from "./SourcePanel";
import { CHAPTERS, whereIs } from "../../app/chapters";
import { stopOf, useStepTrack } from "../../app/stepScroll";

type Beat = {
  source: SourceId | null;
  view: "raw" | "site" | "refresh";
  lit: boolean;
  title: string;
  body: ReactNode;

  why?: ReactNode;
  caught?: string;
  connection?: Connection;
};

const connection = (from: SourceId, to: SourceId) =>
  SOURCES.connections.find((c) => c.from === from && c.to === to);

function buildBeats(): Beat[] {
  const eg = SOURCES.workedExample;
  const roll = sourceById(SOURCES, "state-roll");
  const county = sourceById(SOURCES, "county");
  const acs = sourceById(SOURCES, "acs");
  const tiger = sourceById(SOURCES, "tiger");
  const sunbiz = sourceById(SOURCES, "sunbiz");
  const file = roll.files?.find((f) => f.file.toLowerCase().includes(eg.county.toLowerCase()));
  const keptCount = keptFields(roll).length;
  const automatic = SOURCES.sources.filter((s) => s.refresh.status === "automatic").length;
  const total = SOURCES.sources.length;
  return [
    {
      source: "state-roll",
      view: "raw",
      lit: false,
      title: "It starts as one row in a state file.",
      body: (
        <p>
          The {roll.custodian} publishes every parcel in {eg.county} County in one file
          {file ? (
            <>
              {" "}
              ({fileSize(file.bytes)}
              {file.rows != null && <>, {fmt(file.rows)} rows</>})
            </>
          ) : null}
          . Each row has {fmt(roll.columns ?? 0)} columns. This is one of those rows,
          exactly as published, except that we blanked the addresses.
        </p>
      ),
      why: (
        <>
          Almost every count of parcels, homes and owner names on this page starts as a
          row like this one. A parcel is one piece of land with its own ID. It can hold
          one home or hundreds, which is why the page always says whether it is counting
          parcels or homes.
        </>
      ),
    },
    {
      source: "state-roll",
      view: "raw",
      lit: true,
      title: `We keep ${countWord(keptCount)} fields.`,
      body: (
        <p>
          Most of the columns are tax values and exemption codes this project doesn't
          use. We keep the parcel ID, the use code, the number of homes, the year built,
          the owner's name and the Census block.
        </p>
      ),
      why: (
        <>
          Each kept field does one job later. The use code (the state's short label for the
          kind of property) decides whether a parcel
          counts as housing (chapter 3). The owner's name is what the records tools
          group and search by (chapter 5). The Census block places the parcel in a
          tract, so it can sit beside the survey (chapter 4).
        </>
      ),
      caught: roll.catches[0]?.fact,
    },
    {
      source: "county",
      view: "raw",
      lit: true,
      title: "The parcel ID finds the same parcel in the county's file.",
      body: (
        <>
          <p>{connection("state-roll", "county")?.explain}</p>
          <p>
            The county's file adds what the state's leaves out: the full owner name and
            the parcel's recorded sales.
          </p>
        </>
      ),
      why: (
        <>
          We count with the state's file because it is laid out the same way for every
          county. Each county's own file is richer but different, so we use it for what
          the state's file lacks. The transfers tool in chapter 5 is built on the sales
          this file adds.
        </>
      ),
      caught: county.catches[1]?.fact,
      connection: connection("state-roll", "county"),
    },
    {
      source: "acs",
      view: "raw",
      lit: true,
      title: "The Census block puts the parcel in a tract.",
      body: (
        <>
          <p>{connection("state-roll", "acs")?.explain}</p>
          <p>
            The survey's row for that tract counts renter households by how much of
            their income goes to rent. Adding and dividing a few of its columns gives
            the share this site reports.
          </p>
        </>
      ),
      why: (
        <>
          This is where a record about one parcel meets an estimate about a whole area.
          The two share a place and nothing more: the survey never says which households
          live on which parcel. The margin-of-error columns (the M's) are why this page
          shows a range beside every survey number.
        </>
      ),
      caught: acs.catches[1]?.fact,
      connection: connection("state-roll", "acs"),
    },
    {
      source: "tiger",
      view: "raw",
      lit: true,
      title: "The tract ID draws it on the map.",
      body: <p>{connection("acs", "tiger")?.explain}</p>,
      why: (
        <>
          The map file holds outlines and IDs: no people and no rents. It is what lets
          chapter 4 color each tract by a number from another file. Area on a map is
          land, so a large tract at the edge of a county can hold fewer households than
          a small one downtown.
        </>
      ),
      caught: tiger.catches[0]?.fact,
      connection: connection("acs", "tiger"),
    },
    {
      source: "sunbiz",
      view: "raw",
      lit: true,
      title: "The owner's name points to a company filing.",
      body: <p>{connection("state-roll", "sunbiz")?.explain}</p>,
      why: (
        <>
          This connection is weaker than the others. The first three join on an ID that
          both offices use. This one compares two names typed into two different
          systems. A filing can add a document number, whether the company is active,
          and the officers and addresses on file, which is how chapter 5 follows one
          filing to the next. It can't say who ultimately owns or controls the company.
        </>
      ),
      caught: sunbiz.catches[0]?.fact,
      connection: connection("state-roll", "sunbiz"),
    },
    {
      source: null,
      view: "site",
      lit: true,
      title: "This is what the site shows for that one parcel.",
      body: (
        <p>
          Each line comes from one of the {countWord(total)} files, and names the part
          of this page where it appears.
        </p>
      ),
      why: (
        <>
          Read down the list and you have the whole method: a parcel from the roll, its
          sales from the county, its tract's rent burden from the survey, its outline
          from the map file and a possible company from the registry. Every figure in
          chapters 3 to 5 is this same path, repeated for every parcel and tract.
        </>
      ),
    },
    {
      source: null,
      view: "refresh",
      lit: true,
      title: "When an office publishes a newer file, we can pull it.",
      body: (
        <>
          <p>
            Every source says how often it updates and where to check.{" "}
            {cap(countWord(automatic))} of the {countWord(total)} downloads{" "}
            {automatic === 1 ? "is" : "are"} automatic today
            {automatic < total ? "; the others have their own download scripts." : "."}
          </p>
          <p>{SOURCES.rebuild.what}</p>
        </>
      ),
      why: (
        <>
          The numbers on this page describe the files as we downloaded them; each
          source's card gives the dates. When an office posts a newer file, the download and
          database steps can be run again on it, and the result is saved beside the old one
          so the two can be compared.
        </>
      ),
    },
  ];
}
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

const ORDER: SourceId[] = ["state-roll", "county", "acs", "tiger", "sunbiz"];

function Desk({
  beat,
  index,
  beats,
  feature,
  cumulative,
}: {
  beat: Beat;
  index: number;
  beats: Beat[];
  feature: GeoFeature | null;
  cumulative: boolean;
}) {
  if (beat.view === "site")
    return (
      <div className="desk">
        <p className="label desk-title">
          On this site, from the {countWord(ORDER.length)} files
        </p>
        <ol className="desk-site">
          {ORDER.map((id) => {
            const source = sourceById(SOURCES, id);
            const seen = SEEN_AT[id];
            return (
              <li key={id} style={{ ["--src" as string]: SOURCE_COLOR[id] }}>
                <p className="label">
                  <i className="dot" style={{ ["--sw" as string]: SOURCE_COLOR[id] }} />{" "}
                  {source.name}
                </p>
                <p className="desk-site-line">{source.onSite}</p>
                <p className="small desk-site-where">
                  Chapter {whereIs(CHAPTERS, seen.id)?.n} · {seen.label}
                </p>
              </li>
            );
          })}
        </ol>
      </div>
    );
  if (beat.view === "refresh")
    return (
      <div className="desk">
        <p className="label desk-title">When each office posts a new file</p>
        <ul className="desk-refresh">
          {ORDER.map((id) => {
            const source = sourceById(SOURCES, id);
            const status = refreshStatus(source.refresh.status);
            return (
              <li key={id} style={{ ["--src" as string]: SOURCE_COLOR[id] }}>
                <div className="desk-refresh-head">
                  <p className="desk-refresh-name">
                    <i className="dot" style={{ ["--sw" as string]: SOURCE_COLOR[id] }} />{" "}
                    {source.name}
                  </p>
                  <span className={"tag " + status.tone}>{status.label}</span>
                </div>
                <p className="small desk-refresh-cadence">{source.refresh.cadence}</p>
              </li>
            );
          })}
        </ul>
      </div>
    );
  const source = sourceById(SOURCES, beat.source!);
  const kept = keptFields(source);
  const earlier = cumulative
    ? [
        ...new Set(
          beats
            .slice(0, index)
            .filter((b) => b.lit && b.source && b.source !== beat.source)
            .map((b) => b.source!),
        ),
      ]
    : [];
  const block = isDelimited(sourceById(SOURCES, "state-roll").rawRecord)
    ? (sourceById(SOURCES, "state-roll").rawRecord as { columns: { column: string; value: string }[] })
        .columns.find((c) => c.column === "CENSUS_BK")?.value
    : null;
  return (
    <div className="desk" style={{ ["--src" as string]: SOURCE_COLOR[source.id] }}>
      <header className="desk-head">
        <p className="label">
          <i className="dot" style={{ ["--sw" as string]: SOURCE_COLOR[source.id] }} />{" "}
          {source.custodian}
        </p>
        <a className="ext desk-link" href={source.links[0]?.url} target="_blank" rel="noreferrer">
          {source.name}
        </a>
      </header>
      {beat.connection && (
        <div className="desk-join">
          <p className="label">Reached by · {beat.connection.id}</p>
          <p className="desk-join-value mono pre">
            {beat.connection.to === "acs" && block ? (
              <BlockToTract block={block} />
            ) : (
              exampleLines(beat.connection.example).join("\n")
            )}
          </p>
        </div>
      )}
      <p className="desk-caption">{rawCaption(source)}</p>
      <div className="desk-raw">
        <RawRecord source={source} lit={beat.lit} feature={feature} />
      </div>
      {(beat.lit || cumulative) && (
      <div className={"desk-record" + (beat.lit ? " is-on" : "")} aria-hidden={!beat.lit}>
        <p className="label desk-title">
          {cumulative ? "Our record of this parcel so far" : "What we keep"}
        </p>
        {earlier.map((id) => {
          const other = sourceById(SOURCES, id);
          return (
            <p
              key={id}
              className="desk-earlier"
              style={{ ["--src" as string]: SOURCE_COLOR[id] }}
            >
              <b>{other.name}</b>
              <span className="mono">
                {keptFields(other)
                  .map((f) => (typeof f.value === "string" ? f.value.trim() : ""))
                  .filter(Boolean)

                  .slice(...(id === "acs" ? [2, 3] : [0, 4]))
                  .join(" · ")}
              </span>
            </p>
          );
        })}
        <ol className="desk-kept">
          {kept.map((field, i) => (
            <li key={field.key}>
              <span className="desk-kept-n">{i + 1}</span>
              <span className="mono desk-kept-key">{field.key}</span>
              <span className="mono desk-kept-value pre">{field.value}</span>
              <span className="desk-kept-meaning">{field.meaning}</span>
            </li>
          ))}
        </ol>
      </div>
      )}
    </div>
  );
}

export function RecordStory({ feature }: { feature: GeoFeature | null }) {
  const beats = buildBeats();
  const reduced = useReducedMotion();
  const roomy = useMedia("(min-width: 1000px) and (min-height: 720px)");
  const pinned = roomy && !reduced;
  const [register, active] = useActiveIndex(beats.length, 0.6);
  const current = beats[active];

  const list = useRef<HTMLOListElement>(null);
  useStepTrack(
    () => [...(list.current?.querySelectorAll(":scope > .story-beat") ?? [])].map(stopOf),
    pinned,
  );
  return (
    <div className={"plate story" + (pinned ? " is-pinned" : " is-inline")}>
      <div className="wrap story-grid">
        <ol className="story-beats" ref={list}>
          {beats.map((beat, i) => (
            <li
              key={beat.title}
              ref={register(i)}
              className={"story-beat" + (pinned && i === active ? " is-on" : "")}
            >
              <p className="label">
                Step {i + 1} of {beats.length}
              </p>
              <h4 className="display h-step">{beat.title}</h4>
              <div className="prose">{beat.body}</div>
              {beat.why && (
                <p className="story-why">
                  <b>Why it matters.</b> {beat.why}
                </p>
              )}
              {beat.caught && (
                <p className="story-caught">
                  <b>What we caught.</b> {beat.caught}
                </p>
              )}
              {!pinned && (
                <Desk beat={beat} index={i} beats={beats} feature={feature} cumulative={false} />
              )}
            </li>
          ))}
        </ol>
        {pinned && (
          <div className="story-stage" role="region" aria-label="Evidence for the step being read">
            <div className="story-stage-in" key={current.view + (current.source ?? "")}>
              <Desk beat={current} index={active} beats={beats} feature={feature} cumulative />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
