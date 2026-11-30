// The Weather tab's Reports: the airport's reports and forecast as sent, each group explained beside
// it (by the server, gather/explain.py); the last day's reports to pick from; a box to paste any
// report into; and the same for the airports around, chosen from a list.
import { esc, num, timeOf, dateOf, api } from "./util.js";

const COVER = { FEW: "Few clouds", SCT: "Scattered", BKN: "Broken", OVC: "Overcast", OVX: "Obscured", VV: "Obscured" };
// what the reader chose, kept through the tab's redraws each minute
const pick = { icao: null, time: null, pasted: "" };
const airportsSeen = new Map();         // icao -> {at, data}
const explained = new Map();            // text -> the server's explanation (or an error)
let current = null;                     // (el, W, state)

// ---------- ceiling and visibility on one ladder ----------
// The four categories are the ladder's rungs, the same height on both sides: the ceiling on the
// left, the visibility on the right, so whichever is lower is the one that sets the category.
const RUNGS = [["VFR", 0.4, 3000, 12000, 5, 10], ["MVFR", 0.22, 1000, 3000, 3, 5], ["IFR", 0.19, 500, 1000, 1, 3], ["LIFR", 0.19, 0, 500, 0, 1]];
export function ladder(width, height, n) {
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


const short = (name) => String(name || "").split(",")[0].replace(/\s+(Intl|International|Arpt|Airport|Muni|Rgnl|Fld)\.?$/i, "");

export function reportsHtml(W, state) {
  const own = W.station, list = (W.airports || []).filter((a) => a.icao !== own);
  if (pick.icao && pick.icao !== own && !list.some((a) => a.icao === pick.icao)) pick.icao = null;
  const opts = [`<option value="${esc(own)}">${esc(own)} · ${esc(short(W.name) || "this airport")}</option>`,
    ...list.map((a) => `<option value="${esc(a.icao)}"${pick.icao === a.icao ? " selected" : ""}>${esc(a.icao)} · ${esc(a.name)}, ${Math.round(a.nm)} nm</option>`)];
  return `<div class="wx-reports">
    <div class="rp-bar"><label for="rp-airport">Reports from</label>
      <select id="rp-airport"${list.length ? "" : " disabled"} title="${list.length ? "The airports around" : "No other airports nearby"}">${opts.join("")}</select>
      <span class="dim" id="rp-note"></span></div>
    <div class="rp-grid">
      <section class="rp-col"><h2 id="rp-rep-title">The latest report</h2><div class="rp-raw mono" id="rp-rep-raw"></div>
        <div class="rp-scroll"><table class="rp-dec" id="rp-rep-dec"></table></div>
        <figure class="wx-fig rp-ladder" id="fig-clouds"><div class="wx-draw" id="rp-ladder"></div>
          <figcaption><p class="cap-main" id="rp-lad-main"></p><p class="dim">The lower of the two sets the flight category.</p></figcaption></figure></section>
      <section class="rp-col"><h2 id="rp-taf-title">The forecast</h2><div class="rp-raw mono" id="rp-taf-raw"></div>
        <div class="rp-scroll"><table class="rp-dec" id="rp-taf-dec"></table></div></section>
      <section class="rp-col"><h2>The last 24 hours</h2><div class="rp-scroll"><div class="rp-hist" id="rp-hist"></div></div>
        <div class="rp-paste"><label for="rp-paste"><b>Decode any report.</b> Paste a METAR or TAF from anywhere.</label>
          <textarea id="rp-paste" rows="3" spellcheck="false" autocomplete="off" placeholder="METAR KSEA 292053Z 18012G22KT 6SM -RA BR BKN014 OVC025 08/06 A2988">${esc(pick.pasted)}</textarea></div></section>
    </div></div>`;
}

export function drawReports(el, W, state) {
  current = [el, W, state];
  const sel = el.querySelector("#rp-airport");
  sel.value = pick.icao || W.station;
  sel.addEventListener("change", () => { pick.icao = sel.value === W.station ? null : sel.value; pick.time = null; show(); });
  const box = el.querySelector("#rp-paste");
  let typing = null;
  box.addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(() => { pick.pasted = box.value.trim(); show(); }, 350); });
  show();
}

// the chosen airport's day: the place's own is in hand; another is asked for, and kept a few minutes
function dayOf(icao, W) {
  if (!icao || icao === W.station) return Promise.resolve(W);
  const kept = airportsSeen.get(icao);
  if (kept && Date.now() - kept.at < 5 * 60000) return Promise.resolve(kept.data);
  return api(`api/airport?icao=${encodeURIComponent(icao)}`).then(async (r) => {
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || "No reports from there.");
    airportsSeen.set(icao, { at: Date.now(), data });
    return data;
  });
}

function explain(text) {
  if (explained.has(text)) return Promise.resolve(explained.get(text));
  return api(`api/decode?text=${encodeURIComponent(text)}`).then(async (r) => {
    const got = r.ok ? await r.json() : { error: (await r.json().catch(() => ({}))).error || "That isn't a report this can read." };
    if (explained.size > 200) explained.clear();
    explained.set(text, got);
    return got;
  });
}

async function show() {
  const [el, W0] = current, $ = (id) => el.querySelector(`#${id}`), note = $("rp-note");
  let W;
  try {
    note.textContent = pick.icao ? "Asking…" : "";
    W = await dayOf(pick.icao, W0);
    note.textContent = "";
  } catch (e) {
    note.textContent = e.message;
    W = W0;
  }
  if (!el.isConnected) return;
  const hist = W.history || [], chosen = hist.find((r) => r.time === pick.time) || hist[hist.length - 1];
  $("rp-hist").innerHTML = hist.slice().reverse().map((r) => `<button type="button" data-t="${r.time}" aria-pressed="${r === chosen && !pick.pasted}">
      <span class="t">${esc(timeOf(r.time))}</span><span class="catchip"><i class="sw cat-${esc(r.category)}"></i>${esc(r.category || "–")}</span>
      <span class="r">${esc((r.raw || "").replace(/^(METAR|SPECI)\s+\S+\s+\S+\s+/, ""))}</span></button>`).join("") || `<p class="dim">No reports in the last day.</p>`;
  $("rp-hist").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { pick.time = +b.dataset.t; pick.pasted = ""; $("rp-paste").value = ""; show(); }));
  const pasted = pick.pasted, isTaf = /^\s*TAF\b/i.test(pasted);
  // the report column: the one pasted, or the one picked
  if (pasted && !isTaf) {
    $("rp-rep-title").textContent = "The report you pasted";
    render($("rp-rep-raw"), $("rp-rep-dec"), await explain(pasted));
    $("fig-clouds").hidden = true;
  } else if (chosen) {
    const latest = chosen === hist[hist.length - 1];
    $("rp-rep-title").textContent = `${latest ? "The latest report" : `The report from ${dateOf(chosen.time) === dateOf(Date.now() / 1000) ? "" : dateOf(chosen.time, { weekday: "short" }) + " "}${timeOf(chosen.time)}`}${pick.icao ? `, ${W.station}` : ""}`;
    render($("rp-rep-raw"), $("rp-rep-dec"), await explain(chosen.raw));
    $("fig-clouds").hidden = false;
    const lb = $("rp-ladder");
    lb.innerHTML = ladder(Math.max(180, lb.clientWidth - 12), Math.max(170, Math.min(230, lb.clientHeight - 12 || 200)), chosen);
    $("rp-lad-main").textContent = `${chosen.ceiling == null ? "No ceiling" : `Ceiling ${num(chosen.ceiling)} ft`}; ${chosen.visibility == null ? "visibility not given" : chosen.visibility_plus || chosen.visibility >= 10 ? "10+ miles" : `${chosen.visibility} miles`}.`;
  }
  // the forecast column: the one pasted, or the airport's
  const taf = W.taf && W.taf.raw;
  $("rp-taf-title").textContent = pasted && isTaf ? "The forecast you pasted" : `The forecast${pick.icao ? `, ${W.station}` : ""}`;
  if (pasted && isTaf) render($("rp-taf-raw"), $("rp-taf-dec"), await explain(pasted));
  else if (taf) render($("rp-taf-raw"), $("rp-taf-dec"), await explain(taf));
  else { $("rp-taf-raw").textContent = ""; $("rp-taf-dec").innerHTML = `<tr><td class="dim">No forecast from this airport.</td></tr>`; }
}

// the report as sent, each group a chip, and its meaning beside it in the table; either one lights the other
function render(raw, table, got) {
  if (!got || got.error) { raw.textContent = ""; table.innerHTML = `<tr><td class="dim">${esc((got && got.error) || "")}</td></tr>`; return; }
  raw.innerHTML = got.groups.map((g, i) => (g.text ? `${g.part === "change" ? "<br>" : ""}<span class="g${g.part === "remarks" ? " rmk" : ""}" data-i="${i}">${esc(g.text)}</span>` : "")).join(" ");
  table.innerHTML = got.groups.map((g, i) => (g.part === "change"
    ? `<tr class="head" data-i="${i}"><td colspan="2">${g.text ? `<span class="mono">${esc(g.text)}</span> · ` : ""}${esc(g.meaning)}</td></tr>`
    : `<tr data-i="${i}"><td class="mono">${esc(g.text)}</td><td${g.meaning ? "" : ' class="dim"'}>${esc(g.meaning || "Not explained here")}</td></tr>`)).join("");
  const light = (i, on) => [raw, table].forEach((p) => p.querySelectorAll(`[data-i="${i}"]`).forEach((e) => e.classList.toggle("hl", on)));
  for (const e of [...raw.querySelectorAll("[data-i]"), ...table.querySelectorAll("[data-i]")]) {
    e.addEventListener("pointerenter", () => light(e.dataset.i, true));
    e.addEventListener("pointerleave", () => light(e.dataset.i, false));
  }
}
