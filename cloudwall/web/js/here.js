// rough: only fixes too coarse to measure from have come; heading: degrees true it is travelling, while moving
export const here = { on: false, pos: null, failed: "", since: 0, rough: false, heading: null, headingAt: 0 };
let watch = null, precise = false, moved = () => {}, fixAt = 0;

// m: GPS wanders, and each move redraws the map
const STILL_M = 50;
// m: coarser is a guess from the mobile network; the GPS is asked then
const COARSE_M = 2000;
// s: a watch can go quiet even while the page stays visible
const STALE_S = 120;
// m/s (about 9 mph): slower, the GPS's heading wanders
const MOVING_MS = 4;
// s: a heading this old is no longer the way it's going
const HEADING_S = 15;
const apartM = (a, b) => Math.hypot((b.lat - a.lat) * 111195, (b.lon - a.lon) * 111195 * Math.cos(a.lat * Math.PI / 180));

// the quick, low-power fix first (Wi-Fi: tens of metres); only while the page is in view
function look(resolve) {
  let first = !!resolve;
  const done = (ok) => { if (first) { first = false; resolve(ok); } };
  watch = navigator.geolocation.watchPosition((p) => {
    if (p.timestamp < fixAt || Date.now() - p.timestamp >= STALE_S * 1000) return;
    const at = { lat: p.coords.latitude, lon: p.coords.longitude };
    if (p.coords.accuracy > COARSE_M) {
      here.rough = true;
      if (!precise) { precise = true; navigator.geolocation.clearWatch(watch); look(); }
      return done(true);
    }
    const c = p.coords;
    fixAt = p.timestamp;
    here.failed = "";
    here.rough = false;
    if (c.speed != null && c.speed >= MOVING_MS && c.heading != null && Number.isFinite(c.heading)) { here.heading = c.heading; here.headingAt = fixAt; }
    else if (c.speed != null && c.speed < MOVING_MS) here.heading = null;
    if (!here.pos || apartM(here.pos, at) > STILL_M) { here.pos = at; moved(); }
    done(true);
  }, (err) => {
    if (err.code !== err.PERMISSION_DENIED && !first) return;      // signal lost a while: keep the last place
    here.failed = err.code === err.PERMISSION_DENIED ? "Location access was refused: allow it for this page in the browser's settings"
      : "Couldn't find where this device is";
    stopHere();
    moved();
    done(false);
  }, { enableHighAccuracy: precise, timeout: 20000, maximumAge: 60000 });
}

// Checked before each state request. A stationary watch may need restarting to get a fresh fix.
export function expireHere() {
  if (!here.pos || Date.now() - fixAt < STALE_S * 1000) return;
  here.pos = here.heading = null;
  here.failed = "No recent location. Distances are from home.";
  if (watch != null) { navigator.geolocation.clearWatch(watch); look(); }
}

// the way this device is travelling, or null while it's still (or it hasn't said)
export const travelling = () => (here.on && here.heading != null && Date.now() - here.headingAt < HEADING_S * 1000 ? here.heading : null);

// precise: the GPS from the start, not the quick fix first
export function startHere(onMove, { precise: gps = false } = {}) {
  here.failed = "";
  if (!window.isSecureContext) { here.failed = "Using your location needs CloudWall opened over HTTPS (the private link)"; return Promise.resolve(false); }
  if (!("geolocation" in navigator)) { here.failed = "This browser can't tell where it is"; return Promise.resolve(false); }
  stopHere();
  precise = gps;
  here.on = true;
  here.since = Date.now();
  here.rough = false;
  moved = onMove;
  return new Promise((resolve) => look(resolve));
}

export function stopHere() {
  if (watch != null) navigator.geolocation.clearWatch(watch);
  watch = null;
  precise = false;
  fixAt = 0;
  here.on = false;
  here.pos = null;
  here.heading = null;
}

document.addEventListener("visibilitychange", () => {
  if (!here.on) return;
  if (document.hidden) {
    if (watch != null) { navigator.geolocation.clearWatch(watch); watch = null; }
    return;
  }
  expireHere();
  if (watch == null) look();
});
