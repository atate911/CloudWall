// The Weather tab's charts on one clock, the last day and the next: the 48 hours (category, the
// day's notes, temperature, wind, ceiling, visibility, altimeter), and the sky over the airport
// through them. Drawn at their box's own pixel size, so lettering stays one size.
import { esc, num, clamp, timeOf, dateOf, minutesOf } from "./util.js";
import { skyToday } from "./astro.js";

const F = (c) => (c == null ? null : (c * 9) / 5 + 32);
const BANDS_CEIL = [[100, 500, "LIFR"], [500, 1000, "IFR"], [1000, 3000, "MVFR"], [3000, 12000, "VFR"]];
const BANDS_VIS = [[0, 1, "LIFR"], [1, 3, "IFR"], [3, 5, "MVFR"], [5, 10, "VFR"]];
const short = (t) => timeOf(t, { hour: "numeric" }).replace(" AM", "a").replace(" PM", "p").replace(/^12p$/, "noon");
const passing = (p) => p.change === "TEMPO" || p.change === "PROB" || !!p.probability;

/** The clock both charts share: 24 hours back to the end of the forecast (at most 24 ahead). */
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

// night and twilight between t0 and t1, from the sun at the house
function nights(home, t0, t1) {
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
  const width = box.clientWidth, height = Math.max(300, box.clientHeight);
  const { t0, t1, now } = span(W);
  // the rows' names in a column at the left; on a phone, each above its row instead
  const LW = width < 380 ? 0 : width < 600 ? 98 : 138, TW = LW && LW < 138 ? 36 : 40, PR = 12, axH = 34, gap = LW ? 6 : 17;
  const px0 = LW + TW, px1 = width - PR, x = (t) => px0 + ((clamp(t, t0, t1) - t0) / (t1 - t0)) * (px1 - px0);
  const rows = [["cat", 0, 24], ["notes", 0, 20], ["temp", 1.25], ["wind", 1], ["ceil", 1.1], ["vis", 0.8], ["press", 0.8]];
  const fixed = rows.reduce((a, r) => a + (r[2] || 0) + gap, 0), share = rows.reduce((a, r) => a + r[1], 0);
  const unit = Math.max(30, (height - axH - fixed - 18) / share), top = {}, hgt = {};
  let y = axH;
  for (const [k, f, h] of rows) { top[k] = y; hgt[k] = h || Math.round(f * unit); y += hgt[k] + gap; }
  const H = y + 16;
  const hist = W.history.filter((m, i) => m.time >= t0 || (W.history[i + 1] && W.history[i + 1].time > t0));
  const base = (W.taf ? W.taf.periods : []).filter((p) => !passing(p) && p.to > now);
  const last = W.history[W.history.length - 1];
  let s = "", under = "";

  for (const [a, b] of nights(home, t0, t1)) under += `<rect class="wd-night" x="${x(a)}" y="${axH}" width="${Math.max(0, x(b) - x(a))}" height="${H - axH - 14}"/>`;
  // the clock: days at midnight, hours every three (six when narrow)
  const every = px1 - px0 < 560 ? 6 : 3;
  for (let t = Math.ceil(t0 / 3600) * 3600; t <= t1; t += 3600) {
    const hr = Math.round(minutesOf(new Date(t * 1000)) / 60) % 24;
    if (hr === 0) { under += `<line class="wd-midnight" x1="${x(t)}" x2="${x(t)}" y1="2" y2="${H - 14}"/>`; s += `<text class="wd-day" x="${x(t) + 4}" y="11">${esc(dateOf(t, { weekday: "short" }))}</text>`; }
    else if (hr % every === 0) s += `<text class="tick" x="${x(t)}" y="${axH - 8}" text-anchor="middle">${short(t)}</text>`;
  }
  s += `<line class="wd-axis" x1="${px0}" x2="${px1}" y1="${axH - 2}" y2="${axH - 2}"/>`;

  // rows' names, and their values at the cursor (filled by the cursor)
  const label = (k, title) => (LW ? `<text class="wd-title" x="0" y="${top[k] + 11}">${title}</text><text class="wd-val" data-v="${k}" x="0" y="${top[k] + 26}"></text><text class="wd-sub" data-s="${k}" x="0" y="${top[k] + 39}"></text>`
    : `<text class="wd-title" x="${px0}" y="${top[k] - 5}">${title} <tspan class="wd-val small" data-v="${k}"></tspan></text>`);
  s += (LW ? label("cat", LW < 138 ? "Category" : "Flight category") : "") + label("temp", "Temperature") + label("wind", "Wind") + label("ceil", "Ceiling") + label("vis", "Visibility") + label("press", "Altimeter");
  for (const k of ["temp", "wind", "ceil", "vis", "press"]) { const ys = LW ? top[k] - gap / 2 : top[k] - gap + 1; s += `<line class="wd-sep" x1="${LW ? 0 : px0}" x2="${px1}" y1="${ys}" y2="${ys}"/>`; }

  // flight category: runs of one, the forecast paler, "at times" thin beneath
  const runs = [];
  hist.forEach((m, i) => { const to = i < hist.length - 1 ? hist[i + 1].time : now, c = m.category || "none", l = runs[runs.length - 1];
    if (l && l.c === c && !l.fc) l.to = to; else runs.push({ from: Math.max(m.time, t0), to, c }); });
  base.forEach((p) => runs.push({ from: Math.max(p.from, now), to: p.to, c: p.category || "none", fc: true }));
  for (const r of runs) {
    const w = x(r.to) - x(r.from) - 2;
    if (w > 0) s += `<rect class="cat-fill cat-${esc(r.c)}${r.fc ? " fc" : ""}" x="${x(r.from) + 1}" y="${top.cat}" width="${w}" height="16" rx="3"/>${w > 40 && r.c !== "none" ? `<text class="wd-inbar" x="${x(r.from) + 6}" y="${top.cat + 12}">${r.c}</text>` : ""}`;
  }
  (W.taf ? W.taf.periods : []).filter((p) => passing(p) && p.to > now).forEach((p) => {
    s += `<rect class="cat-fill cat-${esc(p.category || "none")} fc" x="${x(Math.max(p.from, now)) + 1}" y="${top.cat + 18}" width="${Math.max(2, x(p.to) - x(Math.max(p.from, now)) - 2)}" height="5" rx="2"><title>${esc(p.probability ? `${p.probability}% chance` : "At times")}: ${esc(p.words || "")}</title></rect>`;
  });

  // the day's notes, where they happened (one left out where it would run into the last)
  let room = -Infinity;
  for (const n of W.notes || []) {
    if (n.time < t0 || n.time > t1) continue;
    const nx = x(n.time), wide = n.text.length * 5.9 + 10;
    if (nx < room) continue;
    s += `<line class="wd-note${n.forecast ? " fc" : ""}" x1="${nx}" x2="${nx}" y1="${top.cat - 2}" y2="${top.notes + 14}"/><text class="wd-notext" x="${nx + 4}" y="${top.notes + 13}">${esc(n.text)}</text>`;
    room = nx + wide;
  }

  const scale = (k, lo, hi, pad = 5) => (v) => top[k] + pad + (hgt[k] - 2 * pad) * (1 - (v - lo) / Math.max(1e-9, hi - lo));
  const ticks = (yf, vals, fmt) => vals.map((v) => `<line class="wd-grid" x1="${px0}" x2="${px1}" y1="${yf(v)}" y2="${yf(v)}"/><text class="tick" x="${px0 - 6}" y="${yf(v) + 3.5}" text-anchor="end">${fmt(v)}</text>`).join("");

  // temperature and dew point (°F): the gap between them shaded, blue where it is 3°F or less (mist, fog)
  const both = hist.filter((m) => m.temp_c != null && m.dew_c != null);
  const tv = hist.flatMap((m) => [F(m.temp_c), F(m.dew_c)]).filter((v) => v != null);
  if (tv.length) {
    const lo = Math.floor(Math.min(...tv) - 2), hi = Math.ceil(Math.max(...tv) + 2), yt = scale("temp", lo, hi);
    s += ticks(yt, [...new Set([Math.ceil(lo / 5) * 5, Math.floor(hi / 5) * 5])], (v) => `${v}°`);
    const band = (pts, cls) => (pts.length > 1 ? `<path class="${cls}" d="M${pts.map((m) => `${x(m.time).toFixed(1)},${yt(F(m.temp_c)).toFixed(1)}`).join(" L")} L${pts.slice().reverse().map((m) => `${x(m.time).toFixed(1)},${yt(F(m.dew_c)).toFixed(1)}`).join(" L")}Z"/>` : "");
    s += band(both, "wd-spread");
    let run = [];
    for (const m of both) { if (m.temp_c - m.dew_c <= 1.7) run.push(m); else { s += band(run, "wd-spread close"); run = []; } }
    s += band(run, "wd-spread close");
    s += `<path class="ln temp" d="${pathOf(hist.map((m) => [x(Math.max(m.time, t0)), m.temp_c == null ? null : yt(F(m.temp_c))]))}"/>`;
    s += `<path class="ln dew" d="${pathOf(hist.map((m) => [x(Math.max(m.time, t0)), m.dew_c == null ? null : yt(F(m.dew_c))]))}"/>`;
    const room = px1 - x(now) - 8, say = room >= 230 ? "The airport's forecast gives no temperatures" : room >= 125 ? "No forecast temperatures" : "";
    if (say) s += `<text class="wd-faint" x="${x(now) + 8}" y="${top.temp + hgt.temp / 2 + 4}">${say}</text>`;
  }

  // wind and gusts (kt), the forecast's as steps
  const wv = [...hist.map((m) => Math.max(m.wind.speed || 0, m.wind.gust || 0)), ...base.map((p) => Math.max(p.wind.speed || 0, p.wind.gust || 0))];
  const wmax = Math.ceil(Math.max(15, ...wv) / 10) * 10, yw = scale("wind", 0, wmax);
  s += ticks(yw, [0, wmax], (v) => v);
  s += `<path class="ln wind" d="${pathOf(hist.map((m) => [x(Math.max(m.time, t0)), yw(m.wind.speed || 0)]))}"/>`;
  const gusts = hist.filter((m) => m.wind.gust && m.time >= t0);
  s += gusts.map((m) => `<circle class="gust" cx="${x(m.time)}" cy="${yw(m.wind.gust)}" r="3.5"/>`).join("");
  if (gusts.length) { const g = gusts.reduce((a, b) => (b.wind.gust > a.wind.gust ? b : a)); s += `<text class="wd-faint" x="${x(g.time)}" y="${yw(g.wind.gust) - 7}" text-anchor="middle">gust ${g.wind.gust}</text>`; }
  s += `<path class="ln wind fc" d="${stepsOf(base.map((p) => [x(Math.max(p.from, now)), yw(p.wind.speed || 0)]), x(t1))}"/>`;
  s += base.filter((p) => p.wind.gust).map((p) => `<line class="ln gustline fc" x1="${x(Math.max(p.from, now))}" x2="${x(p.to)}" y1="${yw(p.wind.gust)}" y2="${yw(p.wind.gust)}"/><text class="wd-faint" x="${x(Math.max(p.from, now)) + 4}" y="${yw(p.wind.gust) - 4}">gusts ${p.wind.gust}</text>`).join("");

  // ceiling (log) and visibility (root) over the category bands, so the limits have room
  const lg = (ft) => Math.log(clamp(ft ?? 12000, 100, 12000)), yc = (ft) => top.ceil + 3 + (hgt.ceil - 6) * (1 - (lg(ft) - lg(100)) / (lg(12000) - lg(100)));
  for (const [a, b, k] of BANDS_CEIL) s += `<rect class="wash-${k}" x="${px0}" y="${yc(b)}" width="${px1 - px0}" height="${yc(a) - yc(b)}"/>`;
  s += [500, 1000, 3000].map((v) => `<text class="tick" x="${px0 - 6}" y="${yc(v) + 3.5}" text-anchor="end">${num(v)}</text>`).join("") + `<text class="tick" x="${px0 - 6}" y="${yc(12000) + 7}" text-anchor="end">none</text>`;
  s += `<path class="ln ceil" d="${stepsOf(hist.map((m) => [x(Math.max(m.time, t0)), yc(m.ceiling)]), x(now))}"/><path class="ln ceil fc" d="${stepsOf(base.map((p) => [x(Math.max(p.from, now)), yc(p.ceiling)]), x(t1))}"/>`;
  const yv = (mi) => top.vis + 3 + (hgt.vis - 6) * (1 - Math.sqrt(clamp(mi ?? 10, 0, 10) / 10));
  for (const [a, b, k] of BANDS_VIS) s += `<rect class="wash-${k}" x="${px0}" y="${yv(b)}" width="${px1 - px0}" height="${yv(a) - yv(b)}"/>`;
  s += [1, 3, 5].map((v) => `<text class="tick" x="${px0 - 6}" y="${yv(v) + 3.5}" text-anchor="end">${v}</text>`).join("") + `<text class="tick" x="${px0 - 6}" y="${yv(10) + 7}" text-anchor="end">10+</text>`;
  s += `<path class="ln vis" d="${stepsOf(hist.map((m) => [x(Math.max(m.time, t0)), yv(m.visibility)]), x(now))}"/><path class="ln vis fc" d="${stepsOf(base.map((p) => [x(Math.max(p.from, now)), yv(p.visibility)]), x(t1))}"/>`;

  // altimeter
  const pv = hist.map((m) => m.altimeter_inhg).filter((v) => v != null);
  if (pv.length) {
    const lo = Math.min(...pv) - 0.03, hi = Math.max(...pv) + 0.03, yp = scale("press", lo, hi);
    s += ticks(yp, [...new Set([Math.ceil(lo * 10) / 10, Math.floor(hi * 10) / 10])], (v) => v.toFixed(1));
    s += `<path class="ln press" d="${pathOf(hist.map((m) => [x(Math.max(m.time, t0)), m.altimeter_inhg == null ? null : yp(m.altimeter_inhg)]))}"/>`;
  }

  // now, and the cursor's line and tag
  s += `<line class="wd-now" x1="${x(now)}" x2="${x(now)}" y1="${axH - 6}" y2="${H - 14}"/><text class="wd-nowtag" x="${x(now)}" y="${H - 3}" text-anchor="middle">now</text>`;
  s += `<text class="wd-faint" x="${x(now) - 18}" y="${H - 3}" text-anchor="end">‹ reported</text><text class="wd-faint" x="${x(now) + 18}" y="${H - 3}">forecast ›</text>`;
  s += `<g class="wd-cursor" visibility="hidden"><line x1="0" x2="0" y1="${axH - 6}" y2="${H - 14}"/></g>`;
  box.innerHTML = `<svg class="wd" width="${width}" height="${H}" viewBox="0 0 ${width} ${H}" role="img" aria-label="${esc("The last 24 hours and the forecast: " + (W.headline || ""))}">${under}${s}</svg>`;
  return { x, px0, px1, t0, t1, now, last };
}

/** The values at time t, in the rows' labels and in the readout beneath. */
export function readAt(box, readout, W, g, t) {
  const svg = box.querySelector("svg.wd");
  if (!svg) return;
  const c = at(W, t ?? g.now), r = c && c.rec, rep = c && c.kind === "report";
  const set = (k, v, sub = "") => { const a = svg.querySelector(`[data-v="${k}"]`), b = svg.querySelector(`[data-s="${k}"]`); if (a) a.textContent = v; if (b) b.textContent = sub; };
  if (!r) return;
  const w = r.wind || {};
  set("cat", r.category || "–", rep ? "" : "forecast");
  set("temp", rep && r.temp_c != null ? `${Math.round(F(r.temp_c))}°F` : "–", rep && r.dew_c != null ? `dew point ${Math.round(F(r.dew_c))}°F` : "");
  set("wind", w.speed ? `${w.variable || w.dir == null ? "VRB" : String(w.dir).padStart(3, "0") + "°"} ${w.speed} kt` : w.speed === 0 ? "Calm" : "–", w.gust ? `gusting ${w.gust}` : "");
  set("ceil", r.ceiling == null ? "None" : `${num(r.ceiling)} ft`);
  set("vis", r.visibility == null ? "–" : r.visibility_plus || r.visibility >= 10 ? `${r.visibility >= 10 ? 10 : Math.round(r.visibility)}+ mi` : `${r.visibility} mi`);
  set("press", rep && r.altimeter_inhg != null ? r.altimeter_inhg.toFixed(2) : "–");
  const cur = svg.querySelector(".wd-cursor");
  if (t == null) cur.setAttribute("visibility", "hidden");
  else { const cx = g.x(c.t); cur.setAttribute("visibility", "visible"); cur.firstElementChild.setAttribute("x1", cx); cur.firstElementChild.setAttribute("x2", cx); }
  if (readout) {
    readout.innerHTML = rep
      ? `<b>${t == null ? "Latest report" : "Report"}, ${esc(timeOf(r.time))}:</b> ${esc(r.words ? r.words.summary : "")}. <span class="raw-inline">${esc(r.raw || "")}</span>`
      : `<b>Forecast for ${esc(dateOf(c.t, { weekday: "short" }))} ${esc(timeOf(c.t))}:</b> ${esc(r.category || "")}, ${esc(r.words || "")}${c.tempo.length ? `; at times ${esc(c.tempo.map((q) => q.words).join("; "))}` : ""}.`;
  }
}

/** The sky over the airport through the 48 hours: cloud reported and forecast, the freezing level,
 * icing advised, pilot reports at their time and height. Heights on a root scale, so low cloud has room. */
export function drawSky(box, W, home) {
  const width = box.clientWidth, height = Math.max(220, box.clientHeight);
  const { t0, t1, now } = span(W);
  const TW = 46, PR = 10, axH = 18, padB = 22, TOP = 20000;
  const px0 = TW, px1 = width - PR, x = (t) => px0 + ((clamp(t, t0, t1) - t0) / (t1 - t0)) * (px1 - px0);
  const y = (ft) => axH + (height - axH - padB) * (1 - Math.sqrt(clamp(ft, 0, TOP) / TOP));
  let s = "", under = "";
  for (const [a, b] of nights(home, t0, t1)) under += `<rect class="wd-night" x="${x(a)}" y="${axH}" width="${Math.max(0, x(b) - x(a))}" height="${height - axH - padB}"/>`;
  for (const ft of [500, 1000, 3000, 6000, 10000, 15000, TOP]) s += `<line class="wd-grid" x1="${px0}" x2="${px1}" y1="${y(ft)}" y2="${y(ft)}"/><text class="tick" x="${px0 - 6}" y="${y(ft) + 3.5}" text-anchor="end">${ft >= 18000 ? `FL${ft / 100}` : ft >= 1000 ? `${ft / 1000}k` : ft}</text>`;
  for (const [v, k] of [[500, "LIFR"], [1000, "IFR"], [3000, "MVFR"]]) s += `<line class="wd-limit lim-${k}" x1="${px0}" x2="${px1}" y1="${y(v)}" y2="${y(v)}"/>`;
  s += `<line class="clouds ground" x1="${px0}" x2="${px1}" y1="${y(0)}" y2="${y(0)}"/>`;
  // icing advised over the airport, from the freezing level up
  const ice = (W.hazards ? W.hazards.items : []).find((h) => h.kind === "airmet" && /icing/i.test(h.title) && h.over);
  const fz = W.aloft && W.aloft.freezing && W.aloft.freezing.length ? W.aloft.freezing : null;
  if (ice) {
    const until = ice.until ? Math.min(ice.until, t1) : t1, base = fz ? fz[0].ft : 4000;
    under += `<rect class="wd-ice" x="${x(now - 1800)}" y="${y(TOP)}" width="${Math.max(4, x(until) - x(now - 1800))}" height="${y(base) - y(TOP)}"/>`;
    const name = px1 - x(now - 1800) - 8 >= ice.title.length * 5.4 ? ice.title : "Icing";
    s += `<text class="wd-faint halo" x="${x(now - 1800) + 4}" y="${y(TOP) + 12}">${esc(name)}</text>`;
  }
  // cloud, each report's layers held until the next, the forecast's lighter; thicker for more cover
  const layer = (from, to, c, fc) => {
    if (c.base == null) return "";
    const ok = { FEW: 2, SCT: 4, BKN: 6, OVC: 8, OVX: 8, VV: 8 }[c.cover] || 2, th = 2 + ok * 0.9;
    return `<rect class="wd-cloud${["BKN", "OVC", "OVX", "VV"].includes(c.cover) ? " deck" : ""}${fc ? " fc" : ""}" x="${x(from)}" y="${y(c.base) - th}" width="${Math.max(1, x(to) - x(from))}" height="${th}"/>`;
  };
  W.history.forEach((m, i) => { const to = i < W.history.length - 1 ? W.history[i + 1].time : now; if (to > t0) for (const c of m.clouds) s += layer(Math.max(m.time, t0), to, c, false);
    if (/rain|drizzle|shower|snow/.test(m.weather || "") && m.clouds.length) s += `<rect class="wd-rain" x="${x(Math.max(m.time, t0))}" y="${y(Math.min(...m.clouds.map((c) => c.base ?? 1e9)))}" width="${Math.max(1, x(to) - x(Math.max(m.time, t0)))}" height="${y(0) - y(Math.min(...m.clouds.map((c) => c.base ?? 1e9)))}"/>`; });
  (W.taf ? W.taf.periods : []).filter((p) => !passing(p) && p.to > now).forEach((p) => {
    for (const c of p.clouds) s += layer(Math.max(p.from, now), p.to, c, true);
    const lowest = Math.min(...p.clouds.map((c) => c.base ?? 1e9));
    if (/rain|drizzle|shower|snow/.test(p.weather || "") && lowest < 1e9) s += `<rect class="wd-rain fc" x="${x(Math.max(p.from, now))}" y="${y(lowest)}" width="${x(p.to) - x(Math.max(p.from, now))}" height="${y(0) - y(lowest)}"/>`;
  });
  // the freezing level ahead (the model's)
  if (fz) s += `<path class="wd-fzl" d="${pathOf(fz.map((f) => [x(f.time), y(f.ft)]))}"/><text class="wd-fzltext halo" x="${x(fz[fz.length - 1].time) - 2}" y="${y(fz[fz.length - 1].ft) - 6}" text-anchor="end">0 °C</text>`;
  // pilot reports, at their time and height
  for (const h of (W.hazards ? W.hazards.items : []).filter((q) => q.kind === "pirep" && q.ft != null && q.time > t0)) {
    const px = x(h.time), py = y(Math.min(h.ft, TOP));
    s += `<g class="wa-pirep${h.urgent ? " urgent" : ""}"><path d="M${px},${py - 6} L${px + 6},${py} L${px},${py + 6} L${px - 6},${py}Z"/><title>${esc(h.title)}: ${esc(h.detail)}</title></g>`;
  }
  s += `<line class="wd-now" x1="${x(now)}" x2="${x(now)}" y1="${axH - 4}" y2="${y(0)}"/>`;
  for (let t = Math.ceil(t0 / 21600) * 21600; t <= t1; t += 21600) s += `<text class="tick" x="${x(t)}" y="${height - 6}" text-anchor="middle">${short(t)}</text>`;
  s += `<text class="wd-faint" x="${x(now) - 6}" y="${axH - 6}" text-anchor="end">reported</text><text class="wd-faint" x="${x(now) + 6}" y="${axH - 6}">forecast</text>`;
  box.innerHTML = `<svg class="wsky" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="The sky over the airport through the last day and the next">${under}${s}</svg>`;
}
