// The phone's Look up: the aircraft someone outside is most likely looking at, its photo, type and journey.
// The server orders what can be seen and says where to look (state.look), and sends the one shown whole
// (state.shown, asked for with show=); the flight card under it (app.js moves #hero into #lk-more) has the rest.
import { $, esc, num, mmss, ident, clamp, since, POINTS, fromWords } from "./util.js";
import { showLogo, cardBadges, typeWords, operatorWords, credit, routeNote } from "./parts.js";
import { plate, typeInfo, kindPlate } from "./plate.js";
import { nowLine, noRoute } from "./situation.js";
import { compass, facing } from "./compass.js";
import { travelling } from "./here.js";
import { sky } from "./sky.js";

const SPAN = 180;         // degrees of the horizon the strip shows
const SWIPE_PX = 50;

let pick = null;          // hex swiped to, kept while it can be seen
let pan = null;           // where the strip was dragged to (degrees), with no compass
let last = null, hooks = {}, alarms = [];      // alarms: the emergencies not put aside
let shown = { hex: null, photo: null, logo: null, plate: null };

const SKELETON = `
<div class="lk-first" id="lk-first">
  <div class="lk-sky" id="lk-sky"><svg class="lk-strip" id="lk-strip" role="img" aria-label="Where to look, along the horizon"></svg></div>
  <figure class="lk-photo" id="lk-photo"><div class="lk-plate sil-box" id="lk-plate"></div><p class="lk-note" id="lk-note" role="status"></p></figure>
  <div class="lk-who">
    <div class="lk-names"><div class="lk-flight"><b id="lk-flight"></b><span class="badges" id="lk-badges"></span></div><div class="lk-type" id="lk-type"></div></div>
    <div class="logo-tile" id="lk-logo" hidden><img class="logo" id="lk-logo-img" alt=""></div>
  </div>
  <div class="lk-trip" id="lk-trip"></div>
  <div class="lk-where" id="lk-where"></div>
  <div class="lk-tools"><div class="lk-pager" id="lk-pager"></div>
    <button class="lk-compass" id="lk-compass" aria-pressed="false" title="Turn the strip with the phone: point it where you're looking">Compass</button></div>
</div>
<div class="lk-none" id="lk-none" hidden></div>`;

// the fullest record of it there is: the card's, the one shown, then the plain one
const byHex = (state, hex) => [state.hero, state.shown].find((a) => a && a.hex === hex)
  || state.aircraft.find((a) => a.hex === hex) || (state.beyond || []).find((a) => a.hex === hex) || null;

// a flight followed from the board or the radar; an emergency not put aside; one swiped to; the likeliest
function choice(state) {
  const list = state.look || [];
  if (alarms.length) return alarms[0];
  if (state.pinned && state.hero) return state.hero;
  if (pick && !list.some((l) => l.hex === pick)) pick = null;
  const hex = pick || (list[0] && list[0].hex);
  return hex ? byHex(state, hex) : null;
}
// sent as first=: kept first unless another becomes much likelier; as show=: the one on screen
export const lookFirst = () => (last && last.look && last.look[0] ? last.look[0].hex : null);
export const lookShown = () => shown.hex;

// opts: emergencies (not put aside), unpin(), hide() (puts them aside), compass(), changed()
export function renderLook(el, state, opts = {}) {
  hooks = opts;
  alarms = opts.emergencies || [];
  last = state;
  if (!el.querySelector("#lk-first")) { el.innerHTML = SKELETON; listen(el); shown = { hex: null, photo: null, logo: null, plate: null }; }
  const a = choice(state), entry = a && (state.look || []).find((l) => l.hex === a.hex);
  $("lk-first").hidden = !a;
  $("lk-more").hidden = !a;
  $("lk-none").hidden = !!a;
  if (!a) { shown.hex = null; noneHtml(state); drawStrip(); return null; }
  if (shown.hex !== a.hex) { shown.hex = a.hex; $("lk-first").classList.remove("enter"); void $("lk-first").offsetWidth; $("lk-first").classList.add("enter"); }
  who(a, state);
  photo(a);
  set("lk-trip", tripHtml(a, state));
  set("lk-where", whereHtml(a, entry, state));
  set("lk-pager", pagerHtml(state, a));
  drawStrip();
  return a;
}

function set(id, html) { const e = $(id); if (e._html !== html) e.innerHTML = e._html = html; }

function who(a, state) {
  $("lk-flight").textContent = ident(a);
  const b = cardBadges(a);
  if ($("lk-badges").innerHTML !== b) $("lk-badges").innerHTML = b;
  const type = typeWords(a.type_name) || a.type || "Type not known", by = operatorWords(a);
  set("lk-type", `<span>${esc(type)}</span>${by ? `<span class="lk-by">${esc(by)}</span>` : ""}`);
  const logo = `${a.hex}|${a.airline_iata || ""}`;
  if (shown.logo !== logo) { shown.logo = logo; showLogo($("lk-logo"), $("lk-logo-img"), state, a.airline_iata); }
}

// the type's drawing until the photo has loaded, or for good without one
function photo(a) {
  const info = typeInfo(a), key = `${info.type}|${info.shape}|${info.length}|${a.icon}`;
  if (shown.plate !== key) { shown.plate = key; $("lk-plate").innerHTML = plate(info, { dim: false }) || kindPlate(a.icon); }
  const fig = $("lk-photo"), src = a.photo && a.photo_by ? a.photo : null;
  if (shown.photo === src) return;
  shown.photo = src;
  fig.querySelectorAll(":scope > img, .credit").forEach((e) => e.remove());
  fig.classList.remove("has-photo");
  if (!src) return;
  const img = new Image();
  img.referrerPolicy = "no-referrer";
  img.alt = `${ident(a)}, photographed by ${a.photo_by}`;
  img.onload = () => {
    if (shown.photo !== src) return;
    fig.prepend(img);
    fig.insertAdjacentHTML("beforeend", credit(a.photo_link, a.photo_by));
    fig.classList.add("has-photo");
  };
  img.src = src;
}

function tripHtml(a, state) {
  if (a.emergency && alarms.some((x) => x.hex === a.hex)) {
    return `<div class="lk-em"><b>Squawk ${esc(a.emergency_code)}: ${esc(a.emergency_title)}</b><span>${esc(a.emergency_meaning)}</span>` +
      `<button class="lk-em-hide" data-em-hide>Hide for this flight</button></div>`;
  }
  const r = a.route && a.route.plausible ? a.route : null, doing = nowLine(a, state);
  if (r) {
    const end = (p) => `<b>${esc(p.city || p.name || p.iata || "?")}</b> <small>${esc(p.iata || "")}</small>`;
    return `<div class="lk-route">${end(r.origin)}<span class="lk-arrow" aria-label="to">→</span>${end(r.dest)}</div><div class="lk-doing">${esc(doing || routeNote(r))}</div>`;
  }
  const [what] = noRoute(a, state);
  return `<div class="lk-route plain"><b>${esc(what)}</b></div>${doing && doing !== what ? `<div class="lk-doing">${esc(doing)}</div>` : ""}`;
}

// where to look: the server's words for one in view, else how far off and which way
function whereHtml(a, entry, state) {
  const where = entry ? entry.where : `${a.dist.toFixed(1)} nm ${a.compass} ${fromWords(state).of}${a.elev != null && a.elev > 0 ? `, about ${Math.round(a.elev)}° up` : ""}`;
  const moving = entry && entry.moving ? `, <span class="lk-moving">${esc(entry.moving)}</span>` : "";
  const facts = [a.alt == null || a.on_ground ? null : `${num(a.alt)} ft, ${a.phase}`, `${a.dist.toFixed(1)} nm away`, a.gs ? `${num(a.gs)} kt` : null].filter(Boolean).join(" · ");
  const sound = entry && entry.sound ? `<div class="lk-sound">${esc(entry.sound.words)}</div>` : "";
  const t = since(state), coming = a.due && a.cpa_s - t > 5 ? `<div class="lk-due">${fromWords(state).over === "overhead" ? "Overhead" : "Over the house"} in <b data-oh="${a.cpa_s}">${mmss(a.cpa_s - t)}</b></div>` : "";
  return `<div class="lk-look"><b>${esc(where)}</b>${moving}</div><div class="lk-facts">${esc(facts)}</div>${coming}${sound}`;
}

function pagerHtml(state, a) {
  const list = state.look || [], i = list.findIndex((l) => l.hex === a.hex);
  if (list.length < 2 && i >= 0) return "";
  const dots = list.map((l, j) => `<button class="lk-dot${j === i ? " on" : ""}" data-look="${esc(l.hex)}" aria-label="${esc(ident(byHex(state, l.hex) || { hex: l.hex }))}"></button>`).join("");
  // an emergency stays first until a swipe or Hide puts it aside
  const alarm = alarms.length > 0;
  const words = alarm ? (list.length ? "Emergency: swipe for the rest" : "Emergency") : i < 0 ? "Followed" : `${i + 1} of ${list.length} in view`;
  return `<button class="lk-step" data-step="-1" aria-label="Previous"${alarm || i <= 0 ? " disabled" : ""}>‹</button><span class="lk-dots">${dots}</span>` +
    `<span class="lk-count">${words}</span><button class="lk-step" data-step="1" aria-label="Next"${(alarm ? !list.length : i >= list.length - 1) ? " disabled" : ""}>›</button>`;
}

function noneHtml(state) {
  const n = state.aircraft.filter((x) => !x.on_ground).length, next = state.next, t = since(state);
  const blind = !n && !state.status.ok && !!state.status.source;
  set("lk-none", `<h1>${blind ? "No flight data" : "Nothing you'd see right now"}</h1>` +
    `<p>${blind ? "Aircraft show here again as soon as positions arrive." : n ? `${n} aircraft within ${state.tracking.radius_nm} nm, all too low or too far off to see.` : `No aircraft within ${state.tracking.radius_nm} nm.`}</p>` +
    (next ? `<p class="lk-next">Next ${fromWords(state).over}: <b>${esc(ident(next))}</b>${next.type_name ? `, ${esc(typeWords(next.type_name))}` : ""}, in <b data-oh="${next.cpa_s}">${mmss(Math.max(0, next.cpa_s - t))}</b>${next.passes ? `, passing ${esc(next.passes)}` : ""}.</p>` : ""));
}

// along the horizon: across is direction (SPAN degrees), up is height above it
export function drawStrip() {
  const svg = $("lk-strip"), state = last;
  if (!svg || !state || !svg.clientWidth) return;
  const W = svg.clientWidth, H = svg.clientHeight, base = H - 14;
  // the way the phone faces, else (in a car, from the server's words too) the way it's going
  const a = choice(state), heading = facing() ?? (state.observer && state.observer.from === "you" ? travelling() : null);
  const centre = heading != null ? heading : pan != null ? pan : a ? a.brg : 180;
  const x = (b) => W / 2 + (((b - centre + 540) % 360) - 180) / SPAN * W;
  const y = (e) => base - (base - 10) * Math.pow(clamp(e, 0, 90) / 90, 0.6);
  // a name near either end is set inward, not cut off
  const label = (cls, px, py, words) => `<text class="${cls}${px < 36 ? " l" : px > W - 36 ? " r" : ""}" x="${px.toFixed(1)}" y="${py.toFixed(1)}">${esc(words)}</text>`;
  const parts = [`<rect class="lk-gnd" x="0" y="${base}" width="${W}" height="${H - base}"/>`, `<path class="lk-hz" d="M0,${base}H${W}"/>`];
  for (let b = 0; b < 360; b += 45) {
    const px = x(b);
    if (px < 8 || px > W - 8) continue;
    parts.push(`<text class="lk-pt${b % 90 ? "" : " main"}" x="${px.toFixed(1)}" y="${H - 2}">${POINTS[b / 22.5]}</text>`);
  }
  const sun = sky.sun;
  if (sun && sun.el > -1 && Math.abs(x(sun.az) - W / 2) < W / 2) parts.push(`<circle class="lk-sun" cx="${x(sun.az).toFixed(1)}" cy="${y(sun.el).toFixed(1)}" r="7"/>`);
  const list = state.look || [];
  // a name only where it has room: the chosen one's first, then in the server's order
  const named = a && a.elev != null ? [[x(a.brg), y(Math.max(a.elev, 0))]] : [];
  const roomy = (px, py) => named.every(([qx, qy]) => Math.abs(qx - px) > 64 || Math.abs(qy - py) > 14);
  for (const l of list) {
    const c = byHex(state, l.hex);
    if (!c || (a && c.hex === a.hex) || c.elev == null) continue;
    const px = x(c.brg), py = y(c.elev);
    if (px < 0 || px > W) continue;
    const name = roomy(px, py) ? label("", px, py - 7, ident(c)) : "";
    if (name) named.push([px, py]);
    parts.push(`<g class="lk-other" data-look="${esc(c.hex)}"><circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="3.5"/>` +
      `${name}<circle class="lk-hit" cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="14"/></g>`);
  }
  if (a && a.elev != null) {
    const entry = list.find((l) => l.hex === a.hex), s = entry && entry.sound;
    let px = x(a.brg);
    const py = y(Math.max(a.elev, 0));
    if (s) {
      const sx = x(s.brg), sy = y(s.elev);
      if (sx > -10 && sx < W + 10) parts.push(`<path class="lk-heard-line" d="M${sx.toFixed(1)},${sy.toFixed(1)}L${px.toFixed(1)},${py.toFixed(1)}"/>` +
        `<circle class="lk-heard" cx="${sx.toFixed(1)}" cy="${sy.toFixed(1)}" r="5"/><text class="lk-heard-t" x="${sx.toFixed(1)}" y="${(sy + 15).toFixed(1)}">heard</text>`);
    }
    if (px < 8 || px > W - 8) {
      // off the strip: an arrow at the edge it's past
      const left = px < 8;
      px = left ? 4 : W - 4;
      parts.push(`<path class="lk-edge" d="M${px},${py}l${left ? 9 : -9},-6v12z"/><text class="lk-edge-t${left ? "" : " r"}" x="${left ? 16 : W - 16}" y="${py + 4}">${esc(ident(a))}</text>`);
    } else parts.push(`<circle class="lk-me" cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="6"/>${label("lk-me-t", px, py - 10, ident(a))}`);
  }
  if (heading != null) parts.push(`<path class="lk-facing" d="M${W / 2 - 6},0h12l-6,7z"/>`);
  const html = parts.join("");
  if (svg._html !== html) { svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.innerHTML = svg._html = html; }
  const btn = $("lk-compass");
  if (btn.getAttribute("aria-pressed") !== String(compass.on)) btn.setAttribute("aria-pressed", String(compass.on));
}

function step(d) {
  const state = last, list = (state && state.look) || [];
  if (!list.length) return;
  if (alarms.length) { pick = null; if (hooks.hide) hooks.hide(); return; }
  const a = choice(state), i = list.findIndex((l) => l.hex === (a && a.hex));
  const j = clamp(i + d, 0, list.length - 1);
  if (i >= 0 && j === i) return;
  choose(list[j].hex);
}
function choose(hex) {
  const list = (last && last.look) || [];
  pick = list[0] && list[0].hex === hex ? null : hex;
  pan = null;
  if (last && last.pinned && hooks.unpin) hooks.unpin();
  if (hooks.changed) hooks.changed();
}

function listen(el) {
  el.addEventListener("click", (e) => {
    const s = e.target.closest("[data-step]");
    if (s) return step(+s.dataset.step);
    const d = e.target.closest("[data-look]");
    if (d) { if (alarms.length && hooks.hide) hooks.hide(); return choose(d.dataset.look); }
    if (e.target.closest("[data-em-hide]") && hooks.hide) return hooks.hide();
    if (e.target.closest("#lk-compass") && hooks.compass) return hooks.compass();
  });
  // a swipe across the card steps through what's in view; a drag along the strip turns it. Moves and
  // lifts are heard on the window: an update can redraw what the finger came down on, and the lift
  // then goes to the page, not the card
  let down = null;
  el.addEventListener("pointerdown", (e) => {
    if (!e.isPrimary || e.target.closest("button, a")) return;
    const strip = e.target.closest("#lk-sky");
    down = { x: e.clientX, y: e.clientY, strip: !!strip, from: pan, moved: false };
  });
  window.addEventListener("pointermove", (e) => {
    if (!down || !down.strip || facing() != null || travelling() != null) return;
    const svg = $("lk-strip"), a = choice(last);
    const from = down.from != null ? down.from : a ? a.brg : 180;
    if (Math.abs(e.clientX - down.x) > 4) down.moved = true;
    pan = (from - ((e.clientX - down.x) / svg.clientWidth) * SPAN + 360) % 360;
    drawStrip();
  });
  const up = (e) => {
    if (!down) return;
    const dx = e.clientX - down.x, dy = e.clientY - down.y, was = down;
    down = null;
    if (!was.strip && Math.abs(dx) > SWIPE_PX && Math.abs(dx) > 1.5 * Math.abs(dy)) step(dx < 0 ? 1 : -1);
  };
  window.addEventListener("pointerup", up);
  window.addEventListener("pointercancel", () => { down = null; });
}

// the next ones' photos, fetched ahead so a swipe doesn't wait
export function preloadLook(state) {
  for (const l of (state.look || []).slice(0, 4)) {
    const c = byHex(state, l.hex);
    if (c && c.photo && !preloaded.has(c.photo)) { preloaded.add(c.photo); const i = new Image(); i.referrerPolicy = "no-referrer"; i.src = c.photo; }
  }
}
const preloaded = new Set();
