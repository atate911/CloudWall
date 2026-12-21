// rough: only fixes too coarse to measure from have come; heading: degrees true it is travelling, while moving
export const here = { on: false, pos: null, failed: "", since: 0, rough: false, heading: null, headingAt: 0 };
// fixAt: when the last new precise reading arrived (this clock, not the reading's own stamp); stamp: its stamp
// car: a car's own GPS, which knows its heading at any speed and says nothing while it stands; still: it last said it stood
let car = false, still = false;
let watch = null, precise = false, moved = () => {}, fixAt = 0, stamp = null, lookedAt = 0;

// m: GPS wanders, and each move redraws the map
const STILL_M = 50;
// m: coarser is a guess from the mobile network; the GPS is asked then
const COARSE_M = 2000;
// s: a watch can go quiet, the device still or not: asked again after this, its position dropped after twice this
const QUIET_S = 60;
// m/s (about 9 mph): slower, the GPS's heading wanders
const MOVING_MS = 4;
// m/s: a car slower than this is standing
const STILL_MS = 1;
// s: a heading this old is no longer the way it's going
const HEADING_S = 15;
const apartM = (a, b) => Math.hypot((b.lat - a.lat) * 111195, (b.lon - a.lon) * 111195 * Math.cos(a.lat * Math.PI / 180));

// the quick, low-power fix first (Wi-Fi: tens of metres); only while the page is in view
function look(resolve) {
  let first = !!resolve;
  lookedAt = Date.now();
  const done = (ok) => { if (first) { first = false; resolve(ok); } };
  watch = navigator.geolocation.watchPosition((p) => {
    const at = { lat: p.coords.latitude, lon: p.coords.longitude };
    if (p.coords.accuracy > COARSE_M) {
      here.rough = true;
      if (!precise) { precise = true; navigator.geolocation.clearWatch(watch); look(); }
      return done(true);
    }
    const c = p.coords;
    if (p.timestamp !== stamp) { stamp = p.timestamp; fixAt = Date.now(); }        // the same reading handed back isn't news
    here.rough = false;
    still = car && !(c.speed >= STILL_MS);
    if ((car || (c.speed != null && c.speed >= MOVING_MS)) && c.heading != null && Number.isFinite(c.heading)) {
      here.heading = c.heading;
      here.headingAt = Math.min(p.timestamp, Date.now());     // a reading the browser kept may be from before a turn
    }
    else if (!car && c.speed != null && c.speed < MOVING_MS) here.heading = null;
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

// before each state request and on coming back to the page: a quiet watch is asked again, then let go of
export function freshenHere() {
  if (!here.on || !fixAt) return;
  const now = Date.now(), quiet = now - fixAt;
  if (here.pos && !still && quiet >= 2 * QUIET_S * 1000) { here.pos = here.heading = null; here.since = now; }
  if (watch != null && quiet >= QUIET_S * 1000 && now - lookedAt >= QUIET_S * 1000) { navigator.geolocation.clearWatch(watch); look(); }
}

// the way this device is travelling (a car standing: the way it points), or null while it's still (or it hasn't said)
export const travelling = () => (here.on && here.heading != null && (still || Date.now() - here.headingAt < HEADING_S * 1000) ? here.heading : null);

// precise: the GPS from the start, not the quick fix first; ofCar: see car above
export function startHere(onMove, { precise: gps = false, ofCar = false } = {}) {
  here.failed = "";
  if (!window.isSecureContext) { here.failed = "Using your location needs CloudWall opened over HTTPS (the private link)"; return Promise.resolve(false); }
  if (!("geolocation" in navigator)) { here.failed = "This browser can't tell where it is"; return Promise.resolve(false); }
  stopHere();
  precise = gps;
  car = ofCar;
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
  stamp = null;
  still = false;
  here.on = false;
  here.pos = null;
  here.heading = null;
}

document.addEventListener("visibilitychange", () => {
  if (!here.on) return;
  if (document.hidden) {
    still = false;            // it may be driven while the page isn't watching
    if (watch != null) { navigator.geolocation.clearWatch(watch); watch = null; }
    return;
  }
  freshenHere();
  if (watch == null) look();
});
