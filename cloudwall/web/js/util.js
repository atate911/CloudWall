export const $ = (id) => document.getElementById(id);
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const num = (n) => (n == null ? "–" : Math.round(n).toLocaleString("en-US"));
export const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
// t: s since the answer. Due overhead and more than 5 s off: worth a countdown, which tickCounts keeps going
export const comingOver = (a, t) => a.due && a.cpa_s - t > 5;
export const ohIn = (a, t) => `<b data-oh="${a.cpa_s}">${mmss(Math.max(0, a.cpa_s - t))}</b>`;
export const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const RAD = Math.PI / 180;
export const POINTS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];

export function phone() {
  const c = document.documentElement.classList;
  return c.contains("phone") ? (c.contains("land") ? "side" : "stack") : null;
}

// Every time shown is in the house's zone (state.airport.tz); unset or invalid: the browser's.
let zone;
export const setZone = (z) => { if (z && z !== zone) { try { new Intl.DateTimeFormat([], { timeZone: z }); zone = z; } catch { zone = undefined; } } };
// Formatters cached: toLocale*String with options builds a new one per call. own/defaults are
// toLocaleTimeString's and toLocaleDateString's, so results match theirs.
const fmts = new Map(), N = "numeric";
const TIME_F = ["hour", "minute", "second", "dayPeriod", "fractionalSecondDigits"], TIME_D = { hour: N, minute: N, second: N };
const DATE_F = ["weekday", "year", "month", "day"], DATE_D = { year: N, month: N, day: N };
function local(kind, t, opts, own, defaults) {
  const d = new Date(typeof t === "number" ? t * 1000 : t);
  if (isNaN(d)) return "Invalid Date";
  const key = kind + zone + JSON.stringify(opts);
  let f = fmts.get(key);
  if (!f) {
    const o = { ...opts, timeZone: zone };
    if (!own.some((k) => o[k] !== undefined) && o.dateStyle === undefined && o.timeStyle === undefined) Object.assign(o, defaults);
    fmts.set(key, (f = new Intl.DateTimeFormat([], o)));
  }
  return f.format(d);
}
export const timeOf = (t, opts = { hour: "numeric", minute: "2-digit" }) => local("t", t, opts, TIME_F, TIME_D);
export const dateOf = (t, opts = { weekday: "short", month: "short", day: "numeric" }) => local("d", t, opts, DATE_F, DATE_D);
export function minutesOf(d) {
  const key = "m" + zone;
  let f = fmts.get(key);
  if (!f) fmts.set(key, (f = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: zone })));
  const p = Object.fromEntries(f.formatToParts(d).map((x) => [x.type, x.value]));
  return +p.hour * 60 + +p.minute;
}
// what the answer's distances and times are measured from: the screen's own position (sent as at=), or home
export const fromYou = (state) => !!(state && state.observer && state.observer.from === "you");
export const viewpoint = (state) => (fromYou(state) ? { ...state.home, lat: state.observer.lat, lon: state.observer.lon } : state.home);
// "2 nm north of you", "overhead in 0:30"; from home, "of home", "over the house in 0:30"
export const fromWords = (state) => (fromYou(state) ? { of: "of you", over: "overhead", Over: "Overhead" }
  : { of: "of home", over: "over the house", Over: "Over the house" });
export const ident = (a) => a.ident || a.flight_no || (a.callsign || "").trim() || a.reg || a.hex.toUpperCase();
export const dataAge = (state) => (state && state._at ? Math.max(0, (Date.now() - state._at) / 1000) : 0);
export const COUNT_STOP_S = 20;
export const since = (state) => Math.min(COUNT_STOP_S, dataAge(state));
export function runwayList(runways) {
  const r = String(runways || "").split(/\s*\/\s*/).filter(Boolean);
  return r.length > 1 ? `${r.slice(0, -1).join(", ")} and ${r[r.length - 1]}` : r.join("");
}
export const degF = (c) => (c == null ? "–" : `${Math.round((c * 9) / 5 + 32)}°F`);
export const altText = (a) => (a.on_ground ? "GND" : a.alt == null ? "–" : num(a.alt));

export function projected(a, dt) {
  const d = ((a.gs || 0) * dt) / 3600, t = (a.track || 0) * RAD;
  return { lat: a.lat + (d * Math.cos(t)) / 60, lon: a.lon + (d * Math.sin(t)) / (60 * Math.cos(a.lat * RAD)) };
}
// nm east (x) and north (y); east or west the shorter way, across the date line too
export function offset(home, p) {
  return { x: (((p.lon - home.lon + 540) % 360) - 180) * 60 * Math.cos(home.lat * RAD), y: (p.lat - home.lat) * 60 };
}
// alt ft; az, el degrees; dist nm
export function azEl(home, p, alt) {
  const o = offset(home, p), dist = Math.hypot(o.x, o.y);
  return {
    az: (Math.atan2(o.x, o.y) / RAD + 360) % 360, dist,
    el: Math.atan2((alt || 0) - (home.elevation_ft || 0), Math.max(dist, 0.01) * 6076.12) / RAD,
  };
}
// degrees; low-precision almanac formula
export function sunPosition(date, lat, lon) {
  const d = date / 86400000 + 2440587.5 - 2451545;
  const g = (357.529 + 0.98560028 * d) * RAD, q = 280.459 + 0.98564736 * d;
  const L = (q + 1.915 * Math.sin(g) + 0.02 * Math.sin(2 * g)) * RAD, e = (23.439 - 0.00000036 * d) * RAD;
  const ra = Math.atan2(Math.cos(e) * Math.sin(L), Math.cos(L)), dec = Math.asin(Math.sin(e) * Math.sin(L));
  const gmst = (18.697374558 + 24.06570982441908 * d) % 24;
  const ha = (gmst * 15 + lon) * RAD - ra, phi = lat * RAD;
  const el = Math.asin(Math.sin(phi) * Math.sin(dec) + Math.cos(phi) * Math.cos(dec) * Math.cos(ha));
  const az = Math.atan2(-Math.sin(ha), Math.tan(dec) * Math.cos(phi) - Math.sin(phi) * Math.cos(ha));
  return { el: el / RAD, az: (az / RAD + 360) % 360 };
}

export function store(key, value) {
  try {
    if (value === undefined) return localStorage.getItem("cloudwall." + key);
    localStorage.setItem("cloudwall." + key, value);
  } catch (e) { /* private mode */ }
  return value;
}

const PAGE = typeof location === "undefined" ? { search: "", pathname: "" } : location;   // Node tests
const PARAMS = new URLSearchParams(PAGE.search);
const KIOSK_PAGE = /\/kiosk\/?$/.test(PAGE.pathname) || PARAMS.get("mode") === "kiosk";
export const placeChoice = PARAMS.get("place") || (KIOSK_PAGE ? "" : store("place") || "");
export const placeGiven = PARAMS.has("place");
// some Teslas name themselves ("Tesla/<software version>"); others say only that they are plain Chromium
// on Linux, known then by their screen's 16 touch points (a PC's touchscreen commonly has 10)
const TESLA_TOUCHES = 16;
export function isTesla(nav) {
  if (/\bTesla\/\S+/.test(nav.userAgent)) return true;
  // browsers add a made-up brand, such as "Not(A:Brand"
  const brands = (nav.userAgentData?.brands || []).map((b) => b.brand).filter((b) => !/^\W*Not\b.*Brand$/.test(b.replace(/_/g, " ")));
  return /X11; Linux/.test(nav.userAgent) && nav.maxTouchPoints === TESLA_TOUCHES && brands.length === 1 && brands[0] === "Chromium";
}
// ?mode=car tries the car's layout anywhere
export const isCar = () => PARAMS.get("mode") === "car" || isTesla(navigator);
// chosen in the menu, not followed; one stored before the menu said how is taken as chosen
export const placeByHand = () => store("placeBy") === "hand" || (store("placeBy") == null && !!store("place"));
// else a server that accepts and then says nothing holds every poll open
const API_WAIT_MS = 15000;
// the place answering a car, when it isn't the one chosen (state.following, or another that watches where it is)
let serving = "";
export const servedBy = (id) => { serving = id; };
export function api(path, opts) {
  const place = (!path.startsWith("api/state") && serving) || placeChoice;
  const q = place ? `place=${encodeURIComponent(place)}` : KIOSK_PAGE ? "kiosk=1" : "";
  const wait = !opts?.signal && typeof AbortSignal !== "undefined" && AbortSignal.timeout ? { signal: AbortSignal.timeout(API_WAIT_MS) } : null;
  return fetch(q ? `${path}${path.includes("?") ? "&" : "?"}${q}` : path, wait ? { ...opts, ...wait } : opts);
}

// lists redraw every few s: don't re-ask for (and flash) a missing logo
const noLogo = new Map(), NO_LOGO_MS = 10 * 60 * 1000;
export const logoFailed = (code) => { noLogo.set(String(code), Date.now()); };
export const hasLogo = (code) => !!code && !(Date.now() - (noLogo.get(String(code)) || -Infinity) < NO_LOGO_MS);

const KEEP_UPPER = new Set(["LLC", "LLP", "LP", "USA", "US", "FAA", "II", "III", "IV", "PDX", "CO.", "DBA"]);
export function tidyName(name) {
  if (!name || name !== name.toUpperCase() || !/[A-Z]{3}/.test(name)) return name;
  return name.toLowerCase().replace(/[a-z0-9.&'-]+/g, (w) =>
    KEEP_UPPER.has(w.toUpperCase()) ? w.toUpperCase()
      : (w[0].toUpperCase() + w.slice(1)).replace(/^(O'|Mc)([a-z])/, (m, p, c) => p + c.toUpperCase()));
}

export function seatWords(s) {
  if (!s) return null;
  if (s.basis === "cargo") return "Cargo, no passengers";
  const n = s.lo === s.hi ? num(s.n) : s.basis === "airline" ? `${num(s.lo)}–${num(s.hi)}` : `about ${num(s.n)}`;
  return `${n} seat${s.n === 1 ? "" : "s"}`;
}

// SVG path of the logo's corner brackets, half-width h
export function brackets(h) {
  const f = (v) => +v.toPrecision(4), a = h * 0.49, n = f(-h), p = f(h), na = f(-h + a), pa = f(h - a);
  return `M${n},${na}V${n}H${na}M${pa},${n}H${p}V${na}M${p},${pa}V${p}H${pa}M${na},${p}H${n}V${pa}`;
}
