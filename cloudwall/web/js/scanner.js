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
let hero = null, traffic = [];
let view = store("scanView") === "time" ? "time" : "air", zoom = 3600;
const ON_AIR_S = 20;
// ATIS and the weather never stop: the station keeps them only when they are all that is listened to,
// and the tape, the summary and Listen leave them out
const BROADCAST = new Set(["atis", "weather"]);
const broadcastOnly = () => S && S.channels.filter((c) => c.listening).every((c) => BROADCAST.has(c.kind));              // a call this recent is still "on the air" over the radar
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
export function setScannerHero(h, aircraft) {
  const was = hero && hero.hex;
  hero = h ? { hex: h.hex, callsign: (h.callsign || "").trim(), flight: h.ident || h.route?.flight || "" } : null;
  traffic = aircraft || [];
  if (!$("scan")?.closest(".view.active")) return;
  if ((hero && hero.hex) !== was) paintLive();
  else if (view === "air") paintCanvas();
}

// -- listening ---------------------------------------------------------------------------------------
function hear(calls) {
  const muted = mutes(), all = broadcastOnly();
  for (const c of [...calls].sort((a, b) => a.id - b.id)) if (!muted.has(c.mhz) && (all || !BROADCAST.has(c.kind))) listen.queue.push(c);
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
  paintOnAir();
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

// the owner is told what to do; anyone else, only how it stands
function said() {
  const owner = S.may_change;
  if (!S.set_up) return owner ? "No channels yet: add them on the control board's Radio page." : "The scanner isn't set up yet.";
  const run = S.stations.filter((s) => s.running).map((s) => s.station);
  if (!S.on) return run.length ? "The station stops listening within 20 seconds." : owner ? "Turn it on to have the station listen." : "The scanner is off.";
  if (run.length) return `On ${run.join(" and ")}, ${S.mode === "scan" ? "hopping between the channels" : "every channel in its slice at once"}.`;
  if (!S.stations.length) return owner ? "No station has a stick given to the radio: the control board's Stations page gives one." : "The scanner isn't receiving right now.";
  const st = S.stations[0].state || "starting";
  if (st === "off" || st === "ready, and off") return "The station starts listening within 20 seconds.";
  return owner ? `${S.stations[0].station}: ${st}.` : "The scanner isn't receiving right now.";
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
  paintOnAir();
}

function outline(peaks, id, cls = "") {
  if (!peaks) return `<span class="sc-wave none ${cls}"></span>`;
  return `<svg class="sc-wave ${cls}" data-wave="${id}" viewBox="0 0 96 24" preserveAspectRatio="none" aria-hidden="true">${peaks.map((p, i) => {
    const h = Math.max(1.2, p * 0.22);
    return `<rect data-i="${i}" x="${i * 2 + 0.3}" y="${(12 - h / 2).toFixed(1)}" width="1.4" height="${h.toFixed(1)}"/>`;
  }).join("")}</svg>`;
}

function status_() {
  const [cls, word] = status();
  return `<header class="sc-state ${cls}"><span class="sc-lamp"></span><div><h1>${word}</h1><p>${esc(said())}</p></div>
    <button class="sc-switch" role="switch" aria-checked="${S.on}" aria-label="Scanner" title="Scanner ${S.on ? "on" : "off"}" data-on ${S.may_change && S.set_up && !busy ? "" : "disabled"}><span class="knob"></span></button></header>`;
}

/** The airband, 118 to 137 MHz, as an instrument's scale: each channel a needle (taller for those
 *  listened to), the slice each stick hears framed in the mark's brackets, the one playing raised
 *  by its live level. */
const LO = 118, HI = 137;
function bandScope() {
  const x = (mhz) => 8 + (mhz - LO) / (HI - LO) * 584, p = playing();
  let s = `<line class="bs-base" x1="8" y1="48" x2="592" y2="48"/>`;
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
  return `<svg class="sc-band" viewBox="0 0 600 74" role="img" aria-label="The airband from 118 to 137 MHz, with the channels on it${(S.slices || []).length ? " and the part the stick hears" : ""}">${s}</svg>`;
}

/** What is on the air: the band, the frequency, the call's outline and level, who is probably talking. */
function readout() {
  const c = playing();
  if (c) {
    const ch = chan(c.mhz), who = whoOn(c.mhz);
    return `<section class="sc-readout live ${tone(c.mhz, c.kind)}" aria-live="polite">${bandScope()}
      <p class="sc-ro-what"><span class="sc-lamp"></span>${listen.now ? "Playing as the calls come in" : "Playing a call from the log"}<span id="sc-time" class="sc-ro-time"></span></p>
      <div class="sc-ro-main"><b class="sc-freq">${esc(c.mhz)}</b><span class="sc-ro-name">${esc(ch ? ch.name : c.channel)}<small>${esc(KIND[c.kind] || "")}, began ${clock(c.ts)}</small></span>
        <span class="sc-meter" id="sc-meter" aria-hidden="true">${"<i></i>".repeat(14)}</span></div>
      <canvas class="sc-scope" id="sc-scope" aria-hidden="true"></canvas>
      ${outline(c.peaks, c.id, "big")}
      <p class="sc-ro-who">${who ? `Probably ${who}` : "No aircraft to guess for this channel"}</p>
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
  return `<div class="sc-transport">
      <button class="sc-primary ${listen.on ? "on" : ""}" data-listen aria-pressed="${listen.on}">${listen.on ? "Stop listening" : "Listen"}</button>
      <button class="sc-tool" data-skip ${listen.now ? "" : "disabled"}>Skip</button>
      <button class="sc-tool" data-play="${log[0] ? log[0].id : ""}" ${log[0] ? "" : "disabled"}>Replay last</button>
      <label class="sc-vol" title="Volume, on this screen"><span class="sr">Volume</span><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="M15.5 9a4 4 0 0 1 0 6"/></svg><input type="range" min="0" max="1" step="0.05" value="${volume()}" data-vol></label>
    </div>
    ${listen.on ? "" : `<p class="sc-hint">Listen plays each call on this screen as it comes in, a few seconds after it ends.</p>`}`;
}

function heroLine() {
  if (!hero || !S) return "";
  const m = heroMhz(), c = m && chan(m), who = esc(hero.flight || hero.callsign || "The aircraft on the card");
  if (!c) return "";
  const only = !S.group && S.picked.length === 1 && S.picked[0] === m;
  return `<p class="sc-heroline"><span><b class="hero">${who}</b>, on the flight card, is probably on <b>${esc(m)}</b> ${esc(shortName(c))}.</span>
    ${S.may_change && !only ? `<button class="sc-tool small" data-only="${esc(m)}">Listen to it alone</button>` : ""}</p>`;
}

function spark(vals) {
  const top = Math.max(8, ...vals);
  return `<svg class="sc-spark" viewBox="0 0 96 20" preserveAspectRatio="none" aria-hidden="true">${vals.map((v, i) =>
    `<rect x="${i * 8 + 0.5}" y="${(19 - 17 * v / top).toFixed(1)}" width="6" height="${Math.max(0.8, 17 * v / top).toFixed(1)}"/>`).join("")}</svg>`;
}

/** The channels: choose all, a group or by hand above; each row its lamp, last hour and who's on it. */
function channels() {
  const muted = mutes(), now = S.now, p = playing();
  const groups = [{ name: "", label: "All" }, ...S.groups.map((g) => ({ name: g.name, label: g.name }))];
  const chosen = !S.group && S.picked.length;
  const only = !S.group && S.picked.length === 1 ? S.picked[0] : null;
  const seg = `<div class="seg sc-seg small" role="group" aria-label="The station listens to">${groups.map((g) => `<button data-group="${esc(g.name)}" class="${!chosen && S.group === g.name ? "on" : ""}" ${S.may_change && !busy ? "" : "disabled"}>${esc(g.label)}</button>`).join("")}${chosen ? `<button class="on" data-setup>${S.picked.length === 1 ? `${esc(S.picked[0])} alone` : `${S.picked.length} by hand`}</button>` : ""}</div>`;
  const rows = S.channels.map((c) => {
    const state = p && p.mhz === c.mhz ? "now" : c.last && now - c.last < FRESH_S ? "fresh" : "";
    const who = whoOn(c.mhz);
    const ground = BROADCAST.has(c.kind) ? "Kept only when it is chosen alone (Only): it never stops"
      : !who && (c.kind === "ground" || c.kind === "clearance") && c.listening ? "On the ground: no positions" : "";
    return `<li class="${c.listening ? "" : "off"} ${muted.has(c.mhz) ? "muted" : ""} ${tone(c.mhz, c.kind)} ${state} ${filter === c.mhz ? "picked" : ""}">
      <span class="sc-lamp ${state}"></span>
      <button class="sc-ch" data-filter="${esc(c.mhz)}" title="Show only its calls"><b>${esc(c.mhz)}</b><span>${esc(shortName(c))}</span>
        <small>${c.calls ? `${c.calls} this hour, last ${esc(ago(now - c.last))}` : c.last ? `last ${esc(ago(now - c.last))}` : c.listening ? "Not heard yet" : "Not listened to now"}</small></button>
      ${spark(c.spark)}
      <span class="sc-who">${who || esc(ground)}</span>
      <span class="sc-acts"><button class="sc-tog ${only === c.mhz ? "on" : ""}" data-only="${esc(c.mhz)}" aria-pressed="${only === c.mhz}" title="Have the station listen to this channel alone" ${S.may_change && !busy ? "" : "disabled"}>Only</button><button class="sc-tog ${muted.has(c.mhz) ? "on" : ""}" data-mute="${esc(c.mhz)}" aria-pressed="${muted.has(c.mhz)}" title="Keep it out of this screen's speaker">Mute</button></span></li>`;
  }).join("");
  return `<section class="sc-chans"><div class="sc-chans-head"><h2>Channels</h2>${seg}<button class="sc-link" data-setup>${setupOpen ? "Done" : "Edit"}</button></div>
    <div id="sc-setup-slot"></div><ul>${rows}</ul></section>`;
}

// -- the canvas: the airspace, or the timeline --------------------------------------------------------
const VIEW_W = 1000, VIEW_H = 640, REACH_NM = 22;

function sector(cx, cy, r0, r1, a0, a1) {
  const pt = (r, a) => [cx + r * Math.sin(a * Math.PI / 180), cy - r * Math.cos(a * Math.PI / 180)];
  if (a1 - a0 >= 359.9) return r0 ? `M${cx - r1},${cy}a${r1},${r1} 0 1 0 ${2 * r1},0a${r1},${r1} 0 1 0 ${-2 * r1},0ZM${cx - r0},${cy}a${r0},${r0} 0 1 1 ${2 * r0},0a${r0},${r0} 0 1 1 ${-2 * r0},0Z`
    : `M${cx - r1},${cy}a${r1},${r1} 0 1 0 ${2 * r1},0a${r1},${r1} 0 1 0 ${-2 * r1},0Z`;
  const large = a1 - a0 > 180 ? 1 : 0, [x1, y1] = pt(r1, a0), [x2, y2] = pt(r1, a1);
  if (!r0) return `M${cx},${cy}L${x1.toFixed(1)},${y1.toFixed(1)}A${r1},${r1} 0 ${large} 1 ${x2.toFixed(1)},${y2.toFixed(1)}Z`;
  const [x3, y3] = pt(r0, a1), [x4, y4] = pt(r0, a0);
  return `M${x1.toFixed(1)},${y1.toFixed(1)}A${r1},${r1} 0 ${large} 1 ${x2.toFixed(1)},${y2.toFixed(1)}L${x3.toFixed(1)},${y3.toFixed(1)}A${r0},${r0} 0 ${large} 0 ${x4.toFixed(1)},${y4.toFixed(1)}Z`;
}

/** The airspace as a chart: each channel drawn as its place (a tower's circle, approach's ring, the
 *  airfield for ground), each aircraft with the channel it is probably on, the place of the call
 *  playing lit and its probable talkers bracketed. */
function airspace() {
  const m = S.map || {}, main = (m.airports || {})[m.main], c0 = main || m.home;
  if (!c0 || c0.lat == null) return `<p class="sc-hint">Where the channels are isn't known: set the place's airport.</p>`;
  const k = VIEW_H / (2 * REACH_NM), cos = Math.cos(c0.lat * Math.PI / 180);
  const P = (lat, lon) => [VIEW_W / 2 + (lon - c0.lon) * 60 * cos * k, VIEW_H / 2 - (lat - c0.lat) * 60 * k];
  const f = (n) => n.toFixed(1);
  const p = playing(), live = p ? p.mhz : null, talking = talkingNow() || new Set();
  let s = "";
  for (let nm = -40; nm <= 40; nm += 5) {
    s += `<line class="as-grid" x1="${f(VIEW_W / 2 + nm * k)}" y1="0" x2="${f(VIEW_W / 2 + nm * k)}" y2="${VIEW_H}"/><line class="as-grid" x1="0" y1="${f(VIEW_H / 2 + nm * k)}" x2="${VIEW_W}" y2="${f(VIEW_H / 2 + nm * k)}"/>`;
  }
  // the places, by airport and kind
  // drawn as places: towers, approach and departure, ground, and the common frequency of a field with no
  // tower; the rest (clearance, ATIS, weather, unicom, ops) listed in the corner
  const byPlace = {}, listed = [];
  const towered = new Set(S.channels.filter((c) => c.kind === "tower").map((c) => (m.of || {})[c.mhz] || m.main));
  for (const c of S.channels) {
    if (c.kind === "guard") continue;
    const code = (m.of || {})[c.mhz] || m.main;
    const kind = c.kind === "departure" ? "approach" : c.kind;
    const placed = ["tower", "approach", "ground", "center"].includes(kind) || ((kind === "ctaf" || kind === "unicom") && !towered.has(code));
    if (placed) (byPlace[`${code}|${kind}`] ||= []).push(c);
    else listed.push(c);
  }
  let places = "", labels = "";
  const cls = (c) => `as-place ${c.listening ? "" : "off"} ${c.mhz === live ? "on" : ""} ${tone(c.mhz, c.kind)}`;
  const stack = {};                     // the small places' labels, a column beside their airport
  for (const [key, list] of Object.entries(byPlace)) {
    const [code, kind] = key.split("|"), apt = (m.airports || {})[code];
    if (!apt) continue;
    const [x, y] = P(apt.lat, apt.lon), n = list.length;
    list.forEach((c, i) => {
      const a0 = 360 * i / n - 180 / n, a1 = 360 * (i + 1) / n - 180 / n, mid = (a0 + a1) / 2;
      const at = (r, a) => [x + r * Math.sin(a * Math.PI / 180), y - r * Math.cos(a * Math.PI / 180)];
      let d = "", lab = null, anchor = "middle";
      const beside = () => { const row = stack[code] = (stack[code] || 0) + 1; anchor = "end"; return [x - 5 * k - 12, y - 8 + (row - 1) * 17]; };
      if (kind === "tower") { d = sector(x, y, 0, 5 * k, a0, a1); lab = at(5 * k + (mid > 90 && mid < 270 ? 18 : 8), mid); }
      else if (kind === "approach") { d = sector(x, y, 5 * k, 18 * k, a0, a1); lab = at(15 * k, n > 1 ? mid : 45); }
      else if (kind === "ground") { const h = 1.1 * k; d = `M${f(x - h)},${f(y - h)}h${f(2 * h)}v${f(2 * h)}h${f(-2 * h)}Z`; lab = beside(); }
      else if (kind === "ctaf" || kind === "unicom") { d = sector(x, y, 0, 3 * k, a0, a1); lab = at(3 * k + 14, 180); }
      else if (kind === "center") { d = `M0,0H${VIEW_W}V${f(1.6 * k)}H0Z`; lab = [VIEW_W / 2, 1.6 * k - 6]; }
      else { const [qx, qy] = at(1.9 * k, 200 + i * 35); d = `M${f(qx - 5)},${f(qy - 5)}h10v10h-10Z`; lab = beside(); }
      places += `<path class="${cls(c)} k-${esc(kind)}" data-ch="${esc(c.mhz)}" d="${d}"/>`;
      if (lab) labels += `<text class="as-plabel ${c.mhz === live ? "on" : ""} ${c.listening ? "" : "off"}" x="${f(lab[0])}" y="${f(lab[1])}" text-anchor="${anchor}"><tspan class="f">${esc(c.mhz)}</tspan> ${esc(shortName(c))}</text>`;
    });
  }
  // the airports, home and the rings round the main one
  let base = "";
  if (main) {
    const [x, y] = P(main.lat, main.lon);
    for (const nm of [5, 10, 20]) base += `<circle class="as-ring" cx="${f(x)}" cy="${f(y)}" r="${f(nm * k)}"/><text class="as-ringlab" x="${f(x + nm * k * 0.707 + 3)}" y="${f(y + nm * k * 0.707 + 12)}">${nm} nm</text>`;
  }
  for (const [code, apt] of Object.entries(m.airports || {})) {
    const [x, y] = P(apt.lat, apt.lon);
    for (const [[la1, lo1], [la2, lo2]] of apt.runways || []) {
      const [x1, y1] = P(la1, lo1), [x2, y2] = P(la2, lo2);
      base += `<line class="as-rwy" x1="${f(x1)}" y1="${f(y1)}" x2="${f(x2)}" y2="${f(y2)}"/>`;
    }
    if (!(apt.runways || []).length) base += `<circle class="as-field" cx="${f(x)}" cy="${f(y)}" r="5"/>`;
    base += `<text class="as-code" x="${f(x - 10)}" y="${f(y - 10)}" text-anchor="end">${esc(code)}</text>`;
  }
  if (m.home && m.home.lat != null) {
    const [x, y] = P(m.home.lat, m.home.lon);
    base += `<path class="as-home" d="M${f(x)},${f(y - 7)}l6,5v6h-12v-6z"/><text class="as-homelab" x="${f(x + 10)}" y="${f(y + 4)}">Home</text>`;
  }
  // the aircraft, each with the channel it is probably on
  const guess = Object.fromEntries(S.aircraft.map((a) => [a.hex, a.mhz[0]]));
  let craft = "";
  for (const a of traffic) {
    if (a.lat == null) continue;
    const [x, y] = P(a.lat, a.lon);
    if (x < -20 || x > VIEW_W + 20 || y < -20 || y > VIEW_H + 20) continue;
    const isHero = hero && a.hex === hero.hex, talk = talking.has(a.hex), ch = guess[a.hex];
    const quiet = live && !talk && !isHero;
    craft += `<g class="as-craft ${isHero ? "hero" : ""} ${talk ? "talk" : ""} ${quiet ? "quiet" : ""}">
      <path class="as-glyph" d="M0,-9 L6,7 L0,3.5 L-6,7 Z" transform="translate(${f(x)} ${f(y)}) rotate(${Math.round(a.track || 0)})"/>
      ${talk || isHero ? `<path class="as-brk" d="${bracketsAt(x, y, 14)}"/>` : ""}
      <text class="as-cs" x="${f(x + 13)}" y="${f(y - 3)}">${esc(a.ident || (a.callsign || a.hex).trim())}</text>
      ${ch ? `<text class="as-tag" x="${f(x + 13)}" y="${f(y + 12)}">${esc(ch)}</text>` : ""}</g>`;
  }
  // guard: the sheet's frame
  const guard = S.channels.find((c) => c.kind === "guard");
  const frame = guard ? `<rect class="as-guard ${guard.mhz === live ? "on" : ""}" data-ch="${esc(guard.mhz)}" x="1.5" y="1.5" width="${VIEW_W - 3}" height="${VIEW_H - 3}"/>
    <text class="as-plabel guardlab ${guard.mhz === live ? "on" : ""}" x="14" y="${VIEW_H - 14}"><tspan class="f">${esc(guard.mhz)}</tspan> Guard${guard.mhz === live ? ": a call on the emergency channel" : ", the emergency channel, all around"}</text>` : "";
  const corner = listed.length ? `<g class="as-list"><text class="as-listhead" x="${VIEW_W - 16}" y="28" text-anchor="end">Also listened to</text>${listed.map((c, i) =>
    `<text class="as-plabel ${c.mhz === live ? "on" : ""} ${c.listening ? "" : "off"}" x="${VIEW_W - 16}" y="${50 + i * 19}" text-anchor="end"><tspan class="f">${esc(c.mhz)}</tspan> ${esc(shortName(c))}</text>`).join("")}</g>` : "";
  const scale = `<path class="as-scale" d="M${VIEW_W - 24 - 5 * k},${VIEW_H - 22}v-6M${VIEW_W - 24 - 5 * k},${VIEW_H - 25}h${f(5 * k)}M${VIEW_W - 24},${VIEW_H - 22}v-6"/><text class="as-ringlab" x="${f(VIEW_W - 24 - 2.5 * k)}" y="${VIEW_H - 32}" text-anchor="middle">5 nm</text>`;
  return `<svg class="sc-air" viewBox="0 0 ${VIEW_W} ${VIEW_H}" role="img" aria-label="The channels as places around ${esc(m.main || "home")}, and the aircraft with the channel each is probably on">
    ${s}${base}${places}${labels}${craft}${frame}${corner}${scale}</svg>`;
}

function bracketsAt(x, y, h) {
  const a = h * 0.49, f = (n) => n.toFixed(1);
  return `M${f(x - h)},${f(y - h + a)}V${f(y - h)}H${f(x - h + a)}M${f(x + h - a)},${f(y - h)}H${f(x + h)}V${f(y - h + a)}M${f(x + h)},${f(y + h - a)}V${f(y + h)}H${f(x + h - a)}M${f(x - h + a)},${f(y + h)}H${f(x - h)}V${f(y + h - a)}`;
}

/** The recorder: a track for each channel, a block for each call at its time and length. */
function timeline() {
  const end = S.now, span = zoom, start = end - span, p = playing();
  const inSpan = log.filter((c) => c.end >= start);
  const shown = S.channels.filter((c) => c.listening || inSpan.some((k) => k.mhz === c.mhz));
  const x = (t) => Math.max(0, Math.min(1000, (t - start) / span * 1000));
  const rows = shown.map((c) => {
    const marks = inSpan.filter((k) => k.mhz === c.mhz).map((k) => {
      const w = Math.max(2.2, x(k.end) - x(k.ts)), h = k.peaks ? Math.max(6, Math.max(...k.peaks) * 0.26) : 18;
      return `<rect class="${p && p.id === k.id ? "now" : ""}" data-play="${k.id}" x="${x(k.ts).toFixed(1)}" y="${(14 - h / 2).toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}"><title>${esc(c.mhz)} ${esc(c.name)}, ${clock(k.ts)}, ${len(k.end - k.ts)}</title></rect>`;
    }).join("");
    const n = inSpan.filter((k) => k.mhz === c.mhz).length;
    return `<div class="sc-track ${tone(c.mhz, c.kind)} ${c.listening ? "" : "off"}"><button class="sc-track-name" data-filter="${esc(c.mhz)}"><b>${esc(c.mhz)}</b> ${esc(shortName(c))}<small>${n ? `${n} call${n === 1 ? "" : "s"}` : "quiet"}</small></button>
      <svg viewBox="0 0 1000 28" preserveAspectRatio="none" aria-hidden="true"><line x1="0" y1="14" x2="1000" y2="14"/>${marks}</svg></div>`;
  }).join("");
  const step = span === 900 ? 300 : 900;
  let ticks = "";
  for (let t = Math.ceil(start / step) * step; t <= end; t += step) ticks += `<span style="left:${(x(t) / 10).toFixed(1)}%">${new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</span>`;
  return `<div class="sc-tracks">${rows}<div class="sc-axis"><span></span><div>${ticks}<span class="now" style="left:100%">Now</span></div></div></div>${calls()}`;
}

function summary() {
  const all = broadcastOnly(), hour = log.filter((c) => c.end >= S.now - 3600 && (all || !BROADCAST.has(c.kind)));
  if (!hour.length) return "No calls in the last hour.";
  const talk = hour.reduce((s, c) => s + (c.end - c.ts), 0), by = {};
  for (const c of hour) by[c.mhz] = (by[c.mhz] || 0) + 1;
  const [bm, bn] = Object.entries(by).sort((a, b) => b[1] - a[1])[0], bc = chan(bm);
  return `${hour.length} call${hour.length === 1 ? "" : "s"} in the last hour, ${talk < 90 ? `${Math.round(talk)} s` : `${(talk / 60).toFixed(1)} min`} of talk. Busiest: ${bc ? shortName(bc) : bm}, ${bn}.`;
}

function canvas() {
  const seg = `<div class="seg sc-seg" role="group" aria-label="Show">${[["air", "Airspace"], ["time", "Timeline"]].map(([v, l]) => `<button data-view="${v}" class="${view === v ? "on" : ""}" aria-pressed="${view === v}">${l}</button>`).join("")}</div>`;
  const zooms = view === "time" ? `<div class="seg sc-seg small" role="group" aria-label="Over">${[[900, "15 min"], [3600, "1 hour"]].map(([z, l]) => `<button data-zoom="${z}" class="${zoom === z ? "on" : ""}">${l}</button>`).join("")}</div>` : "";
  return `<section class="sc-canvas"><div class="sc-canvas-head">${seg}<p>${esc(summary())}</p>${zooms}</div>
    <div class="sc-canvas-body ${view}">${view === "air" ? airspace() : timeline()}</div></section>`;
}

/** The tape: the latest calls in order, the quiet between them squeezed out. */
function tape() {
  const all = broadcastOnly(), recent = log.filter((c) => all || !BROADCAST.has(c.kind)).slice(0, 14).reverse(), p = playing();
  if (!recent.length) return `<section class="sc-tape"><h2>Recent calls</h2><p class="sc-hint">No calls yet. Each appears here a few seconds after it ends.</p></section>`;
  let s = "";
  recent.forEach((c, i) => {
    const prev = recent[i - 1];
    if (prev && c.ts - prev.end > 20) s += `<span class="sc-gap">${esc(ago(c.ts - prev.end).replace(" ago", ""))}</span>`;
    const w = Math.max(3.2, Math.min(10, (c.end - c.ts) * 1.1));
    s += `<button class="sc-reel ${p && p.id === c.id ? "now" : ""} ${tone(c.mhz, c.kind)}" data-play="${c.id}" style="flex-basis:${w}rem" title="${esc(c.mhz)} ${esc(c.channel)}, ${clock(c.ts)}, ${len(c.end - c.ts)}">
      ${c.peaks ? `<svg viewBox="0 0 96 24" preserveAspectRatio="none" aria-hidden="true"><path d="${mirror(c.peaks)}"/></svg>` : `<span class="sc-wave none"></span>`}
      <span>${esc(c.mhz)}</span></button>`;
  });
  return `<section class="sc-tape"><h2>Recent calls</h2><div class="sc-reels">${s}<span class="sc-gap now">${esc(ago(S.now - recent[recent.length - 1].end).replace(" ago", ""))} to now</span></div></section>`;
}

function mirror(peaks) {
  const n = peaks.length, x = (i) => (i / (n - 1) * 96).toFixed(1), top = peaks.map((v, i) => `${x(i)},${(12 - Math.max(0.6, v * 0.11)).toFixed(1)}`);
  const bottom = peaks.map((v, i) => `${x(i)},${(12 + Math.max(0.6, v * 0.11)).toFixed(1)}`).reverse();
  return `M${top.join("L")}L${bottom.join("L")}Z`;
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
    : `<p class="sc-hint">${filter ? `No calls on ${esc(filter)} yet.` : "No calls yet."}</p>`;
  return `<section class="sc-log"><h2>Calls</h2>${chips}${body}${older && log.length ? `<button class="sc-tool" data-older>Show earlier calls</button>` : ""}</section>`;
}

/** The airspace moves with the traffic: only the canvas is drawn again, every update. */
function paintCanvas() {
  const body = document.querySelector("#sc-live .sc-canvas-body");
  if (body && S && view === "air") body.innerHTML = airspace();
}

function paintLive() {
  const box = $("sc-live");
  if (!box || !S) return;
  const scroll = box.querySelector(".sc-canvas-body")?.scrollTop, side = box.querySelector(".sc-side")?.scrollTop;
  box.innerHTML = `<div class="sc-main">${canvas()}${tape()}</div>
    <div class="sc-side">${status_()}${err ? `<p class="sc-err" role="alert">${esc(err)}</p>` : ""}${readout()}${transport()}${heroLine()}${channels()}</div>`;
  const slot = $("sc-setup-slot"), setup = $("sc-setup");
  if (slot && setup) slot.replaceWith(setup);
  if (scroll) box.querySelector(".sc-canvas-body").scrollTop = scroll;
  if (side) box.querySelector(".sc-side").scrollTop = side;
  paintProgress();
}

// -- on the Overhead tab: the latest call over the radar, and its probable talkers marked on it --------
/** The aircraft probably talking now: on the channel of the call playing here, or of one heard in the
 *  last few seconds. A set of hex codes, or null. */
export function talkingNow() {
  if (!S || !S.on) return null;
  const c = playing() || (log[0] && S.now - log[0].end < ON_AIR_S ? log[0] : null);
  if (!c) return null;
  const hexes = S.aircraft.filter((a) => a.mhz[0] === c.mhz).map((a) => a.hex);
  return hexes.length ? new Set(hexes) : null;
}

function paintOnAir() {
  const box = $("on-air");
  if (!box) return;
  box.hidden = !S || !S.set_up || !S.on;
  if (box.hidden) return;
  const p = playing(), c = p || log[0], fresh = c && (p || S.now - c.end < ON_AIR_S);
  const ch = c && chan(c.mhz), who = c ? whoOn(c.mhz) : "";
  box.className = `on-air ${p ? "playing" : fresh ? "fresh" : ""} ${c ? tone(c.mhz, c.kind) : ""}`;
  box.innerHTML = `<span class="sc-lamp ${p ? "now" : fresh ? "fresh" : ""}"></span>
    ${c ? `<span class="oa-what"><b>${esc(c.mhz)}</b> ${esc(ch ? shortName(ch) : c.channel)}${who ? `<small>probably ${who}</small>` : ""}</span>
      <span class="oa-when">${p ? "playing" : esc(ago(S.now - c.end))}</span>` : `<span class="oa-what">Scanner on<small>no calls yet</small></span>`}
    <button class="oa-btn" data-air-listen aria-pressed="${listen.on}" title="${listen.on ? "Stop playing the calls on this screen" : "Play each call on this screen as it comes in"}">${listen.on ? "Stop" : "Listen"}</button>`;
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
  box.innerHTML = `${!S.may_change ? `<p class="sc-hint">The owner chooses what the scanner listens to, signed in on the control board.</p>` : ""}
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
    const v = t.closest("[data-view]");
    if (v) { view = v.dataset.view; store("scanView", view); return paintLive(); }
    const z = t.closest("[data-zoom]");
    if (z) { zoom = +z.dataset.zoom; return paintLive(); }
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
  $("on-air")?.addEventListener("click", (e) => { if (e.target.closest("[data-air-listen]")) setListening(!listen.on); });
  loadScanner();
  // asked every LIVE_POLL_S while this screen listens, POLL_S while the tab is open or the scanner is on
  // (for the line over the radar), once a minute otherwise
  let n = 0;
  setInterval(() => {
    n += 1;
    if (document.hidden && !listen.on) return;
    const open = !!$("scan")?.closest(".view.active");
    const every = listen.on ? 1 : open || (S && S.on) ? POLL_S / LIVE_POLL_S : 60 / LIVE_POLL_S;
    if (n % every === 0 && !busy) poll();
  }, LIVE_POLL_S * 1000);
}

async function poll() {
  try { take(await ask(null, `?after=${maxId()}&limit=100`), true); } catch { return; }
  paintButton();
  if ($("scan")?.closest(".view.active")) paintLive();
  if (!making && !$("sc-setup")?.contains(document.activeElement)) paintSetup();
}
