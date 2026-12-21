import {
  boundsOverlap,
  fitBounds,
  geometryBounds,
  geometryCentroid,
  geometryPath,
  isGeometry,
  padBounds,
  type Bounds,
  type Geometry,
} from "./geo.ts";
import { project, sheetPoint, type Camera, type Sheet, type Vec3 } from "./axo.ts";
import type { SourceId } from "./sources.ts";

export const SHEET_W = 140;
export const SHEET_H = 100;

export const STACK_ORDER: SourceId[] = ["tiger", "acs", "county", "state-roll", "sunbiz"];
export const GAP_OPEN = 70;
export const GAP_CLOSED = 9;
export const STACK_CAMERA = { yaw: (-60 * Math.PI) / 180, pitch: (30 * Math.PI) / 180 };

type Feature = { geometry: unknown; properties: Record<string, unknown> };

export type StackModel = {

  tractPath: string;

  tractValue: number | null;

  neighbors: Array<{ id: string; d: string; value: number | null }>;

  parcels: Array<{ id: string; d: string; followed: boolean }>;

  parcel: [number, number];

  name: [number, number];
};

export function buildStackModel(input: {
  tractId: string;
  parcelId: string;
  tracts: Feature[];
  values: Map<string, number | null>;
  parcels: Feature[] | null;
}): StackModel | null {
  const tract = input.tracts.find((f) => f.properties.geoid === input.tractId);
  if (!tract || !isGeometry(tract.geometry)) return null;
  const bounds = geometryBounds([tract.geometry]);
  if (!bounds) return null;
  const fit = fitBounds(bounds, SHEET_W, SHEET_H, 9);
  const [west, north] = fit.invert(0, 0);
  const [east, south] = fit.invert(SHEET_W, SHEET_H);
  const extent: Bounds = padBounds([west, south, east, north], 0.02);
  const neighbors = input.tracts
    .filter((f) => f.properties.geoid !== input.tractId && isGeometry(f.geometry))
    .filter((f) => {
      const b = geometryBounds([f.geometry as Geometry]);
      return !!b && boundsOverlap(b, extent);
    })
    .map((f) => ({
      id: String(f.properties.geoid),
      d: geometryPath(f.geometry as Geometry, fit),
      value: input.values.get(String(f.properties.geoid)) ?? null,
    }));
  const parcels = (input.parcels ?? [])
    .filter((f) => isGeometry(f.geometry))
    .map((f) => ({
      id: String(f.properties.parcel_id),
      d: geometryPath(f.geometry as Geometry, fit, 2),
      followed: f.properties.parcel_id === input.parcelId,
    }));
  const followed = (input.parcels ?? []).find(
    (f) => f.properties.parcel_id === input.parcelId && isGeometry(f.geometry),
  );
  const at =
    (followed && geometryCentroid(followed.geometry as Geometry)) ||
    geometryCentroid(tract.geometry);
  if (!at) return null;
  const parcel = fit.point(at[0], at[1]);

  const name: [number, number] = [
    Math.min(96, Math.max(parcel[0] + 46, SHEET_W * 0.44)),
    parcel[1],
  ];
  return {
    tractPath: geometryPath(tract.geometry, fit),
    tractValue: input.values.get(input.tractId) ?? null,
    neighbors,
    parcels,
    parcel,
    name,
  };
}

export type StackPose = {

  assemble: number;

  compress: number;

  time?: number;
};

const SCATTER: Record<SourceId, { dx: number; dy: number; dz: number; spin: number; tilt: number; roll: number }> = {
  sunbiz: { dx: 30, dy: -22, dz: 16, spin: 0.5, tilt: -0.04, roll: 0.03 },
  "state-roll": { dx: -42, dy: 16, dz: 8, spin: -0.34, tilt: 0.03, roll: -0.05 },
  county: { dx: 38, dy: 22, dz: 0, spin: 0.2, tilt: 0.03, roll: 0.05 },
  acs: { dx: -40, dy: -10, dz: -8, spin: -0.46, tilt: -0.05, roll: 0.02 },
  tiger: { dx: 28, dy: 26, dz: -16, spin: 0.56, tilt: 0.04, roll: -0.04 },
};

export function stackSheet(id: SourceId, pose: StackPose): Sheet {
  const level = STACK_ORDER.indexOf(id);
  const gap = GAP_OPEN + (GAP_CLOSED - GAP_OPEN) * pose.compress;
  const loose = 1 - pose.assemble;
  const s = SCATTER[id];
  const t = pose.time ?? 0;
  const drift = loose * (t ? 1 : 0);
  return {
    center: [
      s.dx * loose + drift * 2.2 * Math.sin(t * 0.5 + level * 1.7),
      s.dy * loose + drift * 1.8 * Math.cos(t * 0.43 + level * 2.3),

      level * gap +
        ((GAP_OPEN - gap) * (STACK_ORDER.length - 1)) / 2 +
        s.dz * loose +
        drift * 2.6 * Math.sin(t * 0.61 + level),
    ],
    width: SHEET_W,
    height: SHEET_H,
    spin: s.spin * loose + drift * 0.02 * Math.sin(t * 0.37 + level * 0.9),
    tilt: s.tilt * loose,
    roll: s.roll * loose,
  };
}

export function stackCamera(box: {
  width: number;
  height: number;
  left: number;
  right: number;
  top?: number;
  bottom?: number;
}): Camera {
  const unit: Camera = { ...STACK_CAMERA, scale: 1, ox: 0, oy: 0 };
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (const id of STACK_ORDER) {
    const sheet = stackSheet(id, { assemble: 1, compress: 0 });
    for (const [u, v] of [
      [0, 0],
      [SHEET_W, 0],
      [SHEET_W, SHEET_H],
      [0, SHEET_H],
    ]) {
      const [x, y] = project(unit, sheetPoint(sheet, u, v));
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }
  }
  const top = box.top ?? 0;
  const bottom = box.bottom ?? 0;
  const roomX = Math.max(40, box.width - box.left - box.right);
  const roomY = Math.max(40, box.height - top - bottom);
  const scale = Math.min(roomX / (maxX - minX), roomY / (maxY - minY));
  return {
    ...STACK_CAMERA,
    scale,
    ox: box.left + (roomX - (maxX - minX) * scale) / 2 - minX * scale,
    oy: top + (roomY - (maxY - minY) * scale) / 2 - minY * scale,
  };
}

export const onSheet = (id: SourceId, pose: StackPose, [u, v]: [number, number]): Vec3 =>
  sheetPoint(stackSheet(id, pose), u, v);
