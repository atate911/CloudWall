// Search: an overlay that finds pages and their parts, settings, things to do and problems, and goes
// to each (a setting's shade opened, a button marked).
import { el, esc, S, title, pagesList, problems } from "./core.js";
import { say } from "./words.js";
import { icon } from "./icons.js";

// each setting is on the page core/schema.py says
const TASKS = [
  ["Change what the wall panel shows", "panel", "kiosk.view", "panel kiosk screen card radar layout"],
  ["Dim the wall panel at night", "panel", "kiosk.quiet", "quiet hours sleep night dark clock"],
  ["Change the map under the radar", "maps", "map.style", "map style satellite chart sectional dark light"],
  ["Make the tracking circle bigger or smaller", "location", "tracking.radius_nm", "radius range distance how far"],
  ["Change what counts as overhead", "location", "tracking.overhead_nm", "overhead flyover logged close"],
  ["Move the house", "location", "", "location position coordinates latitude longitude address"],
  ["Watch another place", "location", "", "cabin second place add location"],
  ["Add a station (a Pi with antennas)", "stations", "", "station pi antenna join receiver machine add"],
  ["Give a stick to the VHF radio", "stations", "", "stick dongle sdr vhf airband job serial"],
  ["Set up the radio's channels", "radio", "radio.channels", "vhf airband radio tower frequency channel"],
  ["Connect your own receiver", "adsb", "", "antenna adsb pi tunnel dongle"],
  ["See the receiver's live map", "adsb", "", "tar1090 skyaware map flightaware"],
  ["Add or reorder position feeds", "feeds", "source.urls", "feed adsb.fi adsb.lol airplanes.live source"],
  ["Combine your receiver with the public feeds", "feeds", "source.merge", "merge combine"],
  ["Check which networks cover your area", "feeds", "", "check compare aggregator network coverage latency accurate best feeder"],
  ["Read feeders-only networks through your station", "feeds", "source.via_station", "feeder station home address airplanes.live paired upload"],
  ["Add an adsb.lol feeder's key", "feeds", "source.adsblol_key", "adsb.lol key api limit 500 feeder"],
  ["Keep logging with no screen open", "feeds", "tracking.when_idle", "idle pause log unwatched"],
  ["Connect Flightradar24 for exact routes", "routes", "flightradar24.api_key", "paid route key api credits fr24"],
  ["See how much of the allowance is left", "routes", "", "credits budget spend allowance month"],
  ["Make a private link for the wall", "access", "", "key password link share secret"],
  ["Change the owner's password", "access", "", "password sign in owner lock"],
  ["Back up now", "backups", "", "backup copy save download restore"],
  ["Delete old flyovers from the logbook", "backups", "storage.keep_days", "keep old flyovers logbook history delete space disk retention"],
  ["Get alerts on your phone", "health", "health.notify_url", "ntfy notify alert phone push webhook"],
  ["See what went wrong lately", "health", "", "problems incidents history errors"],
  ["Review every setting", "settings", "", "all settings review list changed defaults file config"],
  ["See what's waiting for a restart", "settings", "", "pending restart saved changes waiting"],
  ["Read the log", "system", "", "log journal messages errors"],
  ["Restart CloudWall", "system", "", "restart reboot service"],
];

// what can be done from the board, and where its button is: search goes there and marks it (nothing runs from search)
const ACTIONS = [
  ["Back up now", "backups", "Back up now", "backup copy save"],
  ["Restart CloudWall", "system", "Restart CloudWall", "restart reboot service"],
  ["Check the whole machine", "health/problems", "Check the whole machine", "doctor check test diagnose"],
  ["Send a test alert", "health/alerts", "Send a test alert", "ntfy notify phone test"],
  ["Copy a report", "health/problems", "Copy a report", "report share help support"],
  ["Make a join code", "stations", "Make a join code", "join station pi add code"],
  ["Make a private link", "access", "private link", "key share link secret"],
  ["Change the owner's password", "access", "password", "password owner sign in"],
  ["Find radio channels near home", "radio/channels", "Find channels near home", "frequency airport tower vhf"],
];

function entries(pages) {
  const out = [];
  for (const p of pagesList()) {
    out.push({ label: p.title, sub: "Page", page: p.id, kind: "page", icon: p.icon, words: p.title.toLowerCase() });
    for (const [id, name] of pages.find((m) => m.id === p.id)?.views || []) out.push({ label: `${p.title}: ${name}`, sub: "Part of a page", page: p.id, target: id, kind: "view", icon: p.icon, words: `${p.title}: ${name}`.toLowerCase() });
  }
  for (const [label, page, target, words] of TASKS) out.push({ label, sub: title(page), page, target, words: `${label} ${words}`.toLowerCase(), kind: "task", icon: "check" });
  for (const [label, at, mark, words] of ACTIONS) { const [page, target] = at.split("/"); out.push({ label, sub: `A button on ${title(page)}`, page, target, mark, words: `${label} ${words}`.toLowerCase(), kind: "action", icon: "play" }); }
  for (const sec of S.settings?.sections || []) for (const s of sec.settings) {
    const id = `${sec.name}.${s.key}`, st = { ...s, section: sec.name };
    out.push({ label: s.label, sub: `${sec.label}, on ${title(s.page)}: ${say(st)}${s.waiting ? " (after a restart)" : ""}`, page: s.page, target: id, kind: "setting", icon: "info",
               words: `${s.label} ${sec.label} ${s.help} ${sec.name} ${s.key} ${say(st)}`.toLowerCase() });
  }
  for (const f of problems()) out.push({ label: f.summary, sub: "An open problem", page: "health", target: "problems", kind: "problem", icon: "problems", words: `${f.summary} ${f.code || ""} problem`.toLowerCase() });
  for (const [code, t] of Object.entries(S.catalogue?.troubles || {})) out.push({ label: t.title.replace(/^./, (c) => c.toUpperCase()), sub: "A known problem: what it means and what to do", page: "health", target: "known", known: code, kind: "known", icon: "info", words: `${t.title} ${code}`.toLowerCase() });
  return out;
}

const RANK = { page: 6, view: 5, task: 4, action: 4, setting: 3, problem: 2, known: 0 };

/** Wait for what a result points at (a button, a known problem) to be drawn, then show it. */
function mark(e) {
  let tries = 0;
  const look = () => {
    const main = document.getElementById("main");
    const node = e.known ? main.querySelector(`.known details[data-text^="${CSS.escape(e.known.toLowerCase())} "]`)
      : [...main.querySelectorAll("button, a.btn")].find((b) => !b.closest("[hidden]") && b.textContent.toLowerCase().includes(e.mark.toLowerCase()));
    if (!node) { if (++tries < 25) setTimeout(look, 120); return; }
    if (e.known) node.open = true;
    node.scrollIntoView({ block: "center" });
    node.classList.add("found");
    setTimeout(() => node.classList.remove("found"), 2600);
    (e.known ? node.querySelector("summary") : node).focus({ preventScroll: true });
  };
  setTimeout(look, 60);
}

/** The search: a button in the rail, and the overlay it opens (also "/" and Ctrl or Cmd with K). `pages`: the page modules. */
export function finder(pages) {
  const box = el(`<div class="finder" role="search"><button type="button" class="finder-box" aria-haspopup="dialog">${icon("positions")}<span>Search the board</span><kbd>/</kbd></button></div>`);
  const dlg = el(`<dialog class="palette" aria-label="Search the board">
    <label class="palette-box">${icon("positions")}<input type="search" placeholder="A page, a setting, something to do, a problem" aria-label="Search the board" autocomplete="off" role="combobox" aria-controls="finder-list" aria-expanded="true"></label>
    <ul class="finder-list" id="finder-list" role="listbox"></ul>
    <p class="palette-foot"><kbd>↑</kbd><kbd>↓</kbd> to move, <kbd>Enter</kbd> to go there, <kbd>Esc</kbd> to close</p></dialog>`);
  document.body.append(dlg);
  const input = dlg.querySelector("input"), list = dlg.querySelector("ul");
  let hits = [], at = 0, all = [];
  const paint = () => {
    const q = input.value.toLowerCase().trim();
    if (!q) hits = all.filter((e) => e.kind === "task").slice(0, 8);
    else {
      const words = q.split(/\s+/);
      hits = all.map((e) => {
        let score = RANK[e.kind];
        const label = e.label.toLowerCase();
        for (const w of words) { if (!e.words.includes(w)) return null; score += label.includes(w) ? 3 : 1; }
        return [score + (label === q ? 20 : label.startsWith(q) ? 6 : 0), e];
      }).filter(Boolean).sort((a, b) => b[0] - a[0]).slice(0, 10).map((x) => x[1]);
    }
    at = Math.min(at, Math.max(0, hits.length - 1));
    list.innerHTML = (q ? "" : `<li class="finder-head">Common tasks</li>`) + (hits.map((e, i) => `<li role="option" id="hit-${i}" data-i="${i}" aria-selected="${i === at}">
      ${icon(e.icon)}<span><b>${esc(e.label)}</b><small>${esc(e.sub)}</small></span></li>`).join("") || `<li class="finder-none">Nothing by that name. Every setting is listed on All settings.</li>`);
    input.setAttribute("aria-activedescendant", hits.length ? `hit-${at}` : "");
    list.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
  };
  const open = () => { if (dlg.open) return; all = entries(pages); input.value = ""; at = 0; dlg.showModal(); paint(); input.focus(); };
  const choose = (e) => {
    if (!e) return;
    dlg.close();
    location.hash = e.target ? `#${e.page}/${e.target}` : `#${e.page}`;
    if (e.mark || e.known) mark(e);
  };
  box.querySelector("button").onclick = open;
  input.oninput = () => { at = 0; paint(); };
  input.onkeydown = (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); at = Math.min(hits.length - 1, at + 1); paint(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); at = Math.max(0, at - 1); paint(); }
    else if (e.key === "Enter") { e.preventDefault(); choose(hits[at]); }
  };
  list.onclick = (e) => { const li = e.target.closest("[data-i]"); if (li) choose(hits[+li.dataset.i]); };
  dlg.onclick = (e) => { if (e.target === dlg) dlg.close(); };       // a click on the dimmed page around it
  addEventListener("keydown", (e) => {
    const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName);
    if ((e.key === "/" && !typing) || (e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey))) { e.preventDefault(); open(); }
  });
  return box;
}

/** Show the setting the address names (#panel/kiosk.quiet), opening its shade. */
export function reveal(target) {
  if (!target) return;
  let node = document.querySelector(`[data-setting="${CSS.escape(target)}"]`);
  if (!node) return false;
  const view = node.closest("[data-view]");
  if (view?.hidden) node.closest(".page").show?.(view.dataset.view);
  for (let d = node.closest("details"); d; d = d.parentElement?.closest("details")) d.open = true;
  node.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  node.classList.add("found");
  setTimeout(() => node.classList.remove("found"), 2600);
  node.querySelector("input, button[role=switch], button[role=radio], button.txt-show, .set-body button")?.focus({ preventScroll: true });
  return true;
}
