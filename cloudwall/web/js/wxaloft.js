// The Weather tab's Aloft view: the wind and temperature by height as the aircraft measured them in the
// last half hour (the server's `aloft`), against the standard atmosphere and the forecast's contrail
// levels; aircraft losing GPS nearby (`gps`), and those flying circles. What it says is the server's.
import { esc, num, ident } from "./util.js";

const TOP_FT = 45000, T_LO = -65, T_HI = 25;
const W = 560, H = 380, PAD_T = 14, PAD_B = 30, X_WIND = 92, X_T0 = 230, X_T1 = W - 16;

const yOf = (ft) => PAD_T + (1 - Math.min(ft, TOP_FT) / TOP_FT) * (H - PAD_T - PAD_B);
const xOf = (c) => X_T0 + ((Math.max(T_LO, Math.min(T_HI, c)) - T_LO) / (T_HI - T_LO)) * (X_T1 - X_T0);
const isa = (ft) => Math.max(-56.5, 15 - 1.98 * ft / 1000);

function profile(bands, levels) {
  let s = "";
  for (const l of levels || []) {                        // the forecast's contrail levels, behind
    if (l.state === "none") continue;
    s += `<rect class="al-trail ${l.state}" x="${X_T0}" y="${yOf(l.ft + 1500)}" width="${X_T1 - X_T0}" height="${yOf(l.ft - 1500) - yOf(l.ft + 1500)}"/>`;
  }
  for (let ft = 0; ft <= TOP_FT; ft += 5000) {
    s += `<line class="al-grid" x1="${X_WIND - 60}" x2="${X_T1}" y1="${yOf(ft)}" y2="${yOf(ft)}"/>` +
      `<text class="al-tick" x="4" y="${yOf(ft) + 4}">${ft ? `${ft / 1000}k` : "0"}</text>`;
  }
  for (let c = -60; c <= 20; c += 20) s += `<text class="al-tick" x="${xOf(c)}" y="${H - 10}" text-anchor="middle">${c}°</text>`;
  const std = Array.from({ length: 46 }, (_, i) => `${xOf(isa(i * 1000)).toFixed(1)},${yOf(i * 1000).toFixed(1)}`).join(" ");
  s += `<polyline class="al-std" points="${std}"/>`;
  const temps = bands.filter((b) => b.temp_c != null);
  if (temps.length > 1) s += `<polyline class="al-temp" points="${temps.map((b) => `${xOf(b.temp_c).toFixed(1)},${yOf(b.ft).toFixed(1)}`).join(" ")}"/>`;
  for (const b of bands) {
    const y = yOf(b.ft);
    if (b.temp_c != null) s += `<circle class="al-dot" cx="${xOf(b.temp_c)}" cy="${y}" r="4"><title>${b.temp_c}°C at ${num(b.ft)} ft</title></circle>`;
    if (b.wind_kt != null) {
      // an arrow the way the wind blows, longer the stronger
      const len = 10 + Math.min(1, b.wind_kt / 150) * 34, to = ((b.wind_dir + 180) % 360) * Math.PI / 180;
      const dx = Math.sin(to) * len / 2, dy = -Math.cos(to) * len / 2;
      s += `<line class="al-arrow" x1="${X_WIND - dx}" y1="${y - dy}" x2="${X_WIND + dx}" y2="${y + dy}" marker-end="url(#al-head)"/>` +
        `<text class="al-kt" x="${X_WIND + 30}" y="${y + 4}">${num(b.wind_kt)} kt</text>`;
    }
  }
  return `<svg class="al-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Wind and temperature by height, as aircraft measured them">
    <defs><marker id="al-head" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0,0 L10,5 L0,10 z"/></marker></defs>
    <text class="al-head" x="${X_WIND}" y="${PAD_T - 2}" text-anchor="middle">Wind</text>
    <text class="al-head" x="${(X_T0 + X_T1) / 2}" y="${PAD_T - 2}" text-anchor="middle">Temperature</text>${s}</svg>`;
}

function rows(bands) {
  return bands.slice().reverse().map((b) => `<tr><td class="mono">${num(b.ft)}</td>
    <td class="r">${b.wind_kt != null ? `${String(b.wind_dir).padStart(3, "0")}° ${num(b.wind_kt)} kt` : "–"}</td>
    <td class="r">${b.temp_c != null ? `${b.temp_c}°C` : "–"}</td>
    <td class="r${b.isa_c > 0 ? " warm" : b.isa_c < 0 ? " cold" : ""}">${b.isa_c != null ? `${b.isa_c > 0 ? "+" : ""}${b.isa_c}` : "–"}</td>
    <td class="r dim">${b.n}</td></tr>`).join("");
}

export function aloftHtml(W, state) {
  const a = W.aloft, gps = state.gps, circling = (state.aircraft || []).filter((x) => x.circling);
  const gpsHtml = gps ? `<div class="al-gps${gps.likely ? " likely" : ""}"><h2>GPS</h2>
      <p>${esc(gps.words || `All ${gps.of} aircraft in range that send their position's accuracy have kept it over the last ten minutes.`)}</p></div>` : "";
  const circHtml = circling.length ? `<div class="al-circ"><h2>Flying circles</h2><ul>${circling.map((x) =>
      `<li><b>${esc(ident(x))}</b> ${x.circling.turns === 1 ? "a full circle" : `${x.circling.turns} full circles`} to the ${esc(x.circling.dir)}${x.alt != null ? `, ${num(x.alt)} ft` : ""}</li>`).join("")}</ul>
      <p class="dim">In the last ten minutes: holding, or circling over something.</p></div>` : "";
  if (!a) {
    return `<div class="wx-aloft-view"><div class="al-empty"><h2>Wind and temperature aloft</h2>
      <p>No aircraft has reported the wind or temperature in the last half hour. Airliners and business jets say them when ground radars ask, so this fills in with the traffic.</p></div>${gpsHtml}${circHtml}</div>`;
  }
  const levels = (W.contrails || {}).levels;
  return `<div class="wx-aloft-view">
    <section class="al-fig"><h2>Wind and temperature aloft</h2>
      <p class="cap-main">${esc(a.words || "")}</p>
      ${profile(a.bands, levels)}
      <p class="dim small">Measured by ${a.aircraft} aircraft in the last half hour, each band 3,000 ft deep. Dashed: the standard atmosphere.${levels ? " Shaded: where the forecast says contrails form (darker, long-lasting)." : ""}</p></section>
    <section class="al-side">
      <table class="rw al-table"><thead><tr><th>Height, ft</th><th class="r">Wind</th><th class="r">Temp</th><th class="r">Than standard</th><th class="r">Aircraft</th></tr></thead><tbody>${rows(a.bands)}</tbody></table>
      ${gpsHtml}${circHtml}
    </section></div>`;
}
