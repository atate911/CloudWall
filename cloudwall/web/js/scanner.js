// The Scanner tab, and the scanner button beside the settings: the VHF radio from the wall. On or off,
// the group of channels it listens to, groups made by ticking channels, and the latest calls to play.
// Everything here is worked out by the server (/api/radio); this draws it and sends the owner's taps.
import { $, esc } from "./util.js";

let S = null, busy = false, err = "", making = false, playing = null, player = null;
const POLL_S = 6;

const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" });
export const SCANNER_ICON = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 7.2V2.8"/><rect x="6.5" y="7.2" width="11" height="14" rx="2"/><path d="M9.3 10.6h5.4"/><circle cx="12" cy="16.3" r="2.1"/></svg>`;

async function ask(body) {
  const r = await fetch("api/radio", body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const got = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(got.error || `CloudWall said ${r.status}`);
  return got;
}

async function change(body) {
  busy = true; err = ""; paint();
  try { S = await ask(body); making = false; } catch (e) { err = e.message; }
  busy = false; paint();
}

/** Asked again every POLL_S while the tab is open; once a minute otherwise, for the button. */
export async function loadScanner() {
  try { S = await ask(); err = err && S ? err : ""; } catch { S = S || null; }
  paint();
}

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
  if (S.picked.length === 1) {
    const c = S.channels.find((x) => x.mhz === S.picked[0]);
    return `${S.picked[0]}${c ? ` ${c.name}` : ""} alone`;
  }
  if (S.picked.length) return `${S.picked.length} channels you chose`;
  return "every channel";
}

function paintButton() {
  const b = $("btn-scan");
  if (!b) return;
  b.hidden = !S || !S.set_up;
  if (!S) return;
  const live = S.on && S.stations.some((s) => s.running);
  b.classList.toggle("on", S.on);
  b.classList.toggle("live", live);
  b.setAttribute("aria-pressed", String(S.on));
  b.title = S.on ? `Scanner on${S.group ? `: ${S.group}` : ""}. Tap to turn it off` : "Scanner off. Tap to turn it on";
  b.disabled = busy || !S.may_change;
  const n = $("n-scan");
  if (n) n.textContent = S.on ? "on" : "";
}

function paint() {
  paintButton();
  const box = $("scan");
  if (!box || !box.closest(".view.active")) return;
  if (!S) { box.innerHTML = `<p class="dim">The scanner isn't answering.</p>`; return; }
  const can = S.may_change && !busy;
  const groups = [{ name: "", channels: S.channels.map((c) => c.mhz) }, ...S.groups];
  const nameOf = Object.fromEntries(S.channels.map((c) => [c.mhz, c.name]));
  const isOn = (g) => g.name === S.group && (g.name || !S.picked.length);
  const cards = groups.map((g) => `<div class="sc-group ${isOn(g) ? "on" : ""}">
      <button class="sc-pick" data-group="${esc(g.name)}" ${can ? "" : "disabled"} aria-pressed="${isOn(g)}">
        <b>${g.name ? esc(g.name) : "All channels"}</b>
        <span>${g.channels.map((m) => `${esc(m)} ${esc(nameOf[m] || "")}`).join(" · ")}</span></button>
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
  const calls = S.calls.length ? `<ol class="sc-calls">${S.calls.map((c) => `<li class="${playing === c.id ? "playing" : ""}">
      <button class="sc-play" data-play="${c.id}" aria-label="${playing === c.id ? "Stop" : "Play"}">${playing === c.id ? "■" : "▶"}</button>
      <span class="t">${clock(c.ts)}</span><b>${esc(c.mhz)}</b><span class="ch">${esc(c.channel)}</span><span class="d">${(c.end - c.ts).toFixed(0)} s</span></li>`).join("")}</ol>`
    : `<p class="dim">No calls yet. Each appears here a few seconds after it ends.</p>`;
  box.innerHTML = `<div class="sc">
    <section class="sc-head">
      <button class="sc-switch" role="switch" aria-checked="${S.on}" data-on ${can && S.set_up ? "" : "disabled"}><span class="knob"></span></button>
      <div><h2>Scanner ${S.on ? "on" : "off"}</h2><p>${esc(said())}</p><p class="sc-what">Listening to ${esc(listeningTo())}</p></div></section>
    ${err ? `<p class="sc-err" role="alert">${esc(err)}</p>` : ""}
    ${!S.may_change ? `<p class="dim">Sign in on the control board (/admin) to change the scanner from this screen.</p>` : ""}
    <section><h3 class="label">Listen to</h3><div class="sc-groups">${cards}</div>${maker}</section>
    <section><h3 class="label">Channels</h3><p class="dim sc-hint">Tick the ones to scan, or listen to one alone.</p>${chans}</section>
    <section><h3 class="label">Latest calls</h3>${calls}</section></div>`;
}

function play(id) {
  if (player) { player.pause(); URL.revokeObjectURL(player.src); player = null; }
  if (playing === id) { playing = null; paint(); return; }
  playing = id; paint();
  fetch(`api/radio/calls/${id}`).then((r) => { if (!r.ok) throw new Error(); return r.blob(); }).then((b) => {
    if (playing !== id) return;
    player = document.createElement("audio");
    player.src = URL.createObjectURL(b);
    player.onended = () => { if (playing === id) { playing = null; paint(); } };
    return player.play();
  }).catch(() => { if (playing === id) { playing = null; err = "That call couldn't be played"; paint(); } });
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
    const del = t.closest("[data-del]");
    if (del) return change({ groups: S.groups.filter((g) => g.name !== del.dataset.del), ...(S.group === del.dataset.del ? { group: "" } : {}) });
    const pick = t.closest("[data-group]");
    if (pick) return change({ group: pick.dataset.group });
    if (t.closest("[data-make]")) { making = true; return paint(); }
    if (t.closest("[data-cancel]")) { making = false; return paint(); }
    const only = t.closest("[data-only]");
    if (only) return change(S.picked.length === 1 && S.picked[0] === only.dataset.only ? { group: "" } : { picked: [only.dataset.only] });
    const p = t.closest("[data-play]");
    if (p) play(+p.dataset.play);
  });
  // ticking a channel: those ticked are scanned (none left ticked: every channel)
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
    if (!chans.length) { err = "Tick at least one channel for the group"; return paint(); }
    change({ groups: [...S.groups, { name, channels: chans }], group: name });
  });
  loadScanner();
  let n = 0;
  setInterval(() => {
    if (document.hidden) return;
    const open = !!$("scan")?.closest(".view.active");
    if (open || ++n % 10 === 0) { if (!busy && !(making && open)) loadScanner(); }
  }, POLL_S * 1000);
}
