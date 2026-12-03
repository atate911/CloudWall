// Type plates and the fleet lineup: the side elevations used as type identifiers, with their
// real length beneath them like an engineering drawing's dimension line.
import { drawing, silhouetteScale } from "./silhouette.js";
import { hasProfile } from "./profiles.js";
import { esc, num, tidyName } from "./util.js";
import { shortType } from "./parts.js";
import { iconFor } from "./icons.js";

export const feet = (m) => Math.round(m * 3.28084);

// What a drawing needs of a record: type code, broad shape, length, and model names (which pick a
// variant sharing a type code). A record without them gets a single-aisle stand-in; a kind no
// stand-in looks like (a glider, a balloon) gets no drawing.
const NO_STANDIN = new Set(["glider", "balloon", "airship", "ultralight", "drone", "gyro"]);
export function typeInfo(a) {
  const none = !a.known && NO_STANDIN.has(a.icon);
  return { type: a.type, shape: none ? null : a.shape || "narrow", length: a.length || 36, known: !!a.known,
    name: [a.model, a.type_name || a.name].filter(Boolean).join(" ") };
}

// A side elevation over a dimension line. Sizes itself inside its nearest size container (a
// .sil-box): `share` of its width, or as wide as its height allows. dim: show the length; note: a line under it.
export function plate(info, { share = silhouetteScale(info.length), dim = true, note = "" } = {}) {
  if (!info.shape) return "";
  const d = drawing(info.type, info.shape, info.length, info.name);
  if (!d.svg) return "";
  const known = info.known !== false && hasProfile(info.type), showDim = dim && known;
  const caption = showDim
    ? `<figcaption><div class="dimline"><span><b>${feet(info.length)} ft</b> ${info.length.toFixed(1)} m</span></div>${note ? `<div class="plate-note">${esc(note)}</div>` : ""}</figcaption>`
    : "";
  return `<figure class="plate${known ? "" : " standin"}${showDim ? "" : " nodim"}" style="--w:${share.toFixed(3)};--ar:${(d.w / d.h).toFixed(4)}">${d.svg}${caption}</figure>`;
}

// Lay drawings out at one scale (px per metre) in rows, smallest first, in a W x H px box.
// items: [{ w, h }] in metres. The scale is capped so the longest spans at most maxShare of the
// width. An item's slot is at least its `min` (its caption), or minSlot. Returns { k, rows } with rows
// as arrays of indexes into items.
export function lineup(items, W, H, { gap = 18, minSlot = 48, label = 30, rowGap = 10, maxShare = 0.5 } = {}) {
  if (!items.length || W <= 0 || H <= 0) return { k: 0, rows: [] };
  const longest = Math.max(...items.map((i) => i.w));
  const place = (k) => {
    const rows = [];
    let row = [], x = 0;
    items.forEach((it, i) => {
      const slot = Math.max(it.w * k, it.min || minSlot);
      if (row.length && x + gap + slot > W) { rows.push(row); row = []; x = 0; }
      x += (row.length ? gap : 0) + slot;
      row.push(i);
    });
    if (row.length) rows.push(row);
    const height = rows.reduce((s, r) => s + Math.max(...r.map((i) => items[i].h * k)) + label, 0) + rowGap * (rows.length - 1);
    return height <= H ? rows : null;
  };
  let lo = 0, hi = (W * maxShare) / longest, best = null;
  if (place(hi)) return { k: hi, rows: place(hi) };
  for (let n = 0; n < 40; n++) {
    const mid = (lo + hi) / 2, rows = mid > 0 && place(mid);
    if (rows) { lo = mid; best = rows; } else hi = mid;
  }
  return { k: lo, rows: best || [] };
}

// A round length for a scale bar about `px` pixels long at k pixels per metre.
export function scaleBar(k, px = 110) {
  const steps = [2, 5, 10, 20, 25, 50, 100];
  const m = steps.reduce((best, s) => (Math.abs(s * k - px) < Math.abs(best * k - px) ? s : best), steps[0]);
  return { m, px: m * k };
}

export const drawn = (info) => info.known !== false && hasProfile(info.type);

// For a kind with no side elevation: its outline from the radar, nose to the right like the drawings.
export function kindPlate(kind) {
  const ic = iconFor(kind), r = ic.r * 1.08;
  return `<figure class="plate kindplate"><svg viewBox="${-r} ${-r} ${2 * r} ${2 * r}" aria-hidden="true"><path d="${ic.d}"${ic.upright ? "" : ' transform="rotate(90)"'}/></svg></figure>`;
}

// Today's types from the logbook's answer, each with how many and its name in words, those with a drawing.
export function todaysFleet(L) {
  return ((L && L.types_today) || []).map((t) => ({ info: typeInfo(t), n: t.n, words: shortType(tidyName(t.name || t.model || "")) }))
    .filter((t) => drawn(t.info)).slice(0, 36);
}

// "Boeing 737 MAX 8" -> ["Boeing", "737 MAX 8"]: the maker over the model, split before the first word
// with a figure in it ("de Havilland Canada" over "DHC-8-400").
export function makerModel(words, type) {
  const w = (words || "").split(" ").filter(Boolean);
  if (!w.length) return ["", type];
  const at = w.findIndex((x, i) => i > 0 && /\d/.test(x));
  const cut = at > 0 ? at : w.length > 1 ? 1 : 0;
  return [w.slice(0, cut).join(" "), w.slice(cut).join(" ")];
}

// types: [{ info, n, words }] from todaysFleet, or with lines: [small, bold] naming each its own way
// (the in-range line-up: its type over its flight). box: the element to fill. Each drawing is named in
// words, and its slot is at least as wide as that name, measured as drawn. about: a tap opens the type.
export function renderLineup(box, types, { maxShare = 0.72, about = false } = {}) {
  const items = types.map((t) => ({ ...t, ...drawing(t.info.type, t.info.shape, t.info.length, t.info.name), name: t.lines || makerModel(t.words, t.info.type) }))
    .filter((t) => t.svg)
    .sort((a, b) => a.info.length - b.info.length);
  const caption = (t) => `<figcaption>${t.name[0] ? `<span>${esc(t.name[0])}</span>` : ""}<b>${esc(t.name[1])}${t.n > 1 ? ` <i>×${num(t.n)}</i>` : ""}</b></figcaption>`;
  box.innerHTML = `<div class="fleet-row fleet-probe" aria-hidden="true">${items.map((t) => `<figure class="fleet-item">${caption(t)}</figure>`).join("")}</div>`;
  const caps = [...box.querySelectorAll(".fleet-probe figcaption")].map((c) => c.getBoundingClientRect());
  items.forEach((t, i) => { t.min = Math.ceil(caps[i].width) + 10; });
  const capH = Math.ceil(Math.max(26, ...caps.map((c) => c.height))) + 4;
  const W = box.clientWidth, H = box.clientHeight - 24;   // room for the scale bar
  const { k, rows } = lineup(items, W, H, { label: capH, maxShare });
  if (!rows.length) { box.innerHTML = ""; return; }
  const bar = scaleBar(k);
  box.style.setProperty("--cap", `${capH}px`);
  box.innerHTML = rows.map((r) => `<div class="fleet-row">${r.map((i) => {
    const t = items[i], label = [t.name.join(" "), `${t.info.length.toFixed(1)} m`].join(", ");
    return `<figure class="fleet-item" style="width:${Math.max(t.w * k, t.min).toFixed(1)}px"${about
      ? ` data-about="${esc(t.info.type)}" role="button" tabindex="0" aria-label="About the ${esc(label)}"` : ` title="${esc(label)}"`}>
      <div class="fleet-draw" style="width:${(t.w * k).toFixed(1)}px;height:${(t.h * k).toFixed(1)}px">${t.svg}</div>${caption(t)}</figure>`;
  }).join("")}</div>`).join("") +
    `<div class="fleet-scale"><i style="width:${bar.px.toFixed(1)}px"></i><span>${bar.m} m · ${feet(bar.m)} ft</span></div>`;
}
