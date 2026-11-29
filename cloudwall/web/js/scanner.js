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
  log = [...added, ...log].sort((a, b) => b.id - a.id).slice(0, 400);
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
  try { take(await ask(null, log.length ? `?after=${maxId()}&limit=100` : "?limit=40"), log.length > 0); } catch { /* the next try */ }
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
    return manual.audio.play();
  }).catch(() => { manual = null; err = "That call couldn't be played"; paintLive(); });
}

// -- words -------------------------------------------------------------------------------------------
function said() {
  if (!S.set_up) return "No channels yet: add them on the control board's Radio page.";
  const run = S.stations.filter((s) => s.running).map((s) => s.station);
  if (!S.on) return run.length ? "The station stops listening within 20 seconds." : "Turn it on here, or with the scanner button at the top.";
  if (run.length) return `Listening on ${run.join(", ")}.`;
  if (!S.stations.length) return "On, but no station has a stick given to the radio (the control board's Stations page).";
  const st = S.stations[0].state || "starting";
  return `On: ${st === "off" || st === "ready, and off" ? "the station starts listening within 20 seconds" : st}.`;
}

function listeningTo() {
  if (S.group) return `the ${S.group} group`;
  if (S.picked.length === 1) return `${S.picked[0]} ${chan(S.picked[0])?.name || ""} alone`.replace(/ +alone/, " alone");
  if (S.picked.length) return `${S.picked.length} channels you chose`;
  return "every channel";
}

// -- drawing -----------------------------------------------------------------------------------------
function paintButton() {
  const b = $("btn-scan");
  if (!b) return;
  b.hidden = !S || !S.set_up;
  if (!S) return;
  const live = S.on && S.stations.some((s) => s.running);
  b.classList.toggle("on", S.on);
  b.classList.toggle("live", live);
  b.classList.toggle("playing", !!(listen.now || manual));
  b.setAttribute("aria-pressed", String(S.on));
  b.title = S.on ? `Scanner on: listening to ${listeningTo()}. Tap to turn it off` : "Scanner off. Tap to turn it on";
  b.disabled = busy || !S.may_change;
  const n = $("n-scan");
  if (n) n.textContent = S.on ? "on" : "";
}

function spark(values) {
  const top = Math.max(8, ...values);           // seconds of talk in five minutes: a quiet hour still shows its shape
  return `<svg class="sc-spark" viewBox="0 0 120 24" preserveAspectRatio="none" aria-hidden="true">${values.map((v, i) =>
    `<rect x="${i * 10 + 1}" y="${(24 - Math.max(v ? 2 : 0.6, 22 * v / top)).toFixed(1)}" width="8" height="${Math.max(v ? 2 : 0.6, 22 * v / top).toFixed(1)}" rx="1"/>`).join("")}</svg>`;
}

function outline(peaks, id) {
  if (!peaks) return `<span class="sc-wave none"></span>`;
  return `<svg class="sc-wave" data-wave="${id}" viewBox="0 0 96 20" preserveAspectRatio="none" aria-hidden="true">${peaks.map((p, i) =>
    `<rect x="${i * 2}" y="${(10 - Math.max(0.5, p / 10.5)).toFixed(1)}" width="1.3" height="${Math.max(1, p / 5.25).toFixed(1)}"/>`).join("")}</svg>`;
}

function tiles() {
  const muted = mutes(), now = S.now, playing = listen.now || (manual && log.find((c) => c.id === manual.id));
  const shown = S.channels.filter((c) => c.listening);
  if (!shown.length) return `<p class="dim">No channels are being listened to.</p>`;
  return `<div class="sc-tiles">${shown.map((c) => {
    const live = playing && playing.mhz === c.mhz, fresh = c.last && now - c.last < FRESH_S;
    const who = c.likely.length ? `${c.likely.slice(0, 3).map(esc).join(", ")}${c.likely.length > 3 ? ` +${c.likely.length - 3}` : ""}` : "";
    return `<div class="sc-tile k-${esc(c.kind)} ${live ? "live" : fresh ? "fresh" : ""} ${muted.has(c.mhz) ? "muted" : ""} ${filter === c.mhz ? "picked" : ""}">
      <button class="sc-tile-main" data-filter="${esc(c.mhz)}" title="Show only this channel's calls">
        <span class="sc-light" aria-hidden="true"></span>
        <span class="sc-tile-top"><b>${esc(c.mhz)}</b><span class="sc-kind">${esc(c.kind)}</span></span>
        <span class="sc-tile-name">${esc(c.name)}</span>
        ${spark(c.spark)}
        <span class="sc-tile-foot">${c.last ? `heard ${ago(now - c.last)}` : "not heard yet"}${c.calls ? ` · ${c.calls} this hour` : ""}</span>
        ${who ? `<span class="sc-who" title="Probably on this channel now, from where each is and what it is doing">${who}</span>` : ""}
      </button>
      <button class="sc-mute" data-mute="${esc(c.mhz)}" aria-pressed="${muted.has(c.mhz)}" title="${muted.has(c.mhz) ? "Muted on this screen: tap to hear it again" : "Mute it on this screen"}">${muted.has(c.mhz) ? "Muted" : "Mute"}</button>
    </div>`;
  }).join("")}</div>`;
}

function heroLine() {
  if (!hero || !S) return "";
  const a = S.aircraft.find((x) => x.hex === hero.hex);
  const who = esc(hero.flight || hero.callsign || "The aircraft on the card");
  if (!a) return `<div class="sc-hero dim"><b>${who}</b>: no channel to guess for it among those listened to.</div>`;
  const c = chan(a.mhz[0]);
  const only = S.picked.length === 1 && S.picked[0] === a.mhz[0];
  return `<div class="sc-hero"><span><b>${who}</b> is probably on <b class="f">${esc(a.mhz[0])}</b> ${esc(c ? c.name : "")}${a.mhz.length > 1 ? `<span class="dim"> (or ${a.mhz.slice(1).map(esc).join(", ")})</span>` : ""}</span>
    ${S.may_change && !only ? `<button class="sc-btn small" data-only="${esc(a.mhz[0])}">Listen to it alone</button>` : ""}</div>`;
}

function nowPlaying() {
  const c = listen.now || (manual && log.find((x) => x.id === manual.id));
  if (!listen.on && !manual) return `<div class="sc-now idle"><span class="dim">Tap Listen and this screen plays each call as it comes in, a few seconds after it ends.</span></div>`;
  if (!c) return `<div class="sc-now waiting"><span class="sc-light"></span><span>Listening${listen.queue.length ? `: ${listen.queue.length} waiting` : " for the next call"}…</span>${mutes().size ? `<span class="dim small">${mutes().size} muted here</span>` : ""}</div>`;
  const ch = chan(c.mhz);
  return `<div class="sc-now playing"><span class="sc-light"></span>
    <span class="sc-now-what"><b class="f">${esc(c.mhz)}</b> ${esc(ch ? ch.name : c.channel)}<span class="dim small"> · ${clock(c.ts)}${ch && ch.likely.length ? ` · probably ${ch.likely.slice(0, 2).map(esc).join(" or ")}` : ""}</span></span>
    <span class="sc-bar"><i id="sc-bar"></i></span><span class="sc-time" id="sc-time"></span>
    ${manual ? `<button class="sc-btn small quiet" data-play="${manual.id}">Stop</button>` : `<button class="sc-btn small quiet" data-skip>Skip</button>`}</div>`;
}

function logHtml() {
  const rows = log.filter((c) => !filter || c.mhz === filter);
  const chips = `<div class="sc-chips"><button class="sc-chip ${filter ? "" : "on"}" data-filter="">All</button>${S.channels.filter((c) => c.listening || log.some((x) => x.mhz === c.mhz)).map((c) =>
    `<button class="sc-chip ${filter === c.mhz ? "on" : ""}" data-filter="${esc(c.mhz)}">${esc(c.mhz)}</button>`).join("")}</div>`;
  const playingId = (manual && manual.id) || (listen.now && listen.now.id);
  const list = rows.length ? `<ol class="sc-calls">${rows.map((c) => `<li class="${playingId === c.id ? "playing" : ""}">
      <button class="sc-play" data-play="${c.id}" aria-label="${manual && manual.id === c.id ? "Stop" : "Play"}">${manual && manual.id === c.id ? "■" : "▶"}</button>
      <span class="t">${clock(c.ts)}</span><b>${esc(c.mhz)}</b><span class="ch">${esc(c.channel)}</span>
      ${outline(c.peaks, c.id)}
      <span class="d">${Math.max(1, Math.round(c.end - c.ts))} s${c.level != null ? `<i> · ${Math.round(c.level)} dB</i>` : ""}</span>
      <a class="sc-save" href="api/radio/calls/${c.id}" download="${esc(c.mhz)}-${new Date(c.ts * 1000).toISOString().slice(0, 19).replace(/[-:T]/g, "")}" title="Save it" aria-label="Save it">↓</a></li>`).join("")}</ol>`
    : `<p class="dim">${filter ? `No calls on ${esc(filter)} yet.` : "No calls yet. Each appears here a few seconds after it ends."}</p>`;
  return `${chips}${list}${older && log.length ? `<button class="sc-btn quiet" data-older>Load earlier</button>` : ""}`;
}

function paintLive() {
  const box = $("sc-live");
  if (!box || !S) return;
  const live = S.on && S.stations.some((s) => s.running);
  box.innerHTML = `
    <section class="sc-head">
      <button class="sc-switch" role="switch" aria-checked="${S.on}" aria-label="Scanner on" data-on ${S.may_change && S.set_up && !busy ? "" : "disabled"}><span class="knob"></span></button>
      <div class="sc-head-words"><h2>Scanner ${S.on ? "on" : "off"}${live ? `<span class="sc-dot" title="A station is listening"></span>` : ""}</h2>
        <p>${esc(said())}</p><p class="sc-what">Listening to ${esc(listeningTo())}${S.today ? ` · ${S.today} call${S.today === 1 ? "" : "s"} today` : ""}</p></div>
      <div class="sc-listen">
        <button class="sc-big ${listen.on ? "on" : ""}" data-listen aria-pressed="${listen.on}">${listen.on ? "■ Stop" : "▶ Listen"}</button>
        <label class="sc-vol" title="Volume, on this screen"><span aria-hidden="true">🔈</span><input type="range" min="0" max="1" step="0.05" value="${volume()}" data-vol aria-label="Volume"></label>
      </div>
    </section>
    ${err ? `<p class="sc-err" role="alert">${esc(err)}</p>` : ""}
    ${nowPlaying()}
    ${heroLine()}
    <section><h3 class="label">Channels</h3>${tiles()}</section>
    <section><h3 class="label">Calls</h3>${logHtml()}</section>`;
  paintProgress();
}

function paintProgress() {
  const a = (manual && manual.audio) || listen.audio, bar = $("sc-bar"), time = $("sc-time");
  if (!a || !bar) return;
  const d = Number.isFinite(a.duration) ? a.duration : 0;
  bar.style.width = `${d ? (100 * a.currentTime / d).toFixed(1) : 0}%`;
  if (time) time.textContent = `${Math.floor(a.currentTime)} / ${Math.round(d)} s`;
  const id = (manual && manual.id) || (listen.now && listen.now.id);
  const wave = document.querySelector(`[data-wave="${id}"]`);
  if (wave) wave.style.setProperty("--at", `${d ? (100 * a.currentTime / d).toFixed(1) : 0}%`);
}

function paintNow() { if ($("sc-live")) paintLive(); }

function paintSetup() {
  const box = $("sc-setup");
  if (!box || !S) return;
  const can = S.may_change && !busy;
  const groups = [{ name: "", channels: S.channels.map((c) => c.mhz) }, ...S.groups];
  const isOn = (g) => g.name === S.group && (g.name || !S.picked.length);
  const cards = groups.map((g) => `<div class="sc-group ${isOn(g) ? "on" : ""}">
      <button class="sc-pick" data-group="${esc(g.name)}" ${can ? "" : "disabled"} aria-pressed="${isOn(g)}">
        <b>${g.name ? esc(g.name) : "All channels"}</b>
        <span>${g.channels.map((m) => `${esc(m)} ${esc(chan(m)?.name || "")}`).join(" · ")}</span></button>
      ${g.name && can ? `<button class="sc-del" data-del="${esc(g.name)}" title="Delete this group" aria-label="Delete ${esc(g.name)}">×</button>` : ""}</div>`).join("");
  const maker = making ? `<form class="sc-make" id="sc-make">
      <input name="name" maxlength="40" placeholder="Its name: Towers, Tower and ground…" required>
      <div class="sc-ticks">${S.channels.map((c) => `<label><input type="checkbox" value="${esc(c.mhz)}"><b>${esc(c.mhz)}</b> ${esc(c.name)}</label>`).join("")}</div>
      <div class="sc-acts"><button class="sc-btn">Save the group</button><button type="button" class="sc-btn quiet" data-cancel>Cancel</button></div></form>`
    : can && S.channels.length ? `<button class="sc-btn quiet" data-make>+ New group</button>` : "";
  const only = S.picked.length === 1 ? S.picked[0] : null;
  const chans = `<ul class="sc-chans">${S.channels.map((c) => `<li class="${c.listening ? "on" : ""}">
      <label><input type="checkbox" data-tick="${esc(c.mhz)}" ${c.listening ? "checked" : ""} ${can ? "" : "disabled"}>
        <b>${esc(c.mhz)}</b><span class="nm">${esc(c.name)}</span></label>
      <span class="hr">${c.calls ? `${c.calls} call${c.calls === 1 ? "" : "s"} this hour` : ""}</span>
      <button class="sc-only ${only === c.mhz ? "on" : ""}" data-only="${esc(c.mhz)}" ${can ? "" : "disabled"}
        title="Listen to this channel alone" aria-pressed="${only === c.mhz}">${only === c.mhz ? "Only this ✓" : "Only this"}</button></li>`).join("")}</ul>`;
  box.innerHTML = `<details class="sc-setup" ${setupOpen ? "open" : ""}>
    <summary><span class="label">What it listens to</span><span class="sc-what">${esc(listeningTo())}</span></summary>
    ${!S.may_change ? `<p class="dim">Sign in on the control board (/admin) to change the scanner from this screen.</p>` : ""}
    <h4>A group, or all of them</h4><div class="sc-groups">${cards}</div>${maker}
    <h4>Or channels picked by hand</h4><p class="dim sc-hint">Tick the ones to scan, or listen to one alone.</p>${chans}</details>`;
}

function paint(setup) {
  paintButton();
  const box = $("scan");
  if (!box || !box.closest(".view.active")) return;
  if (!S) { box.innerHTML = `<p class="dim">The scanner isn't answering.</p>`; return; }
  if (!$("sc-live")) { box.innerHTML = `<div class="sc"><div id="sc-live" class="sc-live"></div><div id="sc-setup"></div></div>`; setup = true; }
  paintLive();
  if (setup) paintSetup();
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
    if (p) playByHand(+p.dataset.play);
  });
  box.addEventListener("toggle", (e) => { if (e.target.matches?.(".sc-setup")) setupOpen = e.target.open; }, true);
  box.addEventListener("input", (e) => {
    if (!e.target.matches("[data-vol]")) return;
    store("scanVol", e.target.value);
    for (const a of [listen.audio, manual && manual.audio]) if (a) a.volume = +e.target.value;
  });
  // ticking a channel: those ticked are scanned (none left ticked, or all of them: every channel)
  box.addEventListener("change", (e) => {
    const tick = e.target.closest("[data-tick]");
    if (!tick) return;
    const now = S.channels.filter((c) => c.listening).map((c) => c.mhz);
    const want = tick.checked ? [...new Set([...now, tick.dataset.tick])] : now.filter((m) => m !== tick.dataset.tick);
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
