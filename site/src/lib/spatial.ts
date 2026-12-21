export function parseBbox(
  raw: string | null | undefined,
): [number, number, number, number] | null {
  if (!raw || raw.length > 120) return null;
  const n = raw.split(",").map((v) => (v.trim() === "" ? NaN : Number(v)));
  if (n.length !== 4 || !n.every(Number.isFinite)) return null;
  const [west, south, east, north] = n;
  return west >= -180 &&
    west < east &&
    east <= 180 &&
    south >= -90 &&
    south < north &&
    north <= 90
    ? (n as [number, number, number, number])
    : null;
}

export function featureBounds(
  features: readonly { geometry: unknown }[],
): [number, number, number, number] | null {
  let west = Infinity,
    south = Infinity,
    east = -Infinity,
    north = -Infinity;
  function walk(value: unknown) {
    if (!Array.isArray(value)) return;
    if (
      value.length >= 2 &&
      typeof value[0] === "number" &&
      typeof value[1] === "number" &&
      Number.isFinite(value[0]) &&
      Number.isFinite(value[1])
    ) {
      west = Math.min(west, value[0]);
      east = Math.max(east, value[0]);
      south = Math.min(south, value[1]);
      north = Math.max(north, value[1]);
    } else for (const child of value) walk(child);
  }
  for (const feature of features)
    if (
      feature.geometry &&
      typeof feature.geometry === "object" &&
      "coordinates" in feature.geometry
    )
      walk(feature.geometry.coordinates);
  return parseBbox([west, south, east, north].join(","));
}
