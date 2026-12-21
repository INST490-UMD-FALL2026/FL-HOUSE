import { interpolateRgbBasis } from "d3-interpolate";

export const NEUTRALS = ["#e9e9e6", "#d3d3cf", "#b9b9b5", "#9c9c98", "#7d7d7a", "#5e5e5c", "#403f3e", "#222222"];

const SHEET_BLUES = ["#eef4fc", "#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"];

const clamp = (t: number) => Math.min(1, Math.max(0, t));
const neutral = interpolateRgbBasis(NEUTRALS);
const sheetBlue = interpolateRgbBasis(SHEET_BLUES);

export const ramp = (t: number) => neutral(clamp(t));

export const censusSheet = (t: number) => sheetBlue(clamp(t));

export function luminance(color: string) {
  let r = 0;
  let g = 0;
  let b = 0;
  const hex = /^#([0-9a-f]{6})$/i.exec(color);
  const rgb = /^rgb\((\d+),\s*(\d+),\s*(\d+)\)$/.exec(color);
  if (hex) {
    r = parseInt(hex[1].slice(0, 2), 16);
    g = parseInt(hex[1].slice(2, 4), 16);
    b = parseInt(hex[1].slice(4, 6), 16);
  } else if (rgb) {
    r = +rgb[1];
    g = +rgb[2];
    b = +rgb[3];
  }
  const lin = (c: number) => {
    const s = c / 255;
    return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

export const inkOn = (fill: string) => (luminance(fill) > 0.36 ? "#141414" : "#ffffff");
