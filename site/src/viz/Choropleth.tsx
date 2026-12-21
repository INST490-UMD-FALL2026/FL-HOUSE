import { useMemo, useState } from "react";
import { fitBounds, geometryBounds, geometryPath, isGeometry, type Geometry } from "../lib/geo";
import { short } from "../lib/analysis";
import type { GeoFeature } from "../types";
import { useSize } from "../hooks";
import { MapControls, usePanZoom } from "./usePanZoom";
import "./viz.css";

export function Choropleth({
  features,
  color,
  selected,
  pins = [],
  onSelect,
  tip,
  label,
  fitKey,
  ratio = 0.62,
  minHeight = 320,
  maxHeight = 640,
}: {
  features: GeoFeature[];

  color: (id: string) => string | null;
  selected: string | null;
  pins?: readonly string[];

  onSelect?: (id: string) => void;

  tip: (id: string) => string[];
  label: string;

  fitKey?: string;
  ratio?: number;
  minHeight?: number;
  maxHeight?: number;
}) {
  const [box, { width }] = useSize<HTMLDivElement>();
  const height = Math.min(maxHeight, Math.max(minHeight, Math.round(width * ratio)));

  const pan = usePanZoom(width, height, 12, fitKey ?? String(features.length));
  const [hover, setHover] = useState<{ x: number; y: number; id: string } | null>(null);

  const drawn = useMemo(() => {
    if (!width) return [];
    const shapes = features.filter((f) => isGeometry(f.geometry));
    const bounds = geometryBounds(shapes.map((f) => f.geometry as Geometry));
    if (!bounds) return [];
    const fit = fitBounds(bounds, width, height, 14);
    return shapes.map((f) => ({
      id: f.properties.geoid,
      d: geometryPath(f.geometry as Geometry, fit, 1),
    }));
  }, [features, width, height]);

  const order = (id: string) => (id === selected ? 2 : pins.includes(id) ? 1 : 0);
  const sorted = useMemo(
    () => [...drawn].sort((a, b) => order(a.id) - order(b.id)),

    [drawn, selected, pins.join(",")],
  );
  const hatch = "hatch-" + label.replace(/[^a-z0-9]/gi, "").slice(0, 24);

  return (
    <div
      ref={box}
      className="choro"
      style={{ minHeight }}
      role="group"
      aria-label="Map you can zoom and move"
      {...pan.keys}
    >
      {width > 0 && (
        <svg
          ref={pan.bind}
          width={width}
          height={height}
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label={label}
          className={pan.view.k > 1 ? "is-zoomed" : undefined}
          {...pan.handlers}
          onPointerLeave={() => {
            pan.handlers.onPointerLeave();
            setHover(null);
          }}
        >
          <defs>
            <pattern id={hatch} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <rect width="6" height="6" fill="#ffffff" />
              <line x1="0" y1="0" x2="0" y2="6" stroke="#9c9c98" strokeWidth="1" />
            </pattern>
          </defs>
          <g transform={pan.transform}>
            {sorted.map((t) => {
              const fill = color(t.id);
              return (
                <g key={t.id}>
                {(t.id === selected || pins.includes(t.id)) && (
                  <path d={t.d} className={"choro-casing" + (t.id === selected ? "" : " is-pin")} />
                )}
                <path
                  d={t.d}
                  fill={fill ?? `url(#${hatch})`}
                  className={
                    "choro-tract" +
                    (t.id === selected ? " is-selected" : "") +
                    (pins.includes(t.id) ? " is-pinned" : "") +
                    (onSelect ? "" : " is-static")
                  }
                  onClick={() => {
                    if (onSelect && !pan.dragging()) onSelect(t.id);
                  }}
                  onPointerMove={(e) => {
                    if (pan.dragging()) {
                      setHover(null);
                      return;
                    }
                    const r = e.currentTarget.ownerSVGElement!.getBoundingClientRect();
                    setHover({ x: e.clientX - r.left, y: e.clientY - r.top, id: t.id });
                  }}
                />
                </g>
              );
            })}
          </g>
          <g className="pmap-north" transform={`translate(${width - 22} 16)`} aria-hidden="true">
            <path d="M0 14V0M-4 5L0 0L4 5" />
            <text y={27} textAnchor="middle">
              N
            </text>
          </g>
        </svg>
      )}
      <MapControls pan={pan} what="county" />
      {hover && (
        <div className="tip" style={{ left: hover.x, top: hover.y }}>
          <b>Tract {short(hover.id)}</b>
          {tip(hover.id).map((line) => (
            <span key={line}>{line}</span>
          ))}
        </div>
      )}
    </div>
  );
}
