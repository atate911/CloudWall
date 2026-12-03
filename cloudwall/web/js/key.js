// The radar's and the Map view's key: what each mark drawn right now means, read off the drawing
// itself, so it lists only what is on the screen.
import { esc, brackets } from "./util.js";
import { catIcon } from "./situation.js";
import { HEIGHT_STOPS } from "./heat.js";

const sw = (inner, vb = "-8 -6 16 12") => `<svg class="key-sw" viewBox="${vb}" aria-hidden="true">${inner}</svg>`;
const CATS = [["arr", "Arriving at the airport"], ["dep", "Departing from it"], ["loc", "Flying locally"], ["pass", "Passing over"]];

// [swatch, words] for what the radar (or the Map view) in svg shows now
function entries(svg, map) {
  const has = (sel) => !!svg.querySelector(sel), out = [];
  for (const [c, words] of CATS) if (has(`#s-craft .craft.c-${c}`)) out.push([catIcon(c, null, 16), words]);
  if (map) {
    if (has(".tag-plate")) out.push([sw(`<rect x="-7.5" y="-4" width="15" height="8" rx="1.2" fill="rgb(14 24 38 / .86)"/><path d="M-5,0H5" stroke="#fff" stroke-width="1.4"/>`), "A flight's name; those that matter say where to and how high"]);
  } else {
    if (has("#s-craft .alt-tag")) out.push([sw(`<text x="0" y="3" text-anchor="middle" class="key-alt">2,800↓</text>`, "-11 -6 22 12"), "Its height in feet, under it: ↑ climbing, ↓ descending"]);
    if (has("#s-craft .seqtag, #s-craft .seqring:not([style*='none'])")) out.push([sw(`<circle r="4.6" class="key-seq"/><text y="2.4" text-anchor="middle" class="key-seq-n">1</text>`), "Its place in the landing order"]);
    if (has("#s-craft .vec:not([style*='none'])")) out.push([sw(`<path d="M-7,0H7" class="key-vec"/>`), "Where it will be in a minute"]);
    if (has("#s-trails .trk:not([style*='none']) polyline, #s-trails .trk:not([style*='none']) line")) out.push([sw(`<path d="M-7,3L0,-1L7,-3" class="key-trk"/>`), "The selected aircraft's track, coloured by height"]);
    if (has("#s-static .approach")) out.push([sw(`<path d="M-7,0H7" class="key-appr"/>`), "The approach to a runway in use"]);
    if (has("#s-static .beyond")) out.push([sw(`<rect x="-7" y="-5" width="14" height="10" class="key-beyond"/>`), "Past the range: the map and aircraft in grey"]);
  }
  if (has("#s-craft .sel-ring:not([style*='none'])")) out.push([sw(`<path d="${brackets(4.6)}" class="key-sel"/>`), "The selected aircraft, on the card"]);
  if (has("#s-static .tfr")) out.push([sw(`<rect x="-6" y="-4.5" width="12" height="9" class="tfr"/>`), "A temporary flight restriction"]);
  if (has("#s-static .helipad.dest, #s-static .map-hosp")) out.push([sw(`<circle r="4" class="key-hosp"/><path d="M-1.6,-2V2M1.6,-2V2M-1.6,0H1.6" class="key-hosp-h"/>`), "The hospital a medical flight is heading to"]);
  if (has("#s-static .field")) out.push([sw(`<circle r="3.6" class="key-field"/><path d="M-3.6,0H3.6" class="key-field"/>`), "A small airfield"]);
  const heat = svg.querySelector("#s-heat");
  if (heat && heat.querySelector("image")) {
    const byHeight = heat.classList.contains("by-height");
    const bar = byHeight ? HEIGHT_STOPS.map(([, c], i) => `<rect x="${-8 + i * (16 / HEIGHT_STOPS.length)}" y="-3" width="${16 / HEIGHT_STOPS.length + 0.1}" height="6" fill="${c}"/>`).join("")
      : `<defs><linearGradient id="key-heat"><stop offset="0" stop-color="#5a46c0"/><stop offset=".5" stop-color="#d0407e"/><stop offset="1" stop-color="#ffe7a3"/></linearGradient></defs><rect x="-8" y="-3" width="16" height="6" fill="url(#key-heat)"/>`;
    out.push([sw(bar), byHeight ? `Today's flights by height: ${HEIGHT_STOPS.map(([ft]) => (ft >= 1000 ? `${ft / 1000}k` : ft)).join(", ")} ft` : "Today's flights: brighter where more have flown"]);
  }
  return out;
}

export function keyHtml(svg, map) {
  const rows = entries(svg, map);
  return `<div class="key-head"><b>Key</b><button type="button" class="key-close" data-key-close aria-label="Close the key">×</button></div>` +
    (rows.length ? `<ul>${rows.map(([s, w]) => `<li>${s}<span>${esc(w)}</span></li>`).join("")}</ul>` : `<p>Nothing on the ${map ? "map" : "radar"} yet.</p>`);
}
