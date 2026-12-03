// The side view: each aircraft at its height, seen from a compass point, with the path it has flown
// (the selected one's whole path in range, the others' last four minutes) and where it will be in a minute, the 3° approaches to the runways in use,
// cloud layers, home and the airport. Heights are to scale up to 6,000 ft (so an approach is a
// straight line); above that the sky to 45,000 ft is pressed together.
import { esc, num, clamp, offset, ident } from "./util.js";
import { drawing } from "./silhouette.js";
import { boardFlight } from "./parts.js";
import { picture } from "./situation.js";

const RAD = Math.PI / 180;
const TOP = 6000;                     // feet at the top of the true scale
const CEIL = 45000;                   // and at the top of the sheet, the heights between pressed together
const UPPER = [0.08, 0.18];           // the share of the sheet's height those take: with nothing up there, and with
const COVER = { FEW: "Few", SCT: "Scattered", BKN: "Broken", OVC: "Overcast", OVX: "Obscured", VV: "Obscured" };
const SHORT8 = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];
const GLIDE_FT_PER_NM = 318.4;        // a 3° approach
const f1 = (v) => v.toFixed(1);

function sideOf(a, w) {
  if (a.icon === "balloon") return { html: `<g class="el-glyph"><ellipse cx="0" cy="${-w * 0.75}" rx="${w * 0.42}" ry="${w * 0.5}"/><path d="M${-w * 0.3},${-w * 0.38}L${-w * 0.1},${-w * 0.08}M${w * 0.3},${-w * 0.38}L${w * 0.1},${-w * 0.08}"/><rect x="${-w * 0.1}" y="${-w * 0.08}" width="${w * 0.2}" height="${w * 0.14}"/></g>`, h: w * 1.3, up: w * 1.3 };
  const d = drawing(a.type, a.shape || (a.icon === "heli" || a.icon === "tandem" ? "heli" : a.icon === "light" ? "piston" : "narrow"), a.length || 30, [a.model, a.type_name].filter(Boolean).join(" "));
  if (!d.svg) return { html: `<circle r="${w * 0.12}"/>`, h: w * 0.24, up: w * 0.12 };
  const h = (w * d.h) / d.w;
  return { html: d.svg.replace("<svg", `<svg width="${f1(w)}" height="${f1(h)}" x="${f1(-w / 2)}" y="${f1(-h * 0.62)}"`), h, up: h * 0.62 };
}

// Seen from a compass point, like an architect's elevation: from the south, west is on the left and
// east on the right, so an aircraft's line shows it running west high and turning back east onto the
// approach. RIGHT: the bearing to the right for each viewpoint.
export const VIEWS = ["S", "W", "N", "E"];
const RIGHT = { S: 90, W: 180, N: 270, E: 0 }, WORD = { S: "south", W: "west", N: "north", E: "east" };

// The runways in use (else all) as { name, thr, far } in nm from home: thr the threshold landed on.
function landingEnds(state) {
  const names = String((state.flow && state.flow.runways) || "").split("/").map((x) => x.trim()).filter(Boolean), out = [];
  for (const r of (state.airport && state.airport.runways) || []) {
    const ends = r.ends.map(([lat, lon]) => offset(state.home, { lat, lon })), ids = r.name.split("/");
    ids.forEach((id, i) => { if (names.includes(id)) out.push({ name: id, thr: ends[i], far: ends[1 - i] }); });
  }
  return { ends: out, landing: names.length > 0 };
}
// Side-on to the runways in use (or the longest), from the south or the west.
export function defaultView(state) {
  const rws = (state.airport && state.airport.runways) || [];
  const l = landingEnds(state).ends[0], r = l ? null : rws[0];
  const [p, q] = l ? [l.thr, l.far] : r ? r.ends.map(([lat, lon]) => offset(state.home, { lat, lon })) : [{ x: 0, y: 0 }, { x: 1, y: 0 }];
  return Math.abs(q.x - p.x) >= Math.abs(q.y - p.y) ? "S" : "W";
}
function geometry(state, from) {
  const v = RIGHT[from] ? from : defaultView(state), b = RIGHT[v] * RAD, rx = Math.sin(b), ry = Math.cos(b);
  const at = (o) => o.x * rx + o.y * ry;
  const along = (p) => at(offset(state.home, p));
  const right = SHORT8[Math.round(RIGHT[v] / 45) % 8], left = SHORT8[(Math.round(RIGHT[v] / 45) + 4) % 8];
  return { view: v, rx, ry, at, along, left, right };
}
// Where the view is seen from, in words: "south".
export function profileFrom(state, from) {
  return WORD[geometry(state, from).view];
}

export function profileHtml(state, W, H, { range = state.tracking.radius_nm, fs = 1, from = null } = {}) {
  const ax = geometry(state, from), lnd = landingEnds(state);
  const padL = 46 * fs, padR = 82 * fs, padT = 20 * fs, padB = 22 * fs;
  // the sky above 6,000 ft takes room only when something is up there
  const high = (state.aircraft || []).some((a) => !a.on_ground && a.alt > TOP && Math.abs(ax.along(a)) <= range);
  const band = (H - padT - padB) * UPPER[high ? 1 : 0], top0 = padT + band;
  const ys = (alt) => (alt > TOP ? top0 - band * Math.min(1, Math.log(alt / TOP) / Math.log(CEIL / TOP)) : top0 + (H - top0 - padB) * (1 - clamp(alt, 0, TOP) / TOP));
  const xs = (nm) => padL + ((W - padL - padR) * (nm + range)) / (2 * range);
  const g0 = ys(0), heroHex = state.hero && state.hero.hex;
  // the 3° approach to each runway in use, seen from this side: out from its threshold, as far as 6,000 ft
  const glides = lnd.ends.map((e) => {
    const L = Math.hypot(e.thr.x - e.far.x, e.thr.y - e.far.y) || 1, ux = (e.thr.x - e.far.x) / L, uy = (e.thr.y - e.far.y) / L;
    const pts = [];
    for (let d = 0; d * GLIDE_FT_PER_NM <= TOP; d += 0.5) { const x = ax.at({ x: e.thr.x + ux * d, y: e.thr.y + uy * d }); if (Math.abs(x) > range) break; pts.push([x, d * GLIDE_FT_PER_NM]); }
    return { name: e.name, pts, x0: ax.at(e.thr), x1: ax.at(e.far) };
  }).filter((g) => g.pts.length > 1 && Math.abs(g.pts.at(-1)[0] - g.pts[0][0]) > 1)      // end-on, it's a line straight up: left out
    // parallel runways a few hundred metres apart are one line at this scale: drawn once, between them
    .reduce((out, g) => {
      const twin = out.find((o) => o.name.replace(/[LCR]$/, "") === g.name.replace(/[LCR]$/, ""));
      if (!twin) out.push({ ...g, names: [g.name] });
      else { twin.names.push(g.name); twin.pts = twin.pts.slice(0, g.pts.length).map(([x, alt], i) => [(x + g.pts[i][0]) / 2, alt]); }
      return out;
    }, []).map((g) => ({ ...g, name: g.names.length > 1 ? `${g.names[0].replace(/[LCR]$/, "")}${g.names.map((n) => n.slice(-1)).join("/")}` : g.names[0] }));
  const approach = glides.length > 0;
  let s = `<defs><pattern id="pf-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line class="el-hatch" x1="0" y1="0" x2="0" y2="6"/></pattern></defs>`;
  s += `<rect class="el-upper" x="${padL}" y="${padT}" width="${W - padL - padR}" height="${f1(band)}"><title>Above ${num(TOP)} ft the heights are pressed together</title></rect>`;
  // the heights down the side, each only where it has room
  const said = [top0];
  for (const alt of [40000, 2000, 4000, 10000, 20000]) {
    const y = ys(alt);
    if (said.some((o) => Math.abs(o - y) < 11.5 * fs)) continue;
    said.push(y);
    s += `<line class="el-grid" x1="${padL}" x2="${W - padR}" y1="${f1(y)}" y2="${f1(y)}"/><text class="el-tick" x="${padL - 6}" y="${f1(y + 3.5)}" text-anchor="end">${num(alt)}</text>`;
  }
  s += `<path class="el-break" d="M${padL},${f1(top0)}H${W - padR}M${padL},${f1(top0 - 2.5)}H${W - padR}"/><text class="el-tick" x="${padL - 6}" y="${f1(top0 + 3.5)}" text-anchor="end">${num(TOP)} ft</text>`;
  s += `<rect x="${padL}" y="${g0}" width="${W - padL - padR}" height="${6 * fs}" fill="url(#pf-hatch)"/><line class="el-ground" x1="${padL}" x2="${W - padR}" y1="${g0}" y2="${g0}"/>`;
  // miles along the ground: a tick every five, a number only where clear of the names and the others
  const apX = ax.along(state.airport), side = (nm) => (nm > 0 ? ax.right : ax.left);
  const half = (text) => (text.length * 5.6 * fs) / 2 + 3 * fs, taken = [[xs(0), half("Home")], [xs(apX), half(state.airport.iata || "")]];
  for (const nm of [-15, 15, -10, 10, -5, 5].filter((n) => Math.abs(n) <= range)) {
    const x = xs(nm), text = `${Math.abs(nm)}${Math.abs(nm) === range ? ` nm ${side(nm)}` : ""}`;
    s += `<line class="el-mile" x1="${f1(x)}" x2="${f1(x)}" y1="${g0}" y2="${f1(g0 + 5 * fs)}"/>`;
    if (taken.some(([o, h]) => Math.abs(o - x) < h + half(text))) continue;
    taken.push([x, half(text)]);
    s += `<text class="el-tick" x="${f1(x)}" y="${f1(g0 + 16 * fs)}" text-anchor="middle">${text}</text>`;
  }
  // the cloud layers
  const frac = { FEW: 0.25, SCT: 0.45, BKN: 0.75, OVC: 1 };
  let seed = 9;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  for (const c of ((state.weather && state.weather.clouds) || []).filter((c) => c.base != null && c.base <= CEIL)) {
    const y = ys(c.base), f = frac[c.cover] || 0.5;
    for (let x = padL + 6; x < W - padR - 20; x += 26 * fs) {
      if (rnd() > f) continue;
      const k = fs * (0.8 + rnd() * 0.5);
      s += `<path class="el-cloud" d="M${f1(x)},${f1(y)}a${5 * k},${5 * k} 0 0 1 ${5 * k},${-5 * k}a${6 * k},${6 * k} 0 0 1 ${10 * k},${-1 * k}a${4.5 * k},${4.5 * k} 0 0 1 ${5 * k},${6 * k}z"/>`;
    }
    s += `<text class="el-cloud-l" x="${W - padR + 8}" y="${f1(y + 3)}">${esc(COVER[c.cover] || c.cover)} ${num(c.base)}</text>`;
  }
  // the runway, the approach and home
  for (const r of (state.airport.runways || [])) {
    const [p, q] = r.ends.map(([lat, lon]) => ax.along({ lat, lon }));
    s += `<line class="el-rwy" x1="${f1(xs(Math.min(p, q)))}" x2="${f1(xs(Math.max(p, q)) + 0.01)}" y1="${f1(g0 - 1.5)}" y2="${f1(g0 - 1.5)}"/>`;
  }
  s += `<text class="el-apt" x="${f1(xs(apX))}" y="${f1(g0 + 16 * fs)}" text-anchor="middle">${esc(state.airport.iata)}</text>`;
  for (const g of glides) s += `<path class="el-gs" d="${g.pts.map(([x, alt], i) => `${i ? "L" : "M"}${f1(xs(x))},${f1(ys(alt))}`).join("")}"><title>The 3° approach to ${esc(g.name)}</title></path>`;
  const hx = xs(0);
  s += `<line class="el-over" x1="${hx}" x2="${hx}" y1="${padT}" y2="${f1(g0 - 11 * fs)}"/><path class="el-home" d="M${hx - 5 * fs},${g0} v${-6 * fs} l${5 * fs},${-5 * fs} l${5 * fs},${5 * fs} v${6 * fs} z"/><text class="el-home-l" x="${hx}" y="${f1(g0 + 16 * fs)}" text-anchor="middle">Home</text>`;
  // the aircraft
  const boxes = [{ x0: W - padR + 4, x1: W, y0: 0, y1: H }];
  let crafts = "", labels = "", paths = "";
  const placed = picture(state).air.filter((a) => a.alt != null && Math.abs(ax.along(a)) <= range).map((a) => {
    const x = xs(ax.along(a)), y = ys(a.alt), w = fs * (14 + 24 * Math.sqrt(Math.min(1, (a.length || 10) / 70)));
    const toward = Math.sin((a.track || 0) * RAD) * ax.rx + Math.cos((a.track || 0) * RAD) * ax.ry, fwd = toward >= 0;
    const sv = sideOf(a, w), sel = a.hex === heroHex, off = false;
    // the last four minutes in height, then a minute ahead at its speed and climb (on the ground at the least)
    // the selected aircraft's whole path since it came in range (heights in hundreds of feet), the others' last four minutes
    const pts = sel && state.hero && state.hero.path && state.hero.path.length > 1 ? state.hero.path.map(([la, lo, h]) => [la, lo, h == null ? null : h * 100]) : a.tail || [];
    const trail = pts.filter((t) => t[2] != null && Math.abs(ax.along({ lat: t[0], lon: t[1] })) <= range).map((t) => [xs(ax.along({ lat: t[0], lon: t[1] })), ys(t[2])]);
    if (trail.length > 1) paths += `<polyline class="pf-path c-${a.activity || "pass"}${sel ? " sel" : ""}" data-hex="${esc(a.hex)}" points="${[...trail, [x, y]].map(([px, py]) => `${f1(px)},${f1(py)}`).join(" ")}"/>`;
    if ((a.gs || 0) > 40 && a.track != null) {
      const nx = xs(clamp(ax.along(a) + (a.gs / 60) * toward, -range, range)), ny = ys(Math.max(0, a.alt + (a.vrate || 0)));
      paths += `<line class="pf-ahead c-${a.activity || "pass"}" data-hex="${esc(a.hex)}" x1="${f1(x)}" y1="${f1(y)}" x2="${f1(nx)}" y2="${f1(ny)}"/>`;
    }
    if (sel) crafts += `<line class="pf-stem" x1="${f1(x)}" x2="${f1(x)}" y1="${f1(y + w * 0.62)}" y2="${g0}"/><circle class="pf-sel" cx="${f1(x)}" cy="${f1(y - sv.up * 0.2)}" r="${f1(w * 0.62)}"/>`;
    // tipped by its real climb or descent angle, doubled so a 3° approach shows, up to 14°
    const fixed = a.icon !== "heli" && a.icon !== "tandem" && a.icon !== "balloon" && (a.gs || 0) > 40;
    const tip = fixed ? clamp((Math.atan2(a.vrate || 0, a.gs * 101.27) / RAD) * 2, -14, 14) : 0;
    // the drawings face right, out along the approach: an arrival is turned round to face the runway
    crafts += `<g class="pf-craft c-${a.activity || "pass"}${sel ? " sel" : ""}${off ? " off" : ""}" data-hex="${esc(a.hex)}" transform="translate(${f1(x)} ${f1(y)}) scale(${fwd ? 1 : -1},1) rotate(${(-tip).toFixed(1)})"><circle class="pf-hit" cy="${f1(-sv.up * 0.2)}" r="${f1(Math.max(w * 0.62, 15 * fs))}"/>${sv.html}</g>`;
    boxes.push({ x0: x - w / 2, x1: x + w / 2, y0: y - sv.up, y1: y + sv.h * 0.4 });
    return { a, x, y, w, sv, sel, off };
  });
  // the approach's name along it, where no aircraft is
  boxes.push({ x0: padL, x1: W - padR, y0: g0 - 3, y1: H });
  if (approach) {
    // written along the first approach, reading left to right whichever way it runs
    const g = glides[0], text = `3° approach${g.names.length > 1 ? "es" : ""}, ${g.name}`, len = text.length * 5.2 * fs;
    for (const at of [3, 9, 16]) {
      if (at + 4 >= g.pts.length) continue;
      let p1 = [xs(g.pts[at][0]), ys(g.pts[at][1])], p2 = [xs(g.pts[at + 4][0]), ys(g.pts[at + 4][1])];
      if (p2[0] < p1[0]) [p1, p2] = [p2, p1];
      const ang = Math.atan2(p2[1] - p1[1], p2[0] - p1[0]), ex = p1[0] + Math.cos(ang) * len, ey = p1[1] + Math.sin(ang) * len + 11 * fs;
      const b = { x0: p1[0], x1: ex, y0: Math.min(p1[1], ey) - 2, y1: Math.max(p1[1], ey) + 12 * fs };
      if (ex > W - padR || boxes.some((o) => !(b.x1 < o.x0 || b.x0 > o.x1 || b.y1 < o.y0 || b.y0 > o.y1))) continue;
      s += `<text class="el-gs-l" transform="translate(${f1(p1[0])} ${f1(p1[1] + 11 * fs)}) rotate(${((ang * 180) / Math.PI).toFixed(1)})">${esc(text)}</text>`;
      break;
    }
  }
  // labels, in order of claim on the room: selected, arrivals by queue number, departures, the rest.
  // The faint ones off the line are named when pointed at (the label is there, hidden).
  const rank = (p) => (p.sel ? 0 : p.a.seq ? p.a.seq : p.off ? 200 : p.a.activity === "dep" ? 50 : 99);
  for (const p of placed.slice().sort((q, r) => rank(q) - rank(r))) {
    const { a, x, y, w, sv } = p, id = p.sel || !a.seq ? boardFlight(ident(a)) : "", seqW = a.seq ? 14 * fs : 0;
    const tw = seqW + id.length * 6.3 * fs + 6, th = 12 * fs;
    const tries = [[x - tw / 2, y - sv.up - 4 * fs], [x + w / 2 + 3, y - 2], [x - w / 2 - 3 - tw, y - 2], [x - tw / 2, y + sv.h * 0.5 + th]];
    let at = null;
    for (const [lx, ly] of tries) {
      const b = { x0: lx, x1: lx + tw, y0: ly - th, y1: ly + 2 };
      if (b.x0 < padL - 4 || b.x1 > W - padR || b.y0 < 0 || b.y1 > g0 - 2) continue;
      if (boxes.some((o) => !(b.x1 < o.x0 || b.x0 > o.x1 || b.y1 < o.y0 || b.y0 > o.y1))) continue;
      at = b; break;
    }
    if (!at) continue;
    if (!p.off) boxes.push(at);
    if (a.seq) labels += `<g class="pf-seq" transform="translate(${f1(at.x0 + 5 * fs)} ${f1(at.y1 - 6 * fs)})"><circle r="${6 * fs}"/><text y="${3.4 * fs}" text-anchor="middle">${a.seq}</text></g>`;
    if (id) labels += `<text class="pf-lab${p.sel ? " sel" : ""}${p.off ? " off" : ""}" data-hex="${esc(a.hex)}" x="${f1(at.x0 + seqW)}" y="${f1(at.y1 - 2)}">${esc(id)}</text>`;
  }
  return `<svg class="profile" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="Aircraft by height, seen from the ${WORD[ax.view]}">${s}${paths}${crafts}${labels}</svg>`;
}
