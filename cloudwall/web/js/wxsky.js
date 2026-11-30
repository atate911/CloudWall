// The Weather tab's Sky: a picture of the sky over the airport, looking south, with the cloud at its
// reported heights and amounts (how thick it is is only drawn, never reported), the sun and moon where
// they are, rain and haze; a slider through the last day and the next; and the almanac.
import { esc, num, clamp, timeOf, dateOf, POINTS, sunPosition } from "./util.js";
import { skyToday, moonPosition, moonPhase, moonGlyph, moonSvg } from "./astro.js";
import { span, at, wet } from "./wxtime.js";

const RAD = Math.PI / 180;
const OKTAS = { FEW: 2, SCT: 4, BKN: 6, OVC: 8, OVX: 8, VV: 8 };
const COVER = { FEW: "Few clouds", SCT: "Scattered", BKN: "Broken", OVC: "Overcast", OVX: "Obscured", VV: "Sky hidden" };
const compass = (d) => POINTS[Math.round(d / 22.5) % 16];
const LONG = { N: "north", NNE: "north-northeast", NE: "north-east", ENE: "east-northeast", E: "east", ESE: "east-southeast", SE: "south-east", SSE: "south-southeast",
  S: "south", SSW: "south-southwest", SW: "south-west", WSW: "west-southwest", W: "west", WNW: "west-northwest", NW: "north-west", NNW: "north-northwest" };
const sky = { t: null, timer: null };        // the slider's time (null: now), kept through the tab's redraws

export function skyHtml(W, state) {
  const { t0, t1, now } = span(W);
  const t = sky.t == null ? now : clamp(sky.t, t0, t1);
  return `<div class="wx-sky">
    <section class="sk-main">
      <div class="sk-scene" id="sk-scene"></div>
      <div class="sk-bar">
        <button type="button" class="sk-play" id="sk-play" aria-pressed="${!!sky.timer}" title="Play the two days">${sky.timer ? "❚❚" : "▶"}</button>
        <div class="sk-track"><input type="range" id="sk-time" min="${Math.round(t0)}" max="${Math.round(t1)}" step="900" value="${Math.round(t)}" aria-label="The time shown">
          <div class="sk-cats" id="sk-cats" aria-hidden="true"></div></div>
        <span class="sk-when" id="sk-when"></span>
        <button type="button" class="go" id="sk-now" hidden>Back to now</button>
      </div>
      <p class="sk-cap" id="sk-cap"></p>
    </section>
    <section class="sk-side">${almanac(state.home, W)}</section>
  </div>`;
}

export function drawSky(el, W, state) {
  const { t0, t1, now } = span(W);
  const box = el.querySelector("#sk-scene"), range = el.querySelector("#sk-time"), play = el.querySelector("#sk-play");
  const show = () => {
    const t = sky.t == null ? now : clamp(sky.t, t0, t1);
    range.value = Math.round(t);
    scene(box, W, state, t);
    el.querySelector("#sk-when").textContent = Math.abs(t - now) < 600 ? "Now" : `${dateOf(t, { weekday: "short" })} ${timeOf(t)}`;
    el.querySelector("#sk-now").hidden = Math.abs(t - now) < 600;
    el.querySelector("#sk-cap").innerHTML = caption(W, state.home, t, now);
  };
  // the flight categories under the slider, as on the Weather view's chart
  const x = (v) => ((clamp(v, t0, t1) - t0) / (t1 - t0)) * 100;
  const runs = [...W.history.map((m, i) => [Math.max(m.time, t0), i < W.history.length - 1 ? W.history[i + 1].time : now, m.category, ""]),
    ...((W.taf || {}).periods || []).filter((p) => !p.probability && p.change !== "TEMPO" && p.to > now).map((p) => [Math.max(p.from, now), p.to, p.category, " fc"])];
  el.querySelector("#sk-cats").innerHTML = runs.filter(([a, b]) => b > t0).map(([a, b, c, fc]) => `<i class="cat-fill cat-${esc(c)}${fc}" style="left:${x(a)}%;width:${Math.max(0.2, x(b) - x(a))}%"></i>`).join("")
    + `<b style="left:${x(now)}%"></b>`;
  range.addEventListener("input", () => { sky.t = +range.value; show(); });
  el.querySelector("#sk-now").addEventListener("click", () => { stop(); sky.t = null; show(); });
  play.addEventListener("click", () => {
    if (sky.timer) { stop(); play.textContent = "▶"; play.setAttribute("aria-pressed", "false"); return; }
    play.textContent = "❚❚";
    play.setAttribute("aria-pressed", "true");
    sky.t = sky.t == null || sky.t >= t1 - 900 ? t0 : sky.t;
    sky.timer = setInterval(() => {
      if (!box.isConnected) return stop();
      sky.t = sky.t + 1200 > t1 ? t0 : sky.t + 1200;
      show();
    }, 90);
  });
  show();
}
function stop() { clearInterval(sky.timer); sky.timer = null; }

// ---------- the picture ----------
const hex = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
const mix = (a, b, f) => { const p = hex(a), q = hex(b); return `rgb(${p.map((v, i) => Math.round(v + (q[i] - v) * clamp(f, 0, 1))).join(",")})`; };
const mixHex = (a, b, f) => { const p = hex(a), q = hex(b); return "#" + p.map((v, i) => Math.round(v + (q[i] - v) * clamp(f, 0, 1)).toString(16).padStart(2, "0")).join(""); };
// the sky's colours by the sun's height: top and horizon
const SKY = [[-18, "#070d1c", "#101a30"], [-10, "#0d1730", "#1f2d4d"], [-5, "#22345c", "#a56e62"], [0, "#3d5a8a", "#e6a46f"], [6, "#5677a6", "#f0c995"], [14, "#5b8dc4", "#bdd4e8"], [40, "#4f86c2", "#c4dbee"]];
function skyColours(el) {
  for (let i = 1; i < SKY.length; i++) if (el <= SKY[i][0]) { const [a, t1, h1] = SKY[i - 1], [b, t2, h2] = SKY[i], f = (el - a) / (b - a); return [mixHex(t1, t2, f), mixHex(h1, h2, f)]; }
  return el < SKY[0][0] ? [SKY[0][1], SKY[0][2]] : [SKY[SKY.length - 1][1], SKY[SKY.length - 1][2]];
}
const seeded = (n) => { let s = (n * 9301 + 49297) % 233280 || 1; return () => (s = (s * 9301 + 49297) % 233280) / 233280; };

function scene(box, W, state, t) {
  const width = box.clientWidth, height = Math.max(200, box.clientHeight), home = state.home;
  const c = at(W, t), r = c ? c.rec : W.now;
  const sun = sunPosition(t * 1000, home.lat, home.lon), moon = moonPosition(t * 1000, home.lat, home.lon), ph = moonPhase(t * 1000);
  const yH = Math.round(height * 0.86), top = 6;
  const ax = (az) => ((az - 90) / 180) * width;                 // looking south: east on the left, west on the right
  const ey = (el) => yH - (el / 60) * (yH - top);
  const fy = (ft) => yH - (Math.min(ft, 13000) / 13000) * (yH - top - 14);
  const layers = (r.clouds || []).filter((q) => q.base != null && OKTAS[q.cover]);
  const cover = Math.max(0, ...layers.map((q) => OKTAS[q.cover])) / 8;
  let [tc, hc] = skyColours(sun.el);
  const grey = sun.el > 0 ? "#9aa4b0" : "#2a3140";
  tc = mixHex(tc, grey, cover * 0.75); hc = mixHex(hc, grey, cover * 0.6);
  const light = clamp((sun.el + 6) / 16, 0, 1), gold = sun.el > -3 && sun.el < 8 ? 1 - Math.abs(sun.el - 2) / 6 : 0;
  let s = `<defs><linearGradient id="sk-air" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${tc}"/><stop offset="1" stop-color="${hc}"/></linearGradient>
    <radialGradient id="sk-glow"><stop offset="0" stop-color="#fff6d8" stop-opacity=".9"/><stop offset="1" stop-color="#ffd88a" stop-opacity="0"/></radialGradient></defs>
    <rect width="${width}" height="${yH}" fill="url(#sk-air)"/>`;
  // stars, on a dark night (behind any cloud)
  if (sun.el < -10) {
    const rnd = seeded(7), n = Math.round(width / 9);
    for (let i = 0; i < n; i++) s += `<circle cx="${(rnd() * width).toFixed(1)}" cy="${(top + rnd() * (yH - top) * 0.85).toFixed(1)}" r="${(0.5 + rnd() * 0.9).toFixed(2)}" fill="#fff" opacity="${(0.35 + rnd() * 0.5) * (1 - cover * 0.8)}"/>`;
  }
  // the sun and the moon where they are, when in front of us
  const body = (p, draw, name) => {
    if (p.el < -2) return "";
    if (p.az < 85 || p.az > 275) return `<text class="sk-note" x="${width - 8}" y="${top + 14 + (name === "Moon" ? 14 : 0)}" text-anchor="end">${name} up in the ${LONG[compass(p.az)]}, behind you</text>`;
    const x = ax(p.az), y = ey(Math.max(p.el, 0));
    return draw(x, y) + `<text class="sk-label" x="${x}" y="${y - 16}" text-anchor="middle">${p.el < 1 ? `${name} on the horizon` : `${name}, ${Math.round(p.el)}° up`}</text>`;
  };
  s += body(sun, (x, y) => `<circle cx="${x}" cy="${y}" r="34" fill="url(#sk-glow)" opacity="${1 - cover * 0.8}"/><circle cx="${x}" cy="${y}" r="9" fill="#fff3c4" opacity="${1 - cover * 0.6}"/>`, "Sun");
  s += body(moon, (x, y) => `<g class="moon" transform="translate(${x} ${y})" opacity="${1 - cover * 0.6}">${moonGlyph(8, ph.phase, ph.fraction)}</g>`, "Moon");
  // the cloud: each layer at its base, its amount as gaps; drifting with the wind as the clock moves
  const w = r.wind || {}, drift = w.speed && w.dir != null ? -Math.sin(((w.dir + 180) % 360) * RAD) * w.speed : 0;
  const cloudFill = mix(mixHex("#4b5567", "#f5f7f9", light), "#f4c9a4", gold * 0.55), shade = mix("#2c3443", "#b9c3ce", light);
  for (const q of [...layers].sort((a, b) => b.base - a.base)) {
    const y = fy(q.base), th = 16 + OKTAS[q.cover] * 3, rnd = seeded(q.base + OKTAS[q.cover]), step = 64;
    const off = ((((t / 3600) * drift * 6) % step) + step) % step;
    let g = "";
    if (OKTAS[q.cover] >= 8) g += `<rect x="0" y="${y - th * 0.7}" width="${width}" height="${th * 0.7}" fill="${cloudFill}"/>`;
    for (let x0 = -step * 2; x0 < width + step * 2; x0 += step) {
      const cx = x0 + off + rnd() * 20, pw = 50 + rnd() * 60, keep = rnd() < OKTAS[q.cover] / 8 + 0.05;
      if (!keep) continue;
      g += `<ellipse cx="${cx}" cy="${y - th * 0.3}" rx="${pw * 0.55}" ry="${th * 0.32}" fill="${cloudFill}"/><ellipse cx="${cx - pw * 0.18}" cy="${y - th * 0.6}" rx="${pw * 0.3}" ry="${th * 0.42}" fill="${cloudFill}"/>`
        + `<ellipse cx="${cx + pw * 0.16}" cy="${y - th * 0.72}" rx="${pw * 0.32}" ry="${th * 0.48}" fill="${cloudFill}"/><ellipse cx="${cx}" cy="${y - th * 0.08}" rx="${pw * 0.5}" ry="${th * 0.12}" fill="${shade}" opacity=".35"/>`;
    }
    s += `<g class="sk-cloud" opacity="${0.94 - (OKTAS[q.cover] < 4 ? 0.1 : 0)}">${g}</g>`;
  }
  // rain or snow from the lowest cloud; haze and mist near the ground
  const v = wet(r.weather), low = layers.length ? Math.min(...layers.map((q) => q.base)) : null;
  if (v >= 0.6) {
    const rnd = seeded(3), n = Math.round((width / 7) * v), y0 = low != null ? fy(low) : top, slant = drift * 0.8, snow = /snow/.test(r.weather || "");
    for (let i = 0; i < n; i++) {
      const x = rnd() * width, y = y0 + rnd() * (yH - y0), len = 9 + rnd() * 8;
      s += snow ? `<circle cx="${x}" cy="${y}" r="1.3" fill="#e9eef5" opacity=".8"/>` : `<line x1="${x}" y1="${y}" x2="${x + slant * 0.6}" y2="${y + len}" stroke="#c7d6e8" stroke-width="1" opacity=".55"/>`;
    }
  }
  const vis = r.visibility == null ? 10 : r.visibility;
  if (vis < 7 || v === 0.35) {
    const thick = clamp((7 - vis) / 7, 0.15, 0.85);
    s += `<linearGradient id="sk-haze" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#d7dde4" stop-opacity="0"/><stop offset="1" stop-color="#d7dde4" stop-opacity="${thick}"/></linearGradient>
      <rect y="${yH - (yH - top) * (0.25 + thick * 0.5)}" width="${width}" height="${(yH - top) * (0.25 + thick * 0.5)}" fill="url(#sk-haze)"/>`;
  }
  // the ground, the airfield on it, and where we're looking
  s += `<rect y="${yH}" width="${width}" height="${height - yH}" fill="${mix("#141b17", "#4b5a4a", light)}"/>`;
  s += `<path d="M${width * 0.3},${height} L${width * 0.47},${yH + 3} L${width * 0.53},${yH + 3} L${width * 0.7},${height} Z" fill="${mix("#20282a", "#6d7774", light)}" opacity=".8"/>`;
  for (const [az, l] of [[90, "East"], [135, "SE"], [180, "South"], [225, "SW"], [270, "West"]]) s += `<text class="sk-dir" x="${clamp(ax(az), 18, width - 18)}" y="${yH + 13}" text-anchor="middle">${l}</text>`;
  for (const ft of [3000, 6000, 9000, 12000]) s += `<text class="sk-ht" x="5" y="${fy(ft) + 3}">${num(ft)} ft</text>`;
  for (const q of layers) s += `<text class="sk-layer" x="${width - 8}" y="${fy(q.base) + 13}" text-anchor="end">${esc(COVER[q.cover] || q.cover)} ${num(q.base)} ft</text>`;
  box.innerHTML = `<svg class="sk-svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(captionText(W, home, t))}">${s}</svg>`;
}

function captionText(W, home, t) {
  const c = at(W, t), r = c ? c.rec : W.now, rep = !c || c.kind === "report";
  const sun = sunPosition(t * 1000, home.lat, home.lon);
  const words = rep ? (r.words ? r.words.summary : "") : `${r.category || ""}${r.words ? `, ${r.words}` : ""}`;
  const sunWords = sun.el > 0 ? `Sun ${Math.round(sun.el)}° up in the ${LONG[compass(sun.az)]}` : sun.el > -6 ? "Twilight" : "Night";
  return `${words}. ${sunWords}.`;
}
function caption(W, home, t, now) {
  const c = at(W, t), rep = !c || c.kind === "report";
  const when = Math.abs(t - now) < 600 ? "Now" : rep ? `Report, ${dateOf(c.rec.time, { weekday: "short" })} ${timeOf(c.rec.time)}` : `Forecast for ${dateOf(t, { weekday: "short" })} ${timeOf(t)}`;
  return `<b>${esc(when)}:</b> ${esc(captionText(W, home, t))}`;
}

// ---------- the almanac ----------
const hm = (ms) => { const m = Math.round(ms / 60000); return `${Math.floor(m / 60)} h ${m % 60} min`; };
function almanac(home, W) {
  const nowMs = Date.now(), k = skyToday(home.lat, home.lon, nowMs), y = skyToday(home.lat, home.lon, nowMs - 86400000), n = skyToday(home.lat, home.lon, nowMs + 86400000);
  const at_ = (ms) => (ms ? esc(timeOf(new Date(ms))) : "–"), day = (ms) => (ms ? esc(dateOf(new Date(ms), { weekday: "short", month: "short", day: "numeric" })) : "–");
  const change = k.daylight && y.daylight ? (k.daylight - y.daylight) / 1000 : null;
  const changeWords = change == null ? "" : Math.abs(change) < 30 ? ", about the same as yesterday"
    : `, ${Math.abs(change) >= 60 ? `${Math.floor(Math.abs(change) / 60)} min ` : ""}${Math.round(Math.abs(change) % 60)} s ${change > 0 ? "longer" : "shorter"} than yesterday`;
  const row = (label, v) => `<div><dt>${label}</dt><dd>${v}</dd></div>`;
  return `<h2>Today</h2>
    <p class="alm-lead">${k.daylight ? `${hm(k.daylight)} of daylight${changeWords}.` : "No sunrise or sunset today."}</p>
    <dl class="alm">${row("First light", at_(k.dawn))}${row("Sunrise", at_(k.sunrise))}${row("Sunset", at_(k.sunset))}${row("Last light", at_(k.dusk))}
      ${row("Golden hour", `until ${at_(k.goldenEnds)}, and from ${at_(k.goldenStarts)}`)}${row("Blue hour", `${at_(k.dawn)} to ${at_(k.blueEnds)}, and ${at_(k.blueStarts)} to ${at_(k.dusk)}`)}
      ${row("Tomorrow", `sunrise ${at_(n.sunrise)}, sunset ${at_(n.sunset)}`)}</dl>
    <h2>The moon</h2>
    <div class="sm-moon">${moonSvg(30, k.phase, k.lit)}<span><b>${esc(k.phaseName)}</b>, ${Math.round(k.lit * 100)}% lit${k.moonUp ? ", up now" : ""}</span></div>
    <dl class="alm">${row("Rises", at_(k.moonrise))}${row("Sets", at_(k.moonset))}${row("Full moon", day(k.nextFull))}${row("New moon", day(k.nextNew))}</dl>
    <h2>Contrails</h2>${contrailStrip(W.contrails)}`;
}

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
