// rough: only fixes too coarse to measure from have come
export const here = { on: false, pos: null, failed: "", since: 0, rough: false };
let watch = null, precise = false, moved = () => {}, hiddenAt = 0;

// m: GPS wanders, and each move redraws the map
const STILL_M = 50;
// m: coarser is a guess from the mobile network; the GPS is asked then
const COARSE_M = 2000;
// s: hidden longer, the device may have moved: its last position isn't used again
const STALE_S = 120;
const apartM = (a, b) => Math.hypot((b.lat - a.lat) * 111195, (b.lon - a.lon) * 111195 * Math.cos(a.lat * Math.PI / 180));

// the quick, low-power fix first (Wi-Fi: tens of metres); only while the page is in view
function look(resolve) {
  let first = !!resolve;
  const done = (ok) => { if (first) { first = false; resolve(ok); } };
  watch = navigator.geolocation.watchPosition((p) => {
    const at = { lat: p.coords.latitude, lon: p.coords.longitude };
    if (p.coords.accuracy > COARSE_M) {
      here.rough = true;
      if (!precise) { precise = true; navigator.geolocation.clearWatch(watch); look(); }
      return done(true);
    }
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

export function startHere(onMove) {
  here.failed = "";
  if (!window.isSecureContext) { here.failed = "Using your location needs CloudWall opened over HTTPS (the private link)"; return Promise.resolve(false); }
  if (!("geolocation" in navigator)) { here.failed = "This browser can't tell where it is"; return Promise.resolve(false); }
  stopHere();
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
  here.on = false;
  here.pos = null;
}

document.addEventListener("visibilitychange", () => {
  if (!here.on) return;
  if (document.hidden) {
    hiddenAt = Date.now();
    if (watch != null) { navigator.geolocation.clearWatch(watch); watch = null; }
    return;
  }
  if (Date.now() - hiddenAt > STALE_S * 1000) { here.pos = null; here.since = Date.now(); }
  if (watch == null) look();
});
