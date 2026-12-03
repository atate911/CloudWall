// The Weather view's chart: the last day and the next on one clock, row by row (which way the
// airport lands, cloud and the flight category, rain, wind and its direction, temperature, the
// altimeter) with the day's notes. Drawn at its box's own pixel size, so lettering stays one size.
import { esc, num, clamp, timeOf, dateOf, minutesOf, POINTS } from "./util.js";
import { skyToday } from "./astro.js";

const F = (c) => (c == null ? null : (c * 9) / 5 + 32);
const BANDS_CEIL = [[100, 500, "LIFR"], [500, 1000, "IFR"], [1000, 3000, "MVFR"], [3000, 12000, "VFR"]];
const short = (t) => timeOf(t, { hour: "numeric" }).replace(" AM", "a").replace(" PM", "p").replace(/^12p$/, "noon");
export const passing = (p) => p.change === "TEMPO" || p.change === "PROB" || !!p.probability;
const ARROW = { west: "← West", east: "East →", north: "↑ North", south: "↓ South" };
const compass = (d) => POINTS[Math.round(d / 22.5) % 16];
const clock = (t) => { const s = timeOf(t); return s === "12:00 AM" ? "midnight" : s === "12:00 PM" ? "noon" : s; };

/** The clock both views share: 24 hours back to the end of the forecast (at most 30 ahead). */
export function span(W, now = Date.now() / 1000) {
  const end = W.taf && W.taf.to ? Math.min(W.taf.to, now + 30 * 3600) : now + 24 * 3600;
  return { t0: now - 24 * 3600, t1: Math.max(end, now + 6 * 3600), now };
}

/** What the clock says at t: the report then (before now), or the forecast period in force. */
export function at(W, t) {
  const now = span(W).now;
  if (t <= now) {
    let r = W.history[0];
    for (const m of W.history) if (m.time <= t) r = m;
    return { kind: "report", rec: r, t: r.time };
  }
  const base = (W.taf ? W.taf.periods : []).filter((p) => !passing(p));
  const p = base.filter((q) => q.from <= t).pop() || base[0];
  return p ? { kind: "forecast", rec: p, t, tempo: (W.taf.periods || []).filter((q) => passing(q) && q.from <= t && t < q.to) } : null;
}

/** Which way the airport landed (or will probably land) at t, or null. */
export function flowAt(W, t) {
  const f = W.flow || {};
  return [...(f.seen || []), ...(f.ahead || [])].find((s) => s.from <= t && t < s.to + 1) || null;
}

// rain's strength from the words: 0 none, .35 mist or fog, .7 light, 1, 1.4 heavy
export const wet = (wx) => {
  const w = (wx || "").toLowerCase();
  if (!/rain|drizzle|shower|snow|sleet|hail|pellets/.test(w)) return /mist|fog|haze|smoke/.test(w) ? 0.35 : 0;
  return /heavy/.test(w) ? 1.4 : /light/.test(w) ? 0.7 : 1;
};

// night between t0 and t1, from the sun at the house
export function nights(home, t0, t1) {
  const out = [];
  for (let d = -1; d <= 2; d++) {
    const k = skyToday(home.lat, home.lon, (t0 + (d + 1) * 86400) * 1000), n = skyToday(home.lat, home.lon, (t0 + (d + 2) * 86400) * 1000);
    if (k.dusk && n.dawn) out.push([k.dusk / 1000, n.dawn / 1000]);
  }
  return out.filter(([a, b]) => b > t0 && a < t1);
}

const pathOf = (pts) => pts.filter((p) => p[1] != null).map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join("");
const stepsOf = (pts, end) => pts.length ? pts.map((p, i) => (i ? `H${p[0].toFixed(1)}V${p[1].toFixed(1)}` : `M${p[0].toFixed(1)},${p[1].toFixed(1)}`)).join("") + `H${end.toFixed(1)}` : "";

/** The 48 hours, filling box. Returns what the cursor needs. */
export function drawDays(box, W, home) {
  const width = box.clientWidth, height = Math.max(340, box.clientHeight);
  const { t0, t1, now } = span(W);
  const LW = width < 560 ? 86 : 118, TW = 30, PR = 40, axH = 30, gap = 9;
  const px0 = LW + TW, px1 = width - PR, x = (t) => px0 + ((clamp(t, t0, t1) - t0) / (t1 - t0)) * (px1 - px0);
  const rows = [["flow", 0, 18], ["turns", 0, 6], ["sky", 1.3], ["notes", 0, 13], ["rain", 0, 20], ["wind", 0.85], ["dir", 0.8], ["temp", 1], ["press", 0.7]];
  const fixed = rows.reduce((a, r) => a + (r[2] || 0) + gap, 0), share = rows.reduce((a, r) => a + r[1], 0);
  const unit = Math.max(30, (height - axH - fixed - 16) / share), top = {}, hgt = {};
  let y = axH;
  for (const [k, f, h] of rows) { top[k] = y; hgt[k] = h || Math.round(f * unit); y += hgt[k] + gap; }
  const H = y + 10;
  const hist = W.history.filter((m, i) => m.time >= t0 || (W.history[i + 1] && W.history[i + 1].time > t0));
  const base = (W.taf ? W.taf.periods : []).filter((p) => !passing(p) && p.to > now);
  const tempo = (W.taf ? W.taf.periods : []).filter((p) => passing(p) && p.to > now);
  const ends = (list, i, end) => (i < list.length - 1 ? list[i + 1].time : end);
  let s = "", under = "";

  for (const [a, b] of nights(home, t0, t1)) under += `<rect class="wd-night" x="${x(a)}" y="${axH}" width="${Math.max(0, x(b) - x(a))}" height="${H - axH - 14}"/>`;
  const every = px1 - px0 < 560 ? 6 : 3;
  for (let t = Math.ceil(t0 / 3600) * 3600; t <= t1; t += 3600) {
    const hr = Math.round(minutesOf(new Date(t * 1000)) / 60) % 24;
    if (hr === 0) { under += `<line class="wd-midnight" x1="${x(t)}" x2="${x(t)}" y1="2" y2="${H - 14}"/>`; s += `<text class="wd-day" x="${x(t) + 4}" y="11">${esc(dateOf(t, { weekday: "short" }))}</text>`; }
    else if (hr % every === 0) s += `<text class="tick" x="${x(t)}" y="${axH - 8}" text-anchor="middle">${short(t)}</text>`;
  }
  s += `<line class="wd-axis" x1="${px0}" x2="${px1}" y1="${axH - 2}" y2="${axH - 2}"/>`;

  // each row's name, and its value at the cursor (filled by readAt); the thin rows on one line
  const label = (k, title) => `<text class="wd-title" x="0" y="${top[k] + 10}">${title}</text><text class="wd-val" data-v="${k}" x="0" y="${top[k] + 26}"></text><text class="wd-sub" data-s="${k}" x="0" y="${top[k] + 39}"></text>`;
  const line1 = (k, title) => `<text class="wd-title" x="0" y="${top[k] + 13}">${title} <tspan class="wd-val small" data-v="${k}"></tspan></text>`;
  s += line1("flow", "Landing") + label("sky", "Cloud base") + line1("rain", "Rain") + label("wind", "Wind") + label("dir", "From")
    + label("temp", "Temperature") + label("press", "Altimeter");
  for (const k of ["sky", "rain", "wind", "dir", "temp", "press"]) s += `<line class="wd-sep" x1="0" x2="${px1}" y1="${top[k] - gap / 2}" y2="${top[k] - gap / 2}"/>`;

  // which way it landed, as CloudWall saw, then the way the forecast wind points to
  const flows = [...((W.flow || {}).seen || []).map((f) => ({ ...f, fc: false })), ...((W.flow || {}).ahead || []).map((f) => ({ ...f, fc: true }))];
  for (const f of flows) {
    const w = x(f.to) - x(f.from) - 1;
    if (w <= 0) continue;
    s += `<rect class="wd-flow ${f.dir === "east" || f.dir === "south" ? "b" : "a"}${f.fc ? " fc" : ""}" x="${x(f.from) + 0.5}" y="${top.flow}" width="${w}" height="${hgt.flow}" rx="3"><title>${esc(f.fc ? "Probably landing" : "Landing")} ${esc(f.dir)}, ${esc(f.runways)}</title></rect>`;
    if (w > 48) s += `<text class="wd-flowtxt${f.fc ? " fc" : ""}" x="${x(f.from) + 6}" y="${top.flow + 12.5}">${ARROW[f.dir] || esc(f.dir)}</text>`;
  }
  if (!flows.length) s += `<text class="wd-faint" x="${px0 + 4}" y="${top.flow + 12.5}">No landings seen lately</text>`;
  let room = -Infinity;
  flows.forEach((f, i) => {
    const prev = flows[i - 1];
    if (f.from <= t0 + 60 || (prev && prev.dir === f.dir && Math.abs(prev.to - f.from) < 120) || (f.fc && f.from <= now + 60)) return;
    const txt = f.fc ? `about ${clock(f.from)}` : clock(f.from), xx = x(f.from);
    if (xx < room) return;
    room = xx + txt.length * 5.6 + 8;
    s += `<line class="wd-turn${f.fc ? " fc" : ""}" x1="${xx}" x2="${xx}" y1="${top.flow}" y2="${top.turns + hgt.turns + 4}"/><text class="wd-faint halo" x="${xx + 3}" y="${top.turns + hgt.turns + 4}">${esc(txt)}</text>`;
  });

  // the sky: the category along its top, the cloud base (log) over the categories' washes
  const cy0 = top.sky + 16, ch = hgt.sky - 16;
  const runs = [];
  hist.forEach((m, i) => { const to = ends(hist, i, now), c = m.category || "none", l = runs[runs.length - 1];
    if (l && l.c === c && !l.fc) l.to = to; else runs.push({ from: Math.max(m.time, t0), to, c }); });
  base.forEach((p) => runs.push({ from: Math.max(p.from, now), to: p.to, c: p.category || "none", fc: true }));
  for (const r of runs) {
    const w = x(r.to) - x(r.from) - 2;
    if (w > 0) s += `<rect class="cat-fill cat-${esc(r.c)}${r.fc ? " fc" : ""}" x="${x(r.from) + 1}" y="${top.sky}" width="${w}" height="12" rx="3"/>${w > 40 && r.c !== "none" ? `<text class="wd-inbar" x="${x(r.from) + 5}" y="${top.sky + 9.5}">${r.c}</text>` : ""}`;
  }
  const lg = (ft) => Math.log(clamp(ft ?? 12000, 100, 12000)), yc = (ft) => cy0 + 3 + (ch - 6) * (1 - (lg(ft) - lg(100)) / (lg(12000) - lg(100)));
  for (const [a, b, k] of BANDS_CEIL) s += `<rect class="wash-${k}" x="${px0}" y="${yc(b)}" width="${px1 - px0}" height="${yc(a) - yc(b)}"/>`;
  for (const v of ch < 80 ? [1000, 6000] : [500, 1000, 3000, 6000]) s += `<text class="tick" x="${px0 - 5}" y="${yc(v) + 3.5}" text-anchor="end">${v >= 1000 ? `${v / 1000}k` : v}</text>`;
  if (yc(6000) - yc(12000) >= 14) s += `<text class="tick" x="${px0 - 5}" y="${yc(12000) + 7}" text-anchor="end">none</text>`;
  s += `<path class="ln" d="${stepsOf(hist.map((m) => [x(Math.max(m.time, t0)), yc(m.ceiling)]), x(now))}"/><path class="ln fc" d="${stepsOf(base.map((p) => [x(Math.max(p.from, now)), yc(p.ceiling)]), x(t1))}"/>`;
  for (const p of tempo.filter((q) => q.ceiling != null)) s += `<line class="ln fc thin" x1="${x(Math.max(p.from, now))}" x2="${x(p.to)}" y1="${yc(p.ceiling)}" y2="${yc(p.ceiling)}"><title>${esc(p.probability ? `${p.probability}% chance` : "At times")}: ${esc(p.words || "")}</title></line>`;

  // the day's notes, where they happened (one left out where it would run into the last)
  room = -Infinity;
  for (const n of W.notes || []) {
    if (n.time < t0 || n.time > t1) continue;
    const nx = x(n.time);
    if (nx < room) continue;
    room = nx + n.text.length * 5.6 + 10;
    s += `<line class="wd-note${n.forecast ? " fc" : ""}" x1="${nx}" x2="${nx}" y1="${top.sky}" y2="${top.notes + 12}"/><text class="wd-notext" x="${nx + 4}" y="${top.notes + 11}">${esc(n.text)}</text>`;
  }

  // rain: each report's until the next, the forecast's paler, "at times" thinner
  const bar = (a, b, v, cls) => { const h = (hgt.rain - 2) * Math.min(1, v / 1.4); return h > 0 && x(b) > x(a) ? `<rect class="wd-rain${cls}" x="${x(a) + 0.5}" y="${top.rain + hgt.rain - h}" width="${Math.max(1, x(b) - x(a) - 1)}" height="${h}"/>` : ""; };
  hist.forEach((m, i) => { s += bar(Math.max(m.time, t0), ends(hist, i, now), wet(m.weather), wet(m.weather) < 0.5 ? " mist" : ""); });
  base.forEach((p) => { s += bar(Math.max(p.from, now), p.to, wet(p.weather), " fc"); });
  tempo.forEach((p) => { s += bar(Math.max(p.from, now), p.to, wet(p.weather), " fc tempo"); });
  s += `<line class="wd-grid" x1="${px0}" x2="${px1}" y1="${top.rain + hgt.rain}" y2="${top.rain + hgt.rain}"/>`;

  // wind and gusts (kt), the forecast's as steps
  const wv = [...hist.map((m) => Math.max(m.wind.speed || 0, m.wind.gust || 0)), ...base.map((p) => Math.max(p.wind.speed || 0, p.wind.gust || 0))];
  const wmax = Math.ceil(Math.max(15, ...wv) / 10) * 10, yw = (v) => top.wind + 3 + (hgt.wind - 6) * (1 - v / wmax);
  for (const v of [0, wmax / 2, wmax]) s += `<line class="wd-grid" x1="${px0}" x2="${px1}" y1="${yw(v)}" y2="${yw(v)}"/><text class="tick" x="${px0 - 5}" y="${yw(v) + 3.5}" text-anchor="end">${v}</text>`;
  s += `<path class="ln" d="${pathOf(hist.map((m) => [x(Math.max(m.time, t0)), yw(m.wind.speed || 0)]))}"/>`;
  s += hist.filter((m) => m.wind.gust).map((m) => `<circle class="gust" cx="${x(m.time)}" cy="${yw(m.wind.gust)}" r="3"/>`).join("");
  s += `<path class="ln fc" d="${stepsOf(base.map((p) => [x(Math.max(p.from, now)), yw(p.wind.speed || 0)]), x(t1))}"/>`;
  s += base.filter((p) => p.wind.gust).map((p) => `<line class="ln fc thin" x1="${x(Math.max(p.from, now))}" x2="${x(p.to)}" y1="${yw(p.wind.gust)}" y2="${yw(p.wind.gust)}"/><text class="wd-faint halo" x="${x(Math.max(p.from, now)) + 4}" y="${yw(p.wind.gust) - 4}">gusts ${p.wind.gust}</text>`).join("");
  const gusts = hist.filter((m) => m.wind.gust && m.time >= t0);
  if (gusts.length) { const g = gusts.reduce((a, b) => (b.wind.gust > a.wind.gust ? b : a)); s += `<text class="wd-faint halo" x="${x(g.time)}" y="${yw(g.wind.gust) - 6}" text-anchor="middle">gusts ${g.wind.gust}</text>`; }

  // where it comes from: a dot for each report, the forecast's as steps; the runways' headings marked,
  // so a wind straight down one is plain to see
  const yd = (d) => top.dir + 3 + (hgt.dir - 6) * (1 - d / 360);
  for (const [d, l] of hgt.dir < 56 ? [[0, "N"], [180, "S"], [360, "N"]] : [[0, "N"], [90, "E"], [180, "S"], [270, "W"], [360, "N"]]) s += `<line class="wd-grid${d % 180 ? " faint" : ""}" x1="${px0}" x2="${px1}" y1="${yd(d)}" y2="${yd(d)}"/><text class="tick" x="${px0 - 5}" y="${yd(d) + 3.5}" text-anchor="end">${l}</text>`;
  const used = new Set(flows.map((f) => f.runways.replace(/ /g, "")));
  const ways = [...(W.runway_winds || [])].sort((a, b) => used.has(b.names.join("/")) - used.has(a.names.join("/")));
  const said = [];
  for (const r of ways) {
    s += `<line class="wd-rwy" x1="${px0}" x2="${px1}" y1="${yd(r.heading)}" y2="${yd(r.heading)}"/>`;
    if (said.every((v) => Math.abs(v - yd(r.heading)) >= 11)) { said.push(yd(r.heading)); s += `<text class="wd-rwyt" x="${px1 + 4}" y="${yd(r.heading) + 3.5}">${esc(r.runway)}</text>`; }
  }
  s += hist.filter((m) => m.time >= t0 && m.wind.dir != null && m.wind.speed && !m.wind.variable).map((m) => `<circle class="wd-dir" cx="${x(m.time)}" cy="${yd(m.wind.dir)}" r="2.6"><title>${esc(timeOf(m.time))}: ${m.wind.dir}°</title></circle>`).join("");
  s += base.filter((p) => p.wind.dir != null && p.wind.speed).map((p) => `<line class="ln fc" x1="${x(Math.max(p.from, now))}" x2="${x(p.to)}" y1="${yd(p.wind.dir)}" y2="${yd(p.wind.dir)}"/>`).join("");

  // temperature and dew point (°F), the gap between them shaded, blue where it's 3°F or less (mist, fog);
  // after now, the model's temperatures
  const model = ((W.temps || {}).temps || []).filter((p) => p.time >= now - 1800 && p.time <= t1);
  const tv = [...hist.flatMap((m) => [F(m.temp_c), F(m.dew_c)]), ...model.map((p) => F(p.temp_c))].filter((v) => v != null);
  if (tv.length) {
    const lo = Math.floor(Math.min(...tv) - 2), hi = Math.ceil(Math.max(...tv) + 2), yt = (v) => top.temp + 3 + (hgt.temp - 6) * (1 - (v - lo) / Math.max(1, hi - lo));
    const marks = [...new Set([Math.ceil(lo / 5) * 5, Math.floor(hi / 5) * 5])];
    for (const v of marks) s += `<line class="wd-grid" x1="${px0}" x2="${px1}" y1="${yt(v)}" y2="${yt(v)}"/><text class="tick" x="${px0 - 5}" y="${yt(v) + 3.5}" text-anchor="end">${v}°</text>`;
    const both = hist.filter((m) => m.temp_c != null && m.dew_c != null);
    const band = (pts, cls) => (pts.length > 1 ? `<path class="${cls}" d="M${pts.map((m) => `${x(Math.max(m.time, t0)).toFixed(1)},${yt(F(m.temp_c)).toFixed(1)}`).join(" L")} L${pts.slice().reverse().map((m) => `${x(Math.max(m.time, t0)).toFixed(1)},${yt(F(m.dew_c)).toFixed(1)}`).join(" L")}Z"/>` : "");
    s += band(both, "wd-spread");
    let run = [];
    for (const m of both) { if (m.temp_c - m.dew_c <= 1.7) run.push(m); else { s += band(run, "wd-spread close"); run = []; } }
    s += band(run, "wd-spread close");
    s += `<path class="ln" d="${pathOf(hist.map((m) => [x(Math.max(m.time, t0)), m.temp_c == null ? null : yt(F(m.temp_c))]))}"/>`;
    s += `<path class="ln dew" d="${pathOf(hist.map((m) => [x(Math.max(m.time, t0)), m.dew_c == null ? null : yt(F(m.dew_c))]))}"/>`;
    const firstDew = hist.find((m) => m.dew_c != null && m.time >= t0);
    if (firstDew) s += `<text class="wd-faint halo" x="${x(firstDew.time) + 4}" y="${Math.min(top.temp + hgt.temp - 2, yt(F(firstDew.dew_c)) + 12)}">dew point</text>`;
    if (model.length) s += `<path class="ln fc" d="${pathOf(model.map((p) => [x(p.time), yt(F(p.temp_c))]))}"><title>The GFS model's temperatures</title></path>`;
    else {
      const left = px1 - x(now) - 8, say = left >= 230 ? "The airport's forecast gives no temperatures" : left >= 125 ? "No forecast temperatures" : "";
      if (say) s += `<text class="wd-faint" x="${x(now) + 8}" y="${top.temp + hgt.temp / 2 + 4}">${say}</text>`;
    }
  }

  // the altimeter, and which way it's going
  const pv = hist.map((m) => m.altimeter_inhg).filter((v) => v != null);
  if (pv.length) {
    const lo = Math.min(...pv) - 0.03, hi = Math.max(...pv) + 0.03, yp = (v) => top.press + 3 + (hgt.press - 6) * (1 - (v - lo) / (hi - lo));
    for (const v of [...new Set([Math.ceil(lo * 10) / 10, Math.floor(hi * 10) / 10])]) s += `<line class="wd-grid" x1="${px0}" x2="${px1}" y1="${yp(v)}" y2="${yp(v)}"/><text class="tick" x="${px0 - 5}" y="${yp(v) + 3.5}" text-anchor="end">${v.toFixed(1)}</text>`;
    s += `<path class="ln press" d="${pathOf(hist.map((m) => [x(Math.max(m.time, t0)), m.altimeter_inhg == null ? null : yp(m.altimeter_inhg)]))}"/>`;
    if (W.pressure) s += `<text class="wd-faint halo" x="${x(now) + 8}" y="${top.press + hgt.press / 2 + 4}">${esc(W.pressure.words === "steady" ? "Steady" : W.pressure.words[0].toUpperCase() + W.pressure.words.slice(1))}</text>`;
  }

  s += `<line class="wd-now" x1="${x(now)}" x2="${x(now)}" y1="${axH - 6}" y2="${H - 14}"/><text class="wd-nowtag" x="${x(now)}" y="${H - 2}" text-anchor="middle">now</text>`;
  s += `<text class="wd-faint" x="${x(now) - 18}" y="${H - 2}" text-anchor="end">‹ as it was</text><text class="wd-faint" x="${x(now) + 18}" y="${H - 2}">forecast ›</text>`;
  s += `<g class="wd-cursor" visibility="hidden"><line x1="0" x2="0" y1="${axH - 6}" y2="${H - 14}"/></g>`;
  box.innerHTML = `<svg class="wd" width="${width}" height="${H}" viewBox="0 0 ${width} ${H}" role="img" aria-label="${esc("The last day and the next: " + (W.headline || ""))}">${under}${s}</svg>`;
  return { x, px0, px1, t0, t1, now };
}

/** The values at time t, in the rows' labels and in the readout beneath. */
export function readAt(box, readout, W, g, t) {
  const svg = box.querySelector("svg.wd");
  if (!svg) return;
  const c = at(W, t ?? g.now - 1), r = c && c.rec, rep = c && c.kind === "report";
  const set = (k, v, sub = "") => { const a = svg.querySelector(`[data-v="${k}"]`), b = svg.querySelector(`[data-s="${k}"]`); if (a) a.textContent = v; if (b) b.textContent = sub; };
  if (!r) return;
  const w = r.wind || {}, f = flowAt(W, t ?? g.now - 1);
  const vis = r.visibility == null ? "" : r.visibility_plus || r.visibility >= 10 ? `${r.visibility >= 10 ? 10 : Math.round(r.visibility)}+ mi` : `${r.visibility} mi`;
  set("flow", f ? f.dir : "–");
  set("sky", r.ceiling == null ? "None" : `${num(r.ceiling)} ft`, [r.category, vis].filter(Boolean).join(", "));
  set("rain", r.weather || "dry");
  set("wind", !w.speed ? (w.speed === 0 ? "Calm" : "–") : `${w.speed} kt`, w.gust ? `gusts ${w.gust}` : rep ? "" : "forecast");
  set("dir", w.speed && w.dir != null && !w.variable ? `${w.dir}°` : w.speed ? "Variable" : "–", w.speed && w.dir != null && !w.variable ? compass(w.dir) : "");
  const roomy = g.px0 > 130;
  let temp = rep ? r.temp_c : null, sub = rep && r.dew_c != null ? `dew point ${Math.round(F(r.dew_c))}°F${r.humidity != null && roomy ? `, ${r.humidity}%` : ""}` : "";
  if (!rep) {
    const m = ((W.temps || {}).temps || []).reduce((a, p) => (!a || Math.abs(p.time - c.t) < Math.abs(a.time - c.t) ? p : a), null);
    if (m && Math.abs(m.time - c.t) < 5400) { temp = m.temp_c; sub = "the model's"; }
  }
  set("temp", temp == null ? "–" : `${Math.round(F(temp))}°F`, sub);
  set("press", rep && r.altimeter_inhg != null ? r.altimeter_inhg.toFixed(2) : "–", rep && r.altimeter_inhg != null ? "inHg" : "");
  const cur = svg.querySelector(".wd-cursor");
  if (t == null) cur.setAttribute("visibility", "hidden");
  else { const cx = g.x(c.t); cur.setAttribute("visibility", "visible"); cur.firstElementChild.setAttribute("x1", cx); cur.firstElementChild.setAttribute("x2", cx); }
  if (readout) {
    const landing = f ? ` ${rep ? "Landing" : "Probably landing"} ${esc(f.dir)}${f.runways ? `, ${esc(f.runways.replace(/ \/ /g, " and "))}` : ""}.` : "";
    readout.innerHTML = rep
      ? (t == null ? `<b>Latest report, ${esc(timeOf(r.time))}:</b> <span class="raw-inline">${esc(r.raw || "")}</span>`      // its words are the figures above
        : `<b>Report, ${esc(timeOf(r.time))}:</b> ${esc(r.words ? r.words.summary : "")}.${landing} <span class="raw-inline">${esc(r.raw || "")}</span>`)
      : `<b>Forecast for ${esc(dateOf(c.t, { weekday: "short" }))} ${esc(timeOf(c.t))}:</b> ${esc(r.category || "")}, ${esc(r.words || "")}${c.tempo.length ? `; at times ${esc(c.tempo.map((q) => q.words).join("; "))}` : ""}.${landing}`;
  }
}
