import { clamp } from "./util.js";

// stops [t, colour, opacity]; by day the top is deep red, as gold would fade into the pale chart
export const HEAT_RAMP = {
  night: [[0, "#4b3aa8", 0], [0.06, "#5a46c0", 0.2], [0.25, "#7a3cb0", 0.5], [0.5, "#d0407e", 0.86], [0.78, "#f6853a", 0.97], [1, "#ffe7a3", 1]],
  day: [[0, "#9a9cc4", 0.12], [0.18, "#8571c4", 0.24], [0.4, "#8a3fae", 0.5], [0.62, "#c0306a", 0.8], [0.82, "#d9461f", 0.94], [1, "#7c1416", 1]],
};
export const hex3 = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const rampCache = {};
function heatLut(night) {
  const k = night ? "night" : "day";
  if (rampCache[k]) return rampCache[k];
  const stops = HEAT_RAMP[k], lut = new Uint8ClampedArray(256 * 4);
  for (let i = 0; i < 256; i++) {
    const t = i / 255;
    let j = 1;
    while (j < stops.length - 1 && t > stops[j][0]) j++;
    const [t0, c0, a0] = stops[j - 1], [t1, c1, a1] = stops[j], f = clamp((t - t0) / (t1 - t0), 0, 1);
    const A = hex3(c0), B = hex3(c1);
    for (let c = 0; c < 3; c++) lut[i * 4 + c] = A[c] + (B[c] - A[c]) * f;
    lut[i * 4 + 3] = 255 * (a0 + (a1 - a0) * f);
  }
  return (rampCache[k] = lut);
}
export const heatLegend = (night) => `linear-gradient(90deg, ${HEAT_RAMP[night ? "night" : "day"].filter(([, , a]) => a > 0)
  .map(([t, c, a]) => `color-mix(in srgb, ${c} ${Math.round(a * 100)}%, transparent) ${Math.round(t * 100)}%`).join(", ")})`;

// three box blurs: near enough a Gaussian, in time independent of r
function smooth(a, size, r) {
  const tmp = new Float32Array(a.length), w = 2 * r + 1;
  const pass = (src, dst, stride, step) => {
    for (let line = 0; line < size; line++) {
      const base = line * stride;
      let acc = 0;
      for (let i = -r; i <= r; i++) acc += src[base + Math.min(size - 1, Math.max(0, i)) * step];
      const last = base + (size - 1) * step, first = src[base], end = src[last];
      for (let i = 0, o = base; i < size; i++, o += step) {
        dst[o] = acc / w;
        // edge pixels repeat beyond the image
        const inn = i + r + 1 < size ? src[o + (r + 1) * step] : end, out = i - r >= 0 ? src[o - r * step] : first;
        acc += inn - out;
      }
    }
  };
  for (let n = 0; n < 3; n++) { pass(a, tmp, size, 1); pass(tmp, a, 1, size); }
  return a;
}

// Each device pixel counts the flights crossing it (once per flight where its segments meet). Lines stay
// sharp, but each is coloured by the count averaged over lines within `soft` px, weighted by coverage
// (so empty map doesn't thin it and crossings make no bright bead), on a log scale whose top is the
// busiest corridor, not its busiest pixel.
// floor: least opacity a line gets (one flight must still show over a busy map)
export function heatImage(heat, size, k, width, night, soft, floor = 0) {
  const buf = new Float32Array(size * size), mine = new Float32Array(size * size), touched = [];
  const mid = size / 2, unit = heat.unit || 100, hw = width / 2, edge2 = (hw + 0.5) ** 2;
  for (const p of heat.paths) {
    for (let i = 2; i < p.length; i += 2) {
      const x0 = mid + (p[i - 2] / unit) * k, y0 = mid - (p[i - 1] / unit) * k, x1 = mid + (p[i] / unit) * k, y1 = mid - (p[i + 1] / unit) * k;
      const dx = x1 - x0, dy = y1 - y0, L2 = dx * dx + dy * dy || 1e-9, reach = hw + 1;
      const bx0 = Math.max(0, Math.floor(Math.min(x0, x1) - reach)), bx1 = Math.min(size - 1, Math.ceil(Math.max(x0, x1) + reach));
      const by0 = Math.max(0, Math.floor(Math.min(y0, y1) - reach)), by1 = Math.min(size - 1, Math.ceil(Math.max(y0, y1) + reach));
      for (let py = by0; py <= by1; py++) for (let px = bx0; px <= bx1; px++) {
        const cx = px + 0.5, cy = py + 0.5;
        let t = ((cx - x0) * dx + (cy - y0) * dy) / L2;
        t = t < 0 ? 0 : t > 1 ? 1 : t;
        const ex = cx - x0 - dx * t, ey = cy - y0 - dy * t, d2 = ex * ex + ey * ey;
        if (d2 >= edge2) continue;
        const cover = hw + 0.5 - Math.sqrt(d2);
        const j = py * size + px, c = cover > 1 ? 1 : cover;
        if (mine[j] === 0) touched.push(j);
        if (c > mine[j]) mine[j] = c;
      }
    }
    for (const j of touched) { buf[j] += mine[j]; mine[j] = 0; }
    touched.length = 0;
  }
  const cover = new Float32Array(buf.length);
  let flights = 0, max = 0, lit = 0;
  for (let j = 0; j < buf.length; j++) { const b = buf[j]; cover[j] = b > 1 ? 1 : b; if (b > flights) flights = b; }
  const num = smooth(buf.slice(), size, soft), den = smooth(cover.slice(), size, soft);
  const lvl = new Float32Array(buf.length);
  for (let j = 0; j < buf.length; j++) if (buf[j] > 0 && den[j] > 1e-4) { lvl[j] = Math.max(1, num[j] / den[j]); if (lvl[j] > max) max = lvl[j]; }
  // busiest corridor: 99.5th percentile of lit pixels, by histogram (sorting is too slow on a Pi)
  const bins = new Uint32Array(1024), lmax = Math.log1p(max) || 1;
  for (let j = 0; j < lvl.length; j++) if (buf[j] > 0.5) { bins[Math.min(1023, (Math.log1p(lvl[j]) / lmax) * 1024 | 0)]++; lit++; }
  let level = lmax, above = lit * 0.005;
  for (let i = 1023; i >= 0 && above > 0; i--) { above -= bins[i]; if (above <= 0) level = ((i + 0.5) / 1024) * lmax; }
  const top = Math.max(Math.log1p(8), level), lut = heatLut(night);
  // by day: log(n) / log(busiest), from one flight
  const dayTop = Math.log(Math.max(8, Math.expm1(level)));
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const img = c.getContext("2d").createImageData(size, size), d = img.data;
  for (let j = 0; j < buf.length; j++) {
    const b = buf[j], v = lvl[j];
    if (b <= 0) continue;
    const t = night ? Math.min(1, Math.log1p(v) / top) ** 1.1 : Math.min(1, Math.log(v) / dayTop);
    const i = Math.max(night ? 1 : 0, Math.round(t * 255)) * 4, o = j * 4;
    d[o] = lut[i]; d[o + 1] = lut[i + 1]; d[o + 2] = lut[i + 2]; d[o + 3] = Math.max(lut[i + 3], floor * 255) * (b > 1 ? 1 : b);
  }
  c.getContext("2d").putImageData(img, 0, 0);
  return { canvas: c, buf: lvl, cover, max, flights };
}


// [ft, colour]
export const HEIGHT_STOPS = [[0, "#f08c2e"], [2000, "#e2456e"], [5000, "#b13fb0"], [10000, "#6a5cd8"], [20000, "#2f8fd8"], [35000, "#3fc1c0"]];
const HEIGHT_RGB = HEIGHT_STOPS.map(([, c]) => hex3(c));
export function heightColour(ft) {
  const s = HEIGHT_STOPS;
  if (ft <= s[0][0]) return s[0][1];
  for (let i = 1; i < s.length; i++) if (ft <= s[i][0]) {
    const A = HEIGHT_RGB[i - 1], B = HEIGHT_RGB[i], f = (ft - s[i - 1][0]) / (s[i][0] - s[i - 1][0]);
    return `rgb(${A.map((v, j) => Math.round(v + (B[j] - v) * f)).join(",")})`;
  }
  return s.at(-1)[1];
}
// k px per nm, home centred; highest first so the approaches lie on top
export function heightImage(heat, size, k, width) {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d"), mid = size / 2, unit = heat.unit || 100, segs = [];
  heat.paths.forEach((p, n) => {
    const alts = (heat.alts || [])[n];
    if (!alts) return;
    for (let i = 2; i < p.length; i += 2) {
      const a0 = alts[i / 2 - 1], a1 = alts[i / 2];
      if (a0 == null || a1 == null) continue;
      segs.push([mid + (p[i - 2] / unit) * k, mid - (p[i - 1] / unit) * k, mid + (p[i] / unit) * k, mid - (p[i + 1] / unit) * k, ((a0 + a1) / 2) * 100]);
    }
  });
  segs.sort((a, b) => b[4] - a[4]);
  g.lineWidth = width; g.lineCap = "round"; g.globalAlpha = 0.75;
  for (const [x0, y0, x1, y1, ft] of segs) { g.strokeStyle = heightColour(ft); g.beginPath(); g.moveTo(x0, y0); g.lineTo(x1, y1); g.stroke(); }
  return { canvas: c };
}
