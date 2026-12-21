import { project, type Camera } from "../../lib/axo";

type Box = { x: number; y: number; w: number; d: number; h: number; floors?: number; bays?: number };
type Form = {

  parcels: Array<[number, number, number, number]>;
  boxes: Box[];

  split?: boolean;
};

export const FORMS: Record<string, Form> = {
  "001": { parcels: [[10, 10, 44, 44]], boxes: [{ x: 22, y: 22, w: 20, d: 18, h: 9, floors: 1, bays: 1 }] },
  "002": { parcels: [[10, 10, 44, 44]], boxes: [{ x: 18, y: 26, w: 28, d: 11, h: 6, floors: 1, bays: 1 }] },
  "008": {
    parcels: [[8, 8, 48, 48]],
    boxes: [{ x: 16, y: 20, w: 32, d: 20, h: 14, floors: 2, bays: 4 }],
  },
  "003": {
    parcels: [[4, 4, 56, 56]],
    boxes: [
      { x: 8, y: 10, w: 22, d: 40, h: 24, floors: 4, bays: 6 },
      { x: 34, y: 10, w: 22, d: 40, h: 24, floors: 4, bays: 6 },
    ],
  },
  "004": {
    parcels: [
      [8, 12, 12, 40],
      [20, 12, 12, 40],
      [32, 12, 12, 40],
      [44, 12, 12, 40],
    ],
    boxes: [{ x: 8, y: 18, w: 48, d: 26, h: 16, floors: 2, bays: 4 }],
    split: true,
  },
  "005": {
    parcels: [[6, 6, 52, 52]],
    boxes: [{ x: 16, y: 14, w: 32, d: 34, h: 28, floors: 5, bays: 4 }],
  },

  "006": {
    parcels: [[6, 6, 52, 52]],
    boxes: [
      { x: 12, y: 12, w: 40, d: 14, h: 12, floors: 2, bays: 7 },
      { x: 12, y: 26, w: 14, d: 26, h: 12, floors: 2, bays: 2 },
    ],
  },

  "007": {
    parcels: [[8, 8, 48, 48]],
    boxes: [
      { x: 14, y: 14, w: 18, d: 14, h: 8, floors: 1, bays: 2 },
      { x: 36, y: 34, w: 14, d: 12, h: 6, floors: 1, bays: 1 },
    ],
  },
};

const CAMERA: Camera = { yaw: Math.PI / 4, pitch: (33 * Math.PI) / 180, scale: 1.55, ox: 80, oy: 46 };
const pt = (x: number, y: number, z: number) => project(CAMERA, [x, y, z]).map((n) => n.toFixed(1)).join(",");
const poly = (points: Array<[number, number, number]>) => points.map(([x, y, z]) => pt(x, y, z)).join(" ");

export function HousingForm({ code }: { code: string }) {
  const form = FORMS[code];
  if (!form) return null;
  const boxes = [...form.boxes].sort((a, b) => a.x + a.y - (b.x + b.y));
  return (
    <svg viewBox="0 0 160 130" className="hform" role="img" aria-label="Schematic drawing, not a real building">
      {form.parcels.map(([x, y, w, d], i) => (
        <polygon
          key={i}
          className="hform-parcel"
          points={poly([
            [x, y, 0],
            [x + w, y, 0],
            [x + w, y + d, 0],
            [x, y + d, 0],
          ])}
        />
      ))}
      {boxes.map((b, i) => {
        const x1 = b.x + b.w;
        const y1 = b.y + b.d;
        const floors = b.floors ?? 1;
        const bays = b.bays ?? 1;
        return (
          <g key={i}>
            <polygon
              className="hform-side-a"
              points={poly([
                [x1, b.y, 0],
                [x1, y1, 0],
                [x1, y1, b.h],
                [x1, b.y, b.h],
              ])}
            />
            <polygon
              className="hform-side-b"
              points={poly([
                [b.x, y1, 0],
                [x1, y1, 0],
                [x1, y1, b.h],
                [b.x, y1, b.h],
              ])}
            />
            <polygon
              className="hform-top"
              points={poly([
                [b.x, b.y, b.h],
                [x1, b.y, b.h],
                [x1, y1, b.h],
                [b.x, y1, b.h],
              ])}
            />
            {Array.from({ length: floors - 1 }, (_, f) => {
              const z = ((f + 1) * b.h) / floors;
              return (
                <polyline
                  key={"f" + f}
                  className="hform-line"
                  points={poly([
                    [b.x, y1, z],
                    [x1, y1, z],
                    [x1, b.y, z],
                  ])}
                />
              );
            })}
            {Array.from({ length: bays - 1 }, (_, k) => {
              const x = b.x + ((k + 1) * b.w) / bays;
              return (
                <g key={"b" + k}>
                  <polyline
                    className="hform-line"
                    points={poly([
                      [x, y1, 0],
                      [x, y1, b.h],
                    ])}
                  />
                  {form.split && (
                    <polyline
                      className="hform-line"
                      points={poly([
                        [x, y1, b.h],
                        [x, b.y, b.h],
                      ])}
                    />
                  )}
                </g>
              );
            })}
          </g>
        );
      })}
    </svg>
  );
}
