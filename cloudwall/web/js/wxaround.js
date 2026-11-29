// The Weather tab's "Around and aloft": the airports around and the advisories on a map, their
// reports and forecasts in a table, and the winds and temperatures aloft over the house.
import { esc, num, clamp, POINTS, timeOf } from "./util.js";

const RAD = Math.PI / 180;
const compass = (d) => POINTS[Math.round(d / 22.5) % 16];
const code = (icao) => icao.replace(/^K(?=[A-Z0-9]{3}$)/, "");

let world = null, worldLoading = null;
function loadWorld() {
  worldLoading = worldLoading || fetch("maps/world.json").then((r) => (r.ok ? r.json() : null)).catch(() => null).then((w) => { world = w; return w; });
  return worldLoading;
}

/** A wind barb: the staff points where the wind comes from, its feathers on the left looking downwind (10 kt long, 5 short, 50 a pennant). */
export function barb(x, y, dir, kt, len = 18) {
  if (!kt || kt < 3) return `<circle class="barb" cx="${x}" cy="${y}" r="5.5"/>`;
  if (dir == null) return "";
  const u = [Math.sin(dir * RAD), -Math.cos(dir * RAD)], f = [Math.sin((dir + 90) * RAD), -Math.cos((dir + 90) * RAD)];
  const ex = x + u[0] * len, ey = y + u[1] * len, fl = len * 0.48, pt = (d) => [ex - u[0] * d, ey - u[1] * d];
  let s = `<line class="barb" x1="${x}" y1="${y}" x2="${ex}" y2="${ey}"/>`, k = Math.round(kt / 5) * 5, at = 0;
  while (k >= 50) { const [ax, ay] = pt(at), [bx, by] = pt(at + 5); s += `<path class="barb-p" d="M${ax},${ay} L${ax + f[0] * fl + u[0] * 2},${ay + f[1] * fl + u[1] * 2} L${bx},${by}Z"/>`; at += 7; k -= 50; }
  while (k >= 10) { const [ax, ay] = pt(at); s += `<line class="barb" x1="${ax}" y1="${ay}" x2="${ax + f[0] * fl + u[0] * 4}" y2="${ay + f[1] * fl + u[1] * 4}"/>`; at += 4; k -= 10; }
  if (k >= 5) { if (!at) at = 4; const [ax, ay] = pt(at); s += `<line class="barb" x1="${ax}" y1="${ay}" x2="${ax + f[0] * fl * 0.5 + u[0] * 2}" y2="${ay + f[1] * fl * 0.5 + u[1] * 2}"/>`; }
  return s;
}

const AREA_CLASS = (h) => (h.kind === "sigmet" || h.kind === "cwa" ? "wa-severe" : /icing/i.test(h.title) ? "wa-ice"
  : /IFR/.test(h.title) ? "wa-ifr" : /mountain/i.test(h.title) ? "wa-mtn" : "wa-turb");

/** The map: airports by category with their winds, the advisories' areas, pilot reports. */
export function drawMap(box, W, airport, onDone) {
  const width = box.clientWidth, height = Math.max(200, box.clientHeight);
  const reach = Math.max(40, ...(W.airports || []).map((a) => a.nm)) + 6;
  const sc = (Math.min(width, height) / 2 - 12) / reach, cx = width / 2, cy = height / 2, k = Math.cos(airport.lat * RAD);
  const P = (lat, lon) => [cx + (lon - airport.lon) * k * 60 * sc, cy - (lat - airport.lat) * 60 * sc];
  const line = (pts) => pts.map(([la, lo]) => P(la, lo).map((v) => v.toFixed(1)).join(",")).join(" L");
  let s = `<defs><clipPath id="wa-clip"><rect width="${width}" height="${height}"/></clipPath>
    <pattern id="wa-hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line class="wa-hatchline" x1="0" y1="0" x2="0" y2="7"/></pattern></defs><g clip-path="url(#wa-clip)">`;
  const placed = [];                                  // [x, y, width] of each label drawn, so none lands on another
  const free = (x, y, w) => !placed.some((p) => Math.abs(p[0] - x) < (p[2] + w) / 2 && Math.abs(p[1] - y) < 12);
  for (const r of [25, 50, 100].filter((r) => r < reach)) {
    s += `<circle class="wa-ring" cx="${cx}" cy="${cy}" r="${r * sc}"/><text class="tick halo" x="${cx + 3}" y="${cy - r * sc - 3}">${r} nm</text>`;
    placed.push([cx + 20, cy - r * sc - 6, 40]);
  }
  const dots = (W.airports || []).map((a) => P(a.lat, a.lon)), home = airport.iata || code(airport.icao), hw = home.length * 7.5;
  const spots = [[cx, cy + 22, "middle"], [cx, cy - 14, "middle"], [cx - 11, cy + 4, "end"], [cx + 11, cy + 4, "start"]];
  const mid = ([sx, sy, a]) => [a === "end" ? sx - hw / 2 : a === "start" ? sx + hw / 2 : sx, sy - 4];
  const crowd = (p) => { const [mx, my] = mid(p); return dots.filter(([dx, dy]) => Math.abs(dx - mx) < hw / 2 + 10 && Math.abs(dy - my) < 13).length; };
  const spot = spots.reduce((a, b) => (crowd(b) < crowd(a) ? b : a));
  placed.push([...mid(spot), hw + 4]);
  if (world) for (const key of ["country", "state"]) for (const l of world[key]) {
    const pts = []; for (let i = 0; i < l.length; i += 2) pts.push([l[i], l[i + 1]]);
    if (pts.some(([la, lo]) => Math.abs(la - airport.lat) < reach / 50 && Math.abs(lo - airport.lon) < reach / (50 * k))) s += `<path class="wa-border" d="M${line(pts)}"/>`;
  }
  for (const h of (W.hazards ? W.hazards.items : []).filter((q) => q.poly && q.poly.length > 2)) s += `<path class="wa-area ${AREA_CLASS(h)}" d="M${line(h.poly)}Z"><title>${esc(h.title)} (${esc(h.source)})</title></path>`;
  for (const a of [...(W.airports || [])].sort((p, q) => p.nm - q.nm)) {
    const [x, y] = P(a.lat, a.lon), c = code(a.icao), lx = x + 8 + c.length * 3.4;
    s += `<g class="wa-stn" data-icao="${esc(a.icao)}"><title>${esc(a.name)}: ${esc(a.summary)}. ${esc(a.raw)}</title>${barb(x, y, a.wind && a.wind.dir, a.wind && a.wind.speed, 16)}<circle class="wa-dot cat-fill cat-${esc(a.category || "none")}" cx="${x}" cy="${y}" r="5"/>`;
    if (free(lx, y, c.length * 7 + 4) && !dots.some(([dx, dy]) => (dx !== x || dy !== y) && Math.abs(dx - lx) < c.length * 3.5 + 7 && Math.abs(dy - y) < 9)) { placed.push([lx, y, c.length * 7 + 4]); s += `<text class="wa-code halo" x="${x + 8}" y="${y + 3.5}">${esc(c)}</text>`; }
    s += "</g>";
  }
  s += `<circle class="wa-home" cx="${cx}" cy="${cy}" r="7"/><text class="wa-code home halo" x="${spot[0]}" y="${spot[1]}" text-anchor="${spot[2]}">${esc(home)}</text>`;
  for (const h of (W.hazards ? W.hazards.items : []).filter((q) => q.kind === "pirep")) {
    const [x, y] = P(h.lat, h.lon);
    s += `<g class="wa-pirep${h.urgent ? " urgent" : ""}"><path d="M${x},${y - 6} L${x + 6},${y} L${x},${y + 6} L${x - 6},${y}Z"/><title>${esc(h.title)}: ${esc(h.detail)}</title></g>`;
  }
  s += "</g>";
  box.innerHTML = `<svg class="wa-map" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="The airports around, by flight category, with the advisories">${s}</svg>`;
  if (!world) loadWorld().then((w) => { if (w && box.isConnected && onDone) onDone(); });
}

/** Each airport's forecast as a strip of categories, now to a day ahead. */
function strip(f, now, w = 120) {
  if (!f || !f.length) return `<span class="dim">${w < 100 ? "none" : "no forecast"}</span>`;
  const x = (t) => ((clamp(t, now, now + 86400) - now) / 86400) * w;
  const base = f.filter((p) => !p.change || p.change === "FM" || p.change === "BECMG");
  return `<svg class="wa-strip" width="${w}" height="10" viewBox="0 0 ${w} 10">${base.filter((p) => p.to > now).map((p) =>
    `<rect class="cat-fill cat-${esc(p.category || "none")}" x="${x(Math.max(p.from, now)) + 0.5}" y="1" width="${Math.max(1, x(p.to) - x(Math.max(p.from, now)) - 1)}" height="8" rx="2"/>`).join("")}</svg>`;
}

/** The airports in a table, nearest first, as many as fit; when narrow, by code alone and without the wind (it's on the map). */
export function airportRows(W, rows, narrow = false) {
  const now = Date.now() / 1000;
  const list = (W.airports || []).slice(0, rows);
  const vis = (a) => (a.visibility == null ? "–" : a.visibility_plus || a.visibility >= 10 ? `${a.visibility >= 10 ? 10 : Math.round(a.visibility)}+` : `${a.visibility}`);
  return `<table class="wa-table"><thead><tr><th>Airport</th><th class="r">nm</th><th>Now</th>${narrow ? "" : "<th>Wind, kt</th>"}<th class="r">Vis, mi</th><th class="r">Ceiling</th><th>${narrow ? "Next 24 h" : "Next 24 hours"}</th></tr></thead><tbody>
    ${list.map((a) => `<tr data-icao="${esc(a.icao)}" title="${esc(a.name)}: ${esc(a.raw)}"><td><b class="mono">${esc(code(a.icao))}</b>${narrow ? "" : ` ${esc(a.name)}`}</td><td class="r">${Math.round(a.nm)} ${compass(a.bearing)}</td>
      <td class="cat-tag"><i class="sw cat-${esc(a.category || "none")}"></i>${esc(a.category || "–")}</td>
      ${narrow ? "" : `<td>${a.wind && a.wind.speed ? `${a.wind.dir == null ? "VRB" : String(a.wind.dir).padStart(3, "0") + "°"} ${a.wind.speed}${a.wind.gust ? "G" + a.wind.gust : ""}` : "calm"}</td>`}
      <td class="r">${vis(a)}</td><td class="r">${a.ceiling == null ? "none" : num(a.ceiling)}</td><td>${strip(a.forecast, now, narrow ? 64 : 120)}</td></tr>`).join("")}</tbody></table>`;
}

/** The air over the house, ground to the jet stream, read like a winds-aloft table: each level's
 * height, wind and temperature, at its height; the ground's from the report. */
export function drawAloft(box, A, rep) {
  const width = box.clientWidth, height = Math.max(180, box.clientHeight);
  if (!A || !A.levels || !A.levels.length) { box.innerHTML = `<p class="dim">Waiting for the model's winds aloft.</p>`; return; }
  const TOP = 40000, padT = 24, padB = 8, y = (ft) => padT + (height - padT - padB) * (1 - clamp(ft, 0, TOP) / TOP);
  const xb = 72, xk = width - 34, xt = width - 2;
  const deg = (c) => (c == null ? "–" : `${c > 0 ? "+" : c < 0 ? "−" : ""}${Math.abs(Math.round(c))}`);
  const height_ = (ft) => (ft >= 18000 ? `FL${Math.round(ft / 1000) * 10}` : num(Math.round(ft / 100) * 100));
  let s = `<text class="wd-title" x="0" y="10">Height, ft</text><text class="wd-title" x="${xk}" y="10" text-anchor="end">kt</text><text class="wd-title" x="${xt}" y="10" text-anchor="end">°C</text>`;
  if (A.freezing_ft) s += `<line class="wd-fzl" x1="${xb - 26}" x2="${xk - 26}" y1="${y(A.freezing_ft)}" y2="${y(A.freezing_ft)}"><title>0 °C at ${num(A.freezing_ft)} ft</title></line>`;
  const row = (yy, name, dir, kt, t) => `<text class="tick" x="0" y="${yy + 3.5}">${name}</text>${barb(xb, yy, dir, kt, 18)}<circle class="barb-p" cx="${xb}" cy="${yy}" r="1.6"/>`
    + `<text class="tick" x="${xk}" y="${yy + 3.5}" text-anchor="end">${kt ?? "–"}</text><text class="tick" x="${xt}" y="${yy + 3.5}" text-anchor="end">${deg(t)}</text>`;
  let last = Infinity;                                       // (a level too near the one below is left out)
  if (rep) { last = y(0); s += row(last, "Ground", rep.wind && rep.wind.dir, rep.wind && rep.wind.speed, rep.temp_c); }
  for (const l of A.levels) { const yy = y(l.ft); if (last - yy < 17) continue; last = yy; s += row(yy, height_(l.ft), l.dir, l.kt, l.temp_c); }
  box.innerHTML = `<svg class="wa-aloft" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="Winds and temperatures aloft">${s}</svg>`;
}

export const updated = (A) => (A && A.at ? `the model's, for ${timeOf(A.at)}` : "");
