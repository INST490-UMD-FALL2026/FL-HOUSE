export type Vec3 = readonly [number, number, number];
export type Camera = {

  yaw: number;

  pitch: number;

  scale: number;

  ox: number;
  oy: number;
};

export type Matrix = readonly [number, number, number, number, number, number];

export function project(camera: Camera, [x, y, z]: Vec3): [number, number] {
  const cos = Math.cos(camera.yaw);
  const sin = Math.sin(camera.yaw);
  const gx = x * cos - y * sin;
  const gy = x * sin + y * cos;
  return [
    camera.ox + camera.scale * gx,
    camera.oy + camera.scale * (gy * Math.sin(camera.pitch) - z * Math.cos(camera.pitch)),
  ];
}

export function depth(camera: Camera, [x, y, z]: Vec3) {
  const gy = x * Math.sin(camera.yaw) + y * Math.cos(camera.yaw);
  return gy * Math.cos(camera.pitch) + z * Math.sin(camera.pitch);
}

export function rotate([x, y, z]: Vec3, spin = 0, tilt = 0, roll = 0): Vec3 {
  let px = x;
  let py = y;
  let pz = z;
  if (roll) {
    const c = Math.cos(roll);
    const s = Math.sin(roll);
    [py, pz] = [py * c - pz * s, py * s + pz * c];
  }
  if (tilt) {
    const c = Math.cos(tilt);
    const s = Math.sin(tilt);
    [px, pz] = [px * c + pz * s, -px * s + pz * c];
  }
  if (spin) {
    const c = Math.cos(spin);
    const s = Math.sin(spin);
    [px, py] = [px * c - py * s, px * s + py * c];
  }
  return [px, py, pz];
}

export type Sheet = {

  center: Vec3;

  width: number;
  height: number;
  spin?: number;
  tilt?: number;
  roll?: number;
};

export function sheetPoint(sheet: Sheet, u: number, v: number): Vec3 {
  const local: Vec3 = [u - sheet.width / 2, v - sheet.height / 2, 0];
  const [x, y, z] = rotate(local, sheet.spin, sheet.tilt, sheet.roll);
  return [sheet.center[0] + x, sheet.center[1] + y, sheet.center[2] + z];
}

export function sheetMatrix(camera: Camera, sheet: Sheet): Matrix {
  const origin = project(camera, sheetPoint(sheet, 0, 0));
  const u = project(camera, sheetPoint(sheet, 1, 0));
  const v = project(camera, sheetPoint(sheet, 0, 1));
  return [
    u[0] - origin[0],
    u[1] - origin[1],
    v[0] - origin[0],
    v[1] - origin[1],
    origin[0],
    origin[1],
  ];
}

export const matrixAttr = (m: Matrix) =>
  "matrix(" + m.map((n) => +n.toFixed(4)).join(" ") + ")";

export function sheetCorners(camera: Camera, sheet: Sheet) {
  return (
    [
      [0, 0],
      [sheet.width, 0],
      [sheet.width, sheet.height],
      [0, sheet.height],
    ] as const
  ).map(([u, v]) => project(camera, sheetPoint(sheet, u, v)));
}

export const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
export const clamp01 = (t: number) => Math.min(1, Math.max(0, t));

export const span = (t: number, from: number, to: number) =>
  clamp01((t - from) / (to - from));

export const ease = (t: number) => t * t * (3 - 2 * t);
export const easeOut = (t: number) => 1 - Math.pow(1 - t, 3);

export function mixSheet(a: Sheet, b: Sheet, t: number): Sheet {
  return {
    center: [
      lerp(a.center[0], b.center[0], t),
      lerp(a.center[1], b.center[1], t),
      lerp(a.center[2], b.center[2], t),
    ],
    width: lerp(a.width, b.width, t),
    height: lerp(a.height, b.height, t),
    spin: lerp(a.spin ?? 0, b.spin ?? 0, t),
    tilt: lerp(a.tilt ?? 0, b.tilt ?? 0, t),
    roll: lerp(a.roll ?? 0, b.roll ?? 0, t),
  };
}
