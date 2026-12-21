import { useMemo, useState, type ReactNode } from "react";
import {
  fitBounds,
  geometryBounds,
  geometryPath,
  isGeometry,
} from "../../lib/geo";
import { fmt } from "../../lib/analysis";
import {
  blockToTract,
  isDelimited,
  isFixed,
  isMapRecord,
  isSurvey,
  rowSegments,
  splitRawLine,
  type DelimitedRecord,
  type FixedRecord,
  type MapRecord,
  type Source,
  type SurveyRecord,
} from "../../lib/sources";
import type { GeoFeature } from "../../types";

export type KeptField = { key: string; value: ReactNode; meaning: string };

const BLANK = /^█+$/;

function Cell({
  name,
  value,
  n,
  lit,
  note,
  kind = "plain",
}: {
  name: ReactNode;
  value: ReactNode;

  n?: number;
  lit?: boolean;

  note?: string;
  kind?: "plain" | "kept" | "dim";
}) {
  return (
    <li className={"rawt-cell is-" + kind + (kind === "kept" && lit ? " is-lit" : "")}>
      <span className="rawt-col">
        {n != null && <b className="rawt-n">{n}</b>}
        {name}
      </span>
      <span className="rawt-val">{value === "" ? <i className="rawt-empty">empty</i> : value}</span>
      {note && <span className="rawt-note">{note}</span>}
    </li>
  );
}

function Gap({ count, hidden = false, title }: { count: number; hidden?: boolean; title?: string }) {
  return (
    <li className={"rawt-gap" + (hidden ? " is-hidden" : "")} title={title}>
      <b>{hidden ? fmt(count) : "+ " + fmt(count)}</b>
      <span>
        {count === 1 ? "column" : "columns"} {hidden ? "hidden here" : "not used"}
      </span>
    </li>
  );
}

function ViewSwitch({ view, onView }: { view: "table" | "text"; onView: (v: "table" | "text") => void }) {
  return (
    <div className="seg rawt-seg" role="group" aria-label="How to show this record">
      <button type="button" aria-pressed={view === "table"} onClick={() => onView("table")}>
        As a table
      </button>
      <button type="button" aria-pressed={view === "text"} onClick={() => onView("text")}>
        As raw text
      </button>
    </div>
  );
}

function Key({ hidden = false, gaps = true }: { hidden?: boolean; gaps?: boolean }) {
  return (
    <ul className="rawt-key">
      <li>
        <i className="rawt-sw is-kept" /> a column we keep
      </li>
      {gaps && (
        <li>
          <i className="rawt-sw is-gap" /> columns this project doesn't use
        </li>
      )}
      {hidden && (
        <li>
          <i className="rawt-sw is-hidden" /> hidden on this site (an address or a person's name)
        </li>
      )}
    </ul>
  );
}

export function RawDelimited({
  record,
  lit,
}: {
  record: DelimitedRecord;
  lit: boolean;
}) {
  const [view, setView] = useState<"table" | "text">("table");
  const parts = useMemo(() => splitRawLine(record), [record]);
  const segments = useMemo(() => rowSegments(record), [record]);
  const hidden = segments.some((s) => s.kind === "hidden");
  let kept = 0;
  return (
    <div className="rawt">
      <div className="rawt-bar">
        <p className="rawt-say">One row of the file, column by column</p>
        <ViewSwitch view={view} onView={setView} />
      </div>
      {view === "table" ? (
        <>
          <ol className="rawt-row" aria-label="The row as a table: each column's name with its value">
            {segments.map((seg, i) =>
              seg.kind === "kept" ? (
                <Cell key={i} kind="kept" lit={lit} n={seg.n} name={seg.column.column} value={seg.column.value} />
              ) : seg.kind === "sample" ? (
                <Cell key={i} kind="dim" name={seg.column.column} value={seg.column.value} />
              ) : seg.kind === "gap" ? (
                <Gap key={i} count={seg.count} title={seg.names} />
              ) : (
                <Gap key={i} count={seg.count} hidden />
              ),
            )}
          </ol>
          <Key hidden={hidden} />
        </>
      ) : (
        <pre className="raw-line" tabIndex={0} aria-label="Raw record, exactly as published">
          {parts.map((part, i) => {
            const comma = i < parts.length - 1 ? "," : "";
            if (part.hidden || BLANK.test(part.text))
              return (
                <span key={i}>
                  <span className="raw-blank" title="Blanked on this site">
                    {part.text}
                  </span>
                  {comma}
                </span>
              );
            if (part.meaning) {
              kept++;
              return (
                <span key={i}>
                  <mark className={"raw-field" + (lit ? " is-lit" : "")}>
                    {part.text}
                    <sup>{kept}</sup>
                  </mark>
                  {comma}
                </span>
              );
            }
            return (
              <span key={i}>
                {part.text}
                {comma}
              </span>
            );
          })}
        </pre>
      )}
    </div>
  );
}

export function keptFromDelimited(record: DelimitedRecord): KeptField[] {
  return record.columns
    .filter((c) => c.meaning)
    .map((c) => ({ key: c.column, value: c.value, meaning: c.meaning! }));
}

export function RawFixed({ record, lit }: { record: FixedRecord; lit: boolean }) {
  const [view, setView] = useState<"table" | "text">("table");
  const pieces: ReactNode[] = [];
  let at = 0;
  record.fields.forEach((field, i) => {
    if (field.start > at)
      pieces.push(<span key={"gap" + i}>{pad(record.shown.slice(at, field.start))}</span>);
    const text = record.shown.slice(field.start, field.end);
    const value = text.trimEnd();
    pieces.push(
      <span key={field.name}>
        <mark className={"raw-field" + (lit ? " is-lit" : "")}>
          {value}
          <sup>{i + 1}</sup>
        </mark>
        {pad(text.slice(value.length))}
      </span>,
    );
    at = field.end;
  });
  if (at < record.shown.length)
    pieces.push(<span key="tail">{pad(record.shown.slice(at))}</span>);
  return (
    <div className="rawt">
      <div className="rawt-bar">
        <p className="rawt-say">One record: every field sits at a set position in the line</p>
        <ViewSwitch view={view} onView={setView} />
      </div>
      {view === "table" ? (
        <>
          <ol className="rawt-row" aria-label="The record as a table: each field's position and name with its value">
            {record.fields.map((field, i) => (
              <Cell
                key={field.name}
                kind="kept"
                lit={lit}
                n={i + 1}
                name={
                  <>
                    {field.name}
                    <i className="rawt-pos">
                      characters {fmt(field.start + 1)}–{fmt(field.end)}
                    </i>
                  </>
                }
                value={field.value}
              />
            ))}
            <li className="rawt-gap is-hidden is-wide">
              <b>{fmt(record.hiddenCharacters)}</b>
              <span>more characters hidden here</span>
            </li>
          </ol>
          <ul className="rawt-key">
            <li>
              <i className="rawt-sw is-kept" /> a field we keep
            </li>
            <li>
              <i className="rawt-sw is-hidden" /> {record.hiddenNote}
            </li>
          </ul>
        </>
      ) : (
        <pre className="raw-line raw-fixed" tabIndex={0} aria-label="Raw record, exactly as published">
          {pieces}
          <span className="raw-blank" title="Blanked on this site">
            {"█".repeat(48)}
          </span>
          <span className="raw-more">
            {" "}
            … {fmt(record.hiddenCharacters)} more characters, hidden on this site
          </span>
        </pre>
      )}
    </div>
  );
}

const pad = (spaces: string) =>
  spaces ? <span className="raw-pad">{spaces.replace(/ /g, "·")}</span> : null;

export function keptFromFixed(record: FixedRecord): KeptField[] {
  return record.fields.map((f) => ({ key: f.name, value: f.value, meaning: f.meaning }));
}

export function RawSurvey({ record, lit }: { record: SurveyRecord; lit: boolean }) {
  const names = record.header.split(",");
  const values = record.row.split(",");
  const short = (name: string) => name.replace(record.table + "_", "");

  const meaning = (name: string) => {
    const code = short(name);
    if (code in record.columnKey) return record.columnKey[code];
    return code.startsWith("M") && "M" in record.columnKey ? "margin of error" : undefined;
  };
  let kept = 0;
  const margins = names.filter((name, i) => i > 0 && short(name).startsWith("M")).length;
  return (
    <div className="rawt">
      <div className="rawt-bar">
        <p className="rawt-say">One tract's row of the table, column by column</p>
      </div>
      <ol className="rawt-row is-tight" aria-label="The row as a table: each column's code with this tract's value">
        {names.map((name, i) => {
          const code = short(name);

          if (i > 0 && code.startsWith("M")) return null;
          const used = code in record.columnKey;
          return (
            <Cell
              key={i}
              kind={used ? "kept" : "dim"}
              lit={lit}
              n={used ? ++kept : undefined}
              name={i === 0 ? name : code}
              value={values[i] ?? ""}
              note={used ? record.columnKey[code] : meaning(name)}
            />
          );
        })}
        {margins > 0 && (
          <li className="rawt-gap" title="One margin-of-error column for each estimate">
            <b>+ {fmt(margins)}</b>
            <span>margin-of-error columns, one per estimate</span>
          </li>
        )}
      </ol>
      <ul className="rawt-key">
        <li>
          <i className="rawt-sw is-kept" /> a column the rent-burden share uses
        </li>
        <li>E = an estimate. Each one has a margin-of-error column (M) with the same number.</li>
      </ul>
    </div>
  );
}

export function surveyMath(record: SurveyRecord): KeptField[] {
  const m = record.math;
  const parts = Object.values(m.burdenedParts);
  return [
    {
      key: "Households in the calculation",
      value: `${fmt(m.renterHouseholds)} − ${fmt(m.notComputable)} = ${fmt(m.computable)}`,
      meaning:
        "All renter households, minus those whose rent couldn't be compared with income.",
    },
    {
      key: "Paying 30% or more",
      value: `${parts.map((n) => fmt(n)).join(" + ")} = ${fmt(m.burdened30plus)}`,
      meaning: "The four columns from 30% up, added together.",
    },
    {
      key: "Share paying 30% or more",
      value: `${fmt(m.burdened30plus)} ÷ ${fmt(m.computable)} = ${m.share30plus.toFixed(1)}%`,
      meaning: "Households at 30% or more, out of households in the calculation.",
    },
    {
      key: "Share paying 50% or more",
      value: `${fmt(m.severe50plus)} ÷ ${fmt(m.computable)} = ${m.share50plus.toFixed(1)}%`,
      meaning: "The same households, counted at the higher threshold.",
    },
  ];
}

export function RawMap({
  record,
  lit,
  feature,
}: {
  record: MapRecord;
  lit: boolean;
  feature: GeoFeature | null;
}) {
  const outline = useMemo(() => {
    if (!feature || !isGeometry(feature.geometry)) return null;
    const bounds = geometryBounds([feature.geometry]);
    if (!bounds) return null;
    return geometryPath(feature.geometry, fitBounds(bounds, 220, 130, 8));
  }, [feature]);
  return (
    <div className="rawt">
      <div className="rawt-bar">
        <p className="rawt-say">One tract's record in the map file, field by field</p>
      </div>
      <div className="raw-map">
        <ol className="rawt-row is-tight" aria-label="The record as a table: each field's name with its value">
          {Object.entries(record.record).map(([key, value]) => {
            const kept = key === "GEOID" || key === "NAME";
            return (
              <Cell
                key={key}
                kind={kept ? "kept" : "dim"}
                lit={lit}
                n={kept ? (key === "GEOID" ? 1 : 2) : undefined}
                name={key}
                value={value}
              />
            );
          })}
        </ol>
        {outline && (
          <svg
            viewBox="0 0 220 130"
            className="raw-outline"
            role="img"
            aria-label={"Outline of tract " + record.record.NAME + " as stored in the map file"}
          >
            <path d={outline} />
          </svg>
        )}
      </div>
      <Key gaps={false} />
    </div>
  );
}

export function keptFromMap(record: MapRecord): KeptField[] {
  const land = Number(record.record.ALAND);
  return [
    {
      key: "GEOID",
      value: record.record.GEOID,
      meaning: "The tract ID. The survey uses the same one.",
    },
    {
      key: "NAME",
      value: record.record.NAME,
      meaning: record.record.NAMELSAD + ", the name people use.",
    },
    ...(Number.isFinite(land)
      ? [
          {
            key: "ALAND",
            value: `${fmt(land)} m² = ${(land / 1e6).toFixed(2)} km²`,
            meaning: "Land area.",
          },
        ]
      : []),
  ];
}

export function RawRecord({
  source,
  lit,
  feature,
}: {
  source: Source;
  lit: boolean;
  feature: GeoFeature | null;
}) {
  const raw = source.rawRecord;
  if (isDelimited(raw)) return <RawDelimited record={raw} lit={lit} />;
  if (isFixed(raw)) return <RawFixed record={raw} lit={lit} />;
  if (isSurvey(raw)) return <RawSurvey record={raw} lit={lit} />;
  if (isMapRecord(raw)) return <RawMap record={raw} lit={lit} feature={feature} />;
  return null;
}

export function keptFields(source: Source): KeptField[] {
  const raw = source.rawRecord;
  if (isDelimited(raw)) return keptFromDelimited(raw);
  if (isFixed(raw)) return keptFromFixed(raw);
  if (isSurvey(raw)) return surveyMath(raw);
  if (isMapRecord(raw)) return keptFromMap(raw);
  return [];
}

export function rawCaption(source: Source): string {
  const raw = source.rawRecord;
  if (isDelimited(raw)) {
    const empty = raw.columns.filter((c) => c.value === "").length;
    const file = raw.file ?? source.files?.[source.files.length - 1]?.file;
    return (
      (file ? file + " · " : "") +
      `one row · ${fmt(raw.columnCount)} columns, ${fmt(empty)} of them empty for this parcel`
    );
  }
  if (isFixed(raw))
    return `${raw.file} · record ${fmt(raw.recordNumber)} · ${fmt(raw.recordLength)} characters, each field at a fixed position`;
  if (isSurvey(raw))
    return `Table ${raw.table} · ${raw.tableName} · the column names, then this tract's row`;
  if (isMapRecord(raw))
    return `one of ${fmt(raw.floridaTracts)} Florida tracts in the file · the record, plus the outline it stores`;
  return "";
}

export function BlockToTract({ block }: { block: string }) {
  const tract = blockToTract(block);
  return (
    <span className="raw-b2t mono">
      <span className="raw-b2t-keep">{tract}</span>
      <s>{block.slice(tract.length)}</s>
      <span aria-hidden="true"> → </span>
      <span className="sr-only"> becomes </span>
      <b>{tract}</b>
      <span className="raw-b2t-note">
        drop the last {block.length - tract.length === 1 ? "digit" : block.length - tract.length + " digits"}: the
        first {tract.length} are the tract
      </span>
    </span>
  );
}
