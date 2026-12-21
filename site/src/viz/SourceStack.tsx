import { memo, useId, useMemo } from "react";
import {
  matrixAttr,
  project,
  sheetMatrix,
  type Camera,
} from "../lib/axo";
import { censusSheet } from "../lib/color";
import {
  SOURCE_COLOR,
  type Connection,
  type SourceId,
  type SourcesContent,
} from "../lib/sources";
import {
  SHEET_H,
  SHEET_W,
  STACK_ORDER,
  onSheet,
  stackCamera,
  stackSheet,
  type StackModel,
  type StackPose,
} from "../lib/stackModel";
import { useSize } from "../hooks";
import "./SourceStack.css";

type Props = {
  content: SourcesContent;
  model: StackModel | null;
  pose: StackPose;

  threads: number[];

  labels?: number;

  chips?: number;
  selected?: SourceId | null;
  onSelect?: (id: SourceId) => void;

  dense?: boolean;

  minHeight?: number;
  title: string;
  description: string;
};

function threadFor(connection: Connection) {
  const levels = [
    STACK_ORDER.indexOf(connection.from),
    STACK_ORDER.indexOf(connection.to),
  ].sort((a, b) => a - b);
  const line: "name" | "parcel" =
    connection.from === "sunbiz" || connection.to === "sunbiz" ? "name" : "parcel";
  return { low: STACK_ORDER[levels[0]], high: STACK_ORDER[levels[0] + 1], line };
}

export function exampleLines(example: string) {
  return example
    .split(/(?=\s[↔→]\s)/)
    .map((part) => part.trim())
    .filter(Boolean);
}

const GIVES: Record<string, string> = {
  tiger: "The tract borders every map is drawn on.",
  acs: "Rent and income from sampled households: each tract's rent burden.",
  county: "Full owner names, sales history and the parcel shapes on our maps.",
  "state-roll": "Each parcel's owner, homes and tract. This is what links the sheets.",
  sunbiz: "Search an owner's name to find the company, its officers and address.",
};

const custodianShort = (custodian: string) => {
  const parts = custodian.split(" · ");
  return parts.length > 1 ? parts[0] + " + " + (parts.length - 1) + " more" : custodian;
};

const SheetArt = memo(function SheetArt({
  id,
  model,
  content,
  clip,
}: {
  id: SourceId;
  model: StackModel;
  content: SourcesContent;
  clip: string;
}) {
  const eg = content.workedExample;
  const rowTop = Math.min(SHEET_H - 12, Math.max(13, model.parcel[1] - 4.5));
  const rules = Array.from({ length: 10 }, (_, i) => 13 + i * 8.6);
  if (id === "tiger" || id === "acs")
    return (
      <g clipPath={`url(#${clip})`}>
        {model.neighbors.map((n) => (
          <path
            key={n.id}
            d={n.d}
            className="stk-neighbor"
            style={
              id === "acs"
                ? { fill: n.value == null ? "var(--stk-none)" : censusSheet(n.value / 100) }
                : undefined
            }
          />
        ))}
        <path
          d={model.tractPath}
          className="stk-tract"
          style={
            id === "acs"
              ? {
                  fill:
                    model.tractValue == null
                      ? "var(--stk-none)"
                      : censusSheet(model.tractValue / 100),
                }
              : undefined
          }
        />
        <text className="stk-print" x={SHEET_W - 5} y={SHEET_H - 5} textAnchor="end">
          {id === "tiger" ? "GEOID " + eg.tractId : "TRACT " + eg.tract}
        </text>
      </g>
    );
  if (id === "county")
    return (
      <g clipPath={`url(#${clip})`}>
        <path d={model.tractPath} className="stk-tract-ghost" />
        {model.parcels.map((p) => (
          <path
            key={p.id}
            d={p.d}
            className={p.followed ? "stk-parcel is-followed" : "stk-parcel"}
          />
        ))}
        <text className="stk-print" x={SHEET_W - 5} y={SHEET_H - 5} textAnchor="end">
          {model.parcels.length ? model.parcels.length + " PARCEL OUTLINES" : "PARCEL OUTLINES"}
        </text>
      </g>
    );

  const roll = id === "state-roll";
  const cells: Array<{ x: number; w: number; text: string }> = roll
    ? [
        { x: Math.max(2, model.parcel[0] - 7), w: 37, text: eg.parcelId },
        { x: Math.max(42, model.name[0] - 9), w: 58, text: eg.recordedName },
      ]
    : [
        { x: Math.max(2, model.name[0] - 46), w: 35, text: eg.companyNumber },
        { x: Math.max(40, model.name[0] - 9), w: 62, text: eg.companyName },
      ];
  return (
    <g clipPath={`url(#${clip})`}>
      <rect className="stk-ledger-head" x={0} y={0} width={SHEET_W} height={9} />
      {rules.map((y) => (
        <line key={y} className="stk-ledger-rule" x1={0} x2={SHEET_W} y1={y} y2={y} />
      ))}
      {[24, 52, 78, 104, 122].map((x) => (
        <line key={x} className="stk-ledger-rule" x1={x} x2={x} y1={9} y2={SHEET_H} />
      ))}
      <rect className="stk-row" x={0} y={rowTop} width={SHEET_W} height={9} />
      {cells.map((cell) => (
        <g key={cell.text}>
          <rect className="stk-cell" x={cell.x} y={rowTop} width={cell.w} height={9} />
          <text className="stk-print stk-cell-text" x={cell.x + 2} y={rowTop + 6.4}>
            {cell.text}
          </text>
        </g>
      ))}
      <text className="stk-print" x={4} y={6.4}>
        {roll ? "PARCEL_ID" : "DOCUMENT NO."}
      </text>
      <text className="stk-print" x={roll ? 44 : 42} y={6.4}>
        {roll ? "OWN_NAME" : "COMPANY NAME"}
      </text>
    </g>
  );
});

export function SourceStack({
  content,
  model,
  pose,
  threads,
  labels = 1,
  chips = 1,
  selected = null,
  onSelect,
  dense = false,
  minHeight = 520,
  title,
  description,
}: Props) {
  const [box, size] = useSize<HTMLDivElement>();
  const uid = useId().replace(/[^a-zA-Z0-9]/g, "");
  const width = size.width;
  const height = Math.max(minHeight, size.height);

  const camera: Camera | null = useMemo(() => {
    if (!width) return null;
    const side = dense
      ? { left: 14, right: Math.min(170, width * 0.46) }
      : width < 640
        ? { left: 168, right: 186 }
        : { left: Math.min(196, width * 0.28), right: Math.min(250, width * 0.35) };
    return stackCamera({ width, height, ...side, top: 18, bottom: 18 });
  }, [width, height, dense]);

  const sources = useMemo(
    () => new Map(content.sources.map((s) => [s.id, s])),
    [content.sources],
  );

  if (!camera || !model)
    return (
      <div ref={box} className="stk" style={{ minHeight }} role="img" aria-label={title}>
        <p className="stk-wait">Drawing the five sources…</p>
      </div>
    );

  const flatPose: StackPose = { ...pose, time: pose.time };
  const points = { parcel: model.parcel, name: model.name } as const;

  const drawn = STACK_ORDER.map((id) => {
    const sheet = stackSheet(id, flatPose);
    return {
      id,
      matrix: matrixAttr(sheetMatrix(camera, sheet)),
      corner: project(camera, onSheet(id, flatPose, [SHEET_W, SHEET_H])),
    };
  });

  const segments = content.connections.map((connection, i) => {
    const t = threadFor(connection);
    const amount = Math.min(1, Math.max(0, threads[i] ?? 0));
    const a = project(camera, onSheet(t.low, flatPose, points[t.line]));
    const b = project(camera, onSheet(t.high, flatPose, points[t.line]));
    return { connection, ...t, amount, a, b };
  });

  const assembled: StackPose = { assemble: 1, compress: 0 };
  const labelX =
    Math.max(
      ...STACK_ORDER.map(
        (id) => project(camera, onSheet(id, assembled, [SHEET_W, SHEET_H]))[0],
      ),
    ) + (dense ? 10 : 18);
  const chipX =
    Math.min(
      ...content.connections.map((c) => {
        const t = threadFor(c);
        return project(camera, onSheet(t.low, assembled, points[t.line]))[0];
      }),
    ) - (dense ? 8 : 16);
  const labelY = new Map(
    STACK_ORDER.map((id) => [
      id,
      project(camera, onSheet(id, assembled, [SHEET_W, SHEET_H]))[1],
    ]),
  );

  const pitch = Math.abs(labelY.get(STACK_ORDER[1])! - labelY.get(STACK_ORDER[0])!);
  const tight = !dense && pitch < 52;
  const roomy = !dense && pitch >= 110;
  const showText = camera.scale >= 1.45;
  const hasSelection = selected != null;

  return (
    <div
      ref={box}
      className={
        "stk" + (dense ? " is-dense" : "") + (tight ? " is-tight" : "") + (onSelect ? " is-pickable" : "")
      }
      style={{
        minHeight,
        ["--stk-label-w" as string]:
          Math.max(120, width - labelX - 4) + "px",
        ["--stk-chip-w" as string]: Math.max(110, chipX - 4) + "px",
      }}
    >
      <svg
        width={width}
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={title}
        className={showText ? "stk-art" : "stk-art no-print-text"}
      >
        <desc>{description}</desc>
        <defs>
          <clipPath id={uid + "clip"}>
            <rect x={0} y={0} width={SHEET_W} height={SHEET_H} />
          </clipPath>
        </defs>
        {drawn.map(({ id, matrix }) => (
          <g
            key={id}
            transform={matrix}
            className={
              "stk-sheet stk-" +
              id +
              (selected === id ? " is-selected" : hasSelection ? " is-dim" : "")
            }
            style={{ ["--src" as string]: SOURCE_COLOR[id] }}
            onClick={onSelect ? () => onSelect(id) : undefined}
          >
            <rect className="stk-shadow" x={3} y={5} width={SHEET_W} height={SHEET_H} />
            <rect className="stk-base" x={0} y={0} width={SHEET_W} height={SHEET_H} />
            <SheetArt id={id} model={model} content={content} clip={uid + "clip"} />
            <rect className="stk-edge" x={0} y={0} width={SHEET_W} height={SHEET_H} />
          </g>
        ))}
        {}
        {drawn.map(({ id, corner }) => (
          <line
            key={id}
            className="stk-leader"
            x1={corner[0] + 3}
            y1={corner[1]}
            x2={labelX - 4}
            y2={labelY.get(id)}
            style={{ opacity: labels }}
          />
        ))}
        {segments.map((s, i) =>
          s.amount > 0 ? (
            <g
              key={s.connection.id}
              className={"stk-thread" + (s.line === "name" ? " is-lead" : "")}
            >
              <line
                className="stk-thread-halo"
                x1={s.a[0]}
                y1={s.a[1]}
                x2={s.a[0] + (s.b[0] - s.a[0]) * s.amount}
                y2={s.a[1] + (s.b[1] - s.a[1]) * s.amount}
              />
              <line
                className="stk-thread-line"
                x1={s.a[0]}
                y1={s.a[1]}
                x2={s.a[0] + (s.b[0] - s.a[0]) * s.amount}
                y2={s.a[1] + (s.b[1] - s.a[1]) * s.amount}
              />
              <circle className="stk-pierce" cx={s.a[0]} cy={s.a[1]} r={3.2} />
              {s.amount >= 1 && (
                <circle className="stk-pierce" cx={s.b[0]} cy={s.b[1]} r={3.2} />
              )}
              <line
                className="stk-chip-leader"
                x1={chipX + 2}
                x2={(s.a[0] + s.b[0]) / 2 - 5}
                y1={(s.a[1] + s.b[1]) / 2}
                y2={(s.a[1] + s.b[1]) / 2}
                style={{ opacity: s.amount >= 1 ? chips : 0 }}
              />
              {dense && (
                <text
                  className="stk-letter"
                  x={(s.a[0] + s.b[0]) / 2 - 9}
                  y={(s.a[1] + s.b[1]) / 2 + 4}
                  textAnchor="end"
                  style={{ opacity: s.amount >= 1 ? chips : 0 }}
                >
                  {String.fromCharCode(97 + i)}
                </text>
              )}
            </g>
          ) : null,
        )}
      </svg>

      {}
      <ol className="stk-sources" style={{ opacity: labels }}>
        {[...drawn].reverse().map(({ id }) => {
          const source = sources.get(id)!;
          return (
            <li
              key={id}
              className={
                "stk-source" +
                (selected === id ? " is-selected" : hasSelection ? " is-dim" : "")
              }
              style={{
                left: labelX,
                top: labelY.get(id),
                ["--src" as string]: SOURCE_COLOR[id],
              }}
            >
              {onSelect && (
                <button
                  type="button"
                  className="stk-pick"
                  aria-pressed={selected === id}
                  onClick={() => onSelect(id)}
                >
                  <span className="sr-only">Show {source.name}</span>
                </button>
              )}
              <span className="label stk-who">
                <i className="dot" style={{ ["--sw" as string]: SOURCE_COLOR[id] }} />
                {custodianShort(source.custodian)}
              </span>
              {onSelect ? (

                <span className="stk-name">{source.name}</span>
              ) : (
                <a
                  className="ext stk-name"
                  href={source.links[0]?.url}
                  target="_blank"
                  rel="noreferrer"
                >
                  {source.name}
                </a>
              )}
              {roomy && !onSelect && GIVES[id] && <span className="stk-gives">{GIVES[id]}</span>}
            </li>
          );
        })}
      </ol>

      {}
      {!dense && (
        <ul className="stk-chips">
          {segments.map((s) => (
            <li
              key={s.connection.id}
              className={"stk-chip" + (s.line === "name" ? " is-lead" : "")}
              style={{
                left: chipX,
                top: (s.a[1] + s.b[1]) / 2,
                opacity: s.amount >= 1 ? chips : 0,
              }}
            >
              <span className="label">{s.connection.id}</span>
              <span className="stk-value pre">
                {exampleLines(s.connection.example).map((line) => (
                  <span key={line}>{line}</span>
                ))}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function ConnectionList({
  content,
  lettered = false,
}: {
  content: SourcesContent;
  lettered?: boolean;
}) {
  const names = new Map(content.sources.map((s) => [s.id, s.name]));
  return (
    <ol className="stk-key">
      {content.connections.map((c, i) => (
        <li key={c.id}>
          {lettered && <b className="stk-key-letter">{String.fromCharCode(97 + i)}</b>}
          <div>
            <p className="label">
              {c.id}
              <span>
                {" "}
                · {names.get(c.from)} → {names.get(c.to)}
              </span>
            </p>
            <p className="stk-value pre">
              {exampleLines(c.example).map((line) => (
                <span key={line}>{line}</span>
              ))}
            </p>
            <p className="small stk-key-explain">{c.explain}</p>
          </div>
        </li>
      ))}
    </ol>
  );
}
