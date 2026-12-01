// The Logbook tab: the totals, the day by hour, today's fleet to one scale, the type collection, records and recent flyovers,
// and what the paid route provider has been used for.
import { $, esc, num, timeOf, dateOf, api } from "./util.js";
import { badges, recordsHtml, shortType } from "./parts.js";
import { plate, drawn, typeInfo, renderLineup, todaysFleet } from "./plate.js";
import { refresh } from "./fresh.js";
import { openAbout } from "./about.js";

function budgetLine(fa) {
  const u = fa.unit || "lookups";
  const parts = [`${esc(fa.label)} ${u} used today: ${num(fa.used_today)}${fa.daily_limit != null ? ` of ${num(fa.daily_limit)} allowed` : ""}`];
  if (fa.period_budget != null) {
    parts.push(`${num(fa.period_used)} of ${num(fa.period_budget)} this billing period (${Math.round(fa.margin * 100)}% of ${num(fa.monthly_limit)} held back, resets ${esc(fa.resets)})`);
  }
  if (fa.reported) parts.push(`${esc(fa.label)} itself reports ${num(fa.reported["24h"])} ${u} in the last 24 hours and ${num(fa.reported["30d"])} in 30 days`);
  if (fa.problem) parts.push(`paused: ${esc(fa.problem)}`);
  else if (fa.period_budget != null && fa.period_used >= fa.period_budget) parts.push("budget used up: free routes until the period resets");
  else if (fa.daily_limit != null && fa.used_today >= fa.daily_limit) parts.push("today's share used: free routes until midnight");
  return parts.join(". ") + ".";
}

export async function loadLog(state) {
  const L = await refresh("api/logbook", 0);
  if (!L) return;
  const fa = state && state.live_routes;
  const max = Math.max(1, ...L.hours.map((h) => h.n)), byHour = Object.fromEntries(L.hours.map((h) => [h.hour, h.n]));
  let bars = "";
  for (let h = 0; h < 24; h++) bars += `<i class="${byHour[h] ? "" : "z"}" style="height:${((byHour[h] || 0) / max) * 100}%" title="${h}:00"></i>`;
  const axis = ["12a", "6a", "12p", "6p", ""].map((t) => `<span>${t}</span>`).join("");
  $("n-log").textContent = L.today || "";
  $("log").innerHTML = `
    <div class="stats">
      <div class="stat"><div class="label">Flyovers today</div><div class="v">${num(L.today)}</div></div>
      <div class="stat"><div class="label">Seats today</div><div class="v">≈ ${num(L.seats_today.seats)}</div></div>
      <div class="stat"><div class="label">Flyovers, all time</div><div class="v">${num(L.total)}</div></div>
      <div class="stat"><div class="label">Seats, all time</div><div class="v">≈ ${num(L.seats_total.seats)}</div></div>
      <div class="stat"><div class="label">Types collected</div><div class="v">${L.types.length}</div></div>
      <div class="stat"><div class="label">Airlines</div><div class="v">${L.airlines.length}</div></div>
    </div>
    <p class="stats-note">Seats are estimated from each flight's airline and aircraft type; cargo flights count as none.${
      L.seats_total.flights - L.seats_total.known ? ` ${num(L.seats_total.flights - L.seats_total.known)} flyover${L.seats_total.flights - L.seats_total.known === 1 ? "" : "s"} of unknown type left out.` : ""}</p>
    <h2>Today by hour</h2><div class="hours">${bars}</div><div class="hours-axis">${axis}</div>
    ${todaysFleet(L).length >= 2 ? `<h2>Today’s fleet, to one scale</h2><div id="log-fleet"></div>` : ""}
    <h2>Type collection</h2><div id="log-coll"></div>
    <div class="cols"><div>${recordsHtml("Records today", L.records_today)}</div><div>${recordsHtml("Records all time", L.records_all)}</div></div>
    <h2 style="margin-top:.9rem">Flyovers</h2>
    <div id="log-flyovers"></div>
    ${fa && fa.enabled ? `<h2 style="margin-top:1.4rem">Flight data usage</h2><div class="usage">${budgetLine(fa)}</div>` : ""}`;
  if ($("log-fleet")) $("log-fleet").replaceWith(fleetLine(todaysFleet(L)));
  $("log-coll").replaceWith(collection(L.types));
  recent = L.recent;
  if (!earlier.length) more = L.recent.length >= RECENT;
  drawFlyovers();
}

// The flyovers: the newest from the logbook's answer, then those asked for with "Show earlier", by day.
const RECENT = 40, PAGE = 50;
let recent = [], earlier = [], more = false, asking = false;
function dayWords(ts) {
  const d = dateOf(ts), today = dateOf(Date.now() / 1000), yesterday = dateOf(Date.now() / 1000 - 86400);
  return d === today ? "Today" : d === yesterday ? "Yesterday" : dateOf(ts, { weekday: "long", month: "long", day: "numeric", year: "numeric" });
}
function drawFlyovers() {
  const box = $("log-flyovers");
  if (!box) return;
  const seen = new Set(recent.map((s) => s.id)), list = [...recent, ...earlier.filter((s) => !seen.has(s.id))];
  let out = "", day = null;
  for (const s of list) {
    const d = dayWords(s.ts);
    if (d !== day) { out += `<h3 class="rec-day">${esc(d)}</h3>`; day = d; }
    out += `<div class="rec"><span><b>${esc(s.flight || s.callsign || s.reg || s.hex)}</b> <span class="dim">${esc(s.type || "")} ${s.origin ? esc(s.origin) + " → " + esc(s.dest) : ""}</span> ${badges(s.badges)}</span>
      <span class="dim">${timeOf(s.ts)}, ${num(s.alt_ft)} ft, ${s.min_dist_nm.toFixed(1)} nm from home</span></div>`;
  }
  box.innerHTML = (out || '<p class="dim">No flyovers yet.</p>') +
    (more ? `<button type="button" class="more-btn" id="log-earlier"${asking ? " disabled" : ""}>${asking ? "Looking…" : "Show earlier flyovers"}</button>` : "");
}
async function showEarlier() {
  const last = earlier.at(-1) || recent.at(-1);
  if (!last || asking) return;
  asking = true; drawFlyovers();
  try {
    const got = await (await api(`api/logbook/flyovers?before=${last.ts}&limit=${PAGE}`)).json();
    earlier.push(...got.flyovers);
    more = got.more;
  } catch { /* the button stays, to try again */ }
  asking = false; drawFlyovers();
}

// Today's fleet side by side at one scale: drawn again only when the types or the room for them change.
// The tab can be built while hidden, so it is drawn once it has a size.
let fleet = { key: null, el: null, types: [], w: 0 };
const fleetSized = new ResizeObserver(() => drawFleet());
function drawFleet() {
  const w = fleet.el ? fleet.el.clientWidth : 0;
  if (!w || w === fleet.w) return;
  fleet.w = w;
  renderLineup(fleet.el, fleet.types, { about: true });
}
function fleetLine(types) {
  const key = types.map((t) => `${t.info.type}:${t.n}`).join(",");
  if (fleet.key === key && fleet.el) return fleet.el;
  if (fleet.el) fleetSized.unobserve(fleet.el);
  const el = document.createElement("div");
  el.className = "fleet-box log-fleet";
  fleet = { key, el, types, w: 0 };
  fleetSized.observe(el);
  return el;
}

// The type collection: its drawings are kept between refreshes and rebuilt only when the list changes.
let coll = { key: null, el: null };
function collection(types) {
  const key = types.map((t) => `${t.type}:${t.n}:${t.model || ""}`).join(",");
  if (coll.key === key && coll.el) return coll.el;
  const el = document.createElement("div");
  el.className = "collection";
  const day = (ts) => {
    const d = new Date(ts * 1000);
    return d.toLocaleDateString([], d.getFullYear() === new Date().getFullYear() ? { month: "short", day: "numeric" } : { month: "short", year: "numeric" });
  };
  el.innerHTML = types.map((t) => {
    const info = typeInfo(t);
    return `<figure class="coll${drawn(info) ? "" : " unknown"}" data-about="${esc(t.type)}" data-name="${esc(t.name || "")}" data-model="${esc(t.model || "")}"
      role="button" tabindex="0" aria-label="About the ${esc(t.name || t.type)}"><div class="sil-box">${drawn(info) ? plate(info, { dim: false }) : `<code>${esc(t.type)}</code>`}</div>
      <figcaption><div><code>${esc(t.type)}</code> <span>${esc(shortType(t.name) || "")}</span></div>
      <div class="dim"><b>${num(t.n)}</b> ${t.n === 1 ? "sighting" : "sightings"}${t.first ? `, since ${day(t.first)}` : ""}</div></figcaption></figure>`;
  }).join("") || '<span class="dim">Nothing yet. The first flyover starts the collection.</span>';
  coll = { key, el };
  return el;
}

function aboutFrom(e) {
  const f = e.target.closest("figure.coll[data-about], figure.fleet-item[data-about]");
  if (f) openAbout(f.dataset.about, { name: f.dataset.name || null, model: f.dataset.model || null });
  return !!f;
}
$("log").addEventListener("click", (e) => { if (e.target.closest("#log-earlier")) showEarlier(); else aboutFrom(e); });
$("log").addEventListener("keydown", (e) => { if ((e.key === "Enter" || e.key === " ") && aboutFrom(e)) e.preventDefault(); });
