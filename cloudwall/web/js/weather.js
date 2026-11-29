// Aviation weather: the Weather tab (the weather now and the 48 hours, and the airports around and
// the air aloft), and a compact version for the quiet-sky rotation. What it says is the server's
// (gather/weather_words.py, hazards.py); this only draws.
import { $, esc, num, offset, degF, timeOf, dateOf, store } from "./util.js";
import { runwaysFor } from "./map.js";
import { skyToday, moonSvg } from "./astro.js";
import { drawDays, readAt, drawSky } from "./wxtime.js";
import { drawMap, airportRows, drawAloft, updated } from "./wxaround.js";

const COVER = { FEW: "Few clouds", SCT: "Scattered", BKN: "Broken", OVC: "Overcast", OVX: "Obscured", VV: "Obscured" };
// A report may have no category; one no longer current (`old`) keeps its category, dimmed.
export const catBadge = (n, old) =>
  `<div class="cat-badge${old ? " old" : ""}"><i class="sw big cat-${esc(n.category)}"></i><b>${esc(n.category || "–")}</b></div>`;
const hoursAgo = (min) => (min < 90 ? `${min} min ago` : `${Math.round(min / 60)} h ago`);
const RAD = Math.PI / 180;
const clock = (t) => timeOf(t);
const hourLabel = (t) => timeOf(t, { hour: "numeric" });
const passing = (p) => p.change === "TEMPO" || p.change === "PROB" || !!p.probability;

// Reports usually start with their kind ("METAR KPDX ..."), so that word becomes the label.
function rawLine(kind, raw) {
  const m = /^(METAR|SPECI|TAF(?: AMD| COR)?)\s+/.exec(raw || "");
  return `<p><b>${m ? m[1] : kind}</b> ${esc(m ? raw.slice(m[0].length) : raw || "")}</p>`;
}

// ---------- wind and runways ----------
export function runwayHeadings(state) {
  const home = state.home;
  return runwaysFor(state).map((r) => {
    const [a, b] = r.ends.map(([lat, lon]) => offset(home, { lat, lon }));
    const hdg = (Math.atan2(b.x - a.x, b.y - a.y) / RAD + 360) % 360;   // true heading of the first end's direction
    const [n1, n2] = r.name.split("/");
    return { name: r.name, ends: [n1, n2], hdg };
  });
}

export function windRose(size, w, runways, label = "Wind") {
  const c = size / 2, R = size / 2 - 22, cx = c, cy = c;
  let s = `<circle class="rose-ring" cx="${cx}" cy="${cy}" r="${R}"/>`;
  for (let d = 0; d < 360; d += 30) {
    const big = d % 90 === 0, x1 = cx + Math.sin(d * RAD) * R, y1 = cy - Math.cos(d * RAD) * R;
    const x2 = cx + Math.sin(d * RAD) * (R - (big ? 9 : 5)), y2 = cy - Math.cos(d * RAD) * (R - (big ? 9 : 5));
    s += `<line class="rose-tick" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"/>`;
  }
  for (const [d, l] of [[0, "N"], [90, "E"], [180, "S"], [270, "W"]]) {
    s += `<text class="rose-dir" x="${cx + Math.sin(d * RAD) * (R + 12)}" y="${cy - Math.cos(d * RAD) * (R + 12) + 4}" text-anchor="middle">${l}</text>`;
  }
  // runways, parallels side by side
  const groups = new Map();
  runways.forEach((r) => { const k = Math.round(r.hdg / 10); groups.set(k, [...(groups.get(k) || []), r]); });
  let labels = "";   // drawn last, so the wind arrow never hides a runway number
  for (const rs of groups.values()) {
    const L = R * 0.6, r0 = rs[0], ux = Math.sin(r0.hdg * RAD), uy = -Math.cos(r0.hdg * RAD);
    rs.forEach((r, i) => {
      const off = (i - (rs.length - 1) / 2) * 12, px = -uy * off, py = ux * off;
      s += `<line class="rose-rwy" x1="${cx - ux * L + px}" y1="${cy - uy * L + py}" x2="${cx + ux * L + px}" y2="${cy + uy * L + py}"/>`;
    });
    const join = (names) => names.length > 1 && names.every((n) => n.slice(0, -1) === names[0].slice(0, -1))
      ? names[0].slice(0, -1) + names.map((n) => n.slice(-1)).join("/") : names.join(" ");
    const a = join(rs.map((r) => r.ends[0])), b = join(rs.map((r) => r.ends[1]));
    labels += `<text class="rose-rwy-label" x="${cx - ux * (L + 18)}" y="${cy - uy * (L + 18) + 4}" text-anchor="middle">${esc(a)}</text>`;
    labels += `<text class="rose-rwy-label" x="${cx + ux * (L + 18)}" y="${cy + uy * (L + 18) + 4}" text-anchor="middle">${esc(b)}</text>`;
  }
  s += planSock(cx, cy, R, w);
  s += labels;
  return `<svg class="rose" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" role="img" aria-label="${esc(label)}">${s}</svg>`;
}

// The windsock seen from above, at the middle of the rose, streaming downwind. Like an ICAO sock
// it has five bands and is fully out at 15 kt (each band about 3 kt). Drawn along +x and turned to
// the wind. Gusts make it swing; calm leaves only its hoop round the mast.
let socks = 0;
function planSock(cx, cy, R, w) {
  const speed = (w && w.speed) || 0;
  let s = "";
  if (!speed || w.variable || w.dir == null) {
    s += `<circle class="sock-hoop calm" cx="${cx}" cy="${cy}" r="7.5"/>`;
    s += `<text class="rose-calm" x="${cx}" y="${cy + 30}" text-anchor="middle">${speed ? `Variable, ${speed} kt` : "Calm"}</text>`;
  } else {
    const n = ++socks, e = Math.min(1, speed / 15), L = R * 0.86 * (0.3 + 0.7 * e);
    const deg = (w.dir + 90) % 360;                 // +x turned to point downwind (from w.dir, toward w.dir + 180)
    const m = 5, r0 = 8.6, r1 = r0 * (0.6 - 0.12 * e), tail = m + L;     // the hoop, the radii; fuller wind, slimmer tail
    const f = (v) => v.toFixed(2);
    // the cloth's edge: taper, a slight belly, and a ripple, more in a light wind
    const half = (t) => r0 + (r1 - r0) * t + 0.6 * Math.sin(Math.PI * t) + (0.25 + 0.35 * (1 - e)) * Math.sin(Math.PI * 5 * t) * t;
    const edge = (sgn) => Array.from({ length: 25 }, (_, k) => { const t = k / 24; return `${f(m + L * t)},${f(sgn * half(t))}`; });
    const out = `M${edge(-1).join(" L")} L${edge(1).reverse().join(" L")}Z`;
    const rt = half(1), ex = Math.max(1.2, rt * 0.32);                   // the open tail, seen a little from the side
    let bands = "";
    for (let i = 0; i < 5; i++) {
      const a = m + (L / 5) * i, b = m + (L / 5) * (i + 1) + (i < 4 ? 0.2 : ex + 1), bow = i ? 1.4 : 0, bow2 = i < 4 ? 1.4 : 0;
      bands += `<path class="sock-band ${i % 2 ? "w" : "o"}" d="M${f(a)},${-r0 - 2} Q${f(a + bow * 2)},0 ${f(a)},${r0 + 2} L${f(b)},${r0 + 2} Q${f(b + bow2 * 2)},0 ${f(b)},${-r0 - 2}Z"/>`;
    }
    const gusty = w.gust && w.gust - speed >= 5;
    s += `<defs><clipPath id="sock-${n}"><path d="${out}"/></clipPath>
      <linearGradient id="sock-g${n}" x1="0" y1="0" x2="0" y2="1"><stop class="sock-sh" offset="0"/><stop class="sock-mid" offset=".3"/><stop class="sock-hi" offset=".5"/><stop class="sock-mid" offset=".7"/><stop class="sock-sh" offset="1"/></linearGradient></defs>`;
    s += `<path class="sock-shadow" d="${out}" transform="translate(${f(cx + 2.2)} ${f(cy + 3)}) rotate(${deg})"/>`;
    s += `<g class="sock-body ${gusty ? "gusty" : "breezy"}" style="transform-origin:${cx}px ${cy}px"><g transform="translate(${cx} ${cy}) rotate(${deg})">
      <line class="sock-arm" x1="0" y1="0" x2="${m}" y2="0"/>
      <g clip-path="url(#sock-${n})">${bands}<rect x="${m - 1}" y="${-r0 - 2}" width="${f(L + 6)}" height="${2 * r0 + 4}" fill="url(#sock-g${n})"/></g>
      <path class="sock-edge" d="${out}"/>
      <ellipse class="sock-mouth" cx="${f(tail)}" cy="0" rx="${f(ex)}" ry="${f(rt - 0.15)}"/>
      <ellipse class="sock-hoop" cx="${m}" cy="0" rx="1.3" ry="${f(r0 + 0.5)}"/></g></g>`;
    const t = ((w.dir + 180) % 360) * RAD, ux = Math.sin(t), uy = -Math.cos(t);
    s += `<text class="rose-speed" x="${cx - ux * 26}" y="${cy - uy * 26 + 5}" text-anchor="middle">${speed}${w.gust ? `G${w.gust}` : ""}</text>`;
  }
  return s + `<circle class="sock-mast" cx="${cx}" cy="${cy}" r="3"/>`;
}

// ---------- clouds, side view ----------
function cloudView(width, height, n) {
  const top = Math.max(10000, ...n.clouds.map((c) => Math.min(c.base + 2000, 25000)));
  const padL = width < 320 ? 50 : 64, padR = 8, padT = 14, padB = 26, plotH = height - padT - padB, plotW = width - padL - padR;
  const y = (ft) => padT + plotH * (1 - Math.min(ft, top) / top);
  let s = "";
  const step = top > 15000 ? 5000 : 2000;
  for (let ft = 0; ft <= top; ft += step) {
    s += `<line class="grid" x1="${padL}" x2="${width - padR}" y1="${y(ft)}" y2="${y(ft)}"/>`;
    s += `<text class="tick" x="${padL - 8}" y="${y(ft) + 4}" text-anchor="end">${ft ? num(ft) : "Ground"}</text>`;
  }
  s += `<line class="ground" x1="${padL}" x2="${width - padR}" y1="${y(0)}" y2="${y(0)}"/>`;
  // the layer's name and height beside its blocks, or above them when the figure is too narrow
  const blocks = 8, gap = 3, bw = Math.max(4, Math.min(16, (plotW - 120 - gap * (blocks - 1)) / blocks));
  const beside = plotW - 6 - blocks * (bw + gap) - 8 >= 100;
  n.clouds.forEach((c) => {
    const yy = y(c.base), ceil = c.base === n.ceiling;
    for (let i = 0; i < blocks; i++) {
      s += `<rect class="okta ${i < c.oktas ? "on" : ""} ${ceil ? "ceil" : ""}" x="${padL + 6 + i * (bw + gap)}" y="${yy - 7}" width="${bw}" height="14" rx="4"/>`;
    }
    const lx = beside ? padL + 6 + blocks * (bw + gap) + 8 : padL + 6, ly = beside ? yy + 5 : yy - 12;
    s += `<text class="layer ${ceil ? "ceil" : ""}" x="${lx}" y="${ly}">${esc(COVER[c.cover] || c.cover)} ${num(c.base)}</text>${ceil && beside ? `<text class="layer-note" x="${lx}" y="${yy + 19}">ceiling</text>` : ""}`;
  });
  if (!n.clouds.length) s += `<text class="layer" x="${padL + 10}" y="${y(top / 2)}">No clouds reported</text>`;
  return `<svg class="clouds" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(n.words ? n.words.sky : "The cloud")}">${s}</svg>`;
}

// ---------- ceiling and visibility on one ladder ----------
// The four categories are the ladder's rungs, the same height on both sides: the ceiling on the
// left, the visibility on the right, so whichever is lower is the one that sets the category.
const RUNGS = [["VFR", 0.4, 3000, 12000, 5, 10], ["MVFR", 0.22, 1000, 3000, 3, 5], ["IFR", 0.19, 500, 1000, 1, 3], ["LIFR", 0.19, 0, 500, 0, 1]];
function ladder(width, height, n) {
  const padT = 10, padB = 18, H = height - padT - padB, x0 = 44, tw = 14, xv = width - 50;
  let top = padT, s = "";
  const rungs = RUNGS.map(([k, share, c0, c1, v0, v1]) => { const r = { k, y0: top, y1: top + share * H, c0, c1, v0, v1 }; top = r.y1; return r; });
  const yOf = (v, lo, hi, key) => {
    const r = rungs.find((q) => v >= q[lo] && v < q[hi]) || (v >= rungs[0][hi] ? rungs[0] : rungs[rungs.length - 1]);
    const f = key === "c" && r.k === "VFR" ? Math.log(Math.min(v, r.c1) / r.c0) / Math.log(r.c1 / r.c0) : (Math.min(v, r[hi]) - r[lo]) / (r[hi] - r[lo]);
    return r.y1 - Math.max(0, Math.min(1, f)) * (r.y1 - r.y0);
  };
  const yc = (ft) => yOf(ft ?? 12000, "c0", "c1", "c"), yv = (mi) => yOf(mi ?? 10, "v0", "v1", "v");
  for (const r of rungs) {
    s += `<rect class="wash-${r.k}" x="${x0}" y="${r.y0}" width="${xv + tw - x0}" height="${r.y1 - r.y0}"/>`;
    s += `<text class="ld-rung" x="${xv - 5}" y="${r.y0 + 12}" text-anchor="end">${r.k}</text>`;
  }
  s += `<rect class="ld-tape" x="${x0}" y="${padT}" width="${tw}" height="${H}"/><rect class="ld-tape" x="${xv}" y="${padT}" width="${tw}" height="${H}"/>`;
  for (const v of [500, 1000, 3000]) s += `<text class="tick" x="${x0 - 5}" y="${yc(v) + 3.5}" text-anchor="end">${num(v)}</text>`;
  s += `<text class="tick" x="${x0 - 5}" y="${padT + 9}" text-anchor="end">none</text><text class="ld-head" x="${x0 + tw / 2}" y="${height - 4}" text-anchor="middle">ceiling</text>`;
  for (const v of [1, 3, 5]) s += `<text class="tick" x="${xv + tw + 5}" y="${yv(v) + 3.5}">${v} mi</text>`;
  s += `<text class="tick" x="${xv + tw + 5}" y="${padT + 9}">10+</text><text class="ld-head" x="${xv + tw / 2}" y="${height - 4}" text-anchor="middle">visibility</text>`;
  // the cloud's layers, an eighth of the sky a block, at their heights beside the ceiling's tape
  const placed = [], room = xv - 8 - (x0 + tw + 70);
  for (const c of [...n.clouds].filter((q) => q.base != null).sort((a, b) => a.base - b.base)) {
    const yy = Math.max(padT + 6, yc(c.base)), ceil = c.base === n.ceiling, bw = 5.5;
    for (let i = 0; i < 8; i++) s += `<rect class="okta${i < c.oktas ? " on" : ""}${ceil ? " ceil" : ""}" x="${x0 + tw + 6 + i * (bw + 1.5)}" y="${yy - 5}" width="${bw}" height="10" rx="2"/>`;
    const name = room >= 96 ? `${COVER[c.cover] || c.cover} ${num(c.base)}` : room >= 34 ? num(c.base) : "";
    if (name && !placed.some((p) => Math.abs(p - yy) < 12)) { placed.push(yy); s += `<text class="layer${ceil ? " ceil" : ""}" x="${x0 + tw + 70}" y="${yy + 4}">${esc(name)}</text>`; }
  }
  // the readings: the lower of the two sets the category, and is drawn in ink
  const cy = yc(n.ceiling), vy = yv(n.visibility), byCeil = cy >= vy - 0.5;
  s += `<path class="ld-ptr${byCeil ? " sets" : ""}" d="M${x0 - 1},${cy} l-7,-5 v10Z"/><line class="ld-mark${byCeil ? " sets" : ""}" x1="${x0}" x2="${x0 + tw}" y1="${cy}" y2="${cy}"/>`;
  s += `<path class="ld-ptr${byCeil ? "" : " sets"}" d="M${xv + tw + 1},${vy} l7,-5 v10Z"/><line class="ld-mark${byCeil ? "" : " sets"}" x1="${xv}" x2="${xv + tw}" y1="${vy}" y2="${vy}"/>`;
  return `<svg class="ladder" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc((n.words ? `${n.words.sky}; ${n.words.visibility}` : ""))}">${s}</svg>`;
}

// ---------- the forecast strip, for the quiet-sky slide ----------
function tafStrip(width, taf, maxRows = 99) {
  if (!taf || !taf.periods.length) return `<p class="dim">No forecast available.</p>`;
  const now = Date.now() / 1000, t0 = Math.max(taf.from || now, now - 3600), t1 = taf.to || t0 + 86400;
  const padL = 8, padR = 8, x = (t) => padL + ((Math.min(Math.max(t, t0), t1) - t0) / (t1 - t0)) * (width - padL - padR);
  const base = taf.periods.filter((p) => !passing(p));
  let s = "";
  base.forEach((p) => { if (p.to > t0) s += `<rect class="cat-fill cat-${esc(p.category)}" x="${x(p.from)}" y="18" width="${Math.max(2, x(p.to) - x(p.from) - 2)}" height="20" rx="4"/>`; });
  taf.periods.filter(passing).forEach((p) => { if (p.to > t0) s += `<rect class="cat-fill cat-${esc(p.category)} tempo" x="${x(p.from)}" y="42" width="${Math.max(2, x(p.to) - x(p.from) - 2)}" height="9" rx="3"/>`; });
  // (an hour too near either end would be cut in half: its label is left out)
  for (let t = Math.ceil(t0 / 10800) * 10800; t <= t1; t += 10800) if (x(t) > padL + 14 && x(t) < width - padR - 14) s += `<text class="tick" x="${x(t)}" y="12" text-anchor="middle">${hourLabel(t)}</text>`;
  const strip = `<svg class="taf-strip" width="${width}" height="56" viewBox="0 0 ${width} 56" role="img" aria-label="Forecast flight categories">${s}</svg>`;
  return `${strip}<ul class="taf-list">${forecastRows(taf, maxRows)}</ul>`;
}

// each forecast period still to come: when, its category, and its words
function forecastRows(taf, maxRows = 99) {
  const now = Date.now() / 1000;
  return taf.periods.filter((p) => p.to > now).slice(0, maxRows).map((p) => {
    const span = `${clock(p.from)} to ${clock(p.to)}`;
    const when = p.probability ? `${p.probability}% chance${p.change === "TEMPO" ? " at times" : ""} ${span}`
      : p.change === "TEMPO" ? `At times ${span}`
      : p.change === "BECMG" && p.becoming_by > now ? `Becoming, ${clock(Math.max(p.from, now))} to ${clock(p.becoming_by)}`
      : `From ${clock(Math.max(p.from, now))}`;
    return `<li><span class="when">${esc(when)}</span><span class="cat-tag"><i class="sw cat-${esc(p.category)}"></i>${esc(p.category || "–")}</span><span>${esc(p.words || "")}</span></li>`;
  }).join("");
}

// ---------- hazards, restrictions first ----------
// each as [in full, its title alone], so a short column can still list them all
function hazardItems(W) {
  const out = (W.tfrs || []).map((t) => {
    const top = `<div class="tfr-top"><b>${esc(t.name || "Flight restriction")}</b>${t.drones_only ? `<span class="tag">Drones only</span>` : ""}${t.active ? `<span class="tag on">Active</span>` : ""}</div>`;
    return [`<article class="tfr-item${t.active ? " active" : ""}">${top}
      <p>${esc(t.kind)}. ${esc(tfrAlt(t))}${t.dist_nm != null ? `, ${t.dist_nm < 0.5 ? "over the house" : `${t.dist_nm} nm away`}` : ""}.</p>
      <p class="dim">${esc(tfrWhen(t))}. NOTAM ${esc(t.id)}</p>
      ${t.text ? `<details><summary>Full notice</summary><p class="notam">${esc(t.text)}</p></details>` : ""}
    </article>`, `<article class="tfr-item brief${t.active ? " active" : ""}">${top}</article>`];
  });
  for (const h of (W.hazards && W.hazards.items) || []) {
    const when = h.until ? `until ${clock(h.until)}` : h.time ? `${clock(h.time)}` : "";
    const top = `<div class="tfr-top"><b>${esc(h.title)}</b><span class="tag${h.over ? " over" : ""}${h.urgent ? " on" : ""}">${h.over ? "Over the airport" : `${h.nm} nm`}</span></div>`;
    out.push([`<article class="hz-item hz-${esc(h.kind)}${h.urgent ? " urgent" : ""}">${top}
      ${h.detail ? `<p>${esc(h.detail)}</p>` : ""}<p class="dim">${esc(h.source)}${when ? `, ${esc(when)}` : ""}</p></article>`,
      `<article class="hz-item brief hz-${esc(h.kind)}${h.urgent ? " urgent" : ""}">${top}</article>`]);
  }
  return out;
}
function hazardsHtml(W, items, more = "") {
  const z = W.hazards;
  const none = !items.length ? `<p class="sum">${z && z.checked ? "Nothing reported or advised nearby." : "No flight restrictions nearby."}</p>` : "";
  const clear = z && z.clear && z.clear.length ? `<p class="hz-clear">Checked and clear: ${esc(z.clear.map((c) => c[0].toLowerCase() + c.slice(1)).join("; "))}.</p>` : "";
  return `${none}${items.map((i) => (Array.isArray(i) ? i[0] : i)).join("")}${more}${clear}`;
}
const inner = (el) => { const c = getComputedStyle(el); return [el.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight), el.clientHeight - parseFloat(c.paddingTop) - parseFloat(c.paddingBottom)]; };

// ---------- the tab ----------
let last = null;                       // (el, W, state): drawn again when the view changes
let days = null;                       // the 48 hours' geometry, for the cursor
export function renderWeatherTab(el, W, state) {
  if (!W || !W.now) {
    el.innerHTML = `<div class="wx-empty"><h1>Weather</h1><p>Waiting for the latest report from ${esc(state ? state.airport.icao : "the airport")}.</p></div>`;
    return;
  }
  last = [el, W, state];
  const n = W.now, view = store("wxview") === "around" ? "around" : "now";
  const age = Math.round((Date.now() / 1000 - n.time) / 60);
  el.innerHTML = `<div class="wx-page">
    <header class="wx-head">
      ${catBadge(n, W.stale)}
      <div class="wx-hl"><h1>${esc(W.headline || (n.words && n.words.summary) || "")}</h1>
        <p class="dim${W.stale ? " old-note" : ""}">${esc(W.station)} ${n.special ? "special report" : "report"} from ${clock(n.time)}, ${age < 1 ? "just now" : hoursAgo(age)}${W.taf && W.taf.issued ? `; forecast from ${clock(W.taf.issued)}` : ""}${W.stale ? ": no newer report has come, so this is how it was, not how it is" : ""}</p></div>
      <div class="seg wx-views" role="tablist" aria-label="Weather views">
        <button role="tab" data-wxview="now" class="${view === "now" ? "on" : ""}" aria-selected="${view === "now"}">Weather</button><button role="tab" data-wxview="around" class="${view === "around" ? "on" : ""}" aria-selected="${view === "around"}">Around and aloft</button></div>
    </header>
    ${view === "now" ? nowHtml(W) : aroundHtml(W)}
  </div>`;
  el.querySelectorAll("[data-wxview]").forEach((b) => b.addEventListener("click", () => { store("wxview", b.dataset.wxview); renderWeatherTab(...last); }));
  if (view === "now") drawNow(W, state);
  else drawAround(W, state);
}

function nowHtml(W) {
  const n = W.now;
  const metric = (label, v, unit, s) => `<div class="metric"><div class="label">${label}</div><div class="v">${v}${unit ? ` <small>${unit}</small>` : ""}</div><div class="s">${s}</div></div>`;
  const deg = (c) => (c == null ? "–" : Math.round((c * 9) / 5 + 32));
  const spread = n.temp_c == null || n.dew_c == null ? "" : n.temp_c - n.dew_c <= 2 ? "fog or low cloud likely" : `${Math.round((n.temp_c - n.dew_c) * 1.8)}°F above the dew point`;
  const using = W.landing ? W.landing.runways.split("/").map((r) => r.trim()) : [];
  const rows = (W.runway_winds || []).map((r) => {
    const use = r.names.some((x) => using.includes(x)), head = Math.round(r.head);
    return `<tr class="${use ? "use" : ""}"><td><span class="use-dot${use ? "" : " off"}"></span><span class="mono">${esc(r.runway)}</span></td>
      <td class="r${head < -2 ? " tail" : ""}">${head >= 0 ? `${head} head` : `${-head} tail`}${r.gust_head != null ? `<span class="dim"> (${Math.round(Math.abs(r.gust_head))})</span>` : ""}</td>
      <td class="r">${Math.round(r.cross)}${r.side ? ` ${r.side}` : ""}${r.gust_cross != null ? `<span class="dim"> (${Math.round(r.gust_cross)})</span>` : ""}</td></tr>`;
  }).join("");
  const k = skyToday(last[2].home.lat, last[2].home.lon);
  const t = (ms) => (ms ? dayClock(ms) : "–");
  return `<div class="wx-grid">
    <section class="wx-now">
      <div class="metrics wx-metrics">
        ${metric("Temperature", deg(n.temp_c), "°F", `dew point ${degF(n.dew_c)}`)}
        ${metric("Humidity", n.humidity ?? "–", n.humidity == null ? "" : "%", spread)}
        ${metric("Altimeter", n.altimeter_inhg ?? "–", "inHg", `${num(n.altimeter_hpa)} hPa`)}
        ${metric("Density altitude", num(n.density_alt), "ft", `the field is at ${num(W.elevation_ft)} ft`)}
      </div>
      <figure class="wx-fig fig-wind" id="fig-wind"><div class="wx-draw" id="wx-rose"></div>
        <figcaption><p class="cap-main">${esc(n.words ? n.words.wind : "")}</p>
          ${rows ? `<table class="rw"><thead><tr><th>Landing on</th><th class="r">Head or tail</th><th class="r">Across, kt</th></tr></thead><tbody>${rows}</tbody></table>` : ""}
          <p class="dim">${W.landing ? `Landing ${esc(W.landing.dir)}, on ${esc(W.landing.runways)}.` : "No landings seen lately to tell the way the airport is landing."}</p></figcaption></figure>
      <figure class="wx-fig fig-ladder" id="fig-clouds"><div class="wx-draw" id="wx-ladder"></div>
        <figcaption><p class="cap-main">${esc(n.words ? n.words.sky : "")}</p><p>${esc(n.words && n.words.visibility ? n.words.visibility : "")}</p>
          <p class="dim">The lower of the two sets the flight category.</p></figcaption></figure>
    </section>
    <section class="wx-trend">
      <h2>The last 24 hours and the forecast</h2>
      <div class="wx-days" id="wx-days"></div>
      <div class="hreadout" id="wx-readout"></div>
    </section>
    <section class="wx-side">
      <div class="panel-hazards"><h2>Hazards and restrictions</h2><div id="wx-hazards"></div></div>
      <div class="panel-forecast"><h2>Forecast</h2>${W.taf ? `<ul class="taf-list">${forecastRows(W.taf)}</ul>
        <details class="raw-fold"><summary>As issued</summary><div class="raw">${rawLine("TAF", W.taf.raw)}${rawLine("METAR", n.raw)}</div></details>` : `<p class="dim">No forecast available.</p>`}</div>
      <div class="panel-sky"><h2>Sun, moon and contrails</h2>
        <p class="sm-line"><span>First light <b>${t(k.dawn)}</b></span><span>Sunrise <b>${t(k.sunrise)}</b></span><span>Sunset <b>${t(k.sunset)}</b></span><span>Last light <b>${t(k.dusk)}</b></span></p>
        <div class="sm-moon">${moonSvg(30, k.phase, k.lit)}<span><b>${esc(k.phaseName)}</b>, ${Math.round(k.lit * 100)}% lit${k.moonUp ? ", up now" : ""}</span></div>
        ${contrailStrip(W.contrails)}</div>
    </section>
  </div>`;
}

function drawNow(W, state) {
  const n = W.now, el = last[0];
  const fit = getComputedStyle(el.querySelector(".wx-grid")).getPropertyValue("--wx-fit").trim() === "1";
  const rb = $("wx-rose"), lb = $("wx-ladder"), [rw, rh] = inner(rb), [lw, lh] = inner(lb);
  rb.innerHTML = windRose(Math.max(140, Math.min(rw, fit ? rh : 260, 300)), n.wind, runwayHeadings(state), n.words ? n.words.wind : "Wind");
  lb.innerHTML = ladder(Math.max(170, lw), fit ? Math.max(150, lh) : 240, n);
  // the hazards panel takes the column's room: what doesn't fit is on Around and aloft
  const all = hazardItems(W), hz = $("wx-hazards"), side = el.querySelector(".wx-side");
  let shown = all.length;
  hz.innerHTML = hazardsHtml(W, all);
  while (fit && shown > 1 && side.scrollHeight > side.clientHeight + 1) {
    shown--;
    hz.innerHTML = hazardsHtml(W, all.slice(0, shown), `<button class="go hz-more" data-wxview="around">${all.length - shown} more on Around and aloft ›</button>`);
  }
  hz.querySelectorAll("[data-wxview]").forEach((b) => b.addEventListener("click", () => { store("wxview", "around"); renderWeatherTab(...last); }));
  const box = $("wx-days"), readout = $("wx-readout");
  days = drawDays(box, W, state.home);
  readAt(box, readout, W, days, null);
  let held = false;
  const tAt = (e) => { const r = box.getBoundingClientRect(), px = e.clientX - r.left; return px < days.px0 ? null : days.t0 + ((px - days.px0) / (days.px1 - days.px0)) * (days.t1 - days.t0); };
  box.addEventListener("pointermove", (e) => { if (!held || e.pointerType === "mouse") { held = false; readAt(box, readout, W, days, tAt(e)); } });
  box.addEventListener("pointerdown", (e) => { held = e.pointerType !== "mouse"; readAt(box, readout, W, days, tAt(e)); });
  box.addEventListener("pointerleave", () => { if (!held) readAt(box, readout, W, days, null); });
}

function aroundHtml(W) {
  const z = W.hazards, n = (W.airports || []).length;
  return `<div class="wx-around">
    <section class="wa-left">
      <h2>${n ? `${n} airports within ${Math.round(Math.max(...W.airports.map((a) => a.nm)))} nm` : "The airports around"}</h2>
      <div class="wa-mapbox" id="wa-map"></div>
      <p class="wa-key"><span><i class="lk wa-ifr"></i>IFR advised</span><span><i class="lk wa-mtn"></i>Mountains hidden</span><span><i class="lk wa-ice"></i>Icing</span><span><i class="lk wa-turb"></i>Turbulence</span><span><i class="lk wa-pirepkey"></i>Pilot report</span></p>
      <div class="wa-tablebox" id="wa-table"></div>
    </section>
    <section class="wa-right">
      <h2>The sky over the airport</h2>
      <div class="wa-sky"><div class="wa-skybox" id="wa-sky"></div><div class="wa-aloftbox" id="wa-aloft"></div></div>
      <p class="wa-key"><span><i class="lk wd-cloudkey"></i>Cloud reported, thicker for more cover</span><span><i class="lk wd-cloudkey fc"></i>forecast</span><span><i class="lk wd-icekey"></i>Icing advised</span><span><i class="lk wd-fzlkey"></i>Freezing level${W.aloft && W.aloft.freezing_ft ? `, ${num(W.aloft.freezing_ft)} ft now (${esc(updated(W.aloft))})` : ""}</span><span><i class="lk wa-pirepkey"></i>Pilot report</span></p>
      <h2>Hazards and restrictions${z ? ` within ${z.radius_nm} nm` : ""}</h2>
      <div class="wa-hazards" id="wa-hazards"></div>
    </section>
  </div>`;
}

function drawAround(W, state) {
  const ap = state.airport, el = last[0];
  const fit = getComputedStyle(el.querySelector(".wx-around")).getPropertyValue("--wx-fit").trim() === "1";
  const map = $("wa-map"), table = $("wa-table");
  // as many airports in the table as fit; the map takes the rest
  let rows = (W.airports || []).length;
  const narrow = table.clientWidth < 560;
  table.innerHTML = airportRows(W, rows, narrow);
  while (fit && rows > 3 && table.scrollHeight > table.clientHeight + 1) table.innerHTML = airportRows(W, --rows, narrow);
  drawMap(map, W, ap, () => drawMap(map, W, ap));
  drawSky($("wa-sky"), W, state.home);
  drawAloft($("wa-aloft"), W.aloft, W.now);
  const hz = $("wa-hazards");
  // all of them here: the last ones by their titles alone if the column is short, then only a count
  const all = hazardItems(W), over = () => fit && hz.scrollHeight > hz.clientHeight + 1;
  hz.innerHTML = hazardsHtml(W, all);
  for (let k = 1; k <= all.length && over(); k++) hz.innerHTML = hazardsHtml(W, all.map((i, j) => (j >= all.length - k ? i[1] : i[0])));
  for (let shown = all.length - 1; shown >= 1 && over(); shown--) hz.innerHTML = hazardsHtml(W, all.slice(0, shown).map((i) => i[1]), `<p class="hz-clear">${all.length - shown} more don't fit on this screen.</p>`);
}

// ---------- sun and moon, contrails, restrictions ----------
// "Sunset 4:38 PM, first quarter moon"
export function sunMoonLine(home, short = false) {
  const now = Date.now(), k = skyToday(home.lat, home.lon, now);
  let sun;
  if (k.sunrise && now < k.sunrise) sun = `Sunrise ${clock(k.sunrise / 1000)}`;
  else if (k.sunset && now < k.sunset) sun = `Sunset ${clock(k.sunset / 1000)}`;
  else { const t = skyToday(home.lat, home.lon, now + 86400000).sunrise; sun = t ? `Sunrise ${clock(t / 1000)}` : null; }
  const moon = `${k.phaseName.toLowerCase()}${k.phaseName.endsWith("moon") ? "" : " moon"}`;
  if (short) return [sun, moon[0].toUpperCase() + moon.slice(1)].filter(Boolean).join("<br>");
  return [sun, `${moon}, ${Math.round(k.lit * 100)}% lit`].filter(Boolean).join(", ");
}
// In the house's time zone, like every other time on the screens
const dayClock = (ms) => {
  const d = new Date(ms);
  return dateOf(d) === dateOf(new Date()) ? timeOf(d) : `${dateOf(d, { weekday: "short" })} ${timeOf(d)}`;
};

const TRAIL = { persistent: "Long-lasting", short: "Short-lived", none: "None" };
function contrailStrip(c) {
  if (!c || !c.levels) return `<p class="dim">Waiting for the upper-air forecast.</p>`;
  // each level a cell, lowest on the left: solid where trails last, striped where they fade
  const cells = c.levels.map((l) => `<div class="ct-cell ct-${l.state}" title="${num(l.ft)} ft: ${Math.round(l.temp_c)}°C, ${l.rhi}% humidity over ice. ${TRAIL[l.state]}">
    <i></i><b>${Math.round(l.ft / 1000)}</b></div>`).join("");
  return `<p class="ct-sum">${esc(c.summary)}.</p>
    <div class="ct-strip" role="img" aria-label="${esc(c.levels.map((l) => `${num(l.ft)} ft: ${TRAIL[l.state].toLowerCase()}`).join("; "))}">${cells}</div>
    <p class="ct-key"><span><i class="ct-persistent"></i>Long-lasting</span><span><i class="ct-short"></i>Short-lived</span><span><i class="ct-none"></i>None</span><span class="dim">thousands of feet</span></p>`;
}

export function tfrWhen(t) {
  if (!t.start && !t.end) return "Until further notice";
  if (t.active) return t.end ? `Active until ${dayClock(t.end * 1000)}` : "Active, until further notice";
  return `${dayClock(t.start * 1000)}${t.end ? ` to ${dayClock(t.end * 1000)}` : ""}`;
}
export function tfrAlt(t) {
  if (!t.floor || !t.ceiling) return "";
  return `${t.floor.text === "the surface" ? "Surface" : t.floor.text} to ${t.ceiling.text}`;
}

// ---------- compact version for the quiet-sky rotation ----------
export function weatherSlide(el, W, state) {
  const n = W.now, runways = runwayHeadings(state), w = n.words || {};
  const best = (W.runway_winds || [])[0];
  el.innerHTML = `<div class="idle wx-slide">
      <div class="wx-head">
        ${catBadge(n, W.stale)}
        <div><h1>Weather at ${esc(state.airport.iata)}</h1><p class="sum">${esc(w.summary || "")}</p>
          <p class="dim">${degF(n.temp_c)}, dew point ${degF(n.dew_c)}, altimeter ${n.altimeter_inhg ?? "–"}. Report from ${clock(n.time)}.</p>
          <p class="dim">${esc(sunMoonLine(state.home))}.${W.contrails ? ` ${esc(W.contrails.summary)}.` : ""}</p></div>
      </div>
      <div class="wx-figs"><figure class="fig-wind" id="sw-wind"></figure><figure class="fig-clouds" id="sw-clouds"></figure></div>
      ${W.taf ? `<div class="sw-taf"><h2>Forecast</h2><div id="sw-taf"></div></div>` : ""}
    </div>`;
  const size = Math.min($("sw-wind").clientWidth, $("sw-wind").clientHeight || 240, 240);
  $("sw-wind").innerHTML = windRose(size, n.wind, runways, w.wind || "Wind") + `<figcaption><p class="cap-main">${esc(w.wind || "")}</p>
    ${best && best.head > 0 && n.wind && n.wind.speed ? `<p>Best into the wind: ${esc(best.runway)}, ${Math.round(best.head)} kt headwind, ${Math.round(best.cross)} across</p>` : ""}
    ${W.landing ? `<p class="dim">Landing ${esc(W.landing.dir)}</p>` : ""}</figcaption>`;
  $("sw-clouds").innerHTML = cloudView($("sw-clouds").clientWidth, size, n);
  if ($("sw-taf")) $("sw-taf").innerHTML = tafStrip($("sw-taf").clientWidth, W.taf, 2);
}

