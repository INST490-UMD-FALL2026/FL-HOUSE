export type Position = readonly [number, number] | number[];
export type Geometry =
  | { type: "Polygon"; coordinates: Position[][] }
  | { type: "MultiPolygon"; coordinates: Position[][][] };
export type Bounds = [west: number, south: number, east: number, north: number];
export type Fit = {

  point: (lon: number, lat: number) => [number, number];

  invert: (x: number, y: number) => [number, number];

  scale: number;
};

export function isGeometry(value: unknown): value is Geometry {
  const g = value as { type?: unknown; coordinates?: unknown } | null;
  return (
    !!g &&
    (g.type === "Polygon" || g.type === "MultiPolygon") &&
    Array.isArray(g.coordinates)
  );
}

const polygons = (g: Geometry): Position[][][] =>
  g.type === "Polygon" ? [g.coordinates] : g.coordinates;

export function geometryBounds(geometries: Geometry[]): Bounds | null {
  let west = Infinity;
  let south = Infinity;
  let east = -Infinity;
  let north = -Infinity;
  for (const g of geometries)
    for (const polygon of polygons(g))
      for (const [lon, lat] of polygon[0] ?? []) {
        if (lon < west) west = lon;
        if (lon > east) east = lon;
        if (lat < south) south = lat;
        if (lat > north) north = lat;
      }
  return Number.isFinite(west) ? [west, south, east, north] : null;
}

export function fitBounds(
  [west, south, east, north]: Bounds,
  width: number,
  height: number,
  pad = 0,
): Fit {
  const squeeze = Math.cos((((south + north) / 2) * Math.PI) / 180);
  const spanX = Math.max(1e-9, (east - west) * squeeze);
  const spanY = Math.max(1e-9, north - south);
  const scale = Math.min((width - 2 * pad) / spanX, (height - 2 * pad) / spanY);
  const left = (width - spanX * scale) / 2;
  const top = (height - spanY * scale) / 2;
  return {
    scale,
    point: (lon, lat) => [
      left + (lon - west) * squeeze * scale,
      top + (north - lat) * scale,
    ],
    invert: (x, y) => [west + (x - left) / (squeeze * scale), north - (y - top) / scale],
  };
}

export function geometryPath(g: Geometry, fit: Fit, digits = 1) {
  let d = "";
  for (const polygon of polygons(g))
    for (const ring of polygon) {
      ring.forEach(([lon, lat], i) => {
        const [x, y] = fit.point(lon, lat);
        d += (i ? "L" : "M") + x.toFixed(digits) + " " + y.toFixed(digits);
      });
      d += "Z";
    }
  return d;
}

export function geometryCentroid(g: Geometry): [number, number] | null {
  let best: { area: number; point: [number, number] } | null = null;
  for (const polygon of polygons(g)) {
    const ring = polygon[0];
    if (!ring || ring.length < 3) continue;
    let area = 0;
    let cx = 0;
    let cy = 0;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const cross = ring[j][0] * ring[i][1] - ring[i][0] * ring[j][1];
      area += cross;
      cx += (ring[j][0] + ring[i][0]) * cross;
      cy += (ring[j][1] + ring[i][1]) * cross;
    }
    if (!area) continue;
    const point: [number, number] = [cx / (3 * area), cy / (3 * area)];
    if (!best || Math.abs(area) > best.area) best = { area: Math.abs(area), point };
  }
  return best ? best.point : null;
}

function inRing(ring: Position[], lon: number, lat: number) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if (yi > lat !== yj > lat && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi)
      inside = !inside;
  }
  return inside;
}

export function geometryContains(g: Geometry, lon: number, lat: number) {
  return polygons(g).some(
    (polygon) =>
      !!polygon[0] &&
      inRing(polygon[0], lon, lat) &&
      !polygon.slice(1).some((hole) => inRing(hole, lon, lat)),
  );
}

export const boundsOverlap = (a: Bounds, b: Bounds) =>
  a[0] <= b[2] && a[2] >= b[0] && a[1] <= b[3] && a[3] >= b[1];

export function padBounds([w, s, e, n]: Bounds, fraction: number): Bounds {
  const dx = (e - w) * fraction;
  const dy = (n - s) * fraction;
  return [w - dx, s - dy, e + dx, n + dy];
}
