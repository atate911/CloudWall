// The Scanner tab, and the scanner button beside the settings: the VHF radio from the wall.
//   Listen: this screen plays each call as it comes in, in order, a few seconds after it ends (the
//     stations send whole calls), skipping channels muted here.
//   The channels listened to, each with its light, its last hour and who is probably on it now.
//   The aircraft on the flight card and the channel it is probably on, to listen to it alone.
//   The log of calls: filtered by channel, each with its outline, to play or save.
//   What it listens to (folded away): every channel, a group, or channels picked by hand.
// What is worked out (the guesses, the outlines, the sparklines) is the server's (/api/radio);
// what is this screen's alone (listening, mutes, volume) is kept here.
import { $, esc, store } from "./util.js";

export const SCANNER_ICON = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 7.2V2.8"/><rect x="6.5" y="7.2" width="11" height="14" rx="2"/><path d="M9.3 10.6h5.4"/><circle cx="12" cy="16.3" r="2.1"/></svg>`;
const POLL_S = 6, LIVE_POLL_S = 2, STALE_S = 120, FRESH_S = 45;

let S = null, busy = false, err = "", making = false, setupOpen = false;
let log = [], older = true, filter = "";
let hero = null;
const listen = { on: false, queue: [], now: null, audio: null, url: null };
let manual = null;                  // a call played by hand: {id, audio, url}

const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" });
const ago = (s) => s < 60 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} days ago`;
const mutes = () => { try { return new Set(JSON.parse(store("scanMute") || "[]")); } catch { return new Set(); } };
const volume = () => { const v = parseFloat(store("scanVol")); return Number.isFinite(v) ? v : 0.8; };
const chan = (mhz) => S && S.channels.find((c) => c.mhz === mhz);

// -- talking to the server ---------------------------------------------------------------------------
async function ask(body, query = "") {
  const r = await fetch(`api/radio${query}`, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const got = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(got.error || `CloudWall said ${r.status}`);
  return got;
}

function take(got, fresh) {
  S = got;
  const known = new Set(log.map((c) => c.id));
  const added = got.calls.filter((c) => !known.has(c.id));
  log = [...added, ...log].sort((a, b) => b.id - a.id).slice(0, 800);
  if (fresh && listen.on) hear(added);
}

async function change(body) {
  busy = true; err = ""; paint(true);
  try { take(await ask(body, `?after=${maxId()}`), true); making = false; } catch (e) { err = e.message; }
  busy = false; paint(true);
}

const maxId = () => log.length ? log[0].id : 0;

/** The tab opened, or the button's once-a-minute look. */
export async function loadScanner() {
  const first = `?since=${Math.floor(Date.now() / 1000 - 3600)}&limit=500`;
  try { take(await ask(null, log.length ? `?after=${maxId()}&limit=100` : first), log.length > 0); } catch { /* the next try */ }
  paint(!$("sc-setup")?.childElementCount);
}

/** The aircraft the flight card shows, from the app's state: its likely channel is said here. */
export function setScannerHero(h) {
  const was = hero && hero.hex;
  hero = h ? { hex: h.hex, callsign: (h.callsign || "").trim(), flight: h.route?.flight || "" } : null;
  if ((hero && hero.hex) !== was && $("scan")?.closest(".view.active")) paintLive();
}

// -- listening ---------------------------------------------------------------------------------------
function hear(calls) {
  const muted = mutes();
  for (const c of [...calls].sort((a, b) => a.id - b.id)) if (!muted.has(c.mhz)) listen.queue.push(c);
  next();
}

function next() {
  if (!listen.on || listen.now || manual) return;
  const now = (S && S.now) || Date.now() / 1000;
  listen.queue = listen.queue.filter((c) => now - c.end < STALE_S);       // a backlog after a gap isn't news
  const c = listen.queue.shift();
  if (!c) { paintNow(); return; }
  listen.now = c;
  paintButton();
  fetchAudio(c.id).then((url) => {
    if (listen.now !== c) { URL.revokeObjectURL(url); return; }
    listen.url = url;
    listen.audio = document.createElement("audio");
    listen.audio.src = url;
    listen.audio.volume = volume();
    listen.audio.ontimeupdate = paintProgress;
    listen.audio.onended = listen.audio.onerror = () => done(c);
    analyse(listen.audio);
    return listen.audio.play();
  }).catch(() => done(c));
  paintLive();
}

function done(c) {
  if (listen.now !== c) return;
  if (listen.url) URL.revokeObjectURL(listen.url);
  listen.now = listen.audio = listen.url = null;
  paintButton();
  next();
  paintLive();
}

function setListening(on) {
  listen.on = on;
  listen.queue = [];
  if (!on && listen.now) { listen.audio?.pause(); done(listen.now); }
  paintLive();
}

// The live trace and the meter: the playing call's own audio, through one analyser for the page.
const scope = { ctx: null, an: null, buf: null, raf: 0 };
function analyse(audio) {
  try {
    if (!scope.ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      scope.ctx = new AC();
      scope.an = scope.ctx.createAnalyser();
      scope.an.fftSize = 1024;
      scope.an.connect(scope.ctx.destination);
      scope.buf = new Float32Array(scope.an.fftSize);
    }
    if (scope.ctx.state === "suspended") scope.ctx.resume();
    scope.ctx.createMediaElementSource(audio).connect(scope.an);
  } catch { return; }             // no analyser: the call still plays, without the trace
  cancelAnimationFrame(scope.raf);
  const frame = () => {
    const a = (manual && manual.audio) || listen.audio;
    if (!a || a.paused) { drawScope(null); return; }
    drawScope(scope.an);
    scope.raf = requestAnimationFrame(frame);
  };
  scope.raf = requestAnimationFrame(frame);
}

function drawScope(an) {
  const cv = $("sc-scope"), meter = $("sc-meter");
  let level = 0;
  if (an) {
    an.getFloatTimeDomainData(scope.buf);
    level = Math.sqrt(scope.buf.reduce((s, v) => s + v * v, 0) / scope.buf.length);
  }
  if (cv) {
    const w = cv.clientWidth, h = cv.clientHeight, dpr = window.devicePixelRatio || 1;
    if (cv.width !== Math.round(w * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
    const g = cv.getContext("2d"), css = getComputedStyle(cv);
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    g.strokeStyle = css.borderTopColor;
    g.lineWidth = 1;
    g.beginPath(); g.moveTo(0, h / 2); g.lineTo(w, h / 2); g.stroke();
    if (an) {
      g.strokeStyle = css.color;
      g.lineWidth = 1.6;
      g.beginPath();
      const n = scope.buf.length, gain = Math.min(6, 0.35 / Math.max(level, 0.02));      // a quiet call still fills the trace
      for (let i = 0; i < n; i += 2) {
        const px = i / (n - 1) * w, py = h / 2 - Math.max(-1, Math.min(1, scope.buf[i] * gain)) * (h / 2 - 2);
        if (i) g.lineTo(px, py); else g.moveTo(px, py);
      }
      g.stroke();
    }
  }
  if (meter) {
    const lit = Math.round(Math.min(1, Math.max(0, (20 * Math.log10(level || 1e-6) + 48) / 42)) * meter.children.length);
    [...meter.children].forEach((seg, i) => seg.classList.toggle("on", i < lit));
  }
  const needle = document.querySelector(".sc-band .bs-ch.live");
  if (needle) needle.setAttribute("y2", (47 - 18 - Math.min(1, level * 4) * 18).toFixed(1));
}

async function fetchAudio(id) {
  const r = await fetch(`api/radio/calls/${id}`);
  if (!r.ok) throw new Error(`CloudWall said ${r.status}`);
  return URL.createObjectURL(await r.blob());
}

function playByHand(id) {
  const was = manual && manual.id;
  if (manual) { manual.audio?.pause(); if (manual.url) URL.revokeObjectURL(manual.url); manual = null; }
  if (was === id) { next(); paintLive(); return; }
  if (listen.now) { listen.audio?.pause(); listen.queue.unshift(listen.now); listen.now = listen.audio = null; }   // back in the queue
  manual = { id };
  paintLive();
  fetchAudio(id).then((url) => {
    if (!manual || manual.id !== id) { URL.revokeObjectURL(url); return; }
    manual.url = url;
    manual.audio = document.createElement("audio");
    manual.audio.src = url;
    manual.audio.volume = volume();
    manual.audio.ontimeupdate = paintProgress;
    manual.audio.onended = () => { if (manual && manual.id === id) { URL.revokeObjectURL(url); manual = null; next(); paintLive(); } };
    analyse(manual.audio);
    return manual.audio.play();
  }).catch(() => { manual = null; err = "That call couldn't be played"; paintLive(); });
}

// -- words -------------------------------------------------------------------------------------------
const KIND = { tower: "Tower", ground: "Ground", clearance: "Clearance delivery", atis: "ATIS", approach: "Approach", departure: "Departure",
  center: "Center", ctaf: "Common traffic", unicom: "Unicom", weather: "Weather", guard: "Guard", fss: "Flight service" };

function said() {
  if (!S.set_up) return "No channels yet: add them on the control board's Radio page.";
  const run = S.stations.filter((s) => s.running).map((s) => s.station);
  if (!S.on) return run.length ? "The station stops listening within 20 seconds." : "Turn it on to have the station listen.";
  if (run.length) return `On ${run.join(" and ")}, ${S.mode === "scan" ? "hopping between the channels" : "every channel in its slice at once"}.`;
  if (!S.stations.length) return "No station has a stick given to the radio: the control board's Stations page gives one.";
  const st = S.stations[0].state || "starting";
  return st === "off" || st === "ready, and off" ? "The station starts listening within 20 seconds." : `${S.stations[0].station}: ${st}.`;
}

function status() {
  if (!S.set_up || !S.on) return ["off", "Off"];
  if (S.stations.some((s) => s.running)) return ["on", "Receiving"];
  return S.stations.some((s) => s.stops || /stopping|can't|isn't/.test(s.state || "")) ? ["trouble", "Not receiving"] : ["wait", "Starting"];
}

function listeningTo() {
  if (S.group) return `the ${S.group} group`;
  if (S.picked.length === 1) return `${S.picked[0]} ${chan(S.picked[0])?.name || ""} alone`.replace(/ +alone/, " alone");
  if (S.picked.length) return `${S.picked.length} channels you chose`;
  return "every channel";
}

const len = (s) => s < 60 ? `${Math.max(1, Math.round(s))} s` : `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
const heroMhz = () => (hero && S && S.aircraft.find((a) => a.hex === hero.hex)?.mhz[0]) || null;
const tone = (mhz, kind) => kind === "guard" ? "guard" : mhz === heroMhz() ? "hero" : "";
const playing = () => listen.now || (manual && log.find((c) => c.id === manual.id)) || null;
const shortName = (c) => c.name.replace(/^[A-Z0-9]{2,4} /, "") || c.name;

/** The aircraft probably on a channel, the one on the flight card first and marked. */
function whoOn(mhz) {
  const c = chan(mhz);
  if (!c || !c.likely.length) return "";
  const lead = hero && heroMhz() === mhz ? (hero.callsign || "") : "";
  const names = [...new Set([lead, ...c.likely].filter(Boolean))];
  return names.slice(0, 3).map((n) => n === lead ? `<b class="hero">${esc(n)}</b>` : esc(n)).join(", ") + (names.length > 3 ? ` and ${names.length - 3} more` : "");
}

// -- drawing -----------------------------------------------------------------------------------------
function paintButton() {
  const b = $("btn-scan");
  if (!b) return;
  b.hidden = !S || !S.set_up;
  if (!S) return;
  b.classList.toggle("on", S.on);
  b.classList.toggle("live", status()[0] === "on");
  b.classList.toggle("playing", !!(listen.now || manual));
  b.setAttribute("aria-pressed", String(S.on));
  b.title = S.on ? `Scanner on: listening to ${listeningTo()}. Tap to turn it off` : "Scanner off. Tap to turn it on";
  b.disabled = busy || !S.may_change;
  const n = $("n-scan");
  if (n) n.textContent = S.on ? "on" : "";
}

function outline(peaks, id, cls = "") {
  if (!peaks) return `<span class="sc-wave none ${cls}"></span>`;
  return `<svg class="sc-wave ${cls}" data-wave="${id}" viewBox="0 0 96 24" preserveAspectRatio="none" aria-hidden="true">${peaks.map((p, i) => {
    const h = Math.max(1.2, p * 0.22);
    return `<rect data-i="${i}" x="${i * 2 + 0.3}" y="${(12 - h / 2).toFixed(1)}" width="1.4" height="${h.toFixed(1)}"/>`;
  }).join("")}</svg>`;
}

function head() {
  const [cls, word] = status();
  const last = log[0];
  return `<header class="sc-headline">
      <div class="sc-state ${cls}"><span class="sc-lamp"></span><div><h1>${word}</h1><p>${esc(said())}</p></div></div>
      <label class="sc-onoff"><span>Scanner</span><button class="sc-switch" role="switch" aria-checked="${S.on}" aria-label="Scanner" data-on ${S.may_change && S.set_up && !busy ? "" : "disabled"}><span class="knob"></span></button></label>
    </header>
    <dl class="sc-figs">
      <div><dt>Listening to</dt><dd>${esc(listeningTo().replace(/^the /, ""))}</dd><dd class="s">${S.channels.filter((c) => c.listening).length} of ${S.channels.length} channels</dd></div>
      <div><dt>Calls today</dt><dd>${S.today}</dd><dd class="s">${S.channels.reduce((n, c) => n + c.calls, 0)} in the last hour</dd></div>
      <div><dt>Last call</dt><dd>${last ? esc(ago(S.now - last.end)) : "None yet"}</dd><dd class="s">${last ? `${esc(last.mhz)} ${esc(last.channel)}` : "&nbsp;"}</dd></div>
    </dl>`;
}

/** The airband, 118 to 137 MHz, as an instrument's scale: each channel a needle (taller for those
 *  listened to), the slice each stick hears framed in the mark's brackets, the one playing raised
 *  by its live level. */
const LO = 118, HI = 137;
function bandScope() {
  const x = (mhz) => 10 + (mhz - LO) / (HI - LO) * 980, p = playing();
  let s = `<line class="bs-base" x1="10" y1="48" x2="990" y2="48"/>`;
  for (let m = LO; m <= HI; m += 0.5) {
    const major = m % 2 === 0, whole = m % 1 === 0;
    s += `<line class="bs-tick" x1="${x(m)}" y1="48" x2="${x(m)}" y2="${major ? 54 : whole ? 52 : 50.5}"/>`;
    if (major) s += `<text class="bs-lab" x="${x(m)}" y="70" text-anchor="${m === LO ? "start" : "middle"}">${m}</text>`;
  }
  for (const sl of S.slices || []) {
    const a = x(sl.lo / 1e6), b = x(sl.hi / 1e6), k = 5;
    s += `<path class="bs-slice" d="M${a + k},10H${a}V18M${b - k},10H${b}V18M${a},40V46H${a + k}M${b},40V46H${b - k}"/>`;
    s += `<rect class="bs-slice-fill" x="${a}" y="10" width="${b - a}" height="36"/>`;
  }
  for (const c of S.channels) {
    const live = p && p.mhz === c.mhz, cls = `bs-ch ${c.listening ? "on" : ""} ${live ? "live" : ""} ${tone(c.mhz, c.kind)}`;
    const h = live ? 34 : c.listening ? 22 : 10;
    s += `<line class="${cls}" data-mhz="${esc(c.mhz)}" x1="${x(+c.mhz).toFixed(1)}" y1="47" x2="${x(+c.mhz).toFixed(1)}" y2="${47 - h}"><title>${esc(c.mhz)} ${esc(c.name)}</title></line>`;
    if (live) s += `<text class="bs-now" x="${x(+c.mhz).toFixed(1)}" y="7" text-anchor="middle">${esc(c.mhz)}</text>`;
  }
  return `<svg class="sc-band" viewBox="0 0 1000 74" role="img" aria-label="The airband from 118 to 137 MHz, with the channels on it${(S.slices || []).length ? " and the part the stick hears" : ""}">${s}</svg>`;
}

function readout() {
  const c = playing();
  if (c) {
    const ch = chan(c.mhz), who = whoOn(c.mhz);
    return `<section class="sc-readout live ${tone(c.mhz, c.kind)}" aria-live="polite">${bandScope()}
      <p class="sc-ro-what"><span class="sc-lamp"></span>${listen.now ? "Playing as the calls come in" : "Playing a call from the log"}</p>
      <div class="sc-ro-main"><b class="sc-freq">${esc(c.mhz)}</b><span class="sc-ro-name">${esc(ch ? ch.name : c.channel)}<small>${esc(KIND[c.kind] || "")}</small></span>
        <span class="sc-meter" id="sc-meter" aria-hidden="true">${"<i></i>".repeat(14)}</span></div>
      <canvas class="sc-scope" id="sc-scope" aria-hidden="true"></canvas>
      ${outline(c.peaks, c.id, "big")}
      <p class="sc-ro-foot"><span>Began ${clock(c.ts)}</span><span id="sc-time">${len(c.end - c.ts)}</span>${who ? `<span class="sc-ro-who">Probably ${who}</span>` : ""}</p>
    </section>`;
  }
  if (listen.on) {
    const n = S.channels.filter((c) => c.listening && !mutes().has(c.mhz)).length;
    return `<section class="sc-readout waiting">${bandScope()}
      <p class="sc-ro-what"><span class="sc-lamp"></span>Listening</p>
      <div class="sc-ro-main"><b class="sc-freq dim">–––.–––</b><span class="sc-ro-name">Waiting for the next call<small>on ${n} channel${n === 1 ? "" : "s"}${mutes().size ? `, ${mutes().size} muted here` : ""}${listen.queue.length ? `; ${listen.queue.length} to play` : ""}</small></span></div>
    </section>`;
  }
  const last = log[0];
  if (!last) return `<section class="sc-readout idle">${bandScope()}<div class="sc-ro-main"><b class="sc-freq dim">–––.–––</b><span class="sc-ro-name">No calls yet<small>Each call appears here a few seconds after it ends.</small></span></div></section>`;
  return `<section class="sc-readout idle">${bandScope()}
    <p class="sc-ro-what">Last call, ${esc(ago(S.now - last.end))}</p>
    <div class="sc-ro-main"><b class="sc-freq">${esc(last.mhz)}</b><span class="sc-ro-name">${esc(last.channel)}<small>${esc(KIND[last.kind] || "")}, ${len(last.end - last.ts)} at ${clock(last.ts)}</small></span></div>
    ${outline(last.peaks, last.id, "big")}
  </section>`;
}

function transport() {
  const groups = [{ name: "", label: "All channels" }, ...S.groups.map((g) => ({ name: g.name, label: g.name }))];
  const chosen = !S.group && S.picked.length;
  return `<div class="sc-transport">
      <button class="sc-primary ${listen.on ? "on" : ""}" data-listen aria-pressed="${listen.on}">${listen.on ? "Stop listening" : "Listen"}</button>
      <button class="sc-tool" data-skip ${listen.now ? "" : "disabled"}>Skip</button>
      <button class="sc-tool" data-play="${log[0] ? log[0].id : ""}" ${log[0] ? "" : "disabled"}>Replay last</button>
      <label class="sc-vol"><span>Volume</span><input type="range" min="0" max="1" step="0.05" value="${volume()}" data-vol></label>
    </div>
    ${listen.on ? "" : `<p class="sc-hint">Listen plays each call on this screen as it comes in, a few seconds after it ends.</p>`}
    <div class="sc-listen-to"><span class="sc-lbl">Listen to</span>
      <div class="seg sc-seg" role="group" aria-label="Listen to">${groups.map((g) => `<button data-group="${esc(g.name)}" class="${!chosen && S.group === g.name ? "on" : ""}" ${S.may_change && !busy ? "" : "disabled"}>${esc(g.label)}</button>`).join("")}${chosen ? `<button class="on" data-setup>${S.picked.length === 1 ? `${esc(S.picked[0])} alone` : `${S.picked.length} chosen`}</button>` : ""}</div>
      <button class="sc-link" data-setup>${setupOpen ? "Done" : "Edit groups"}</button></div>`;
}

function bank() {
  const muted = mutes(), now = S.now, p = playing();
  const only = !S.group && S.picked.length === 1 ? S.picked[0] : null;
  return `<section class="sc-bank"><h2>Channels</h2><table class="sc-tbl bank"><thead><tr><th></th><th colspan="2">Channel</th><th class="num">Last heard</th><th class="num">This hour</th><th></th></tr></thead><tbody>${S.channels.map((c) => {
    const state = p && p.mhz === c.mhz ? "now" : c.last && now - c.last < FRESH_S ? "fresh" : "";
    const who = whoOn(c.mhz);
    return `<tr class="${c.listening ? "" : "off"} ${muted.has(c.mhz) ? "muted" : ""} ${tone(c.mhz, c.kind)} ${filter === c.mhz ? "picked" : ""}">
      <td class="lamp"><span class="sc-lamp ${state}"></span></td>
      <td class="f"><button data-filter="${esc(c.mhz)}" title="Show only its calls">${esc(c.mhz)}</button></td>
      <td class="nm"><span>${esc(c.name)}</span>${who ? `<small>Probably ${who}</small>` : c.listening ? "" : `<small>Not listened to now</small>`}</td>
      <td class="num">${c.last ? esc(ago(now - c.last).replace(" ago", "")) : "–"}</td>
      <td class="num">${c.calls || "–"}</td>
      <td class="act"><button class="sc-tog ${only === c.mhz ? "on" : ""}" data-only="${esc(c.mhz)}" aria-pressed="${only === c.mhz}" title="Have the station listen to this channel alone" ${S.may_change && !busy ? "" : "disabled"}>Only</button><button class="sc-tog ${muted.has(c.mhz) ? "on" : ""}" data-mute="${esc(c.mhz)}" aria-pressed="${muted.has(c.mhz)}" title="Keep it out of this screen's speaker">Mute</button></td>
    </tr>`;
  }).join("")}</tbody></table></section>`;
}

function lanes() {
  const end = S.now, start = end - 3600, p = playing();
  const inHour = new Set(log.filter((c) => c.end >= start).map((c) => c.mhz));
  const shown = S.channels.filter((c) => c.listening || inHour.has(c.mhz));
  if (!shown.length) return "";
  const x = (t) => Math.max(0, Math.min(600, (t - start) / 3600 * 600));
  const rows = shown.map((c) => {
    const marks = log.filter((k) => k.mhz === c.mhz && k.end >= start).map((k) =>
      `<rect class="${p && p.id === k.id ? "now" : ""}" data-play="${k.id}" x="${x(k.ts).toFixed(1)}" y="3" width="${Math.max(1.6, x(k.end) - x(k.ts)).toFixed(1)}" height="14"><title>${esc(c.mhz)} ${esc(c.name)}, ${clock(k.ts)}, ${len(k.end - k.ts)}</title></rect>`).join("");
    return `<div class="sc-lane ${tone(c.mhz, c.kind)} ${c.listening ? "" : "off"}"><button class="sc-lane-name" data-filter="${esc(c.mhz)}"><b>${esc(c.mhz)}</b> ${esc(shortName(c))}</button>
      <svg viewBox="0 0 600 20" preserveAspectRatio="none" aria-hidden="true"><line x1="0" y1="10" x2="600" y2="10"/>${marks}</svg></div>`;
  }).join("");
  const ticks = [60, 45, 30, 15, 0].map((m) => `<span style="left:${(600 - m * 10) / 6}%">${m ? `${m} min` : "Now"}</span>`).join("");
  return `<section class="sc-hour"><h2>The last hour</h2><div class="sc-lanes">${rows}<div class="sc-axis"><span class="sc-lane-name"></span><div>${ticks}</div></div></div>
    <p class="sc-hint">Each mark is a call, as long as it lasted. Tap one to hear it.</p></section>`;
}

function calls() {
  const rows = log.filter((c) => !filter || c.mhz === filter).slice(0, filter ? 200 : 60);
  const p = playing();
  const chips = `<div class="seg sc-seg small" role="group" aria-label="Show the calls of">${[["", "All"], ...S.channels.filter((c) => log.some((k) => k.mhz === c.mhz)).map((c) => [c.mhz, c.mhz])].map(([m, l]) =>
    `<button data-filter="${esc(m)}" class="${filter === m ? "on" : ""}">${esc(l)}</button>`).join("")}</div>`;
  const body = rows.length ? `<table class="sc-tbl calls"><thead><tr><th>Time</th><th>Channel</th><th class="w">Outline</th><th class="num">Length</th><th class="num">Level</th><th></th></tr></thead><tbody>${rows.map((c) =>
    `<tr class="${p && p.id === c.id ? "now" : ""} ${tone(c.mhz, c.kind)}">
      <td class="t">${clock(c.ts)}</td>
      <td class="ch"><b>${esc(c.mhz)}</b> ${esc(c.channel)}</td>
      <td class="w">${outline(c.peaks, c.id)}</td>
      <td class="num">${len(c.end - c.ts)}</td>
      <td class="num">${c.level != null ? `${Math.round(c.level)} dB` : "–"}</td>
      <td class="act"><button class="sc-tog" data-play="${c.id}">${manual && manual.id === c.id ? "Stop" : "Play"}</button><a class="sc-tog" href="api/radio/calls/${c.id}" download="${esc(c.mhz)}-${new Date(c.ts * 1000).toISOString().slice(0, 19).replace(/[-:T]/g, "")}" title="Save the recording">Save</a></td></tr>`).join("")}</tbody></table>`
    : `<p class="sc-hint">${filter ? `No calls on ${esc(filter)} yet.` : "No calls yet. Each appears here a few seconds after it ends."}</p>`;
  return `<section class="sc-log"><h2>Calls</h2>${chips}${body}${older && log.length ? `<button class="sc-tool" data-older>Show earlier calls</button>` : ""}</section>`;
}

function paintLive() {
  const box = $("sc-live");
  if (!box || !S) return;
  const keep = box.querySelector(".sc-log .sc-tbl-wrap, .sc-right")?.scrollTop;
  box.innerHTML = `<div class="sc-left">${head()}${err ? `<p class="sc-err" role="alert">${esc(err)}</p>` : ""}${readout()}${transport()}<div id="sc-setup-slot"></div>${bank()}</div>
    <div class="sc-right">${lanes()}${calls()}</div>`;
  const slot = $("sc-setup-slot"), setup = $("sc-setup");
  if (slot && setup) slot.replaceWith(setup);
  if (keep) box.querySelector(".sc-right").scrollTop = keep;
  paintProgress();
}

function paintProgress() {
  const a = (manual && manual.audio) || listen.audio, time = $("sc-time");
  if (!a) return;
  const d = Number.isFinite(a.duration) ? a.duration : 0, frac = d ? a.currentTime / d : 0;
  if (time) time.textContent = `${Math.floor(a.currentTime)} of ${Math.round(d)} s`;
  const id = (manual && manual.id) || (listen.now && listen.now.id);
  for (const wave of document.querySelectorAll(`[data-wave="${id}"]`)) {
    const n = Math.floor(frac * wave.childElementCount);
    for (const r of wave.children) r.classList.toggle("done", +r.dataset.i < n);
  }
}

function paintNow() { if ($("sc-live")) paintLive(); }

function paintSetup() {
  const box = $("sc-setup");
  if (!box || !S) return;
  box.hidden = !setupOpen;
  if (!setupOpen) return;
  const can = S.may_change && !busy;
  const groups = S.groups.map((g) => `<li><b>${esc(g.name)}</b><span>${g.channels.map((m) => `${esc(m)} ${esc(chan(m) ? shortName(chan(m)) : "")}`).join(", ")}</span>
      ${can ? `<button class="sc-tog" data-del="${esc(g.name)}">Delete</button>` : ""}</li>`).join("");
  const maker = making ? `<form class="sc-make" id="sc-make">
      <label class="sc-lbl" for="sc-gname">The group's name</label><input id="sc-gname" name="name" maxlength="40" placeholder="Towers, Tower and ground…" required>
      <div class="sc-ticks">${S.channels.map((c) => `<label><input type="checkbox" value="${esc(c.mhz)}"><b>${esc(c.mhz)}</b> ${esc(c.name)}</label>`).join("")}</div>
      <div class="sc-acts"><button class="sc-primary">Save the group</button><button type="button" class="sc-tool" data-cancel>Cancel</button></div></form>`
    : can && S.channels.length ? `<button class="sc-tool" data-make>New group</button>` : "";
  const picks = `<div class="sc-ticks">${S.channels.map((c) => `<label><input type="checkbox" data-tick="${esc(c.mhz)}" ${!S.group && S.picked.includes(c.mhz) ? "checked" : ""} ${can ? "" : "disabled"}><b>${esc(c.mhz)}</b> ${esc(c.name)}</label>`).join("")}</div>`;
  box.innerHTML = `${!S.may_change ? `<p class="sc-hint">Sign in on the control board (/admin) to change the scanner from this screen.</p>` : ""}
    <h3>Groups</h3>${groups ? `<ul class="sc-glist">${groups}</ul>` : `<p class="sc-hint">None yet: a group is a few channels heard together, such as both towers.</p>`}${maker}
    <h3>Or choose channels for now</h3><p class="sc-hint">Ticked channels are scanned in place of a group. None ticked: every channel.</p>${picks}`;
}

function paint(setup) {
  paintButton();
  const box = $("scan");
  if (!box || !box.closest(".view.active")) return;
  if (!S) { box.innerHTML = `<p class="sc-hint">The scanner isn't answering.</p>`; return; }
  if (!$("sc-live")) { box.innerHTML = `<div class="sc-live" id="sc-live"></div><div class="sc-setup" id="sc-setup" hidden></div>`; setup = true; }
  if (setup) paintSetup();
  paintLive();
}

// -- taps --------------------------------------------------------------------------------------------
async function loadOlder() {
  const oldest = log.length ? log[log.length - 1].id : 0;
  try {
    const got = await ask(null, `?before=${oldest}&limit=40${filter ? `&freq=${encodeURIComponent(filter)}` : ""}`);
    if (got.calls.length < 40) older = false;
    const known = new Set(log.map((c) => c.id));
    log = [...log, ...got.calls.filter((c) => !known.has(c.id))].sort((a, b) => b.id - a.id);
  } catch (e) { err = e.message; }
  paintLive();
}

export function startScanner() {
  const btn = $("btn-scan");
  if (btn) {
    btn.innerHTML = SCANNER_ICON;
    btn.addEventListener("click", () => { if (S) change({ on: !S.on }); });
  }
  const box = $("scan");
  box.addEventListener("click", (e) => {
    const t = e.target;
    if (t.closest("[data-on]")) return change({ on: !S.on });
    if (t.closest("[data-listen]")) return setListening(!listen.on);
    if (t.closest("[data-setup]")) { setupOpen = !setupOpen; making = false; paintSetup(); return paintLive(); }
    if (t.closest("[data-skip]")) { listen.audio?.pause(); return listen.now && done(listen.now); }
    const mute = t.closest("[data-mute]");
    if (mute) {
      const m = mutes();
      if (m.has(mute.dataset.mute)) m.delete(mute.dataset.mute); else m.add(mute.dataset.mute);
      store("scanMute", JSON.stringify([...m]));
      listen.queue = listen.queue.filter((c) => !m.has(c.mhz));
      return paintLive();
    }
    const f = t.closest("[data-filter]");
    if (f) { filter = filter === f.dataset.filter ? "" : f.dataset.filter; older = true; return paintLive(); }
    if (t.closest("[data-older]")) return loadOlder();
    const del = t.closest("[data-del]");
    if (del) return change({ groups: S.groups.filter((g) => g.name !== del.dataset.del), ...(S.group === del.dataset.del ? { group: "" } : {}) });
    const pick = t.closest("[data-group]");
    if (pick) return change({ group: pick.dataset.group });
    if (t.closest("[data-make]")) { making = true; return paintSetup(); }
    if (t.closest("[data-cancel]")) { making = false; return paintSetup(); }
    const only = t.closest("[data-only]");
    if (only) return change(S.picked.length === 1 && S.picked[0] === only.dataset.only ? { group: "" } : { picked: [only.dataset.only] });
    const p = t.closest("[data-play]");
    if (p && p.dataset.play) playByHand(+p.dataset.play);
  });
  box.addEventListener("input", (e) => {
    if (!e.target.matches("[data-vol]")) return;
    store("scanVol", e.target.value);
    for (const a of [listen.audio, manual && manual.audio]) if (a) a.volume = +e.target.value;
  });
  // ticking channels: those ticked are scanned in place of a group (none, or all of them: every channel)
  box.addEventListener("change", (e) => {
    if (!e.target.closest("[data-tick]")) return;
    const want = [...box.querySelectorAll("[data-tick]:checked")].map((c) => c.dataset.tick);
    change(want.length && want.length < S.channels.length ? { picked: want } : { group: "" });
  });
  box.addEventListener("submit", (e) => {
    e.preventDefault();
    const f = e.target, name = f.name.value.trim(), chans = [...f.querySelectorAll("input[type=checkbox]:checked")].map((c) => c.value);
    if (!chans.length) { err = "Tick at least one channel for the group"; return paintLive(); }
    change({ groups: [...S.groups, { name, channels: chans }], group: name });
  });
  loadScanner();
  // asked every LIVE_POLL_S while this screen listens, POLL_S while the tab is open, once a minute otherwise
  let n = 0;
  setInterval(() => {
    n += 1;
    if (document.hidden && !listen.on) return;
    const open = !!$("scan")?.closest(".view.active");
    const every = listen.on ? 1 : open ? POLL_S / LIVE_POLL_S : 60 / LIVE_POLL_S;
    if (n % every === 0 && !busy) poll();
  }, LIVE_POLL_S * 1000);
}

async function poll() {
  try { take(await ask(null, `?after=${maxId()}&limit=100`), true); } catch { return; }
  paintButton();
  if ($("scan")?.closest(".view.active")) paintLive();
  if (!making && !$("sc-setup")?.contains(document.activeElement)) paintSetup();
}
