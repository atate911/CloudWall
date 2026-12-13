// Family format. Metres; stations s aft from the nose tip, heights z up from the keel; D: fuselage height.
//   L0       fuselage length (nose tip to tail-cone end) of the measured variant
//   over     overall length - L0
//   D, W     fuselage height, width; fwd: share of a stretch added ahead of the wing
//   fair     wing-body fairing depth below the keel (D; 0 none), from fairFwd root chords ahead of the wing
//            root to fairAft behind; or belly: outline [s from wing-root LE, z (< 0 below keel)], front to back
//   nose     {tip (height), top, bot: [s, z] outlines}, in D
//   tail     {top, bot: [distance forward of the tail-cone end, z]}, in D
//   body     instead of nose/tail: closed outline [s, z, flag] in D
//   glass    flight-deck panes, each [[s, z]...] in D
//   doors    [s, width, kind, anchor, height, sill]: s < 0 from the tail-cone end; anchor "w": s from the
//            wing-root LE. kind D passenger (default), E overwing exit, C cargo, U upper deck
//   win      window rows {z (D), from, to (s), pitch, w, h, upper}
//   wing     {le (root LE s), root (half-width at root), span, cr, kink [e, chord], ct, sweep (LE, deg),
//            dih (deg), z (chord height at root, D), t [root, tip thickness], rake, bend}
//   wingSide drawn instead of the wing computed from `wing`: [[class, [[s, z, flag]...], closed?]...]
//   stabSide the same for `stab`
//   tip      wingtip device {type fence | (blade) h, sweep, top, base, blend, lo, loSweep, loTip}
//   ftf      flap-track fairings: span fractions, or [e, start, end, depth] in local chords
//   eng      {kind fan|prop, at [span fractions], fwd (inlet ahead of local LE), drop (centre below local
//            chord), len, dia, style sep|long|flat, fx, cx, chev, plug, pylon, aft {s, z}, nose {...}}
//   fin      {le (root LE forward of tail end), cr, ct, h (above crown), sweep, fillet [len, h, straight],
//            cap, round (leading tip corner radius), base (root height above crown), rudder}
//   stab     {le, z (D) | "T" | fz (fraction up the fin), span, root, cr, ct, sweep, dih, bullet}
//   tailEng  centre engine through the fin root {s (inlet forward of tail end), z (above crown), len, dia}
//   gear, struts, rotor: fixed undercarriage, wing struts, rotors
//   extras, overlays: (kit) => void, drawn after the fuselage / last; kit: see draw() in silhouette.js
// types: ICAO code -> family key, [key, {overrides}], or (model names) => either, for variants sharing a code.
const GROUP_FILES = ["boeing", "boeingwide", "airbus", "airbuswide", "regional", "bizjet", "turboprop", "twinturboprop", "commuter", "regionalprop", "light", "singleprop", "utility", "rotorcraft", "military", "fighters"];
const GROUPS = (await Promise.all(GROUP_FILES.map((g) => import(`./profiles/${g}.js`).catch((e) => {
  console.error(`aircraft profiles: ${g}.js did not load`, e);
  return null;
})))).filter(Boolean);
const F = Object.assign({}, ...GROUPS.map((g) => g.families));
const TYPES = Object.assign({}, ...GROUPS.map((g) => g.types));
const DEFAULTS = { narrow: "b737ngw", wide: "b787", quad: "b744", regional: "crj9", bizjet: "cl60", turboprop: "dh8d", piston: "c172", heli: "ec35", fighter: "f15c" };

export const variesByName = (type) => typeof TYPES[type] === "function";

// name: model names, for types whose entry picks a variant by them
export function profileFor(type, shape, length, name = "") {
  let t = TYPES[type];
  if (typeof t === "function") t = t(name);
  const [fam, variant] = Array.isArray(t) ? t : [t || DEFAULTS[shape] || DEFAULTS.narrow];
  const base = F[fam] || F[DEFAULTS[shape]] || F[DEFAULTS.narrow];
  if (!base) return null;
  const f = { ...base, ...(variant || {}) };
  // a stand-in keeps its family's proportions
  f.L = (t && F[fam] && length ? length - (f.over || 0) : base.L0);
  return f;
}
export const hasProfile = (type) => Object.prototype.hasOwnProperty.call(TYPES, type);
export const knownTypes = () => Object.keys(TYPES);
