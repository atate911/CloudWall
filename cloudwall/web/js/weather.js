// The weather for watching the aircraft: the Weather tab in three views (the weather with the last
// day and the next, the sky with its almanac, the reports decoded), and a compact version for the
// quiet-sky rotation. What it says is the server's (gather/weather_words.py, explain.py); this only draws.
import { $, esc, num, offset, degF, timeOf, dateOf, minutesOf, store, POINTS } from "./util.js";
import { runwaysFor } from "./map.js";
import { skyToday, moonSvg } from "./astro.js";
import { drawDays, readAt, passing } from "./wxtime.js";
import { skyHtml, drawSky } from "./wxsky.js";
import { reportsHtml, drawReports } from "./wxreports.js";
import { aloftHtml } from "./wxaloft.js";

const COVER = { FEW: "Few clouds", SCT: "Scattered", BKN: "Broken", OVC: "Overcast", OVX: "Obscured", VV: "Obscured" };
// A report may have no category; one no longer current (`old`) keeps its category, dimmed.
export const catBadge = (n, old) =>
  `<div class="cat-badge${old ? " old" : ""}"><i class="sw big cat-${esc(n.category)}"></i><b>${esc(n.category || "–")}</b></div>`;
const hoursAgo = (min) => (min < 90 ? `${min} min ago` : `${Math.round(min / 60)} h ago`);
const RAD = Math.PI / 180;
const clock = (t) => { const s = timeOf(t); return s === "12:00 AM" ? "midnight" : s === "12:00 PM" ? "noon" : s; };
const hourLabel = (t) => timeOf(t, { hour: "numeric" });
const compass = (d) => POINTS[Math.round(d / 22.5) % 16];
const ARROW_PATH = { west: "M8 24 L22 13 V19.5 H40 V28.5 H22 V35 Z", east: "M40 24 L26 13 V19.5 H8 V28.5 H26 V35 Z",
  north: "M24 8 L13 22 H19.5 V40 H28.5 V22 H35 Z", south: "M24 40 L13 26 H19.5 V8 H28.5 V26 H35 Z" };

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

// ---------- the tab ----------
const VIEWS = [["now", "Weather"], ["sky", "Sky"], ["aloft", "Aloft"], ["reports", "Reports"]];
let last = null;                       // (el, W, state): drawn again when the view changes
export function renderWeatherTab(el, W, state) {
  if (!W || !W.now) {
    el.innerHTML = `<div class="wx-empty"><h1>Weather</h1><p>Waiting for the latest report from ${esc(state ? state.airport.icao : "the airport")}.</p></div>`;
    return;
  }
  last = [el, W, state];
  const busy = document.activeElement;
  if (busy && el.contains(busy) && busy.matches("textarea, select, input")) return;
  const v = store("wxview"), view = VIEWS.some(([k]) => k === v) ? v : "now";
  const n = W.now, age = Math.round((Date.now() / 1000 - n.time) / 60), f = W.landing;
  const badge = f ? `<div class="flow-badge"><svg viewBox="0 0 48 48" aria-hidden="true"><circle cx="24" cy="24" r="22"/><path d="${ARROW_PATH[f.dir] || ARROW_PATH.west}"/></svg>
      <div><b>Landing ${esc(f.dir)}</b><span>${esc(f.runways.replace(/ \/ /g, " · "))}</span></div></div>`
    : `<div class="flow-badge none"><div><b>${esc(n.category || "–")}</b><span>No landings seen lately</span></div></div>`;
  el.innerHTML = `<div class="wx-page">
    <header class="wx-head">${badge}
      <div class="wx-hl"><h1>${esc(W.headline || (n.words && n.words.summary) || "")}</h1>
        <p class="dim${W.stale ? " old-note" : ""}">${esc(W.station)} ${n.special ? "special report" : "report"} from ${clock(n.time)}, ${age < 1 ? "just now" : hoursAgo(age)}${W.taf && W.taf.issued ? `; forecast from ${clock(W.taf.issued)}` : ""}${W.stale ? ": no newer report has come, so this is how it was, not how it is" : ""}</p></div>
      <div class="seg wx-views" role="tablist" aria-label="Weather views">${VIEWS.map(([k, label]) =>
        `<button role="tab" data-wxview="${k}" class="${k === view ? "on" : ""}" aria-selected="${k === view}">${label}</button>`).join("")}</div>
    </header>
    ${view === "now" ? nowHtml(W) : view === "sky" ? skyHtml(W, state) : view === "aloft" ? aloftHtml(W, state) : reportsHtml(W, state)}
  </div>`;
  el.querySelectorAll("[data-wxview]").forEach((b) => b.addEventListener("click", () => { store("wxview", b.dataset.wxview); renderWeatherTab(...last); }));
  if (view === "now") drawNow(W, state);
  else if (view === "sky") drawSky(el, W, state);
  else if (view === "reports") drawReports(el, W, state);
}

// "Straight down 28L/R", from the server's share of the wind on each runway
function runwayWords(W) {
  const using = W.landing ? W.landing.runways.split("/").map((r) => r.trim()) : [];
  const winds = W.runway_winds || [], w = W.now.wind || {};
  if (!w.speed) return "Calm.";
  const mine = winds.find((r) => r.names.some((x) => using.includes(x)));
  if (!mine) return winds[0] ? `Best into the wind: ${winds[0].runway}.` : "";
  const head = Math.round(mine.head), cross = Math.round(mine.cross);
  if (head < 0) return `A ${-head} kt tailwind on ${mine.runway}${cross ? `, ${cross} across` : ""}.`;
  return cross <= 1 ? `Straight down ${mine.runway}.` : `${head} kt down ${mine.runway}, ${cross} across${mine.gust_cross ? ` (gusts ${Math.round(mine.gust_cross)})` : ""}.`;
}

function nowHtml(W) {
  const n = W.now, w = n.wind || {};
  const metric = (label, v, unit, s) => `<div class="metric"><div class="label">${label}</div><div class="v">${v}${unit ? ` <small>${unit}</small>` : ""}</div><div class="s">${s}</div></div>`;
  const deg = (c) => (c == null ? "–" : Math.round((c * 9) / 5 + 32));
  const spread = n.temp_c == null || n.dew_c == null ? "" : n.temp_c - n.dew_c <= 2 ? "fog or low cloud likely" : `${Math.round((n.temp_c - n.dew_c) * 1.8)}° below the temperature`;
  const layers = (n.clouds || []).filter((c) => c.base != null).map((c) => `${(COVER[c.cover] || c.cover).toLowerCase()} ${num(c.base)}`).join(", ");
  const vis = n.visibility == null ? "–" : n.visibility_plus || n.visibility >= 10 ? `${n.visibility >= 10 ? 10 : Math.round(n.visibility)}+` : n.visibility;
  const using = W.landing ? W.landing.runways.split("/").map((r) => r.trim()) : [];
  const rows = (W.runway_winds || []).map((r) => {
    const use = r.names.some((x) => using.includes(x)), head = Math.round(r.head);
    return `<tr class="${use ? "use" : ""}"><td><span class="use-dot${use ? "" : " off"}"></span><span class="mono">${esc(r.runway)}</span></td>
      <td class="r${head < -2 ? " tail" : ""}">${head >= 0 ? `${head} head` : `${-head} tail`}</td><td class="r">${Math.round(r.cross)}${r.gust_cross ? `<span class="dim"> (${Math.round(r.gust_cross)})</span>` : ""}</td></tr>`;
  }).join("");
  const seen = ((W.flow || {}).seen || []).slice(-1)[0];
  const since = W.landing && seen && seen.dir === W.landing.dir && seen.to > Date.now() / 1000 - 3600 ? ` since ${dateOf(seen.from) === dateOf(Date.now() / 1000) ? "" : `${dateOf(seen.from, { weekday: "short" })} `}${clock(seen.from)}` : "";
  const tfrs = W.tfrs || [];
  return `<div class="wx-now-view">
    <div class="metrics wx-strip">
      ${metric("Wind", w.speed ? w.speed : "Calm", w.speed ? "kt" : "", !w.speed ? "" : w.variable || w.dir == null ? `variable${w.gust ? `, gusting ${w.gust}` : ""}` : `from ${String(w.dir).padStart(3, "0")}° (${compass(w.dir)})${w.gust ? `, gusting ${w.gust}` : ""}`)}
      ${metric("Cloud", n.ceiling == null ? "None" : num(n.ceiling), n.ceiling == null ? "" : "ft", esc(layers || "clear skies"))}
      ${metric("Visibility", vis, "mi", `<span class="catchip"><i class="sw cat-${esc(n.category)}"></i>${esc(n.category || "–")}</span>`)}
      ${metric("Temperature", deg(n.temp_c), "°F", n.temp_c == null ? "" : `${Math.round(n.temp_c)} °C`)}
      ${metric("Dew point", deg(n.dew_c), "°F", spread)}
      ${metric("Humidity", n.humidity ?? "–", n.humidity == null ? "" : "%", "relative humidity")}
      ${metric("Altimeter", n.altimeter_inhg ?? "–", "inHg", esc(W.pressure ? W.pressure.words : n.altimeter_hpa ? `${num(n.altimeter_hpa)} hPa` : ""))}
    </div>
    <div class="wx-grid">
      <section class="wx-runways">
        <figure class="wx-fig" id="fig-wind"><div class="wx-draw" id="wx-rose"></div>
          <figcaption><p class="cap-main">${esc(runwayWords(W))}</p>
            ${rows ? `<table class="rw"><thead><tr><th>Runway</th><th class="r">Head or tail</th><th class="r">Across, kt</th></tr></thead><tbody>${rows}</tbody></table>` : ""}
            <p class="dim">${W.landing ? `Landing ${esc(W.landing.dir)}${since}.` : "No landings seen lately to tell the way the airport is landing."}</p></figcaption></figure>
      </section>
      <section class="wx-trend">
        <h2>The last day and the next</h2>
        <div class="wx-days" id="wx-days"></div>
        <div class="hreadout" id="wx-readout"></div>
      </section>
      <section class="wx-side">
        <div><h2>Coming up</h2>${W.taf ? `<ul class="taf-list ahead">${comingUp(W)}</ul>` : `<p class="dim">No forecast from the airport.</p>`}</div>
        <div><h2>Sun and moon</h2>${sunAndMoon(last[2].home, W)}</div>
        ${tfrs.length ? `<div class="panel-tfr"><h2>Restrictions</h2>${tfrs.map((t) => `<article class="tfr-item${t.active ? " active" : ""}">
          <div class="tfr-top"><b>${esc(t.name || "Flight restriction")}</b>${t.active ? `<span class="tag on">Active</span>` : ""}</div>
          <p>${esc(t.kind)}. ${esc(tfrAlt(t))}${t.dist_nm != null ? `, ${t.dist_nm < 0.5 ? "over the house" : `${t.dist_nm} nm away`}` : ""}. <span class="dim">${esc(tfrWhen(t))}.</span></p></article>`).join("")}</div>` : ""}
      </section>
    </div>
  </div>`;
}

// each forecast period still to come, with the turn of the runways it probably brings
function comingUp(W) {
  const now = Date.now() / 1000, ahead = (W.flow || {}).ahead || [];
  return W.taf.periods.filter((p) => p.to > now).slice(0, 5).map((p) => {
    const turn = !passing(p) && ahead.find((s, i) => i > 0 && s.from >= Math.max(p.from, now) - 60 && s.from < p.to && s.dir !== ahead[i - 1].dir);
    const span = `${clock(p.from)} to ${clock(p.to)}`;
    const when = p.probability ? `${p.probability}% chance${p.change === "TEMPO" ? " at times" : ""}, ${span}`
      : p.change === "TEMPO" ? `At times, ${span}` : p.change === "BECMG" && p.becoming_by > now ? `Becoming, ${clock(Math.max(p.from, now))} to ${clock(p.becoming_by)}`
      : p.from <= now ? `Until ${clock(p.to)}` : `From ${clock(p.from)}`;
    return `<li><span class="when"><b>${esc(when)}</b>${passing(p) ? "" : `<span class="catchip"><i class="sw cat-${esc(p.category)}"></i>${esc(p.category || "–")}</span>`}</span>
      <span>${esc(p.words || "")}${turn ? ` <b class="turn">Probably landing ${esc(turn.dir)} from about ${clock(turn.from)}.</b>` : ""}</span></li>`;
  }).join("");
}

// today's light: the times, a bar from midnight to midnight, the moon, contrails in a line
function sunAndMoon(home, W) {
  const nowMs = Date.now(), k = skyToday(home.lat, home.lon, nowMs);
  const mid = nowMs - minutesOf(new Date(nowMs)) * 60000, p = (ms) => Math.max(0, Math.min(100, ((ms - mid) / 86400000) * 100));
  const span = (a, b, cls) => (a && b && b > a ? `<span class="${cls}" style="left:${p(a)}%;width:${p(b) - p(a)}%"></span>` : "");
  const cell = (label, ms) => `<div>${label}<b>${ms ? esc(timeOf(new Date(ms))) : "–"}</b></div>`;
  const bar = span(mid, k.dawn, "lb-night") + span(k.dawn, k.sunrise, "lb-blue") + span(k.sunrise, k.goldenEnds, "lb-gold")
    + span(k.goldenStarts, k.sunset, "lb-gold") + span(k.sunset, k.dusk, "lb-blue") + span(k.dusk, mid + 86400000, "lb-night") + `<em style="left:${p(nowMs)}%"></em>`;
  return `<div class="sm-times">${cell("Sunrise", k.sunrise)}${cell("Golden hour", k.goldenStarts)}${cell("Sunset", k.sunset)}${cell("Dark", k.dusk)}</div>
    <div class="lightbar" role="img" aria-label="Today's light: night, blue hour, golden hour and day, with now marked">${bar}</div>
    <div class="lightkey"><span>6 AM</span><span>noon</span><span>6 PM</span></div>
    <div class="sm-moon">${moonSvg(26, k.phase, k.lit)}<span><b>${esc(k.phaseName)}</b>, ${Math.round(k.lit * 100)}% lit${k.moonUp ? ", up now" : k.moonrise && k.moonrise > nowMs ? `, rises ${esc(timeOf(new Date(k.moonrise)))}` : ""}</span></div>
    ${W.contrails ? `<p class="dim">${esc(W.contrails.summary)}.</p>` : ""}`;
}

function drawNow(W, state) {
  const n = W.now, el = last[0];
  const fit = getComputedStyle(el.querySelector(".wx-grid")).getPropertyValue("--wx-fit").trim() === "1";
  const rb = $("wx-rose"), [rw, rh] = inner(rb);
  rb.innerHTML = windRose(Math.max(140, Math.min(rw, fit ? rh : 280, 320)), n.wind, runwayHeadings(state), n.words ? n.words.wind : "Wind");
  const box = $("wx-days"), readout = $("wx-readout");
  const g = drawDays(box, W, state.home);
  readAt(box, readout, W, g, null);
  let held = false;
  const tAt = (e) => { const r = box.getBoundingClientRect(), px = e.clientX - r.left; return px < g.px0 ? null : g.t0 + ((Math.min(px, g.px1) - g.px0) / (g.px1 - g.px0)) * (g.t1 - g.t0); };
  box.addEventListener("pointermove", (e) => { if (!held || e.pointerType === "mouse") { held = false; readAt(box, readout, W, g, tAt(e)); } });
  box.addEventListener("pointerdown", (e) => { held = e.pointerType !== "mouse"; readAt(box, readout, W, g, tAt(e)); });
  box.addEventListener("pointerleave", () => { if (!held) readAt(box, readout, W, g, null); });
}
const inner = (el) => { const c = getComputedStyle(el); return [el.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight), el.clientHeight - parseFloat(c.paddingTop) - parseFloat(c.paddingBottom)]; };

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

