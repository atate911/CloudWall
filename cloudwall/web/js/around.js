// The phone's Around: the sky near you on one screen. What's up and what it's doing, the radar (app.js
// moves #scope into #ar-radar), which way the airport is landing, what's worth a look, and the weather.
import { $, esc, mmss, ident, since, runwayList, degF } from "./util.js";
import { stripHtml, notesHtml, renderInto, fitPhrases } from "./situation.js";
import { shortType } from "./parts.js";
import { typeWords } from "./hero.js";

export function renderAround(state) {
  renderInto($("ar-head"), stripHtml(state));
  fitPhrases($("ar-head"));
  const n = state.aircraft.filter((a) => !a.on_ground).length;
  $("ar-all").textContent = n ? `All ${n} aircraft ›` : "All aircraft ›";
  renderInto($("ar-list"), [landing(state), nextHtml(state), notesHtml(state, 2)].join(""));
  renderInto($("ar-wx"), weather(state));
}

function landing(state) {
  const f = state.flow;
  return f ? `<p class="ar-line"><span class="label">Landing</span><span>${esc(state.airport.iata)} is landing ${esc(f.dir)}, on ${esc(runwayList(f.runways))}</span></p>` : "";
}

function nextHtml(state) {
  const a = state.hero || state.next, t = since(state);
  if (!a) return "";
  const coming = a.due && a.cpa_s - t > 5;
  const type = shortType(typeWords(a.type_name) || a.type);
  return `<button class="ar-line ar-next" data-hex="${esc(a.hex)}"><span class="label">${coming ? "Next overhead" : "Overhead"}</span>` +
    `<span><b>${esc(ident(a))}</b>${coming ? ` in <b data-oh="${a.cpa_s}">${mmss(Math.max(0, a.cpa_s - t))}</b>` : ""}${type ? ` · ${esc(type)}` : ""}</span></button>`;
}

// on the button to the Weather tab
function weather(state) {
  const w = state.weather;
  if (!w) return "Weather and runways ›";
  const words = [w.temp_c == null ? null : degF(w.temp_c), w.wind_words].filter(Boolean).join(", ");
  return `${esc(words)}${w.category ? ` <b class="cat-${esc(w.category)}">${esc(w.category)}</b>` : ""} ›`;
}
