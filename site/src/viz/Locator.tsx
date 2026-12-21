import { useMemo } from "react";
import { fitBounds, geometryBounds, geometryPath, isGeometry, type Geometry } from "../lib/geo";
import type { GeoFeature } from "../types";
import "./viz.css";

export function Locator({
  features,
  tract,
  label,
  width = 220,
  height = 150,
}: {
  features: GeoFeature[];
  tract: string;
  label: string;
  width?: number;
  height?: number;
}) {
  const drawn = useMemo(() => {
    const shapes = features.filter((f) => isGeometry(f.geometry));
    const bounds = geometryBounds(shapes.map((f) => f.geometry as Geometry));
    if (!bounds) return null;
    const fit = fitBounds(bounds, width, height, 6);
    const here = shapes.find((f) => f.properties.geoid === tract);
    return {
      paths: shapes.map((f) => ({
        id: f.properties.geoid,
        d: geometryPath(f.geometry as Geometry, fit),
      })),
      at: here ? fit.point(here.properties.cx, here.properties.cy) : null,
    };
  }, [features, tract, width, height]);
  if (!drawn) return null;
  const left = !!drawn.at && drawn.at[0] > width * 0.55;
  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      className="locator"
      role="img"
      aria-label={label}
    >
      {drawn.paths.map((p) => (
        <path key={p.id} d={p.d} className={p.id === tract ? "locator-here" : "locator-tract"} />
      ))}
      {drawn.at && (
        <g>
          <circle cx={drawn.at[0]} cy={drawn.at[1]} r={11} className="locator-ring" />
          <line
            x1={drawn.at[0] + (left ? -11 : 11)}
            y1={drawn.at[1]}
            x2={drawn.at[0] + (left ? -26 : 26)}
            y2={drawn.at[1]}
            className="locator-lead"
          />
        </g>
      )}
      <text x={width / 2} y={height - 2} textAnchor="middle" className="locator-north" aria-hidden="true">
        north is up
      </text>
    </svg>
  );
}
