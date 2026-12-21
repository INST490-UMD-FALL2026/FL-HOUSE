import { useMemo, useState } from "react";
import { parcelMapModel } from "../lib/parcelMap";
import { fmt } from "../lib/analysis";
import type { Neighborhood } from "../app/queries";
import type { GeoFeature } from "../types";
import { useSize } from "../hooks";
import { MapControls, usePanZoom } from "./usePanZoom";
import "./viz.css";

export function ParcelMap({
  tract,
  neighborhood,
  selected,
  onSelect,
  closeup = false,
  ratio = 0.72,
  label,
}: {
  tract: GeoFeature | null;
  neighborhood: Neighborhood;
  selected: string | null;
  onSelect?: (group: string) => void;
  closeup?: boolean;
  ratio?: number;
  label: string;
}) {
  const [box, { width }] = useSize<HTMLDivElement>();
  const height = Math.max(260, Math.round(width * ratio));
  const [hover, setHover] = useState<{ x: number; y: number; id: string } | null>(null);
  const pan = usePanZoom(width, height, 24, tract + (closeup ? ":close" : ":whole"));
  const names = useMemo(
    () => new Map(neighborhood.groups.map((g) => [g.id, g.name])),
    [neighborhood],
  );
  const drawn = useMemo(
    () =>
      width
        ? parcelMapModel({
            parcels: neighborhood.geo.features,
            tract: tract?.geometry ?? null,
            selected,
            closeup,
            width,
            height,
          })
        : null,
    [neighborhood, tract, selected, closeup, width, height],
  );
  const hovered = hover && drawn?.parcels.find((p) => p.id === hover.id);
  return (
    <div
      ref={box}
      className="pmap"
      style={{ minHeight: 260 }}
      role="group"
      aria-label="Map of parcels you can zoom and move"
      {...pan.keys}
    >
      {drawn && (
        <svg
          ref={pan.bind}
          width={width}
          height={height}
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label={label}
          className={pan.zoomed ? "is-zoomed" : undefined}
          {...pan.handlers}
          onPointerLeave={() => {
            pan.handlers.onPointerLeave();
            setHover(null);
          }}
        >
          <g transform={pan.transform}>
          {drawn.tract && <path d={drawn.tract} className="pmap-tract" />}
          {drawn.parcels
            .filter((p) => !p.selected)
            .map((p) => (
              <path
                key={p.id}
                d={p.d}
                className="pmap-parcel"
                onClick={onSelect ? () => !pan.dragging() && onSelect(p.group) : undefined}
                onMouseMove={(e) => {
                  if (pan.dragging()) return;
                  const r = e.currentTarget.ownerSVGElement!.getBoundingClientRect();
                  setHover({ x: e.clientX - r.left, y: e.clientY - r.top, id: p.id });
                }}
              />
            ))}
          {drawn.parcels
            .filter((p) => p.selected)
            .map((p) => (
              <path
                key={p.id}
                d={p.d}
                className="pmap-parcel is-selected"
                onMouseMove={(e) => {
                  const r = e.currentTarget.ownerSVGElement!.getBoundingClientRect();
                  setHover({ x: e.clientX - r.left, y: e.clientY - r.top, id: p.id });
                }}
              />
            ))}
          </g>
          <g className="pmap-north" transform={`translate(${width - 22} 16)`} aria-hidden="true">
            <path d="M0 14V0M-4 5L0 0L4 5" />
            <text y={27} textAnchor="middle">
              N
            </text>
          </g>
        </svg>
      )}
      <MapControls pan={pan} what="tract" />
      {hovered && hover && (
        <div className="tip" style={{ left: hover.x, top: hover.y }}>
          <b>{names.get(hovered.group) ?? "Name not listed"}</b>
          <span className="mono pre">Parcel {hovered.id}</span>
          <span>
            {hovered.units == null
              ? "No unit count recorded"
              : fmt(hovered.units) + (hovered.units === 1 ? " recorded home" : " recorded homes")}
          </span>
        </div>
      )}
    </div>
  );
}
