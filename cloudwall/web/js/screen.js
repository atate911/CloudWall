// The screen readout: what a device's browser says of itself, to fit a layout to it (a phone, a car).
import { $, esc, isCar } from "./util.js";
import { compass, startCompass } from "./compass.js";

const rows = (el, pairs) => { el.innerHTML = pairs.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join(""); };
const yes = (b) => (b ? "yes" : "no");
const MPH = 2.23694;        // per m/s
const fix = (n, d = 0) => (n == null || Number.isNaN(n) ? "–" : Number(n).toFixed(d));

// env() is only read through CSS
function insets() {
  const probe = document.createElement("div");
  probe.style.cssText = "position:fixed;visibility:hidden;padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left)";
  document.body.append(probe);
  const s = getComputedStyle(probe), out = ["Top", "Right", "Bottom", "Left"].map((side) => parseFloat(s[`padding${side}`]) || 0);
  probe.remove();
  return out.join(" / ");
}

let fixAt = null, fixed = null, fixFailed = "";
function draw() {
  const vv = window.visualViewport;
  rows($("screen"), [
    ["Page size", `${innerWidth} × ${innerHeight}`],
    ["Visible", vv ? `${Math.round(vv.width)} × ${Math.round(vv.height)}` : "–"],
    ["Whole screen", `${screen.width} × ${screen.height}`],
    ["Pixel ratio", String(devicePixelRatio)],
    ["Turned", screen.orientation ? screen.orientation.type : matchMedia("(orientation: landscape)").matches ? "landscape" : "portrait"],
    ["Edges kept clear (px)", insets()],
  ]);
  rows($("browser"), [
    ["Identifies as", navigator.userAgent],
    ["A car's browser", yes(isCar())],
    ["Touch", navigator.maxTouchPoints > 1 ? `yes, ${navigator.maxTouchPoints} fingers at once` : yes(navigator.maxTouchPoints > 0)],
    ["Hover", yes(matchMedia("(hover: hover)").matches)],
    ["Dark mode asked", yes(matchMedia("(prefers-color-scheme: dark)").matches)],
    ["Less motion asked", yes(matchMedia("(prefers-reduced-motion: reduce)").matches)],
    ["Secure page (HTTPS)", yes(window.isSecureContext)],
  ]);
  const c = fixed && fixed.coords;
  rows($("where"), [
    ["Can ask", yes("geolocation" in navigator && window.isSecureContext)],
    ["Position", c ? `${c.latitude.toFixed(4)}, ${c.longitude.toFixed(4)}` : fixFailed || "not asked yet"],
    ["Within (m)", c ? fix(c.accuracy) : "–"],
    ["Speed (mph)", c && c.speed != null ? fix(c.speed * MPH) : "–"],
    ["Travelling toward (°)", c && c.heading != null && !Number.isNaN(c.heading) ? fix(c.heading) : "–"],
    ["Last fix", fixAt ? `${Math.round((Date.now() - fixAt) / 1000)} s ago` : "–"],
  ]);
  rows($("compass"), [
    ["Has one", yes(typeof DeviceOrientationEvent !== "undefined")],
    ["Facing (°)", compass.heading != null ? fix(compass.heading) : compass.failed || (compass.on ? "no reading yet" : "not asked yet")],
  ]);
}

let watching = null;
$("try-where").addEventListener("click", () => {
  if (!("geolocation" in navigator)) { fixFailed = "this browser has none"; return draw(); }
  if (watching != null) return;
  fixFailed = "asking…";
  watching = navigator.geolocation.watchPosition((p) => { fixed = p; fixAt = Date.now(); fixFailed = ""; draw(); },
    (e) => { fixFailed = e.code === e.PERMISSION_DENIED ? "refused" : "no fix"; draw(); },
    { enableHighAccuracy: true, maximumAge: 0, timeout: 20000 });
  draw();
});
$("try-compass").addEventListener("click", async () => { await startCompass(); draw(); });
$("copy").addEventListener("click", async () => {
  const text = [...document.querySelectorAll("section")].map((s) => `${s.querySelector("h2").textContent}\n` +
    [...s.querySelectorAll("dt")].map((dt) => `  ${dt.textContent}: ${dt.nextElementSibling.textContent}`).join("\n")).join("\n");
  try { await navigator.clipboard.writeText(text); $("copied").textContent = "Copied"; } catch (e) { $("copied").textContent = "This browser won't copy: send a screenshot"; }
});
addEventListener("resize", draw);
setInterval(draw, 1000);
draw();
