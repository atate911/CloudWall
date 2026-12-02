// The left-hand panel: the flight card for the aircraft overhead, or a rotating idle display.
import { $, esc, num, mmss, ident, offset, clamp, tidyName, projected, azEl, POINTS, seatWords, phone, since, dataAge, runwayList, store, timeOf, dateOf, api } from "./util.js";
import { plate, kindPlate, renderLineup, todaysFleet, drawn, typeInfo } from "./plate.js";
import { drawing } from "./silhouette.js";
import { flap, roll } from "./fx.js";
import { map, tileLayout, runwaysFor } from "./map.js";
import { weatherSlide } from "./weather.js";
import { showLogo, badges, boardFlight, localPlace, localWords, recordsHtml, heardGroups, shortType } from "./parts.js";
import { latest, refresh } from "./fresh.js";
import { mappable, drawRouteMap, moveRouteMap, routeScale, routeHeight } from "./routemap.js";
import { medIcon, hospitalLine, skyLook, nowLine } from "./situation.js";

function enter(el) {
  el.classList.add("enter");
  clearTimeout(el._enterTimer);
  el._enterTimer = setTimeout(() => el.classList.remove("enter"), 500);
}

let cur = { hex: null, routeKey: null, cpa0: 0, photo: null };
let slide = 0, slideAt = Date.now(), slideShown = -1, refit = false;
const SLIDE_SECONDS = 14;

const SKELETON = `
  <div class="h-id">
  <div class="h-kicker"><span class="label" id="h-why"></span><span class="heard-by" id="h-heard" hidden></span><button type="button" class="pin-chip so-let" id="h-pin" hidden>Back to overhead</button><span class="est-chip" id="h-est" hidden></span>
    <div class="seg pic" id="h-pic" role="group" aria-label="The card's picture" hidden><button data-pic="map" title="The route on a map">Route</button><button data-pic="plate" title="The aircraft's drawing, and its photo">Aircraft</button></div></div>
  <div class="h-top">
    <div class="h-what">
      <div class="h-type" id="h-type"></div>
      <div class="h-who"><div class="flaps flight" id="h-flight"></div><span id="h-airline"></span><small id="h-sub"></small>
        <div class="tags"><div class="badges" id="h-badges"></div></div></div>
    </div>
    <div class="logo-tile" id="h-logo" hidden><img class="logo" id="h-logo-img" alt=""></div>
  </div>
  <p class="h-doing" id="h-doing"></p>
  </div>
  <div class="h-route" id="h-route"></div>
  <div class="metrics">
    <div class="metric"><div class="label">Altitude</div><div class="v"><span id="h-alt"></span> <small>ft</small> <span id="h-arrow"></span></div><div class="s" id="h-vrate"></div></div>
    <div class="metric"><div class="label">Speed</div><div class="v"><span id="h-gs"></span> <small>kt</small></div><div class="s" id="h-mph"></div></div>
    <div class="metric"><div class="label">Distance</div><div class="v"><span id="h-dist"></span> <small>nm</small></div><div class="s" id="h-dist2"></div></div>
    <div class="metric"><div class="label">Heading</div><div class="v" id="h-hdg"></div><div class="s" id="h-phase"></div></div>
  </div>
  <div class="h-bottom">
    <div class="media" id="h-media"><div class="sil-box" id="h-sil"></div></div>
    <dl class="facts" id="h-facts"></dl>
  </div>`;

// Small marks: who heard the aircraft, and the photo/drawing switch.
const ICONS = {
  receiver: '<path d="M12 21V11"/><path d="M8.5 7.5a5 5 0 0 0 0 7M15.5 7.5a5 5 0 0 1 0 7"/><circle cx="12" cy="11" r="1.3"/>',
  public: '<path d="M7 18h10.5a3.5 3.5 0 0 0 .4-7A5.5 5.5 0 0 0 7.3 9.6 4.2 4.2 0 0 0 7 18z"/>',
  photo: '<rect x="3.5" y="6.5" width="17" height="12.5" rx="2"/><circle cx="12" cy="12.7" r="3.3"/><path d="M9 6.5 10.3 4.5h3.4L15 6.5"/>',
  plate: '<path d="M12 3.5v17M5 11.5l7-2.5 7 2.5M9.5 18.5 12 17.5l2.5 1"/>',
};
const ico = (name) => `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`;
const HEARD = { receiver: "Heard by your own receiver", public: "From the public feed: your receiver isn't hearing it" };

function heardBy(span, who) {
  if (!span) return;
  span.hidden = !HEARD[who];
  if (!HEARD[who] || span.dataset.who === who) return;
  span.dataset.who = who;
  span.className = `heard-by ${who}`;
  span.title = HEARD[who];
  span.setAttribute("role", "img");
  span.setAttribute("aria-label", HEARD[who]);
  span.innerHTML = ico(who);
}

const clock = (t) => timeOf(t);

// The callsign is shown only when it says something the flight number doesn't: BAW21K under
// BA 285, but not DAL178 under DL 178, nor QXE2162 under AS 2162 (the same number).
const flightDigits = (s) => ((/(\d+[A-Z]*)$/.exec(String(s || "").replace(/\s/g, "")) || [])[1] || "").replace(/^0+/, "");
const saysMore = (callsign, id) => !!callsign && callsign !== id && !(flightDigits(callsign) && flightDigits(callsign) === flightDigits(id));

// The type's name as the way into the panel about it (about.js). Plain words on the wall panel
// and for an aircraft whose type has no code.
const aboutLink = (a, words) => (a.type && !document.body.classList.contains("kiosk")
  ? `<button class="about-link" data-about="${esc(a.type)}" title="About this type">${esc(words)}<i aria-hidden="true"> ›</i></button>` : esc(words));

// Origin on the left, destination on the right, whichever way the flight is going on the map.
const aptHtml = (p, to, right, here) => `<div class="apt${right ? " r" : ""}${p.iata === here ? " local" : ""}"><small>${to ? "To" : "From"} ${esc(p.city || p.name || "")}</small>` +
  `<div class="flaps" id="${to ? "h-dest" : "h-orig"}"></div><div class="apt-when" id="${to ? "h-arr" : "h-dep"}"></div></div>`;

function routeHtml(a, state) {
  const r = a.route, ap = localPlace(a, state);
  if (a.route_pending && !r) {
    const prov = (state.live_routes && state.live_routes.label) || "the flight data service";
    return `<div class="noroute pending">Looking up route…<small>Asking ${esc(prov)} where this flight is going</small></div>`;
  }
  if (a.medical && (!r || !r.plausible)) {
    return `<div class="noroute med">${medIcon(28)}<span>${esc(a.hospital ? hospitalLine(a.hospital, state) : `${a.icon === "heli" || a.icon === "tandem" ? "Medical helicopter" : "Air ambulance"}, no flight plan filed`)}` +
      `${a.hospital ? `<small>${a.icon === "heli" || a.icon === "tandem" ? "Medical helicopter" : "Air ambulance"}</small>` : ""}</span></div>`;
  }
  if (a.local === "local") {
    return `<div class="noroute">${esc(localWords(a, state))}<small>Low over the field: training or sightseeing, most likely</small></div>`;
  }
  if (a.local_inferred && (!r || !r.plausible)) {
    // the route database is wrong or silent, but the aircraft is clearly landing or leaving here
    const arriving = a.local === "arriving";
    const why = r ? `Its listed route (${esc(r.origin.iata)} to ${esc(r.dest.iata)}) is out of date` : "No route on file for this flight";
    return `<div class="route inferred">
      ${arriving ? `<div class="apt unknown"><span>Origin not known</span></div>` : `<div class="apt local"><small>${esc(ap.city || ap.iata)}</small><div class="flaps" id="h-orig"></div></div>`}
      <div><svg class="arc" viewBox="0 0 200 40"><path d="M4,34 Q100,-22 196,34" fill="none" stroke="var(--rule)" stroke-width="1" stroke-dasharray="2 3"/></svg>
        <div class="arc-note">${esc(localWords(a, state))}<br><span class="why">${a.local_field ? "Light aircraft, low over the field" : why}</span></div></div>
      ${arriving ? `<div class="apt r local"><small>${esc(ap.city || ap.iata)}</small><div class="flaps" id="h-dest"></div></div>` : `<div class="apt r unknown"><span>Destination not known</span></div>`}
    </div>`;
  }
  if (!r) {
    // the headline above already says what it is and who flies it, so say something new here
    const [what, more] = a.squawk === "1200" ? ["Flying visually", "No flight plan: squawk 1200, the code for visual flight"]
      : a.callsign && a.callsign !== a.reg ? ["No published route", "Nothing on file for this flight"] : ["No flight plan on file", ""];
    return `<div class="noroute quiet">${esc(what)}${more ? `<small>${esc(more)}</small>` : ""}</div>`;
  }
  const iata = state.airport.iata;
  const left = aptHtml(r.origin, false, false, iata), right = aptHtml(r.dest, true, true, iata);
  const cls = r.plausible ? "" : " unsure";
  // the aircraft's side elevation rides the line between them (one with no shape to draw keeps the dot)
  const info = typeInfo(a), dr = info.shape ? drawing(info.type, info.shape, info.length, info.name) : null;
  const rider = dr && dr.svg ? `<span class="rider" style="--ar:${(dr.w / dr.h).toFixed(3)}">${dr.svg}</span>` : "";
  if (worldLayer(state) && mappable(r)) {
    return `<div class="route mapped${cls}">
    ${left}
    <div class="prog${rider ? " ridden" : ""}" id="h-prog" aria-hidden="true"><i></i>${rider || "<b></b>"}</div>
    <div class="arc-note"><div id="h-note"></div><div class="arc-time" id="h-dur"></div></div>
    ${right}
    <div class="rmap" id="h-map"></div>
  </div>`;
  }
  // with no map: an arc
  return `<div class="route${cls}">
    ${left}
    <div><svg class="arc" viewBox="0 0 200 40">
      <path d="M4,34 Q100,-22 196,34" fill="none" stroke="var(--rule)" stroke-width="1"/>
      <path id="h-arc" d="M4,34 Q100,-22 196,34" fill="none" stroke="var(--magenta)" stroke-width="1.4" stroke-linecap="round" pathLength="1"/>
      <path class="arc-head" d="M196,34 L188.4,33.1 L191.5,27.9 Z"/>
      <circle id="h-arc-dot" r="2.4" fill="var(--magenta)"/></svg>
      <div class="arc-note"><div id="h-note"></div><div class="arc-time" id="h-dur"></div></div></div>
    ${right}
  </div>`;
}

// A paid route provider gives the takeoff time (and FlightAware the arrival); otherwise the arrival
// is CloudWall's own estimate, and says "about". Shown for a believable route only.
const hm = (min) => (min >= 60 ? `${Math.floor(min / 60)}h ${String(min % 60).padStart(2, "0")}m` : `${min} min`);
function routeTimes(r) {
  if (!r) return { dep: "", arr: "", dur: "" };
  const when = (label, t, about) => (t ? `<span class="label">${label}</span><b>${about ? "<i>about</i> " : ""}${esc(clock(t))}</b>` : "");
  const arrives = r.landed || r.eta || r.eta_est, est = !r.landed && !r.eta;
  const min = r.departed && arrives ? Math.round((arrives - r.departed) / 60) : 0;
  return {
    dep: when("Departed", r.departed),
    arr: when(r.landed ? "Landed" : "Arrives", arrives, est),
    dur: min > 0 ? `Flight time ${est ? "about " : ""}${hm(min)}` : "",
  };
}

// The server's whole-world map layer, if switched on ([map] route).
const worldLayer = (state) => {
  const w = state.charts && state.charts.layers && state.charts.layers.world;
  return w && w.enabled ? w : null;
};

function routeNote(r) {
  if (!r.plausible) return "Listed route doesn't match where it's flying";
  if (r.flown_nm != null) return `${num(r.flown_nm)} nm flown, ${num(r.left_nm)} nm to go`;
  if (r.left_nm != null) return `${num(r.left_nm)} nm to go`;
  return "";
}

function showHero(el, a, state) {
  const fresh = cur.hex !== a.hex;
  if (fresh) {
    el.innerHTML = SKELETON;
    el.className = "panel hero-card";
    enter(el);
    cur = { hex: a.hex, routeKey: null, cpa0: 0, photo: null };
    slideShown = -1;
    showLogo($("h-logo"), $("h-logo-img"), state, a.airline_iata, $("h-airline"));
  }
  const r = a.route;
  const id = ident(a), info = typeInfo(a);
  // the headline is the type; an aircraft of no known type is headed by its flight
  const called = a.flight_no ? boardFlight(id) : id;
  const type = a.type_name || a.type || "", head = $("h-type"), headed = `${a.type || ""}|${type || called}`;
  if (head.dataset.is !== headed) {
    head.dataset.is = headed;
    head.innerHTML = type ? aboutLink(a, type) : esc(called);
  }
  $("h-flight").hidden = !type;
  flap($("h-flight"), type ? called : "");
  const ga = info.shape === "piston" || info.shape === "heli" || /^N\d/.test(a.callsign || "");
  $("h-airline").textContent = a.airline || (r && r.airline) || (a.owner && a.owner !== "Private" ? tidyName(a.owner) : ga ? "General aviation" : "");
  $("h-sub").innerHTML = [a.operated_by ? `Operated by ${a.operated_by}` : null, saysMore(a.callsign, id) ? a.callsign : null].filter(Boolean).map((t) => `<span>${esc(t)}</span>`).join("");
  const bh = badges(a.medical ? ["MEDICAL", ...(a.badges || []).filter((b) => b !== "MEDICAL")] : a.badges);
  if ($("h-badges").innerHTML !== bh) $("h-badges").innerHTML = bh;
  $("h-pin").hidden = !state.pinned;
  const doing = nowLine(a, state);
  if ($("h-doing").textContent !== doing) $("h-doing").textContent = doing;
  // why this flight, as the Simple panel says it
  const t0 = since(state), coming = a.cpa_s > 0 && a.cpa_nm <= state.tracking.overhead_nm && a.cpa_s - t0 > 5;
  $("h-why").textContent = state.pinned ? "Selected" : coming ? "Over the house next" : a.dist < 1 ? "Overhead now" : a.cpa_s - t0 <= 5 ? "Just passed" : "Nearest now";
  // a followed flight the feed has left out for a moment: its position is an estimate (aged by the
  // server's clock plus the time since it answered: this screen's clock may not agree with it)
  const est = a.coasting ? Math.round((state.status.updated || state.now) - a.coasting + dataAge(state)) : null;
  heardBy($("h-heard"), a.heard_by);
  $("h-est").hidden = est == null;
  if (est != null) $("h-est").textContent = `Position estimated: last report ${Math.max(1, est)} s ago`;

  const inferred = a.local_inferred && a.local !== "local" && (!r || !r.plausible);
  const h = a.hospital, med = a.medical ? `med:${h ? [h.code, h.state, h.eta_s == null ? "" : Math.round((h.eta_s - since(state)) / 60)].join(":") : ""}|` : "";
  const key = med + (a.route_pending && !r ? "pending|" : "") + (inferred ? "inferred:" + a.local + "|" : "") + (r ? [r.flight, r.origin.iata, r.dest.iata, r.plausible].join("|") : "none:" + (a.type_name || a.type || ""));
  let drawMap = false;
  if (key !== cur.routeKey) {
    cur.routeKey = key;
    el.querySelector(".h-bottom > .rmap")?.remove();    // the last route's map, if it stood beside the facts
    $("h-route").innerHTML = routeHtml(a, state);
    el.classList.toggle("mapped", !!$("h-map"));
    if (inferred) {
      const here = localPlace(a, state).iata;
      flap($(a.local === "arriving" ? "h-dest" : "h-orig"), here);
    } else if (r) { flap($("h-orig"), r.origin.iata || "???"); flap($("h-dest"), r.dest.iata || "???"); }
    drawMap = !!$("h-map");     // once the card is filled in and the map has its place (below)
  }
  if (r && !inferred) {
    // no progress figure (far airport's position unknown): show the route without a position
    const known = r.progress != null;
    if ($("h-map") && !drawMap) moveRouteMap($("h-map"), known ? r.progress : null);
    if ($("h-prog")) {        // how far along: the line between the codes, flown in magenta
      $("h-prog").classList.toggle("unknown", !known);
      $("h-prog").style.setProperty("--p", `${(clamp(r.progress ?? 0, 0, 1) * 100).toFixed(1)}%`);
    }
    if ($("h-arc")) {
      $("h-arc").style.display = $("h-arc-dot").style.display = known ? "" : "none";
      const p = clamp(r.progress ?? 0.5, 0.03, 0.97);
      $("h-arc").setAttribute("stroke-dasharray", `${p} 1`);
      $("h-arc-dot").setAttribute("cx", (1 - p) ** 2 * 4 + 2 * (1 - p) * p * 100 + p * p * 196);
      $("h-arc-dot").setAttribute("cy", (1 - p) ** 2 * 34 + 2 * (1 - p) * p * -22 + p * p * 34);
    }
    $("h-note").textContent = routeNote(r);
    const t = routeTimes(r.plausible ? r : null);
    for (const [id, html] of [["h-dep", t.dep], ["h-arr", t.arr], ["h-dur", t.dur]]) {
      const e = $(id);
      if (e && e._html !== html) e.innerHTML = e._html = html;
    }
  }

  const v = a.vrate || 0;
  roll($("h-alt"), a.on_ground ? 0 : a.alt);
  $("h-arrow").innerHTML = v > 300 ? '<span class="up">▲</span>' : v < -300 ? '<span class="down">▼</span>' : "";
  // the autopilot's selected altitude, when it differs from where it is now
  const onApproach = (a.modes || []).includes("approach") || a.local === "arriving";
  const tgt = a.target_alt != null && a.alt != null && a.target_alt >= 1000 && !onApproach && Math.abs(a.target_alt - a.alt) > 300
    && (v > 300 ? a.target_alt > a.alt : v < -300 ? a.target_alt < a.alt : true) ? a.target_alt : null;
  const rate = Math.abs(v) > 100 ? `${v > 0 ? "+" : "−"}${num(Math.abs(v))} ft/min` : "level";
  $("h-vrate").textContent = tgt != null ? `${rate}, heading for ${num(Math.round(tgt / 100) * 100)} ft` : rate;
  roll($("h-gs"), a.gs);
  $("h-mph").textContent = num((a.gs || 0) * 1.15078) + " mph";
  roll($("h-dist"), a.dist, (x) => x.toFixed(1));
  const look = skyLook(a, state);
  $("h-dist2").textContent = `${(a.dist * 1.15078).toFixed(1)} mi ${a.compass}${look ? `, ${Math.round(look.el)}° up` : ""}`;
  $("h-hdg").textContent = a.track == null ? "–" : String(Math.round(a.track)).padStart(3, "0") + "°";
  $("h-phase").textContent = a.local && !doing ? localWords(a, state)
    : a.track == null ? "" : `Toward the ${POINTS[Math.round(a.track / 22.5) % 16]}`;

  const sil = $("h-sil");
  const isNew = (a.badges || []).includes("NEW TYPE");
  const silKey = `${info.type}|${info.shape}|${info.length}|${info.name}|${isNew}|${a.icon}`;
  if (sil && sil.dataset.shape !== silKey) {
    sil.dataset.shape = silKey;
    sil.innerHTML = plate(info, { note: isNew ? "New to your collection" : "" }) || kindPlate(a.icon);
    // the type designator in the sheet's corner, for types drawn from their own measurements
    if (drawn(info)) sil.dataset.code = info.type; else delete sil.dataset.code;
    // a button, not the whole drawing: a tap on the card lets a followed flight go. Not on the wall panel.
    if (a.type && !document.body.classList.contains("kiosk")) {
      sil.insertAdjacentHTML("beforeend", `<button class="about-btn" data-about="${esc(a.type)}" aria-label="About the ${esc(info.name || a.type)}">About this type ›</button>`);
    }
  }
  renderFacts(a, state, since(state));

  if (a.photo && a.photo_by && cur.photo !== a.photo) {
    cur.photo = a.photo;
    const fig = document.createElement("figure");
    fig.className = "photo";
    fig.innerHTML = credit(a.photo_link, a.photo_by);
    const img = new Image();
    img.referrerPolicy = "no-referrer";
    img.alt = "";
    img.onload = () => {
      const m = $("h-media");
      if (cur.photo !== a.photo || !m) return;
      m.querySelectorAll(".photo, .media-seg").forEach((p) => p.remove());
      fig.prepend(img);
      m.prepend(fig);
      m.classList.add("has-photo");
      m.insertAdjacentHTML("beforeend", `<div class="media-seg" role="group" aria-label="Photo or drawing">` +
        `<button data-media="photo" title="The photo of this aircraft" aria-label="Photo">${ico("photo")}</button>` +
        `<button data-media="plate" title="The type's drawing, to scale" aria-label="Drawing">${ico("plate")}</button></div>`);
      showMedia(m);
    };
    img.src = a.photo;
  }
  cur.a = a;
  cur.state = state;
  el.classList.toggle("mapped", !!$("h-map"));
  fitCard(el);
  if (drawMap) {
    drawRouteMap($("h-map"), r, worldLayer(state), state.airport.iata);
    moveRouteMap($("h-map"), r.progress ?? null);
  }
  // fitted again when the card changes size, and when its words do (fonts arriving, a line wrapping)
  if (!el._fit) el._fit = new ResizeObserver(() => { if (el.classList.contains("hero-card")) fitCard(el); });
  if (fresh) {
    el._fit.disconnect();
    for (const part of [el, el.querySelector(".h-id"), el.querySelector(".metrics"), $("h-facts")]) if (part) el._fit.observe(part);
  }
}

// The desktop card is as tall as its row. The map has three places, and takes the one that shows
// the route biggest (the first within 85% of the best, in this order):
//   across: under the airports, the drawing beside the facts below it;
//   beside: beside the facts, in the drawing's place (a north-south route);
//   wide:   under the airports, taking the drawing's room too (an east-west route on a short card).
// When the row is too short, things give way in turn (STEPS): spacing, then the map or the drawing.
// A card with room for only one shows the map, with a switch (Route, Aircraft) stored per screen.
const FITS = ["fit-tight", "fit-nomap", "fit-noplate"];
const STEPS = { across: FITS, wide: ["fit-tight", "fit-nomap"], beside: ["fit-tight", "fit-noplate", "fit-nomap"] };
const picture = () => (store("card") === "plate" ? "plate" : "map");
function fitCard(el, again = false) {
  if (!el.classList.contains("hero-card")) return;
  const map = $("h-map"), r = cur.a && cur.a.route, sw = $("h-pic");
  const over = () => el.scrollHeight > el.clientHeight + 1;
  if (sw) sw.hidden = true;
  el.classList.remove("pic-plate");
  if (phone()) {
    // a phone's card scrolls: its map as tall as the route needs, within reason
    placeMap(el, map, "across");
    el.classList.remove(...FITS);
    if (map && map.clientWidth) map.style.height = `${Math.round(clamp(routeHeight(r, map.clientWidth), 176, Math.min(420, innerHeight * 0.55)))}px`;
    return;
  }
  if (map) map.style.height = "";
  const fit = (how) => {
    placeMap(el, map, how);
    el.classList.remove(...FITS);
    if (how === "wide") el.classList.add("fit-noplate");
    for (const f of STEPS[how]) {
      if (!over()) break;
      if (f === "fit-nomap" && !map) continue;
      el.classList.add(f);
    }
    return map && !el.classList.contains("fit-nomap") ? routeScale(r, map.clientWidth, map.clientHeight) : 0;
  };
  if (!map) { fit("across"); return; }
  // decided again only when the route, the card's size or the room its words take changes, so it
  // doesn't flip back and forth between updates or start the map's animation over
  const words = [".h-id", ".metrics"].map((q) => el.querySelector(q)?.offsetHeight).join(",");
  const key = `${cur.routeKey}|${el.clientWidth}x${el.clientHeight}|${words}|${$("h-facts").childElementCount}|${!!el.querySelector(".media.has-photo")}`;
  if (el._mapKey !== key) {
    el._mapKey = key;
    const s = { across: fit("across"), beside: fit("beside"), wide: fit("wide") }, best = Math.max(s.across, s.beside, s.wide);
    el._mapAt = ["across", "beside", "wide"].find((how) => s[how] >= best * 0.85);
    el._mapBest = best;
  }
  // The card can go on settling after the place was chosen without the key changing: if the map
  // has ended up much smaller than its place promised, choose again (once)
  if (fit(el._mapAt) < el._mapBest * 0.85 - 1e-6 && !again) { el._mapKey = null; fitCard(el, true); return; }
  // the map alone, the drawing left out for want of room: the switch, and the drawing if it's set to
  if (!sw || !el.classList.contains("fit-noplate") || el.classList.contains("fit-nomap") || document.body.classList.contains("kiosk")) return;
  sw.hidden = false;
  if (picture() === "plate") {
    if (el._mapAt === "beside") el.classList.add("pic-plate");      // beside the facts, in the map's place
    else {                                                           // across the card, as when there's no map
      placeMap(el, map, "across");
      el.classList.remove(...FITS);
      el.classList.add("fit-nomap");
      if (over()) el.classList.add("fit-tight");
      if (over()) { fit(el._mapAt); sw.hidden = true; }      // no room for the drawing either: the map stays, with nothing to switch to
    }
  }
  for (const b of sw.children) {
    const on = !sw.hidden && b.dataset.pic === picture();
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  }
}

// The page's fonts arrive after the card is first drawn and change the height of its lines.
if (document.fonts && document.fonts.addEventListener) {
  document.fonts.addEventListener("loadingdone", () => {
    const el = $("hero");
    if (el && el.classList.contains("hero-card")) { el._mapKey = null; fitCard(el); }
  });
}

const mediaPick = () => (store("media") === "plate" ? "plate" : "photo");
function showMedia(m) {
  const pick = mediaPick();
  m.classList.toggle("show-plate", pick === "plate");
  m.querySelectorAll("[data-media]").forEach((b) => b.classList.toggle("on", b.dataset.media === pick));
}
export function setMedia(which) {
  store("media", which === "plate" ? "plate" : "photo");
  const m = $("h-media");
  if (m) showMedia(m);
}

export function setPicture(which) {
  store("card", which === "plate" ? "plate" : "map");
  const el = $("hero");
  if (el) fitCard(el);
}

// At the foot of the route (across, wide) or beside the facts.
function placeMap(el, map, how) {
  const bottom = el.querySelector(".h-bottom"), route = el.querySelector(".route.mapped");
  el.classList.toggle("map-beside", !!map && how === "beside");
  el.classList.toggle("map-wide", !!map && how === "wide");
  if (!map || !bottom || !route) return;
  const home = how === "beside" ? bottom : route;
  if (map.parentElement !== home) home === bottom ? bottom.prepend(map) : route.append(map);
}

// A photo's credit and link, as planespotters.net's terms ask
const credit = (link, by) => `<a class="credit" href="${esc(link)}" target="_blank" rel="noopener noreferrer">© ${esc(by)} · planespotters.net</a>`;

// "autopilot, approach" -> "On, flying the approach"
function autopilotWords(modes) {
  if (!modes || !modes.length) return null;
  const m = new Set(modes), on = m.has("autopilot");
  const doing = m.has("approach") ? "flying the approach" : m.has("tcas") ? "avoiding traffic"
    : m.has("lnav") || m.has("vnav") ? "following its flight plan" : m.has("althold") ? "holding altitude" : null;
  if (!on && !doing) return null;
  return `${on ? "On" : "Off"}${doing ? `, ${doing}` : ""}`;
}

function renderFacts(a, state, elapsed = 0) {
  // a light aircraft landing here with no route has no airports to put its landing time under
  const r = a.route && a.route.plausible ? a.route : null, rows = [];
  if (!r && a.landing_est) rows.push(["Lands", `about ${clock(a.landing_est)}`]);
  const left = a.cpa_s - elapsed;
  // a drifting balloon or a circling glider has no time worth counting down to
  const slow = (a.gs || 0) <= 40 || left > 1800;
  // the clock time, not a count down: the strip's timeline already places it among the next ten minutes
  const at = clock(state.now + a.cpa_s), over = a.cpa_nm <= state.tracking.overhead_nm;
  rows.push(["Overhead", left > 5 ? (slow ? `not for a while; ${a.cpa_nm.toFixed(1)} nm away at the closest` : over ? `at ${at}, right over the house` : `closest at ${at}, ${a.cpa_nm.toFixed(1)} nm away`)
    : a.dist < 1.5 ? "now" : "passed, heading away"]);
  if (a.contrail) rows.push(["Contrail", a.contrail === "persistent" ? "Likely, long-lasting" : "Likely, short-lived"]);
  const seats = seatWords(a.seats);
  if (seats) rows.push(["Seats", seats]);
  // an aircraft the card calls by its registration (no flight number or callsign) has it there already
  if (a.reg && a.reg !== ident(a)) rows.push(["Registration", a.age != null ? `${a.reg}, built ${a.year}` : a.reg]);
  else if (a.reg && a.age != null) rows.push(["Built", String(a.year)]);
  const modes = autopilotWords(a.modes);
  if (modes) rows.push(["Autopilot", modes]);
  const html = rows.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("");
  const dl = $("h-facts");
  if (dl && dl._html !== html) dl.innerHTML = dl._html = html;
}

export function tickHero(elapsed) {
  if (cur.a && cur.state) renderFacts(cur.a, cur.state, elapsed);
}


// ---------- idle: rotate through a few quiet-sky displays ----------
const COVER_WORDS = { FEW: "A few clouds", SCT: "Scattered clouds", BKN: "Broken clouds", OVC: "Overcast", OVX: "Sky obscured", VV: "Sky obscured" };
function weatherWords(w) {
  if (!w) return "";
  const parts = [], layers = (w.clouds || []).filter((c) => c.base != null);
  const deck = layers.find((c) => ["BKN", "OVC", "OVX", "VV"].includes(c.cover)) || layers[0];
  if (deck) parts.push(`${COVER_WORDS[deck.cover] || deck.cover} at ${num(deck.base)} ft`);
  else if (["CLR", "SKC", "CAVOK", "NCD"].includes(w.cover)) parts.push("Clear skies");
  if (w.visibility != null) parts.push(`visibility ${w.visibility} mi`);
  if (!w.wind_kt) parts.push("calm wind");
  else parts.push(`wind ${w.wind_dir === "VRB" ? "variable" : "from the " + POINTS[Math.round(w.wind_dir / 22.5) % 16]} at ${w.wind_kt}${w.gust_kt ? `, gusting ${w.gust_kt}` : ""} kt`);
  if (w.temp_c != null) parts.push(`${Math.round((w.temp_c * 9) / 5 + 32)}°F`);
  return parts.join(", ");
}

function todayLine(state) {
  const bits = [`<b>${state.today}</b> flyover${state.today === 1 ? "" : "s"} logged today${state.seats_today ? `, about <b>${num(state.seats_today)}</b> seats` : ""}`];
  if (state.flow) bits.push(`${esc(state.airport.iata)} landing <b>${esc(state.flow.dir)}</b> on runways ${esc(runwayList(state.flow.runways))}`);
  return bits.join('<span class="sep"></span>');
}

function passText(state, n) {
  const t = Math.max(0, n.cpa_s), at = projected(n, t), alt = Math.max(0, (n.alt || 0) + ((n.vrate || 0) * t) / 60);
  const p = azEl(state.home, at, alt);
  const where = p.dist < 0.3 ? "straight overhead" : `${p.dist.toFixed(1)} nm to the ${POINTS[Math.round(p.az / 22.5) % 16]}, about ${Math.round(p.el)}° up`;
  const v = n.vrate || 0, doing = v > 300 ? "climbing" : v < -300 ? "descending" : "level";
  return `Passes ${where}, at ${num(Math.round(alt / 100) * 100)} ft and ${doing}`;
}

const NEXT_SKELETON = `
  <div class="label">Next overhead</div>
  <div class="nu-row">
    <div class="nu-id"><div class="flaps nu-flight" id="nu-flight"></div><div class="nu-line"><div class="logo-tile small" id="nu-logo" hidden><img class="logo" id="nu-logo-img" alt=""></div><div class="nu-sub" id="nu-sub"></div></div></div>
    <div class="countdown big" id="nu-countdown"><svg viewBox="0 0 40 40"><circle class="c-track" cx="20" cy="20" r="17"/><circle class="c-fill" id="nu-ring" cx="20" cy="20" r="17" pathLength="100" transform="rotate(-90 20 20)"/></svg><b id="nu-count"></b></div>
  </div>
  <div class="nu-route" id="nu-route"></div>
  <div class="nu-plate sil-box" id="nu-plate"></div>
  <div class="nu-look" id="nu-look"></div>
  <div class="nu-foot"><div class="today" id="nu-today"></div><div class="wx" id="nu-wx"></div><div class="raw" id="nu-raw"></div></div>`;

let nextCpa0 = 0;
function fillNext(state, n) {
  flap($("nu-flight"), boardFlight(ident(n)));
  const r = n.route && n.route.plausible ? n.route : null;
  // with a logo showing, the airline's name would only repeat it
  const logoShown = !$("nu-logo").hidden;
  $("nu-sub").textContent = [logoShown ? null : (r && r.airline) || n.airline, n.type_name || n.type].filter(Boolean).join(", ") || "Unknown aircraft";
  const routeHtml = r ? `${esc(r.origin.iata)} <span class="dim">to</span> ${esc(r.dest.iata)}<small>${esc(r.origin.city || "")} to ${esc(r.dest.city || "")}</small>` : "";
  if ($("nu-route").innerHTML !== routeHtml) $("nu-route").innerHTML = routeHtml;
  const info = typeInfo(n), pk = `${info.type}|${info.length}|${info.name}`, pl = $("nu-plate");
  if (pl.dataset.key !== pk) {
    pl.dataset.key = pk;
    pl.innerHTML = drawn(info) ? plate(info) : "";
    pl.hidden = !drawn(info);
  }
  $("nu-look").textContent = passText(state, n);
  const left = n.cpa_s - since(state);
  nextCpa0 = Math.max(nextCpa0, n.cpa_s, 60);
  $("nu-ring").setAttribute("stroke-dasharray", `${clamp((left / nextCpa0) * 100, 0, 100)} 100`);
  $("nu-count").textContent = left > 2 ? mmss(left) : "NOW";
}

function quietFoot(state) {
  const w = state.weather;
  return `<div class="today">${todayLine(state)}</div><div class="wx">${esc(weatherWords(w))}</div>${w && w.raw ? `<div class="raw">${esc(w.raw)}</div>` : ""}`;
}

function quietSlide(el, state, dots, changed) {
  const n = state.next;
  const key = n ? "next:" + n.hex : "quiet";
  if (changed || el._key !== key) {
    el._key = key;
    if (n) {
      nextCpa0 = 0;
      el.innerHTML = `<div class="idle next-up">${NEXT_SKELETON}</div>${dots}`;
      showLogo($("nu-logo"), $("nu-logo-img"), state, n.airline_iata);
      if (!changed) enter(el);
    } else el.innerHTML = `<div class="idle quiet"></div>${dots}`;
  }
  if (n) {
    fillNext(state, n);
    $("nu-today").innerHTML = todayLine(state);
    $("nu-wx").textContent = weatherWords(state.weather);
    $("nu-raw").textContent = (state.weather && state.weather.raw) || "";
    return;
  }
  const airborne = state.aircraft.filter((a) => !a.on_ground).length, around = inRange(state);
  const html = `<div class="dim">Over the house</div><h1>Quiet skies</h1>
    <div class="next">${airborne ? `${airborne} aircraft within ${state.tracking.radius_nm} nm, none heading this way yet.` : `No aircraft within ${state.tracking.radius_nm} nm right now.`}</div>
    ${around.length ? `<div class="dim idle-label">In range now, side by side at their true relative size</div><div class="fleet-box idle-fleet" id="quiet-fleet"></div>` : ""}
    <div class="nu-foot">${quietFoot(state)}</div>`;
  const box = el.querySelector(".idle.quiet");
  if (box._html !== html) { box.innerHTML = box._html = html; box._fleet = null; }
  // drawn again only when what's in range changes, not with every answer
  const seen = around.map((t) => t.lines.join(":")).join(",");
  if (around.length && box._fleet !== seen) { box._fleet = seen; renderLineup($("quiet-fleet"), around, { maxShare: 0.6 }); }
}

// Everything in the air in range, each under the name the radar gives it, for the quiet-skies line-up
function inRange(state) {
  return state.aircraft.filter((a) => !a.on_ground).map((a) => ({ info: typeInfo(a), n: 1, lines: [shortType(tidyName(a.type_name || "")) || a.type || "", boardFlight(ident(a))] }))
    .filter((t) => drawn(t.info)).slice(0, 24);
}
// A type's shape and length, for a drawing of an aircraft that sends no position (the military slide)
const shapes = new Map();
const typeShape = (t) => {
  if (!shapes.has(t)) shapes.set(t, api(`api/type?type=${encodeURIComponent(t)}`).then((r) => (r.ok ? r.json() : null)).catch(() => null));
  return shapes.get(t);
};

function lastSlide(s) {
  const when = timeOf(s.ts);
  return `<div class="dim">Last flyover, ${when}</div><h1>${esc(s.flight || s.callsign || s.reg || s.hex)}</h1>
    <div class="next">${esc([s.airline, s.type_name || s.type].filter(Boolean).join(", "))}</div>
    <div>${s.origin ? `${esc(s.origin)} to ${esc(s.dest)}, ` : ""}${num(s.alt_ft)} ft, ${s.min_dist_nm.toFixed(1)} nm from home</div>
    <div class="badges">${badges(s.badges)}</div>`;
}

// ---- today's traffic: every position since midnight, as a heatmap over the map around home ----
// The colour ramp from one flight to the busiest corridor. Each stop is [t, colour, opacity].
// By day the ramp darkens at the top (deep red), as gold would fade into the pale chart.
const HEAT_RAMP = {
  night: [[0, "#4b3aa8", 0], [0.06, "#5a46c0", 0.2], [0.25, "#7a3cb0", 0.5], [0.5, "#d0407e", 0.86], [0.78, "#f6853a", 0.97], [1, "#ffe7a3", 1]],
  // by day, t is the flights on a log scale from one (see heatImage)
  day: [[0, "#9a9cc4", 0.12], [0.18, "#8571c4", 0.24], [0.4, "#8a3fae", 0.5], [0.62, "#c0306a", 0.8], [0.82, "#d9461f", 0.94], [1, "#7c1416", 1]],
};
const hex3 = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const rampCache = {};
function heatLut(night) {
  const k = night ? "night" : "day";
  if (rampCache[k]) return rampCache[k];
  const stops = HEAT_RAMP[k], lut = new Uint8ClampedArray(256 * 4);
  for (let i = 0; i < 256; i++) {
    const t = i / 255;
    let j = 1;
    while (j < stops.length - 1 && t > stops[j][0]) j++;
    const [t0, c0, a0] = stops[j - 1], [t1, c1, a1] = stops[j], f = clamp((t - t0) / (t1 - t0), 0, 1);
    const A = hex3(c0), B = hex3(c1);
    for (let c = 0; c < 3; c++) lut[i * 4 + c] = A[c] + (B[c] - A[c]) * f;
    lut[i * 4 + 3] = 255 * (a0 + (a1 - a0) * f);
  }
  return (rampCache[k] = lut);
}
const heatLegend = (night) => `linear-gradient(90deg, ${HEAT_RAMP[night ? "night" : "day"].filter(([, , a]) => a > 0)
  .map(([t, c, a]) => `color-mix(in srgb, ${c} ${Math.round(a * 100)}%, transparent) ${Math.round(t * 100)}%`).join(", ")})`;

// The traffic: every flight's line laid down on a buffer of device pixels, each pixel counting the
// flights that crossed it (once per flight where its segments meet), then coloured on a log scale
// so the busiest corridor (not its single busiest pixel) reaches the top of the ramp.
// Smoothed without blurring: the lines stay pixel-sharp, but each pixel is coloured by the count
// averaged over the lines within `soft` device pixels, weighted by coverage, so the empty map
// around doesn't thin it out and crossings make no bright bead.
let heatDrawn = null;

// Three passes of a box blur (near enough a Gaussian), in time proportional to the pixels whatever the radius.
function smooth(a, size, r) {
  const tmp = new Float32Array(a.length), w = 2 * r + 1;
  const pass = (src, dst, stride, step) => {
    for (let line = 0; line < size; line++) {
      const base = line * stride;
      let acc = 0;
      for (let i = -r; i <= r; i++) acc += src[base + Math.min(size - 1, Math.max(0, i)) * step];
      const last = base + (size - 1) * step, first = src[base], end = src[last];
      for (let i = 0, o = base; i < size; i++, o += step) {
        dst[o] = acc / w;
        // the pixel entering the window and the one leaving it, held at the edge beyond the image
        const inn = i + r + 1 < size ? src[o + (r + 1) * step] : end, out = i - r >= 0 ? src[o - r * step] : first;
        acc += inn - out;
      }
    }
  };
  for (let n = 0; n < 3; n++) { pass(a, tmp, size, 1); pass(tmp, a, 1, size); }
  return a;
}

function heatImage(heat, size, k, width, night, soft) {
  const buf = new Float32Array(size * size), mine = new Float32Array(size * size), touched = [];
  const mid = size / 2, unit = heat.unit || 100, hw = width / 2, edge2 = (hw + 0.5) ** 2;
  for (const p of heat.paths) {
    for (let i = 2; i < p.length; i += 2) {
      const x0 = mid + (p[i - 2] / unit) * k, y0 = mid - (p[i - 1] / unit) * k, x1 = mid + (p[i] / unit) * k, y1 = mid - (p[i + 1] / unit) * k;
      const dx = x1 - x0, dy = y1 - y0, L2 = dx * dx + dy * dy || 1e-9, reach = hw + 1;
      const bx0 = Math.max(0, Math.floor(Math.min(x0, x1) - reach)), bx1 = Math.min(size - 1, Math.ceil(Math.max(x0, x1) + reach));
      const by0 = Math.max(0, Math.floor(Math.min(y0, y1) - reach)), by1 = Math.min(size - 1, Math.ceil(Math.max(y0, y1) + reach));
      for (let py = by0; py <= by1; py++) for (let px = bx0; px <= bx1; px++) {
        const cx = px + 0.5, cy = py + 0.5;
        let t = ((cx - x0) * dx + (cy - y0) * dy) / L2;
        t = t < 0 ? 0 : t > 1 ? 1 : t;
        const ex = cx - x0 - dx * t, ey = cy - y0 - dy * t, d2 = ex * ex + ey * ey;
        if (d2 >= edge2) continue;                     // clear of the line: no square root needed
        const cover = hw + 0.5 - Math.sqrt(d2);
        const j = py * size + px, c = cover > 1 ? 1 : cover;
        if (mine[j] === 0) touched.push(j);
        if (c > mine[j]) mine[j] = c;
      }
    }
    for (const j of touched) { buf[j] += mine[j]; mine[j] = 0; }
    touched.length = 0;
  }
  // each lit pixel's smoothed count: sum of counts over sum of coverage, both smoothed alike
  const cover = new Float32Array(buf.length);
  for (let j = 0; j < buf.length; j++) cover[j] = buf[j] > 1 ? 1 : buf[j];
  const num = smooth(Float32Array.from(buf), size, soft), den = smooth(Float32Array.from(cover), size, soft);
  const lvl = new Float32Array(buf.length);
  for (let j = 0; j < buf.length; j++) if (buf[j] > 0 && den[j] > 1e-4) lvl[j] = Math.max(1, num[j] / den[j]);
  // the busiest corridor's level: the 99.5th percentile of the lit pixels, from a histogram
  // (sorting a million pixels is too slow for a Raspberry Pi)
  let max = 0, lit = 0;
  for (let j = 0; j < lvl.length; j++) if (lvl[j] > max) max = lvl[j];
  const bins = new Uint32Array(1024), lmax = Math.log1p(max) || 1;
  for (let j = 0; j < lvl.length; j++) if (buf[j] > 0.5) { bins[Math.min(1023, (Math.log1p(lvl[j]) / lmax) * 1024 | 0)]++; lit++; }
  let level = lmax, above = lit * 0.005;
  for (let i = 1023; i >= 0 && above > 0; i--) { above -= bins[i]; if (above <= 0) level = ((i + 0.5) / 1024) * lmax; }
  const top = Math.max(Math.log1p(8), level), lut = heatLut(night);
  // by day the scale starts at one flight: log(n) / log(busiest), each doubling an even step
  const dayTop = Math.log(Math.max(8, Math.expm1(level)));
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const img = c.getContext("2d").createImageData(size, size), d = img.data;
  for (let j = 0; j < buf.length; j++) {
    const b = buf[j], v = lvl[j];
    if (b <= 0) continue;
    // coloured by the smoothed count; a pixel only partly covered takes the coverage as opacity
    const t = night ? Math.min(1, Math.log1p(v) / top) ** 1.1 : Math.min(1, Math.log(v) / dayTop);
    const i = Math.max(night ? 1 : 0, Math.round(t * 255)) * 4, o = j * 4;
    d[o] = lut[i]; d[o + 1] = lut[i + 1]; d[o + 2] = lut[i + 2]; d[o + 3] = lut[i + 3] * (b > 1 ? 1 : b);
  }
  c.getContext("2d").putImageData(img, 0, 0);
  let flights = 0;                     // the most flights over any one spot, as counted, for the busiest route's mark
  for (let j = 0; j < buf.length; j++) if (buf[j] > flights) flights = buf[j];
  return { canvas: c, buf: lvl, cover, max, flights };
}

// The heatmap is square, beside the caption on a wide card, under it on a tall one. Sized here
// because CSS can't keep a canvas square in a flex layout.
function heatSize(canvas) {
  const box = canvas.closest(".idle.heat"), fig = canvas.parentElement;
  box.classList.toggle("stack", phone() === "stack" || box.clientWidth < box.clientHeight * 1.2);
  let w = fig.clientWidth, h = fig.clientHeight;
  if (h < 160) { h = Math.min(w, 340); fig.style.minHeight = h + "px"; }     // a card that grows to fit (a phone's): a square of the width
  return Math.max(120, Math.floor(Math.min(w, h)));
}

// Draws at once, and again once the map tiles arrive.
function drawHeat(canvas, state, heat) {
  const night = document.body.classList.contains("night");
  canvas._heat = null;          // drawn at the canvas's size, once it is known (paintHeat)
  canvas._night = night;
  const legend = canvas.closest(".idle.heat").querySelector(".heat-legend i");
  if (legend) legend.style.background = heatLegend(night);
  const bm = state.basemap, names = state.charts && state.charts.layers && state.charts.layers.places;
  if (!bm || !bm.enabled) return paintHeat(canvas, state, heat, null);
  const R = heat.radius_nm, px = heatSize(canvas) * (window.devicePixelRatio || 1);
  // (the names at the zoom for CSS pixels, not device pixels, so their lettering isn't halved on a sharp screen)
  const load = (layer, sharp = 1) => tileLayout(state.home, R, (sharp * px) / (2 * R), layer).tiles.map((t) => ({ ...t, img: new Image() }));
  const tiles = load(state.charts && state.charts.map), labels = names && names.enabled ? load(names, 1.15 / (window.devicePixelRatio || 1)) : [];
  let pending = tiles.length + labels.length;
  const done = () => { if (--pending === 0 && canvas.isConnected) paintHeat(canvas, state, heat, tiles, labels); };
  for (const t of [...tiles, ...labels]) { t.img.onload = t.img.onerror = done; t.img.src = t.url; }
  paintHeat(canvas, state, heat, tiles, labels);
}

function paintHeat(canvas, state, heat, tiles, labels = []) {
  const css = heatSize(canvas), dpr = window.devicePixelRatio || 1;
  canvas.style.width = canvas.style.height = css + "px";
  const size = Math.round(css * dpr);
  canvas.width = canvas.height = size;
  const g = canvas.getContext("2d"), R = heat.radius_nm, mid = size / 2, rad = mid - 1, k = rad / R;
  const XY = (lat, lon) => { const o = offset(state.home, { lat, lon }); return [mid + o.x * k, mid - o.y * k]; };
  // colours come from the stylesheet, so the heatmap follows the day and night charts
  const theme = getComputedStyle(document.body), v = (n) => theme.getPropertyValue(n).trim();
  const night = canvas._night, u = css / 300;          // u: one unit of line or lettering at the 300 px design size
  g.clearRect(0, 0, size, size);
  g.save();
  g.beginPath(); g.arc(mid, mid, rad, 0, 7); g.clip();
  g.fillStyle = v("--disc"); g.fillRect(0, 0, size, size);
  const bm = state.basemap;
  if (bm && bm.enabled && tiles) {
    // the map in greys only, quiet under the colour
    const darkMap = ["dark", "carto-dark"].includes(bm.style);
    g.globalAlpha = night ? 0.7 : 0.6;
    g.filter = night ? (darkMap ? "grayscale(1) brightness(1.15) contrast(.95)" : "invert(1) grayscale(1) brightness(.55) contrast(1.1)")
      : (darkMap ? "invert(1) grayscale(1) contrast(.6) brightness(1.25)" : "grayscale(1) contrast(.7) brightness(1.1)");
    const s = rad / R;
    for (const t of tiles) if (t.img.complete && t.img.naturalWidth) g.drawImage(t.img, mid + t.x0 * s, mid - t.y0 * s, (t.x1 - t.x0) * s + 0.5, (t.y0 - t.y1) * s + 0.5);
    g.globalAlpha = 1; g.filter = "none";
  } else if (map) {
    g.strokeStyle = v("--water"); g.lineCap = g.lineJoin = "round";
    for (const w of map.water || []) { g.lineWidth = Math.max(2, w.width_nm * k); g.beginPath(); w.line.forEach(([la, lo], i) => { const [x, y] = XY(la, lo); i ? g.lineTo(x, y) : g.moveTo(x, y); }); g.stroke(); }
  }
  // the traffic, kept between the slide's turns: drawn again only for new data, a new size or the night chart
  if (!(heatDrawn && heatDrawn.heat === heat && heatDrawn.size === size && heatDrawn.night === night))
    heatDrawn = { heat, size, night, img: heatImage(heat, size, k, Math.max(1.2, 1.5 * u) * dpr, night, Math.max(1, Math.round(0.8 * u * dpr))) };
  canvas._heat = heatDrawn.img;
  g.drawImage(canvas._heat.canvas, 0, 0);
  // the place names, over the traffic
  if (labels.length) {
    const s = rad / R;
    g.globalAlpha = night ? 0.75 : 0.68;
    g.filter = night ? "grayscale(1) brightness(.95)" : "grayscale(1) invert(1) brightness(1.1)";
    for (const t of labels) if (t.img.complete && t.img.naturalWidth) g.drawImage(t.img, mid + t.x0 * s, mid - t.y0 * s, (t.x1 - t.x0) * s + 0.5, (t.y0 - t.y1) * s + 0.5);
    g.globalAlpha = 1; g.filter = "none";
  }
  const fade = g.createRadialGradient(mid, mid, rad * 0.965, mid, mid, rad);     // a thin rim, not a fog
  const disc = /^#[0-9a-f]{6}$/i.test(v("--disc")) ? hex3(v("--disc")).join(",") : "128,128,128";    // faded from the disc's own colour, not from black
  fade.addColorStop(0, `rgba(${disc},0)`);
  fade.addColorStop(1, `rgba(${disc},1)`);
  g.fillStyle = fade; g.fillRect(0, 0, size, size);
  // range rings
  const sans = getComputedStyle(canvas).fontFamily || "sans-serif";
  const step = R <= 20 ? 5 : 10, ink = v("--ink"), font = (px, w = 400) => `${w} ${Math.round(px * u * dpr)}px ${sans}`;
  g.strokeStyle = `color-mix(in srgb, ${ink} ${night ? 22 : 26}%, transparent)`;
  g.lineWidth = Math.max(1, 0.8 * u * dpr); g.setLineDash([2 * u * dpr, 3 * u * dpr]);
  g.font = font(7.5); g.fillStyle = `color-mix(in srgb, ${v("--slate")} 80%, transparent)`; g.textAlign = "left";
  for (let r = step; r < R - 0.01; r += step) {
    g.beginPath(); g.arc(mid, mid, r * k, 0, 7); g.stroke();
    const d = r * k * Math.SQRT1_2;
    g.fillText(`${r} nm`, mid + d + 3 * u * dpr, mid - d - 3 * u * dpr);
  }
  g.setLineDash([]);
  // the runways and the airport's code
  const rws = runwaysFor(state);
  g.strokeStyle = ink; g.lineCap = "round"; g.lineWidth = Math.max(1.5, 2.2 * u * dpr);
  for (const r of rws) {
    const [a, b] = r.ends.map(([la, lo]) => XY(la, lo));
    g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.stroke();
  }
  g.restore();
  const [ax, ay] = XY(state.airport.lat, state.airport.lon), lab = (text, x, y, align, weight = 700, px = 10) => {
    g.font = font(px, weight); g.textAlign = align; g.lineJoin = "round";
    g.lineWidth = 3.2 * u * dpr; g.strokeStyle = `color-mix(in srgb, ${v("--disc")} 85%, transparent)`; g.strokeText(text, x, y);
    g.fillStyle = ink; g.fillText(text, x, y);
  };
  if (Math.hypot(ax - mid, ay - mid) < rad * 0.92) lab(state.airport.iata, ax, ay + 16 * u * dpr, "center", 700, 9.5);
  // what the busiest route's mark keeps clear of: the airport and its code, and home and its name
  const U = u * dpr;
  busiest(g, canvas._heat, size, mid, rad, [{ x0: ax - 14 * U, x1: ax + 14 * U, y0: ay - 8 * U, y1: ay + 19 * U },
    { x0: mid - 8 * U, x1: mid + 40 * U, y0: mid - 9 * U, y1: mid + 8 * U }], U, lab, ink);
  g.lineWidth = Math.max(1, 1.4 * u * dpr); g.strokeStyle = ink; g.fillStyle = ink;
  g.beginPath(); g.arc(mid, mid, 5 * u * dpr, 0, 7); g.stroke();
  g.beginPath(); g.arc(mid, mid, 1.8 * u * dpr, 0, 7); g.fill();
  lab("Home", mid + 8.5 * u * dpr, mid + 3.3 * u * dpr, "left", 600, 9);
  // the rim, and north
  g.strokeStyle = v("--rule"); g.lineWidth = Math.max(1, dpr); g.beginPath(); g.arc(mid, mid, rad, 0, 7); g.stroke();
  lab("N", mid, 14 * u * dpr, "center", 700, 9);
}

// The busiest route, marked with its flight count: among the busiest pixels, the one whose mark
// sits clearest of the other names.
function busiest(g, heat, size, mid, rad, avoid, unit, lab, ink) {
  const flights = Math.round(heat.flights);
  if (flights < 5) return;
  const text = `${flights.toLocaleString()} flights`;
  g.font = `700 ${Math.round(9 * unit)}px ${getComputedStyle(g.canvas).fontFamily || "sans-serif"}`;
  const w = g.measureText(text).width, h = 9 * unit;
  const hit = (b) => avoid.reduce((n, a) => n + Math.max(0, Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0)) * Math.max(0, Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0)), 0);
  let best = null;
  const step = Math.max(1, Math.round(unit * 2));          // every few pixels is plenty to choose from
  for (let py = 0; py < size; py += step) for (let px = 0; px < size; px += step) {
    if (heat.cover[py * size + px] < 0.99 || heat.buf[py * size + px] < heat.max * 0.8 || Math.hypot(px - mid, py - mid) > rad * 0.7) continue;
    // the count above or below the mark, to its left or right
    for (const [sx, sy] of [[1, -1], [-1, -1], [1, 1], [-1, 1]]) {
      const tx = px + sx * 7 * unit, ty = py + (sy < 0 ? -6 * unit : 6 * unit + h);
      const box = { x0: sx > 0 ? tx : tx - w, x1: sx > 0 ? tx + w : tx, y0: ty - h, y1: ty + 2 * unit };
      const ring = { x0: px - 6 * unit, x1: px + 6 * unit, y0: py - 6 * unit, y1: py + 6 * unit };
      const inside = Math.max(...[[box.x0, box.y0], [box.x1, box.y1], [box.x0, box.y1], [box.x1, box.y0]].map(([qx, qy]) => Math.hypot(qx - mid, qy - mid))) < rad * 0.9;
      const score = hit(box) + hit(ring) + (inside ? 0 : 1e9);
      if (!best || score < best.score) best = { px, py, tx, ty, align: sx > 0 ? "left" : "right", score };
    }
  }
  if (!best || best.score > 1) return;           // nowhere clear: left unmarked
  g.lineWidth = Math.max(1, 1.3 * unit); g.strokeStyle = ink;
  g.beginPath(); g.arc(best.px, best.py, 4.5 * unit, 0, 7); g.stroke();
  lab(text, best.tx, best.ty, best.align, 700, 9);
}

function showIdle(el, state) {
  if (cur.hex !== null) { cur = { hex: null }; slide = 0; slideAt = Date.now(); slideShown = -1; }   // a flight just left
  for (const what of ["api/logbook", "api/heat", "api/weather"]) refresh(what);     // each at most once a minute
  const L = latest("api/logbook"), H = latest("api/heat"), W = latest("api/weather");
  const slides = ["quiet"];
  if ((state.heard || []).length) slides.unshift("military");
  if ((state.tfrs || []).some((t) => t.active && !t.drones_only)) slides.push("airspace");
  if (W && W.now && !W.stale) slides.push("weather");
  if (H && H.paths && H.paths.length >= 3) slides.push("heat");
  const fleet = todaysFleet(L);
  if (fleet.length >= 2) slides.push("fleet");
  if (L && L.today > 0) slides.push("records");
  if (L && L.recent.length) slides.push("last");
  if (Date.now() - slideAt > SLIDE_SECONDS * 1000) { slide++; slideAt = Date.now(); }
  slide %= slides.length;
  const kind = slides[slide], dots = slides.length > 1 ? `<div class="dots">${slides.map((_, i) => `<i class="${i === slide ? "on" : ""}"></i>`).join("")}</div>` : "";
  const changed = slideShown !== slide, resized = refit;
  refit = false;
  if (changed && !resized) { el.className = "panel idle-card"; enter(el); }
  if (kind === "quiet") {
    quietSlide(el, state, dots, changed);
    slideShown = slide;
    return;
  }
  if (!changed) return;                             // other slides are drawn once
  slideShown = slide;
  el._key = null;
  if (kind === "military") {
    el.innerHTML = `<div class="idle">${militaryHtml(state.heard, state.airport.city)}</div>${dots}`;
    const t = (state.heard[0] || {}).type;
    if (t) typeShape(t).then((d) => {
      const box = $("idle-pic");
      if (!box) return;
      if (d && d.known) box.innerHTML = plate({ type: t, shape: d.shape, length: d.length, known: true, name: d.name || "" }) || "";
      if (!box.innerHTML) box.remove();
    });
  } else if (kind === "airspace") {
    el.innerHTML = `<div class="idle">${airspaceHtml(state)}</div>${dots}`;
  } else if (kind === "weather") {
    el.innerHTML = `<div class="wx-slot"></div>${dots}`;
    weatherSlide(el.querySelector(".wx-slot"), W, state);
  } else if (kind === "heat") {
    el.innerHTML = `<div class="idle heat"><div class="heat-copy"><div class="dim">Since midnight, within ${H.radius_nm} nm</div><h1>Today’s traffic</h1>
      ${H.aircraft ? `<div class="heat-count"><b>${num(H.aircraft)}</b> aircraft</div>` : ""}
      <div class="heat-text">Each one’s path drawn over the others. The bright lines are the routes flown again and again:
      the ${esc(state.airport.iata)} arrival and departure paths. The faint threads are one-off flights.</div>
      <div class="heat-legend"><span>1 flight</span><i></i><span>all day</span></div></div>
      <div class="heat-fig"><canvas id="heat" role="img" aria-label="Map of today's traffic around home"></canvas></div></div>${dots}`;
    drawHeat($("heat"), state, H);
  } else if (kind === "fleet") {
    el.innerHTML = `<div class="idle fleet"><div class="fleet-head"><div class="dim">Since midnight</div><h1>Today’s fleet</h1>
      <div class="dim">${fleet.length} types seen since midnight, side by side at their true relative size</div></div>
      <div class="fleet-box" id="fleet-box"></div></div>${dots}`;
    renderLineup($("fleet-box"), fleet);
  } else if (kind === "records") {
    el.innerHTML = `<div class="idle"><div class="dim">Since midnight</div><h1>Today’s records</h1><div class="dim">${L.today} flyovers so far, ${L.types.length} aircraft types seen since CloudWall started</div>${recordsHtml("", L.records_today)}</div>${dots}`;
  } else {
    const s = L.recent[0];
    const info = typeInfo(s);
    // only credited photos: older entries hold uncredited ones that may show another airframe
    const pic = s.photo && s.photo_by ? `<figure class="photo"><img src="${esc(s.photo)}" alt="" referrerpolicy="no-referrer" onerror="this.parentNode.remove()">${credit(s.photo_link, s.photo_by)}</figure>`
      : drawn(info) ? `<div class="last-plate sil-box">${plate(info)}</div>` : "";
    el.innerHTML = `<div class="idle last">${pic}<div>${lastSlide(s)}</div></div>${dots}`;
  }
}

export function nextSlide() { slide++; slideAt = Date.now(); }
// Something else drew in the card (the emergency takeover): rebuild from scratch next time.
export function forgetHero() { cur = { hex: undefined }; }
// The card changed size: the quiet-sky slide, drawn once to its size, is drawn again at the next
// render, in place. The flight card fits itself (fitCard).
export function heroResized() { if (slideShown >= 0) { slideShown = -1; refit = true; } }

function militaryHtml(heard, city) {
  const groups = heardGroups(heard);
  const lines = groups.map((g) => `<div class="mil-row"><b>${g.n > 1 ? `${g.n} × ` : ""}${esc(g.name)}</b><span>${g.alts.length ? `around ${num(Math.min(...g.alts))}${g.alts.length > 1 && Math.max(...g.alts) - Math.min(...g.alts) > 400 ? `–${num(Math.max(...g.alts))}` : ""} ft` : "altitude unknown"}</span></div>`).join("");
  return `<div class="dim">Heard nearby, position unknown</div><h1>Military jets up</h1>${lines}
    <div class="idle-pic sil-box" id="idle-pic"></div>
    <p class="dim">Their transponders send altitude but no position, so receivers near ${esc(city || "here")} can hear them without placing them on the map. Look and listen: they're usually within a few dozen miles.</p>`;
}

export function airspaceHtml(state) {
  const t = state.tfrs.find((x) => x.active && !x.drones_only);
  const when = t.end ? `until ${dateOf(t.end, { weekday: "short" })} ${timeOf(t.end)}` : "until further notice";
  const alt = t.floor && t.ceiling ? `${t.floor.text === "the surface" ? "From the surface" : `From ${t.floor.text}`} to ${t.ceiling.text}` : "";
  return `<div class="dim">Flight restriction ${t.dist_nm < 0.5 ? "over the house" : `${t.dist_nm} nm away`}</div><h1>${esc(t.name || "Restricted airspace")}</h1>
    <div class="next">${esc(t.kind)}</div><div>${esc([alt, when].filter(Boolean).join(", "))}.</div>
    <p class="dim">Shown as the hatched area on the radar. Source: FAA notice ${esc(t.id)}.</p>`;
}
export function renderHero(el, state) {
  if (state.hero) showHero(el, state.hero, state);
  else { cur.a = null; showIdle(el, state); }
}
