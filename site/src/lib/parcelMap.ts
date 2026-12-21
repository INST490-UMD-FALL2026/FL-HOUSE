import {
  fitBounds,
  geometryBounds,
  geometryPath,
  isGeometry,
  padBounds,
  type Geometry,
} from "./geo.ts";

type ParcelFeature = {
  geometry: unknown;
  properties: { parcel_id: string; group_id: string; units: number | null };
};

export function parcelMapModel(input: {
  parcels: ParcelFeature[];
  tract: unknown;
  selected: string | null;
  closeup: boolean;
  width: number;
  height: number;
}) {
  const features = input.parcels.filter((f) => isGeometry(f.geometry));
  const mine = features.filter((f) => f.properties.group_id === input.selected);
  const tractShape = isGeometry(input.tract) ? input.tract : null;
  const zoomed = input.closeup && mine.length > 0;
  const focus = zoomed
    ? geometryBounds(mine.map((f) => f.geometry as Geometry))
    : geometryBounds(tractShape ? [tractShape] : features.map((f) => f.geometry as Geometry));
  if (!focus) return null;
  const fit = fitBounds(zoomed ? padBounds(focus, 0.55) : focus, input.width, input.height, 14);
  return {
    zoomed,
    tract: tractShape ? geometryPath(tractShape, fit) : null,
    parcels: features.map((f) => ({
      id: f.properties.parcel_id,
      group: f.properties.group_id,
      units: f.properties.units,
      selected: f.properties.group_id === input.selected,
      d: geometryPath(f.geometry as Geometry, fit, 2),
    })),
  };
}
