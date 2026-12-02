// Where this device is, so the radar, map and sky can centre on someone carrying a phone about.
// HTTPS only: browsers keep a plain-HTTP page from knowing where it is.

export const here = { on: false, pos: null, failed: "" };
let watch = null;

// A fix this close to the last is the same place: GPS wanders, and each move draws the map again.
const STILL_M = 50;
const apartM = (a, b) => Math.hypot((b.lat - a.lat) * 111195, (b.lon - a.lon) * 111195 * Math.cos(a.lat * Math.PI / 180));

// Resolves false, with the reason in here.failed. onMove is called with each new position.
export function startHere(onMove) {
  here.failed = "";
  if (!window.isSecureContext) { here.failed = "Centring on you needs CloudWall opened over HTTPS (the private link)"; return Promise.resolve(false); }
  if (!("geolocation" in navigator)) { here.failed = "This browser can't tell where it is"; return Promise.resolve(false); }
  stopHere();
  here.on = true;
  return new Promise((resolve) => {
    let first = true;
    watch = navigator.geolocation.watchPosition((p) => {
      const at = { lat: p.coords.latitude, lon: p.coords.longitude };
      if (p.coords.accuracy > 2000) { if (first) { first = false; resolve(true); } return; }      // a guess from the network: wait for better
      if (!here.pos || apartM(here.pos, at) > STILL_M) { here.pos = at; onMove(); }
      if (first) { first = false; resolve(true); }
    }, (err) => {
      if (err.code !== err.PERMISSION_DENIED && !first) return;      // lost the signal for a while: keep the last place
      here.failed = err.code === err.PERMISSION_DENIED ? "Location access was refused: allow it for this page in the browser's settings"
        : "Couldn't find where this device is";
      stopHere();
      onMove();
      if (first) { first = false; resolve(false); }
    }, { enableHighAccuracy: true, timeout: 20000, maximumAge: 30000 });
  });
}

export function stopHere() {
  if (watch != null) navigator.geolocation.clearWatch(watch);
  watch = null;
  here.on = false;
  here.pos = null;
}
