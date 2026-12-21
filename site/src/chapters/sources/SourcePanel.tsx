import { useId, useRef, type KeyboardEvent } from "react";
import { SOURCES } from "../../content";
import { fmt } from "../../lib/analysis";
import {
  SOURCE_COLOR,
  fileSize,
  plainDate,
  refreshStatus,
  type Source,
} from "../../lib/sources";
import type { GeoFeature } from "../../types";
import { RawRecord, keptFields, rawCaption } from "./Raw";
import { CHAPTERS, whereIs } from "../../app/chapters";
import { describeLink, type OutsideLink } from "../../lib/links";

export type PanelTab = "got" | "raw" | "refresh";
const TABS: Array<{ id: PanelTab; label: string }> = [
  { id: "got", label: "How we got it" },
  { id: "raw", label: "The raw data" },
  { id: "refresh", label: "When it updates" },
];

export const SEEN_AT: Record<Source["id"], { id: string; label: string }> = {
  "state-roll": { id: "neighborhood-records", label: "Read one place · Property records" },
  county: { id: "transfer-records", label: "Follow the records · Transfers" },
  sunbiz: { id: "follow-records", label: "Read one place · Name and company filing" },
  acs: { id: "rent-estimate", label: "Read one place · Rent estimate" },
  tiger: { id: "county-atlas", label: "Compare places · County map" },
};

function citeText(cite: string) {
  const match = /^(.*?):(\d+)(?:-(\d+))?$/.exec(cite);
  if (!match) return cite;
  return match[1] + ", line" + (match[3] ? "s " + match[2] + "–" + match[3] : " " + match[2]);
}

export function LinkList({ links, label }: { links: OutsideLink[]; label: string }) {
  if (!links.length) return null;
  return (
    <ul className="src-links" aria-label={label}>
      {links.map((link) => {
        const about = describeLink(link);
        return (
          <li key={link.url}>
            <a className="ext" href={link.url} target="_blank" rel="noreferrer">
              {link.label}
            </a>
            {about.what && <span className="src-link-what">{about.what}</span>}
            <span className="src-link-kind">
              {about.kind}
              {about.site && " · " + about.site} · opens in a new tab
            </span>
          </li>
        );
      })}
    </ul>
  );
}

export function SourcePanel({
  source,
  tab,
  onTab,
  feature,
}: {
  source: Source;
  tab: PanelTab;
  onTab: (tab: PanelTab) => void;
  feature: GeoFeature | null;
}) {
  const uid = useId();
  const tabs = useRef<Array<HTMLButtonElement | null>>([]);
  function onKey(event: KeyboardEvent<HTMLDivElement>) {
    const index = TABS.findIndex((t) => t.id === tab);
    const next =
      event.key === "ArrowRight"
        ? (index + 1) % TABS.length
        : event.key === "ArrowLeft"
          ? (index + TABS.length - 1) % TABS.length
          : event.key === "Home"
            ? 0
            : event.key === "End"
              ? TABS.length - 1
              : -1;
    if (next < 0) return;
    event.preventDefault();
    onTab(TABS[next].id);
    tabs.current[next]?.focus();
  }
  const status = refreshStatus(source.refresh.status);
  const kept = keptFields(source);
  const seen = SEEN_AT[source.id];
  return (
    <article
      className="src-panel fig"
      style={{ ["--src" as string]: SOURCE_COLOR[source.id] }}
      aria-labelledby={uid + "name"}
    >
      <header className="src-panel-head">
        <p className="label">
          <i className="dot" style={{ ["--sw" as string]: SOURCE_COLOR[source.id] }} />{" "}
          {source.custodian}
        </p>
        <h4 className="display h-step" id={uid + "name"}>
          {source.name}
        </h4>
        <p className="src-panel-what">{source.whatItIs}</p>
        <LinkList links={source.links} label={"The office's own pages for " + source.name} />
      </header>
      <div className="src-tabs" role="tablist" aria-label={source.name} onKeyDown={onKey}>
        {TABS.map((t, i) => (
          <button
            key={t.id}
            ref={(node) => {
              tabs.current[i] = node;
            }}
            role="tab"
            type="button"
            id={uid + "tab-" + t.id}
            aria-selected={tab === t.id}
            aria-controls={uid + "panel-" + t.id}
            tabIndex={tab === t.id ? 0 : -1}
            onClick={() => onTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "got" && (
        <div
          className="src-pane"
          role="tabpanel"
          id={uid + "panel-got"}
          aria-labelledby={uid + "tab-got"}
        >
          <dl className="kv">
            <dt>How</dt>
            <dd>{source.method}</dd>
            {source.files && (
              <>
                <dt>{source.files.length > 1 ? "Files" : "File"}</dt>
                <dd>
                  <ul className="src-files">
                    {source.files.map((file) => (
                      <li key={file.file}>
                        <a className="ext mono" href={file.url} target="_blank" rel="noreferrer">
                          {file.file}
                        </a>
                        <span>
                          {fileSize(file.bytes)}
                          {file.rows != null && " · " + fmt(file.rows) + " rows"}
                        </span>
                        <span>
                          published {plainDate(file.published)} · downloaded{" "}
                          {plainDate(file.downloaded)}
                        </span>
                      </li>
                    ))}
                  </ul>
                </dd>
              </>
            )}
            {source.pulled && (
              <>
                <dt>What we pulled</dt>
                <dd>
                  <ul className="src-files">
                    {source.pulled.map((item) => (
                      <li key={item.what}>
                        <b>{item.what}</b>
                        <span>{item.detail}</span>
                      </li>
                    ))}
                  </ul>
                </dd>
              </>
            )}
            {source.columns != null && (
              <>
                <dt>Columns</dt>
                <dd>{fmt(source.columns)} for every parcel</dd>
              </>
            )}
            <dt>It became</dt>
            <dd>{source.became}</dd>
          </dl>
          <h5 className="label src-sub">What we caught</h5>
          <ul className="src-catches">
            {source.catches.map((item) => (
              <li key={item.fact}>
                <p>{item.fact}</p>
                {item.cite !== "this record" && (
                  <p className="src-cite mono">Our notes: {citeText(item.cite)}</p>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {tab === "raw" && (
        <div
          className="src-pane"
          role="tabpanel"
          id={uid + "panel-raw"}
          aria-labelledby={uid + "tab-raw"}
        >
          <ol className="src-flow">
            <li>
              <p className="label">
                <b>1</b> Raw, exactly as published
              </p>
              <p className="small muted">{rawCaption(source)}</p>
              <div className="plate src-plate">
                <RawRecord source={source} lit feature={feature} />
              </div>
              <p className="note">{SOURCES.privacy}</p>
            </li>
            <li>
              <p className="label">
                <b>2</b> In our database
              </p>
              <ol className="src-kept">
                {kept.map((field, i) => (
                  <li key={field.key}>
                    <span className="src-kept-n">{i + 1}</span>
                    <span className="mono src-kept-key">{field.key}</span>
                    <span className="mono src-kept-value pre">{field.value}</span>
                    <span className="src-kept-meaning">{field.meaning}</span>
                  </li>
                ))}
              </ol>
            </li>
            <li>
              <p className="label">
                <b>3</b> On this site
              </p>
              <p className="src-onsite">{source.onSite}</p>
              <p className="small src-seen">
                You'll see it in chapter {whereIs(CHAPTERS, seen.id)?.n}, “{seen.label}”.
              </p>
            </li>
          </ol>
        </div>
      )}

      {tab === "refresh" && (
        <div
          className="src-pane"
          role="tabpanel"
          id={uid + "panel-refresh"}
          aria-labelledby={uid + "tab-refresh"}
        >
          <dl className="kv">
            <dt>How often it updates</dt>
            <dd>{source.refresh.cadence}</dd>
            <dt>Where to check</dt>
            <dd>
              <a className="ext" href={source.refresh.checkUrl} target="_blank" rel="noreferrer">
                {source.links.find((l) => l.url === source.refresh.checkUrl)?.label ??
                  "The office's download page"}
              </a>
            </dd>
            <dt>Status</dt>
            <dd>
              <span className={"tag " + status.tone}>{status.label}</span>
              {status.text && <p className="src-status-text">{status.text}</p>}
            </dd>
          </dl>
        </div>
      )}
    </article>
  );
}
