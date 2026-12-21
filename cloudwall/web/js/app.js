"use strict";
import { $, esc, clamp, store, phone, fromYou, api, runwayList, since, dataAge, COUNT_STOP_S, logoFailed, setZone, timeOf, minutesOf, placeChoice, placeGiven, placeByHand, isCar, servedBy } from "./util.js";
import { updateSky } from "./sky.js";
import { drawScope, mapReach, radarReach, flashCraft } from "./scope.js";
import { keyHtml } from "./key.js";
import { compass, startCompass, stopCompass, facing } from "./compass.js";
import { here, startHere, stopHere, travelling, freshenHere } from "./here.js";
import { loadMap } from "./map.js";
import { renderHero, tickHero, nextSlide, forgetHero, heroResized, setPicture, setMedia } from "./hero.js";
import { renderEmergency } from "./emergency.js";
import { chime, soundOn, setSound } from "./fx.js";
import { renderWeatherTab } from "./weather.js";
import { renderKiosk, tickKiosk, kioskNext, forgetKiosk, kioskCaption } from "./kiosk.js";
import { paneDividers } from "./divider.js";
import { boardHtml, renderMiniBoard } from "./board.js";
import { loadLog } from "./logbook.js";
import { startScanner, loadScanner, setScannerHero, talkingNow } from "./scanner.js";
import { openAbout, aboutContext } from "./about.js";
import { renderPlace, placeMenu } from "./places.js";
import { refresh, latest, forgetKept } from "./fresh.js";
import { stripHtml, sideHtml, notesHtml, renderInto, tickCounts, picture, notables, keepFocus, flightName, fitPhrases } from "./situation.js";
import { weatherHtml } from "./parts.js";
import { lineHtml, axisHtml, tickTimeline } from "./timeline.js";
import { renderLook, preloadLook, lookFirst, lookShown, drawStrip } from "./lookup.js";
import { renderAround } from "./around.js";

const KIOSK = /\/kiosk\/?$/.test(location.pathname) || new URLSearchParams(location.search).get("mode") === "kiosk";
document.documentElement.classList.add(KIOSK ? "kiosk" : "desk");
document.body.classList.add(KIOSK ? "kiosk" : "desk");
if (KIOSK) document.querySelector('meta[name="viewport"]')?.setAttribute("content", "width=device-width, initial-scale=1, user-scalable=no, viewport-fit=cover");

let state = null, stateAt = 0, stateAtPerf = 0, lastTouch = 0, lastOverhead = null, view = "now", mapFor = null;

// the flight this screen follows; the wall panel lets go after KIOSK_PIN_S s untouched
const KIOSK_PIN_S = 90;
// Simple puts what's worth a look in a third column
const WIDE = matchMedia("(min-width: 1500px) and (min-aspect-ratio: 19/10)");
let myPin = null;
try { myPin = sessionStorage.getItem("cloudwall.pin"); } catch (e) { /* no storage */ }
function pin(hex) {
  myPin = hex || null;
  try { if (myPin) sessionStorage.setItem("cloudwall.pin", myPin); else sessionStorage.removeItem("cloudwall.pin"); } catch (e) { /* as above */ }
  address();
  return poll();
}

// a phone opens on Look up, with the radar on Around; elsewhere both are on Overhead
const VIEWS = ["now", "look", "around", "board", "wx", "log", "scan"];
const homeView = () => (phone() ? "look" : "now");
const radarView = () => (phone() ? "around" : "now");
const fitView = (v) => (phone() ? (v === "now" ? "look" : v) : v === "look" || v === "around" ? "now" : v);
function address() {
  if (KIOSK) return;
  const h = view === homeView() ? (myPin ? `#flight=${myPin}` : "") : `#${view}`;
  if (location.hash !== h) history.replaceState(null, "", h || location.pathname + location.search);
}
function fromAddress() {
  let h = "";
  try { h = decodeURIComponent(location.hash.slice(1)); } catch (e) { /* malformed ("#%"): as if there were none */ }
  const m = /^flight=(~?[0-9a-f]{6})$/i.exec(h);
  lastTouch = Date.now();          // not taken back by the next aircraft overhead
  if (m) { setView(homeView()); pin(m[1].toLowerCase()); } else if (VIEWS.includes(h)) setView(fitView(h));
}

const MODE = new URLSearchParams(location.search).get("mode");
// a car's screen has the phone's tabs, sideways and larger, read at a glance
const CAR = !KIOSK && MODE !== "desktop" && MODE !== "phone" && isCar();
document.documentElement.classList.toggle("car", CAR);
const phoneQ = matchMedia("(max-width: 700px), (max-height: 500px) and (orientation: landscape)");
const landQ = matchMedia("(orientation: landscape)");
function applyPhone() {
  const on = !KIOSK && MODE !== "desktop" && (MODE === "phone" || CAR || phoneQ.matches);
  const was = phone(), cl = document.documentElement.classList;
  cl.toggle("phone", on);
  cl.toggle("land", on && landQ.matches);
  if (phone() === was) return;
  placePanels();
  const v = fitView(view);
  view = v;
  paintView();
  if (state) address();
  followHere();
  forgetHero();
  scopeLabel = "";
  if (view === "wx") loadWeather(true);
  render();
}
phoneQ.addEventListener("change", applyPhone);
landQ.addEventListener("change", applyPhone);

// on a phone the card is Look up's flight data and the radar is Around's
const heroHome = $("hero").nextElementSibling, scopeHome = $("scope").nextElementSibling;
function placePanels() {
  const ph = !!phone();
  if (ph) { $("lk-more").append($("hero")); $("ar-radar").append($("scope")); } else { heroHome.before($("hero")); scopeHome.before($("scope")); }
}
// Look up's first screen fills what the bars leave
const bars = new ResizeObserver(() => {
  const r = document.documentElement.style;
  r.setProperty("--head-h", `${document.querySelector("body > header").offsetHeight}px`);
  r.setProperty("--nav-h", `${document.querySelector("nav").offsetHeight}px`);
});
bars.observe(document.querySelector("body > header"));
bars.observe(document.querySelector("nav"));

const themeMeta = document.querySelector('meta[name="theme-color"]');
function paintTheme() {
  const c = getComputedStyle(document.body).getPropertyValue("--paper").trim();
  if (themeMeta && c && themeMeta.content !== c) themeMeta.content = c;
}

const hidden = new Set();                 // "hex:code"
let emShown = "";
const emKey = (a) => `${a.hex}:${a.emergency_code}`;
function emergencies() {
  return ((state && state.emergency) || []).filter((a) => !hidden.has(emKey(a)));
}

if (!KIOSK) paneDividers(() => { if (state && view === "now") renderMiniBoard(state); });
placeMenu(() => state);

// the kiosk takes [kiosk] view or ?view= ("card": no scope); an emergency always shows the radar
const kioskView = () => { const v = qs.get("view") || (state && state.kiosk && state.kiosk.view); return ["radar", "map", "sky"].includes(v) ? v : "card"; };
const cardOnly = () => KIOSK && kioskView() === "card";
function scopePref() {
  // a car's sky view turns with the way it's going
  const v = KIOSK ? kioskView() : store("scope") || (CAR ? "sky" : "");
  return v === "map" || v === "sky" ? v : "radar";
}
const scopeMode = () => (emergencies().length ? "radar" : scopePref());
const mapStyle = (layers = {}) => { const v = store("mapStyle"); return v === "streets" || (v === "sectional" && layers.sectional && layers.sectional.enabled) ? v : "sat"; };
const heatOn = () => store("mapHeat") === "on";
const heatBy = () => (store("mapHeatBy") === "height" ? "height" : "count");
let keyAt = null;           // stateAtPerf the key was drawn for
// buttons, or [kiosk] settings; the address overrides either (?radar=atc&tracks=off&range=30)
const qs = new URLSearchParams(location.search);
function radarPrefs() {
  const k = (KIOSK && state && state.kiosk) || {}, ranges = radarRanges();
  const pick = (name, saved, ok) => [qs.get(name), saved].find(ok);
  const style = pick("radar", KIOSK ? k.radar : store("radarStyle"), (v) => v === "chart" || v === "atc") || "chart";
  const tracks = pick("tracks", KIOSK ? (k.tracks === false ? "off" : "on") : store("tracks"), (v) => v === "on" || v === "off") !== "off";
  const range = +(pick("range", KIOSK ? k.range_nm : store("range"), (v) => v != null && zoomSteps(ranges).includes(+v)) || ranges[0]);
  return { style, tracks, range };
}
// nm: a pinch zooms through those inside the tracking radius (the server's first range) as well as the server's ranges
const CLOSE = [2, 3, 5, 10];
const radarRanges = () => (state && state.ranges) || [15, 20, 30];
const zoomSteps = (ranges) => [...new Set([...CLOSE.filter((r) => r < ranges[0]), ...ranges])].sort((a, b) => a - b);
// a phone has no Detailed: its Overhead tab is Look up and Around
function density() {
  const ok = (v) => v === "simple" || v === "detailed", k = (KIOSK && state && state.kiosk) || {};
  return [qs.get("density"), KIOSK ? k.density : phone() ? null : store("density")].find(ok) || (KIOSK || phone() ? "simple" : "detailed");
}
const simple = () => density() === "simple";
const quietSky = () => !!state && !state.hero && !state.next && !picture(state).groups.arr.length && !notables(state).some((n) => n.a);
const cardShown = () => KIOSK || !simple() || quietSky();
let scopeLabel = "";
function drawScopeNow(now = performance.now()) {
  // the kiosk's card alone draws no radar, except as the quiet sky's slide
  if (!state || view !== radarView() || (cardOnly() && !document.body.classList.contains("radar-slide"))) return;
  const mode = scopeMode(), pref = scopePref(), { style, tracks, range } = radarPrefs();
  const atc = mode === "radar" && style === "atc";
  const charts = state.charts || { map: state.basemap }, layers = charts.layers || {}, ms = mapStyle(layers);
  const heat = mode === "map" && heatOn();
  if (heat) refresh("api/heat");                    // at most once a minute
  const bm = mode === "sky" ? null : mode === "map" ? layers[ms] : atc ? charts.atc : charts.map;
  const credit = bm && bm.enabled ? bm.attribution : "";
  const dens = density();
  const label = [pref, mode, ms, credit, style, tracks, range, state.ranges, dens, heat, heatBy(), !!(layers.sectional && layers.sectional.enabled)].join("|");
  if (label !== scopeLabel) {
    scopeLabel = label;
    document.querySelectorAll("#scope-seg button").forEach((b) => b.classList.toggle("on", b.dataset.mode === pref));
    document.querySelectorAll("#style-seg button").forEach((b) => b.classList.toggle("on", b.dataset.style === style));
    document.querySelectorAll("#mapstyle-seg button").forEach((b) => b.classList.toggle("on", b.dataset.map === ms));
    $("ms-chart").hidden = !(layers.sectional && layers.sectional.enabled);
    $("btn-heat").classList.toggle("on", heat);
    $("heat-by").hidden = !heat;
    $("scope").style.setProperty("--seg-w", `${$("scope-seg").offsetWidth + 8}px`);
    document.querySelectorAll("#heat-by button").forEach((b) => { b.classList.toggle("on", b.dataset.by === heatBy()); b.setAttribute("aria-pressed", String(b.dataset.by === heatBy())); });
    keyAt = null;
    $("btn-heat").setAttribute("aria-pressed", String(heat));
    $("btn-tracks").classList.toggle("on", tracks);
    $("btn-tracks").setAttribute("aria-pressed", String(tracks));
    $("range-seg").innerHTML = [...new Set([range, ...radarRanges()])].sort((a, b) => a - b).map((r) => `<button data-range="${r}"${r === range ? ' class="on"' : ""}>${r}</button>`).join("") +
      `<span class="seg-unit">nm</span>`;
    $("scope").classList.toggle("atc", atc);
    $("scope").classList.toggle("map", mode === "map");
    $("scope").classList.toggle("sky", mode === "sky");
    $("scope-attrib").textContent = credit;
  }
  // the sky turns with the phone's compass, else (in a car) with the way it's going
  const heading = mode === "sky" ? (phone() ? facing() : null) ?? (centred() ? travelling() : null) : null;
  const centre = centred();
  drawScope($("radar"), state, now, stateAtPerf, mode, { atc, tracks, range, mapStyle: ms, simple: dens === "simple", wall: KIOSK, heading, centre, following: state.following, talking: KIOSK ? null : talkingNow(), heat: heat ? latest("api/heat") : null, heatBy: heatBy() });
  // redrawn with each update, not every frame
  if (!$("scope-key").hidden && keyAt !== stateAtPerf) { keyAt = stateAtPerf; $("scope-key").innerHTML = keyHtml($("radar"), mode === "map"); }
  compassStatus(mode);
  hereStatus();
}

// the server measures from this device within the place's tracking radius; past it, from home
// a car is followed out of every watched place, unless its screen was given one in the menu or the address
const carFollowed = () => CAR && !placeGiven && !placeByHand();
let token = "";
function carToken() {
  if (token) return token;
  try { token = sessionStorage.getItem("cloudwall.car") || ""; } catch (e) { /* as above */ }
  if (!/^[0-9a-z]{8,20}$/.test(token)) token = Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => (b % 36).toString(36)).join("");
  try { sessionStorage.setItem("cloudwall.car", token); } catch (e) { /* as above */ }
  return token;
}
// answered from another place on the way: what was kept of the last one goes, the page stays
function changePlace(id) {
  servedBy(id);
  forgetKept();
  scopeLabel = "";
  if (view === "wx" || view === "log") setTimeout(() => (view === "wx" ? loadWeather(true) : loadLog(state).catch(() => {})));
}
const hereKey = () => (phone() ? "centrePhone" : "centre");
const herePref = () => !KIOSK && (store(hereKey()) || (phone() ? "on" : "off")) === "on";
const hereFrom = () => (state && state.observer ? state.observer.from_home_nm : null);
const centred = () => (fromYou(state) && here.on ? state.observer : null);
const atParam = () => (here.on && here.pos ? `&at=${here.pos.lat.toFixed(3)},${here.pos.lon.toFixed(3)}${state && state.overhead ? `&was=${state.overhead}` : ""}` +
  (travelling() != null ? `&course=${Math.round(travelling())}` : "") + (carFollowed() ? `&follow=${carToken()}` : "") : "");
// s: how long a device may take to find itself before the note says distances are from home
const FIND_S = 30;
let noteHidden = "";
function hereWords() {
  const on = here.on, waited = on && !here.pos ? (Date.now() - here.since) / 1000 : 0;
  const lost = waited > FIND_S ? (here.rough ? "This device can only tell roughly where it is, so distances here are from home."
    : "This device hasn't said where it is, so distances here are from home.") : "";
  return here.failed || lost || (waited > 3 ? "Finding where you are…" : on && here.pos && state.observer ? state.observer.words || "" : "");
}
function hereStatus() {
  const btn = $("btn-here"), on = here.on;
  if (btn.getAttribute("aria-pressed") !== String(on)) { btn.setAttribute("aria-pressed", String(on)); btn.classList.toggle("on", on); }
  const text = unhidden(hereWords());
  if ($("here-note").textContent !== text) $("here-note").textContent = text;
}
// a tap hides a note until it says something else
const hideNote = (note) => { noteHidden = note.textContent; note.textContent = ""; };
const unhidden = (text) => (text === noteHidden ? "" : text);
$("here-note").addEventListener("click", (e) => hideNote(e.currentTarget));
$("look").addEventListener("click", (e) => { if (e.target.id === "lk-note") hideNote(e.target); });

// on to the place that watches where this device is, unless one was chosen in the menu or the address. Once a
// page: at once on the first answer with a position, later only when the screen has been left alone.
let followed = false, observed = false;
function followPlace(s) {
  const best = s.observer && s.observer.place, first = !observed;
  if (s.observer) observed = true;
  if (KIOSK || followed || !best || best === s.place || placeGiven || placeByHand()) return false;
  if (!first && (Date.now() - lastTouch < 60000 || travelling() != null || $("loc-dialog").open || !$("place-menu").hidden)) return false;
  store("place", best);
  if (store("place") !== best) return false;          // storage refused: the reload would come back here
  store("placeBy", "auto");
  followed = true;
  location.reload();
  return true;
}
const hereMoved = () => { lively(); poll(); };
// a car asks the GPS at once: a quick network fix says nothing of speed or heading
const hereOpts = { precise: CAR, ofCar: CAR };
// started without a tap: a refusal is said only once someone presses the button
function followHere() {
  if (herePref() && !here.on) startHere(hereMoved, hereOpts).then((ok) => { if (!ok) here.failed = ""; });
  else if (!herePref() && here.on) { stopHere(); hereMoved(); }
}
$("btn-here").addEventListener("click", async () => {
  if (here.on) { stopHere(); store(hereKey(), "off"); here.failed = ""; return hereMoved(); }
  store(hereKey(), "on");
  if (await startHere(hereMoved, hereOpts)) return;
  store(hereKey(), "off");
  setTimeout(() => { here.failed = ""; }, 6000);
});

function compassStatus(mode) {
  const btn = $("btn-compass"), on = compass.on && mode === "sky";
  if (btn.getAttribute("aria-pressed") !== String(on)) btn.setAttribute("aria-pressed", String(on));
  const waiting = on && facing() == null && Date.now() - compass.at > 2500;
  const text = compass.failed || (waiting ? "No reading from the compass yet: move the phone in a figure of eight" : "");
  if ($("compass-note").textContent !== text) $("compass-note").textContent = text;
}
// Around's Sky view and Look up's strip: a refusal is said for 6 s
async function toggleCompass() {
  if (compass.on) { stopCompass(); compass.failed = ""; store("skyCompass", "off"); render(); return; }
  if (await startCompass()) store("skyCompass", "on");
  else setTimeout(() => { compass.failed = ""; render(); }, 6000);
  render();
}
$("btn-compass").addEventListener("click", toggleCompass);
// Android allows it without a tap, iOS doesn't. Called after applyPhone().
const resumeCompass = () => { if (phone() && store("skyCompass") === "on") startCompass().then((ok) => { if (!ok) compass.failed = ""; }); };

// ~20 fps for 2 s after a change (a report easing in, a touch, the sky turning), else 5 fps: a blip moves
// under 2 px/s and every draw rasters the whole radar again (half a core). Rests while out of sight.
let lastDraw = 0, scopeSeen = true, livelyUntil = 0;
const lively = () => { livelyUntil = performance.now() + 2000; };
new IntersectionObserver((es) => { scopeSeen = es[es.length - 1].isIntersecting; }).observe($("scope"));
for (const what of ["pointerdown", "pointermove", "wheel"]) $("scope").addEventListener(what, lively, { passive: true });
function frame(now) {
  requestAnimationFrame(frame);
  if (view === "look") {      // Look up's strip turns with the phone; the radar is out of sight
    if (compass.on && !document.hidden && now - lastDraw >= 48) { lastDraw = now; drawStrip(); }
    return;
  }
  const turning = compass.on && scopeMode() === "sky";
  if (document.hidden || !scopeSeen || now - lastDraw < (turning || now < livelyUntil ? 48 : 200)) return;
  lastDraw = now;
  drawScopeNow(now);
}
requestAnimationFrame(frame);

async function loadWeather(draw, now = false) {
  const wx = await refresh("api/weather", now ? 0 : undefined);     // at most once a minute, shared with the weather slides
  if (draw && view === "wx" && state) renderWeatherTab($("wx-tab"), wx, state);
}
// the header's weather comes with each answer, the tab's is fetched apart: a new report in one refetches the other
let wxSeen = null;
function followWeather(w) {
  const raw = (w && w.raw) || null;
  if (raw === wxSeen) return;
  wxSeen = raw;                               // once per new report, whatever comes back
  const have = latest("api/weather");
  if (raw && raw !== (have && have.now && have.now.raw)) loadWeather(view === "wx", true);
}
let resizeTimer = null;
addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(() => { if (view === "wx") loadWeather(true); }, 250); });
// desktop only: a phone's panels take their contents' height, and redrawing would change it
const panelSizes = new Map();
let panelTimer = null, cardMoved = false;
const panelsResized = new ResizeObserver((entries) => {
  if (KIOSK || phone()) return;
  let moved = false;
  for (const e of entries) {
    const w = Math.round(e.contentRect.width), h = Math.round(e.contentRect.height), was = panelSizes.get(e.target);
    panelSizes.set(e.target, [w, h]);
    if (was && (was[0] !== w || was[1] !== h)) { moved = true; if (e.target.id === "hero" || e.target.id === "side") cardMoved = true; }
  }
  if (!moved) return;
  clearTimeout(panelTimer);
  panelTimer = setTimeout(() => {
    if (!state || view !== "now") return;
    if (cardMoved) heroResized();
    cardMoved = false;
    scopeLabel = "";
    render();
  }, 150);
});
["hero", "side", "scope", "mini-board"].forEach((id) => panelsResized.observe($(id)));
setInterval(() => { if (!document.hidden) loadWeather(view === "wx"); }, 60000);

// on a phone the board and the weather are reached from Around, whose tab stays lit
function paintView() {
  const v = view, tab = phone() && (v === "board" || v === "wx") ? "around" : v;
  document.querySelectorAll(".view").forEach((e) => e.classList.toggle("active", e.id === "view-" + v));
  document.querySelectorAll("nav button").forEach((b) => {
    b.classList.toggle("active", b.dataset.view === tab);
    if (b.dataset.view === tab) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
}
function setView(v) {
  view = v;
  paintView();
  if (v === "log" && state) loadLog(state).catch(() => {});      // its times in the place's zone: not before the first state
  if (v === "wx") loadWeather(true);
  if (v === "scan") loadScanner();
  if (phone()) scrollTo(0, 0);
  address();
  render();
}
function showHealth(h) {
  const t = $("trouble"), off = $("looks-off");
  t.hidden = !h.major;
  document.body.classList.toggle("in-trouble", !!h.major);
  if (h.major) t.innerHTML = `<b>CloudWall has a problem: ${esc(h.major_title || "see the server")}.</b> <span>${esc(h.major)}</span> <small>On the server, \`cloudwall doctor\` says what to do.</small>`;
  off.hidden = !h.subtle || !!h.major;
  if (h.subtle) {
    off.textContent = `Check: ${h.subtle}`;
    off.title = "What the screens show looks right but may not be. On the server, `cloudwall doctor` says why and what to do.";
  }
}

function renderToggles() {
  const on = soundOn(), night = store("night") || "auto";
  for (const b of $("settings-menu").querySelectorAll("button")) {
    const set = b.dataset.sound ? (b.dataset.sound === "on") === on : b.dataset.night === night;
    b.classList.toggle("on", set);
    b.setAttribute("aria-pressed", String(set));
  }
}
function showSettings(open) {
  $("settings-menu").hidden = !open;
  $("btn-settings").setAttribute("aria-expanded", String(open));
}
let allOpen = false;
function renderPicture(dens) {
  const easy = dens === "simple";
  if (KIOSK) {
    renderInto($("next-line"), lineHtml(state, 2, { skip: state.hero && state.hero.hex, short: true }));
    // a small panel: the wordmark gives way before the next flight is cut short
    const first = $("next-line").querySelector(".tl-k + .tl-e");
    document.body.classList.remove("tight");
    if (first && first.scrollWidth > first.clientWidth + 1) document.body.classList.add("tight");
    renderInto($("k-cap"), kioskCaption(state, !!kioskTrouble()));
    return;
  }
  renderInto($("strip"), stripHtml(state, { short: easy, after: easy ? lineHtml(state, 3, { skip: (state.hero || state.next || {}).hex, lands: false }) : axisHtml(state) })); tickTimeline($("strip"), state);
  fitPhrases($("strip"));
  if (easy && WIDE.matches) { renderInto($("side"), sideHtml(state, { notes: 0 })); renderInto($("notes"), notesHtml(state)); }
  else if (easy) { renderInto($("side"), sideHtml(state)); renderInto($("notes"), ""); }
  const n = picture(state).air.length;
  $("show-all").innerHTML = `${allOpen ? "Hide the list" : `Show all ${n} aircraft, grouped`}<span aria-hidden="true">${allOpen ? "⌃" : "⌄"}</span>`;
  $("show-all").setAttribute("aria-expanded", String(allOpen));
  $("view-now").classList.toggle("all-open", allOpen);
}
function render() {
  if (!state) return;
  lively();
  updateSky(state);
  renderToggles();
  const dens = density();
  document.body.classList.toggle("d-simple", dens === "simple");
  document.body.classList.toggle("d-detailed", dens !== "simple");
  document.body.classList.toggle("sky-quiet", quietSky());
  document.body.classList.toggle("card-only", cardOnly());
  document.querySelectorAll("#dens-seg button").forEach((b) => { b.classList.toggle("on", b.dataset.dens === dens); b.setAttribute("aria-pressed", String(b.dataset.dens === dens)); });
  paintTheme();
  const w = state.weather, f = state.flow;
  renderPlace(state, KIOSK);
  $("flow").hidden = !f;
  if (f) $("flow").innerHTML = `${esc(state.airport.iata)} landing ${esc(f.dir)}, runways ${esc(runwayList(f.runways))}`;
  $("wx").hidden = !w;
  if (w) {
    $("wx").innerHTML = weatherHtml(w);
    $("wx").classList.toggle("old", !!w.stale);
    $("wx").title = w.stale ? "The airport's last report is hours old: no newer one has come" : "";
  }
  $("n-wx").textContent = "";      // the flight category is in the top bar
  followWeather(w);
  $("link").hidden = state.status.ok || !state.status.source;
  $("restart").hidden = !state.restart;
  showHealth(state.health || {});
  const tfr = (state.tfrs || []).find((t) => t.active && !t.drones_only);
  $("tfr-chip").hidden = !tfr;
  if (tfr) $("tfr-chip").textContent = `Flight restriction ${tfr.dist_nm < 0.5 ? "overhead" : `${Math.round(tfr.dist_nm)} nm`}`;
  $("n-board").textContent = state.aircraft.filter((a) => !a.on_ground).length || "";
  const em = emergencies(), all = state.emergency || [];
  document.body.classList.toggle("emergency", em.length > 0);
  $("em-chip").hidden = !all.length;
  if (all.length) $("em-chip").textContent = `${all[0].emergency_code} ${all[0].emergency_title}${all.length > 1 ? ` +${all.length - 1}` : ""}`;
  const key = em.map(emKey).join(",");
  if (key !== emShown) {
    if (em.length && em.some((a) => !emShown.includes(emKey(a)))) { chime("alert"); if (view !== homeView()) setView(homeView()); }
    if (!em.length) { forgetHero(); forgetKiosk(); }
    emShown = key;
  }
  if (em.length) state.hero = em[0];            // the radar highlights it
  if (!KIOSK) setScannerHero(state.hero, state.aircraft);
  if (view === "now") {
    if (em.length) renderEmergency($("hero"), state, em, !KIOSK);
    else if (KIOSK) renderKiosk($("hero"), state, { radar: cardOnly(), offline: !!kioskTrouble() });
    else if (cardShown()) renderHero($("hero"), state);
    renderPicture(dens);
    drawScopeNow(); if (!KIOSK) renderMiniBoard(state);
  }
  if (view === "look") renderLookView(em);
  if (view === "around") { renderAround(state); drawScopeNow(); }
  if (view === "board") { keepFocus($("board"), () => { $("board").innerHTML = boardHtml(state); }); fitPhrases($("board")); }
  noticeNew();
  applyFresh();
  markStale();
  if (KIOSK) hush();
}

// the card under Look up follows the aircraft it shows, not the one overhead
let lookA = null;
// said over the photo: where distances are from, or why the compass won't start
function lookNote() {
  const note = $("lk-note"), words = unhidden(compass.failed || hereWords());
  if (note && note.textContent !== words) note.textContent = words;
}
const hideEmergencies = () => { emergencies().forEach((a) => hidden.add(emKey(a))); render(); };
function renderLookView(em) {
  const a = lookA = renderLook($("look"), state, { emergencies: em, unpin: () => pin(null), hide: hideEmergencies, compass: toggleCompass, changed: render });
  lookNote();
  preloadLook(state);
  // its emergency, if it has one, is on the first screen: this is its flight data
  if (a) renderHero($("hero"), { ...state, hero: a, pinned: state.pinned === a.hex ? state.pinned : null });
}

function markStale() {
  const age = dataAge(state), old = age > COUNT_STOP_S && (state.aircraft.length > 0 || !!state.hero);
  const words = `Not updating: positions ${Math.round(age)} s old`;
  document.body.classList.toggle("stale", old);
  if (KIOSK) { const t = kioskTrouble(); $("stale-note").hidden = !t; if (t) $("stale-note").textContent = t; }
  else if (old) { $("link").hidden = false; $("link").textContent = words; }
  // shown too while CloudWall itself isn't answering
  else { $("link").textContent = "Flight data offline"; $("link").hidden = !pollFailed && (!state || state.status.ok || !state.status.source); }
  return old;
}
// The wall panel has no chips: its note says why what it shows can't be trusted (null: it can). Nothing
// answered since it was opened: said once CloudWall has had OPENING_S to start.
const OPENING_S = 10, opened = Date.now();
const lasting = (s) => (s < 120 ? `${Math.round(s)} s` : s < 7200 ? `${Math.round(s / 60)} min` : `${Math.round(s / 3600)} h`);
function kioskTrouble() {
  if (!state) return Date.now() - opened > OPENING_S * 1000 ? "CloudWall isn't answering" : null;
  if (pollFailed) return "CloudWall isn't answering";
  const s = state.status, age = dataAge(state);
  if (!s.ok && s.source) return `Flight data offline${state._fed ? ` for ${lasting((Date.now() - state._fed) / 1000)}` : ""}`;
  return age > COUNT_STOP_S ? `Not updating: positions ${Math.round(age)} s old` : null;
}

// [kiosk] quiet, "23:00-06:30". Wakes for something overhead or due within a minute, an emergency, and
// for WAKE_S after something new worth a look or a tap.
const WAKE_S = 120;
let wokeAt = 0;
function quietNow(d = new Date()) {
  const m = /^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$/.exec(qs.get("quiet") || (state && state.kiosk && state.kiosk.quiet) || "");
  if (!m) return false;
  const a = +m[1] * 60 + +m[2], b = +m[3] * 60 + +m[4], t = minutesOf(d);
  return a <= b ? t >= a && t < b : t >= a || t < b;
}
function hush() {
  let on = !!state && quietNow() && !emergencies().length && Date.now() - wokeAt > WAKE_S * 1000;
  if (on) {
    const R = state.tracking.overhead_nm, t = since(state);
    on = !picture(state).air.some((a) => a.dist <= R || (a.cpa_s - t > 0 && a.cpa_s - t < 60 && a.cpa_nm <= R));
  }
  document.body.classList.toggle("hush", on);
}
function wake() { wokeAt = Date.now(); hush(); }

// At most once in REFLASH_MS per aircraft, and not for what was there on opening. Rows are redrawn every
// update: each picks the glow up where it had got to.
const FRESH_MS = 3000, REFLASH_MS = 10 * 60 * 1000;
const fresh = new Map(), flashedAt = new Map();
let seenNotable = null, lastNext = null;
function noticeNew() {
  const now = Date.now(), next = (state.hero || state.next || {}).hex || null;
  const notable = new Set(picture(state).air.filter((a) => a.notable && a.notable !== "emergency").map((a) => a.hex));
  for (const [hex, at] of flashedAt) if (now - at >= REFLASH_MS) flashedAt.delete(hex);     // or it grows for weeks
  if (seenNotable) {
    const flash = (hex) => {
      if (now - (flashedAt.get(hex) || 0) < REFLASH_MS) return;
      flashedAt.set(hex, now); fresh.set(hex, now); flashCraft(hex);
    };
    for (const hex of notable) if (!seenNotable.has(hex)) { flash(hex); if (KIOSK) wokeAt = now; }
    if (next && next !== lastNext) flash(next);
  }
  seenNotable = notable; lastNext = next;
}
// the lists are redrawn with every answer: the mark is put back after each
let pointed = null;
function applyPointed() {
  for (const e of document.querySelectorAll(":is(main, header) .pointed")) if (e.dataset.hex !== pointed) e.classList.remove("pointed");
  if (pointed) for (const e of document.querySelectorAll(`:is(main, header) [data-hex="${CSS.escape(pointed)}"]`)) e.classList.add("pointed");
}
function point(hex) { if (hex !== pointed) { pointed = hex; applyPointed(); } }
if (!KIOSK) {
  document.addEventListener("pointerover", (e) => { if (e.pointerType !== "touch") point(e.target.closest?.(":is(main, header) [data-hex]")?.dataset.hex || null); });
  document.documentElement.addEventListener("pointerleave", () => point(null));
}
function applyFresh() {
  applyPointed();
  const now = Date.now();
  for (const e of document.querySelectorAll(":is(main, header) .fresh[data-hex]:not(.craft)")) {
    if (!fresh.has(e.dataset.hex)) { e.classList.remove("fresh"); e.style.animationDelay = ""; }
  }
  for (const [hex, t0] of fresh) {
    const gone = now - t0;
    if (gone > FRESH_MS) { fresh.delete(hex); continue; }
    for (const e of document.querySelectorAll(`main [data-hex="${CSS.escape(hex)}"]:not(.craft), header [data-hex="${CSS.escape(hex)}"]`)) {
      if (e.classList.contains("fresh")) continue;
      e.style.animationDelay = `-${gone}ms`;
      e.classList.add("fresh");
    }
  }
}
// CloudWall not answering: the last positions are kept for STALE_S (as the server does with a silent feed)
const STALE_S = 60;
let lastAnswer = Date.now();
let pollFailed = false;
function dropStale() {
  if (!state || document.hidden || Date.now() - lastAnswer < STALE_S * 1000) return;
  if (!state.status.ok && !state.aircraft.length && !state.hero) return;
  state = { ...state, aircraft: [], beyond: [], hero: null, next: null, pinned: null, overhead: null, emergency: [], heard: [],
    status: { ...state.status, ok: false, source: state.status.source || "CloudWall" } };
  stateAtPerf += 0.001;         // a new picture, as far as the radar's static layer goes
  lastSaid = null;
  render();
}

let pollSeq = 0, shownSeq = 0, serverStarted = null, lastSaid = null;
// Look up's: what it shows first, kept there; what it shows, sent back whole
const lookParams = () => (phone() ? `${lookFirst() ? `&first=${lookFirst()}` : ""}${view === "look" && lookShown() ? `&show=${encodeURIComponent(lookShown())}` : ""}` : "");
async function poll() {
  if (document.hidden) return;          // a hidden tab doesn't count as an open screen
  freshenHere();
  const seq = ++pollSeq, asked = myPin;
  try {
    const shown = state && view === radarView() ? scopeMode() : null, prefs = radarPrefs();
    const off = centred() ? 1 + hereFrom() / prefs.range : 1;
    const far = shown === "radar" && prefs.style === "atc" ? `&square=1${off > 1 ? `&reach=${(Math.SQRT2 * off).toFixed(2)}` : ""}`
      : shown === "radar" ? `&reach=${(radarReach() * off).toFixed(2)}`
      : shown === "map" ? `&reach=${(mapReach() * off).toFixed(2)}` : off > 1 ? `&reach=${off.toFixed(2)}` : "";
    const text = await (await api(`api/state?range=${shown && shown !== "sky" ? prefs.range : 0}${far}` +
      (asked ? `&pin=${encodeURIComponent(asked)}` : "") + atParam() + lookParams())).text();
    // answers can cross: keep the newest, and drop one asked for a flight no longer followed
    if (seq < shownSeq || asked !== myPin) return;
    // an answer often repeats the last but for the time: nothing is redrawn
    const said = text.replace(/"now": ?[\d.]+/, "");
    if (said === lastSaid && state && !pollFailed && !document.body.classList.contains("stale")) { shownSeq = seq; lastAnswer = Date.now(); return; }
    const s = JSON.parse(text);
    lastSaid = said;
    // a restarted server may have a newer page: a wall panel reloads at once, others once untouched for a while
    if (serverStarted == null) serverStarted = s.started;
    else if (s.started && s.started !== serverStarted && (KIOSK || Date.now() - lastTouch > 120000)) { location.reload(); return; }
    // a wall panel moved to another place starts afresh
    if (KIOSK && state?.home && s.home && (state.home.lat !== s.home.lat || state.home.lon !== s.home.lon)) { location.reload(); return; }
    // a desktop's stored place the server doesn't know (removed on another screen) is forgotten, and the
    // page starts afresh on the place it was given (one asked for in the address stays the address's)
    if (!KIOSK && !carFollowed() && placeChoice && s.place !== placeChoice && !qs.has("place") && store("place") === placeChoice) { store("place", ""); store("placeBy", ""); }
    if (!carFollowed() && followPlace(s)) return;
    if (carFollowed() && s.place !== (state && state.place)) changePlace(s.place);
    else if (!KIOSK && state && s.place !== state.place) { location.reload(); return; }
    shownSeq = seq;
    state = s;
    setZone(s.airport?.tz);
    lastAnswer = Date.now();
    pollFailed = false;
    // positions are as old as the server's last feed update, not this answer, so aircraft don't step back
    const age = state.status && state.status.updated ? Math.min(STALE_S, Math.max(0, state.now - state.status.updated)) * 1000 : 0;
    stateAt = state._at = Date.now() - age;
    stateAtPerf = performance.now() - age;
    state._fed = state.status && state.status.updated ? Date.now() - Math.max(0, state.now - state.status.updated) * 1000 : 0;   // the last positions, uncapped
    if (asked && state.pinned !== asked) pin(null);
    if (mapFor !== state.airport.icao) { mapFor = state.airport.icao; loadMap(mapFor).then(() => { scopeLabel = ""; }); }
    const over = state.overhead;
    if (over && over !== lastOverhead) {
      const a = state.aircraft.find((x) => x.hex === over);
      chime(/RARE|MILITARY|EMERGENCY|HIJACK|RADIO/.test(((a && a.badges) || []).join(" ")) ? "rare" : "arrival");
      if (a && !KIOSK) $("said").textContent = `Overhead now: ${flightName(a)}${a.type_name ? `, ${a.type_name}` : ""}${a.route && a.route.plausible ? ` from ${a.route.origin.city || a.route.origin.iata} to ${a.route.dest.city || a.route.dest.iata}` : ""}.`;
      if (view !== homeView() && Date.now() - lastTouch > 45000) setView(homeView());
    }
    lastOverhead = over;
    render();
  } catch (e) { if (seq >= shownSeq) { pollFailed = true; markStale(); } }
}
// a missing logo (404): the colour swatch shows in its place
document.addEventListener("error", (e) => {
  const t = e.target;
  if (t instanceof HTMLImageElement && t.classList.contains("logo") && !t.id) {
    logoFailed(decodeURIComponent((t.getAttribute("src") || "").split("/").pop().split("?")[0]));
    t.closest(".logo-tile").remove();
  }
}, true);
// a tap on the hushed wall panel only wakes it (capture: before the handlers below)
document.addEventListener("click", (e) => { if (document.body.classList.contains("hush")) { e.stopImmediatePropagation(); e.preventDefault(); wake(); } }, true);
document.addEventListener("click", (e) => {
  const b = e.target.closest(".tr[data-hex], .q-row[data-hex], .n-row[data-hex], .pf-craft[data-hex]");
  if (b && !b.closest("#board")) { pin(b.dataset.hex); if (view === "around") setView("look"); return; }
  const nx = e.target.closest(".ar-next[data-hex]");
  if (nx) { pin(nx.dataset.hex); setView("look"); return; }
  const go = e.target.closest(".ar-links [data-view]");
  if (go) { setView(go.dataset.view); return; }
  const d = e.target.closest("button[data-dens]");
  if (d) {      // a button wins over the address
    qs.delete("density"); store("density", d.dataset.dens);
    forgetHero(); forgetKiosk(); scopeLabel = ""; allOpen = false;
    render();
  }
});
$("side").addEventListener("click", (e) => { if (state && state.pinned && e.target.closest("[data-let]")) pin(null); });
$("show-all").addEventListener("click", () => { allOpen = !allOpen; render(); });

document.addEventListener("pointerdown", () => { lastTouch = Date.now(); });
document.querySelector("nav").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setView(b.dataset.view); });
$("board").addEventListener("click", (e) => { const r = e.target.closest("[data-hex]"); if (r) { pin(r.dataset.hex); setView(homeView()); } });
$("board").addEventListener("keydown", (e) => {
  const r = (e.key === "Enter" || e.key === " ") && e.target.closest("tr[data-hex]");
  if (r) { e.preventDefault(); pin(r.dataset.hex); setView(homeView()); }
});
// a target past the tracking radius has no flight card
$("radar").addEventListener("click", (e) => {
  const g = e.target.closest("g[data-hex]");
  if (g && state && state.aircraft.some((a) => a.hex === g.dataset.hex)) {
    pin(g.dataset.hex);
    if (phone()) setView("look");
  }
});
$("hero").addEventListener("click", (e) => {
  // the wall panel's side view: the document's click handler selects it
  if (!state || e.target.closest(".q-row, .pf-craft")) return;
  const pic = e.target.closest("[data-pic]");
  if (pic) { setPicture(pic.dataset.pic); return; }
  const med = e.target.closest("[data-media]");
  if (med) { setMedia(med.dataset.media); return; }
  const ab = !KIOSK && e.target.closest("[data-about]"), of = view === "look" ? lookA : state.hero;
  if (ab && of) { openAbout(ab.dataset.about, aboutContext(of)); return; }
  if (e.target.closest("#em-hide")) { hideEmergencies(); return; }
  if (emergencies().length || view === "look") return;
  if (KIOSK) { if (myPin) pin(null); else if (!state.hero) { kioskNext(); render(); } return; }
  if (state.pinned) pin(null); else if (!state.hero) { nextSlide(); render(); }
});
$("scope-seg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { store("scope", b.dataset.mode); scopeLabel = ""; } });
// a button wins over the address
$("mapstyle-seg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { store("mapStyle", b.dataset.map); scopeLabel = ""; } });
$("style-seg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { qs.delete("radar"); store("radarStyle", b.dataset.style); scopeLabel = ""; } });
$("heat-by").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { store("mapHeatBy", b.dataset.by); scopeLabel = ""; } });
// two fingers (or a trackpad's pinch) zoom the radar and map from step to step
function zoomTo(nm) {
  if (KIOSK) return;          // the wall panel's range is the control board's
  const steps = zoomSteps(radarRanges());
  const to = steps.reduce((b, x) => (Math.abs(Math.log(x / nm)) < Math.abs(Math.log(b / nm)) ? x : b), steps[0]);
  if (to === radarPrefs().range) return;
  qs.delete("range"); store("range", String(to)); scopeLabel = ""; lively(); drawScopeNow(); poll();
}
const fingers = new Map();
let pinchFrom = null, wheelNm = null, wheelAt = 0;
const spread = () => { const [a, b] = [...fingers.values()]; return Math.hypot(a[0] - b[0], a[1] - b[1]); };
// moves and lifts are heard on the window: the radar is redrawn under the fingers, and a lift then
// goes to the page; a first finger down forgets any whose lift was missed
$("radar").addEventListener("pointerdown", (e) => {
  if (e.pointerType !== "touch" || KIOSK) return;
  if (e.isPrimary) fingers.clear();
  fingers.set(e.pointerId, [e.clientX, e.clientY]);
  if (fingers.size === 2) pinchFrom = { d: spread(), nm: radarPrefs().range };
});
window.addEventListener("pointermove", (e) => {
  if (!fingers.has(e.pointerId)) return;
  fingers.set(e.pointerId, [e.clientX, e.clientY]);
  if (pinchFrom && fingers.size === 2 && scopeMode() !== "sky") zoomTo(pinchFrom.nm * pinchFrom.d / Math.max(10, spread()));
});
for (const what of ["pointerup", "pointercancel"]) window.addEventListener(what, (e) => { fingers.delete(e.pointerId); if (fingers.size < 2) pinchFrom = null; });
// Safari's own pinch would zoom the page
$("radar").addEventListener("gesturestart", (e) => e.preventDefault());
$("radar").addEventListener("wheel", (e) => {
  if (!e.ctrlKey || KIOSK || scopeMode() === "sky") return;
  e.preventDefault();
  if (wheelNm == null || e.timeStamp - wheelAt > 400) wheelNm = radarPrefs().range;
  wheelAt = e.timeStamp;
  wheelNm = clamp(wheelNm * Math.exp(e.deltaY * 0.01), 1, 60);
  zoomTo(wheelNm);
}, { passive: false });
const showKey = (on) => { $("scope-key").hidden = !on; $("btn-key").setAttribute("aria-expanded", String(on)); $("btn-key").classList.toggle("on", on); keyAt = null; };
$("btn-key").addEventListener("click", () => showKey($("scope-key").hidden));
$("scope-key").addEventListener("click", (e) => { if (e.target.closest("[data-key-close]")) showKey(false); });
$("btn-heat").addEventListener("click", () => { store("mapHeat", heatOn() ? "off" : "on"); scopeLabel = ""; });
$("btn-tracks").addEventListener("click", () => { const on = radarPrefs().tracks; qs.delete("tracks"); store("tracks", on ? "off" : "on"); scopeLabel = ""; });
$("range-seg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { qs.delete("range"); store("range", b.dataset.range); scopeLabel = ""; poll(); } });
$("btn-settings").addEventListener("click", () => showSettings($("settings-menu").hidden));
$("settings-menu").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (b && b.dataset.sound) { setSound(b.dataset.sound === "on"); renderToggles(); }
  if (b && b.dataset.night) { store("night", b.dataset.night); render(); }
});
document.addEventListener("pointerdown", (e) => { if (!e.target.closest(".settings")) showSettings(false); });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("settings-menu").hidden) { showSettings(false); $("btn-settings").focus(); }
});

(function asking() {
  const every = state && state.status && state.status.every ? state.status.every : 2;
  setTimeout(() => { poll(); asking(); }, Math.min(2000, Math.max(1000, every * 1000)));
})();
document.addEventListener("visibilitychange", () => { if (!document.hidden) { lastAnswer = Date.now(); poll(); } });
setInterval(() => {
  if (KIOSK && myPin && Date.now() - lastTouch > KIOSK_PIN_S * 1000) pin(null);
  dropStale();
  if (markStale() || !state) return;
  const elapsed = (Date.now() - stateAt) / 1000;
  if (view === "look") { tickCounts($("view-look"), state); lookNote(); tickHero(elapsed); return; }
  if (view === "around") { tickCounts($("view-around"), state); return; }
  if (view !== "now") return;
  tickCounts($("view-now"), state);
  if (KIOSK) { tickCounts($("next-line"), state); hush(); } else tickTimeline($("strip"), state);
  if (emergencies().length) { renderEmergency($("hero"), state, emergencies(), !KIOSK); return; }
  if (!cardShown()) return;
  if (KIOSK) tickKiosk(elapsed, state.hero ? null : state);
  else if (state.hero) tickHero(elapsed); else renderHero($("hero"), state);
}, 1000);
setInterval(() => { if (state && view === "board" && !document.hidden) tickCounts($("board"), state); }, 1000);
setInterval(() => { if (state && view === "log" && !document.hidden) loadLog(state).catch(() => {}); }, 30000);
setInterval(() => {
  const d = new Date(), z = String(d.getUTCHours()).padStart(2, "0") + String(d.getUTCMinutes()).padStart(2, "0") + "Z";
  $("clock").innerHTML = `${timeOf(d, { hour: "2-digit", minute: "2-digit" })}<small>${z}</small>`;
}, 1000);
applyPhone();
resumeCompass();
followHere();
if (!KIOSK) { addEventListener("hashchange", fromAddress); if (location.hash) fromAddress(); }
// opened at #wx or #log, the tab waits for the first state
poll().then(() => { loadWeather(view === "wx"); if (view === "log" && state) loadLog(state).catch(() => {}); });
if (!KIOSK) startScanner();
$("em-chip").addEventListener("click", () => { hidden.clear(); emShown = ""; setView(homeView()); render(); });
$("tfr-chip").addEventListener("click", () => setView("wx"));
