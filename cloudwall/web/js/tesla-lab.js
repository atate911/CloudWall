// An experiment, to be removed: what a Tesla's browser offers. Reports never include a position.
import { $, esc, isCar, store } from "./util.js";

const run = Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
const report = { run, started: new Date().toISOString(), facts: {}, tried: {}, drive: [], events: [] };
const nav = navigator, MPH = 2.23694;        // per m/s
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const media = (q) => matchMedia(q).matches;
const say = (text) => { $("said").textContent = text; };
const event = (what) => { report.events.push({ at: new Date().toISOString(), what }); if (report.events.length > 200) report.events.shift(); };

const shown = (v) => (v === true ? "yes" : v === false ? "no" : v == null || v === "" ? "not said" : String(v));
const rows = (el, facts) => { el.innerHTML = Object.entries(facts).map(([k, v]) =>
  `<dt>${esc(k)}</dt><dd class="${v === true ? "yes" : v === false ? "no" : ""}">${esc(shown(v))}</dd>`).join(""); };
function facts(name, add) {
  const all = Object.assign(report.facts[name] ||= {}, add);
  let el = document.querySelector(`dl[data-facts="${name}"]`);
  if (!el) {
    const s = document.createElement("section");
    s.innerHTML = `<h2>${esc(name)}</h2><dl data-facts="${esc(name)}"></dl>`;
    $("cols").append(s);
    el = s.lastElementChild;
  }
  rows(el, all);
}
// one probe failing must not lose the rest
async function probe(name, get) {
  try { facts(name, await get()); } catch (e) { facts(name, { "Probe failed": `${e.name}: ${e.message}` }); }
}

function gpu(kind) {
  const gl = document.createElement("canvas").getContext(kind);
  if (!gl) return null;
  const info = gl.getExtension("WEBGL_debug_renderer_info");
  return String(gl.getParameter(info ? info.UNMASKED_RENDERER_WEBGL : gl.RENDERER));
}
async function identity() {
  const ua = nav.userAgent, hints = nav.userAgentData?.getHighEntropyValues
    ? await nav.userAgentData.getHighEntropyValues(["architecture", "model", "platform", "platformVersion", "fullVersionList"]).catch(() => null) : null;
  return { "Recognised as a car": isCar(), "Tesla software": (/\bTesla\/(\S+)/.exec(ua) || [])[1], Chrome: (/Chrom(?:e|ium)\/([\d.]+)/.exec(ua) || [])[1],
    "Identifies as": ua, "Client hints": hints && JSON.stringify(hints), "Processor cores": nav.hardwareConcurrency,
    "Memory, at least (GB)": nav.deviceMemory, Graphics: gpu("webgl"), Languages: (nav.languages || []).join(", "),
    "Time zone": Intl.DateTimeFormat().resolvedOptions().timeZone, "Installed as an app": media("(display-mode: standalone)") };
}
// anything a car's browser adds for its own pages would show as a global
function extras() {
  const word = /[Tt]esla|[Vv]ehicle|^car([A-Z_]|$)|[a-z_]Car([A-Z_]|$)|[Aa]utopilot|QtCar|QWebChannel|^qt$/;
  const named = [...new Set([...Object.getOwnPropertyNames(window), ...Object.getOwnPropertyNames(Object.getPrototypeOf(nav))])].filter((n) => word.test(n));
  const frame = document.createElement("iframe");
  frame.hidden = true;
  document.body.append(frame);
  const plain = new Set(Object.getOwnPropertyNames(frame.contentWindow));
  const added = Object.getOwnPropertyNames(window).filter((n) => !plain.has(n) && !/^\d+$/.test(n));
  frame.remove();
  return { "Car-like names": named.join(", ") || "none", "Added to this page": added.join(", ") || "none" };
}
const screenFacts = () => ({ "Page size": `${innerWidth} × ${innerHeight}`, "Whole screen": `${screen.width} × ${screen.height}`,
  "Pixel ratio": devicePixelRatio, Turned: screen.orientation?.type, "Dark mode asked": media("(prefers-color-scheme: dark)"),
  "Less motion asked": media("(prefers-reduced-motion: reduce)"), "Wide colour": media("(color-gamut: p3)"),
  "High dynamic range": media("(dynamic-range: high)"), Hover: media("(hover: hover)"), "Touch points": nav.maxTouchPoints,
  "Fullscreen allowed": !!document.fullscreenEnabled });

function frames(ms) {
  return new Promise((resolve) => {
    let n = 0, first = null, over = false;
    const end = (last) => { if (!over) { over = true; resolve(n > 1 ? Math.round((n - 1) * 1000 / (last - first)) : 0); } };
    const step = (t) => { first ??= t; n += 1; if (t - first >= ms) end(t); else if (!over) requestAnimationFrame(step); };
    requestAnimationFrame(step);
    setTimeout(() => { over = true; resolve(0); }, ms * 4);          // hidden: no frames come
  });
}
async function latency() {
  const from = performance.now();
  try {
    const r = await fetch("api/health", { cache: "no-store", signal: AbortSignal.timeout(8000) });
    await r.arrayBuffer();
    return r.ok ? Math.round(performance.now() - from) : null;
  } catch (e) { return null; }
}
async function speedFacts() {
  let sum = 0;
  const from = performance.now();
  for (let i = 1; i < 3e6; i++) sum += Math.sqrt(i) % 3;
  const took = performance.now() - from, trips = [];
  for (let i = 0; i < 5; i++) trips.push(await latency());
  const ok = trips.filter((t) => t != null).sort((a, b) => a - b), c = nav.connection;
  return { "Frames a second": await frames(1500), "3 million square roots (ms)": sum && Math.round(took), "Server answers in (ms)": ok.length ? ok[ok.length >> 1] : "no answer",
    Connection: c ? [c.type, c.effectiveType, c.downlink && `${c.downlink} Mbit/s`, c.rtt && `${c.rtt} ms`].filter(Boolean).join(", ") : null };
}

async function abilities() {
  const has = (o, k) => k in o, devices = await nav.mediaDevices?.enumerateDevices?.().catch(() => []) || [];
  const kinds = (k) => devices.filter((d) => d.kind === k).length;
  const adapter = await nav.gpu?.requestAdapter?.().catch(() => null);
  return { "Secure page (HTTPS)": window.isSecureContext, Location: has(nav, "geolocation"), "Motion sensors": has(window, "DeviceMotionEvent"),
    "Compass events": has(window, "DeviceOrientationEvent"), "Light sensor": has(window, "AmbientLightSensor"), Microphones: kinds("audioinput"), Cameras: kinds("videoinput"),
    "Game controllers": has(nav, "getGamepads"), Bluetooth: has(nav, "bluetooth"), USB: has(nav, "usb"), Serial: has(nav, "serial"), NFC: has(window, "NDEFReader"),
    Battery: has(nav, "getBattery"), "Keep the screen on": has(nav, "wakeLock"), Vibration: has(nav, "vibrate"), Notifications: has(window, "Notification"),
    "Push messages": has(window, "PushManager"), "Works offline (service worker)": has(nav, "serviceWorker"), "Media controls": has(nav, "mediaSession"),
    "Speaks aloud": has(window, "speechSynthesis"), "Listens to speech": has(window, "SpeechRecognition") || has(window, "webkitSpeechRecognition"),
    "WebGL 2": !!gpu("webgl2"), WebGPU: !!adapter, WebAssembly: has(window, "WebAssembly"), WebRTC: has(window, "RTCPeerConnection"), WebSocket: has(window, "WebSocket"),
    "Video decoding": has(window, "VideoDecoder"), "Picture in picture": !!document.pictureInPictureEnabled, Share: has(nav, "share"), Clipboard: has(nav, "clipboard") };
}
function playable() {
  const v = document.createElement("video"), can = (t) => v.canPlayType(t) || "no";
  return { "H.264": can('video/mp4; codecs="avc1.42E01E"'), HEVC: can('video/mp4; codecs="hvc1.1.6.L93.B0"'), VP9: can('video/webm; codecs="vp9"'),
    AV1: can('video/mp4; codecs="av01.0.05M.08"'), AAC: can('audio/mp4; codecs="mp4a.40.2"'), Opus: can('audio/webm; codecs="opus"'), MP3: can("audio/mpeg") };
}
async function storage() {
  const first = store("lab.first") || new Date().toISOString(), visits = Number(store("lab.visits") || 0) + 1;
  store("lab.first", first);
  store("lab.visits", String(visits));
  const e = await nav.storage?.estimate?.(), kept = await nav.storage?.persisted?.();
  return { "Remembers between visits": store("lab.visits") === String(visits), "Visits remembered": visits, "Since": first,
    "Room (MB)": e && Math.round(e.quota / 1e6), "Promised to be kept": kept };
}
async function permissions() {
  const out = {};
  for (const name of ["geolocation", "microphone", "camera", "notifications", "accelerometer", "gyroscope", "magnetometer", "persistent-storage", "screen-wake-lock"]) {
    out[name] = await nav.permissions.query({ name }).then((p) => p.state, () => "not known here");
  }
  return out;
}
async function sentHeaders() {
  const r = await fetch("api/tesla-lab", { cache: "no-store" });
  const { headers } = await r.json();
  return { ...headers.shown, "Other headers, named only": headers.others.join(", ") };
}

const gps = { fixes: 0, first: 0, last: 0, coords: null, watch: null };
function watchLocation() {
  if (gps.watch != null) return "already on";
  if (!nav.geolocation) return "this browser has none";
  gps.watch = nav.geolocation.watchPosition((p) => {
    gps.fixes += 1;
    gps.first ||= Date.now();
    gps.last = Date.now();
    gps.coords = p.coords;
    drawLocation();
  }, (e) => { event(`location: ${e.message || `error ${e.code}`}`); facts("Location", { Trouble: ["", "refused", "no fix", "timed out"][e.code] || e.message }); },
  { enableHighAccuracy: true, maximumAge: 0, timeout: 20000 });
  return "asked: see Location";
}
// an old fix says nothing of now
const FRESH_S = 15;
const fresh = () => (Date.now() - gps.last < FRESH_S * 1000 ? gps.coords : null);
const speedMph = () => (fresh()?.speed == null ? null : Math.round(gps.coords.speed * MPH));
const heading = () => (Number.isFinite(fresh()?.heading) ? Math.round(gps.coords.heading) : null);
function drawLocation() {
  const c = gps.coords;
  facts("Location", { Fixes: gps.fixes, "Seconds between fixes": gps.fixes > 1 ? ((gps.last - gps.first) / 1000 / (gps.fixes - 1)).toFixed(1) : null,
    "Within (m)": Math.round(c.accuracy), "Speed (mph)": speedMph(), "Travelling toward (°)": heading(),
    "Gives altitude": c.altitude != null, "Altitude within (m)": c.altitudeAccuracy && Math.round(c.altitudeAccuracy) });
}

let audio = null;
async function chime() {
  audio ||= new window.AudioContext();
  await audio.resume();
  const o = audio.createOscillator(), g = audio.createGain(), t = audio.currentTime;
  o.frequency.setValueAtTime(660, t);
  o.frequency.setValueAtTime(880, t + 0.2);
  g.gain.setValueAtTime(0.2, t);
  g.gain.exponentialRampToValueAtTime(0.001, t + 0.9);
  o.connect(g).connect(audio.destination);
  o.start(t);
  o.stop(t + 1);
  await wait(300);
  return `${audio.state}, ${audio.sampleRate} Hz, ${audio.destination.maxChannelCount} channels: did you hear it?`;
}
async function speak() {
  const synth = window.speechSynthesis;
  if (!synth) return "this browser has no speech";
  if (!synth.getVoices().length) await wait(800);
  const voices = synth.getVoices(), u = new window.SpeechSynthesisUtterance("Look left. Alaska Airlines, about ten degrees up.");
  const end = new Promise((r) => { u.onend = () => r("spoken"); u.onerror = (e) => r(`failed: ${e.error}`); });
  synth.speak(u);
  return `${voices.length} voices, ${await Promise.race([end, wait(8000).then(() => "never finished")])}`;
}
// opened only to see whether it is allowed, and closed at once: nothing is recorded
async function capture(want) {
  const s = await nav.mediaDevices.getUserMedia(want), track = s.getTracks()[0], set = track.getSettings();
  const got = `allowed: ${track.label || "unnamed"}${set.width ? `, ${set.width} × ${set.height}` : ""}`;
  s.getTracks().forEach((t) => t.stop());
  return got;
}
async function motion() {
  const ask = window.DeviceMotionEvent?.requestPermission;
  if (ask) await ask.call(window.DeviceMotionEvent);
  let n = 0, real = 0, peak = 0;
  const on = (e) => { const a = e.accelerationIncludingGravity; n += 1; if (a?.x != null) { real += 1; peak = Math.max(peak, Math.hypot(a.x, a.y, a.z)); } };
  addEventListener("devicemotion", on);
  await wait(3000);
  removeEventListener("devicemotion", on);
  return real ? `${Math.round(real / 3)} readings a second, up to ${peak.toFixed(1)} m/s²` : n ? "events come, but empty" : "nothing in 3 s";
}
async function light() {
  if (!window.AmbientLightSensor) return "this browser has none";
  const s = new window.AmbientLightSensor();
  return Promise.race([new Promise((r) => { s.onreading = () => { r(`${s.illuminance} lux`); s.stop(); }; s.onerror = (e) => r(`failed: ${e.error.message}`); s.start(); }),
    wait(3000).then(() => "nothing in 3 s")]);
}
async function battery() {
  if (!nav.getBattery) return "this browser doesn't say";
  const b = await nav.getBattery();
  return `${Math.round(b.level * 100)}%, ${b.charging ? "charging" : "not charging"} (probably the screen's own idea, not the car's)`;
}
let lock = null;
async function awake() {
  lock = await nav.wakeLock.request("screen");
  lock.addEventListener("release", () => event("the screen lock was let go"));
  return "held: the screen should stay on";
}
async function fullscreen() {
  const before = `${innerWidth} × ${innerHeight}`;
  await document.documentElement.requestFullscreen();
  await wait(1000);
  const during = `${innerWidth} × ${innerHeight}`;
  await document.exitFullscreen().catch(() => {});
  return `${before} became ${during}`;
}
let playing = null;
async function video() {
  const v = $("video"), c = document.createElement("canvas"), g = c.getContext("2d");
  if (!playing) {
    c.width = 320; c.height = 180;
    let n = 0;
    playing = setInterval(() => { g.fillStyle = `hsl(${n += 5} 60% 45%)`; g.fillRect(0, 0, 320, 180); g.fillStyle = "#fff"; g.font = "40px sans-serif"; g.fillText(String(n), 110, 105); }, 100);
    v.srcObject = c.captureStream(10);
    v.addEventListener("pause", () => event("the video was paused"));
    v.addEventListener("playing", () => event("the video is playing"));
  }
  v.hidden = false;
  await v.play();
  return "playing below: the drive log notes whether it goes on while moving";
}
async function controllers() {
  await wait(3000);
  const pads = [...(nav.getGamepads?.() || [])].filter(Boolean);
  return pads.length ? pads.map((p) => `${p.id} (${p.buttons.length} buttons)`).join("; ") : "none seen: press one of its buttons, then try again";
}
const notify = async () => { const got = await window.Notification.requestPermission(); if (got === "granted") new window.Notification("CloudWall", { body: "A test from the Tesla lab" }); return got; };

const TRIES = { Location: watchLocation, Chime: chime, Speech: speak, Motion: motion, Light: light, Battery: battery, "Screen on": awake, Fullscreen: fullscreen,
  Video: video, Microphone: () => capture({ audio: true }), Camera: () => capture({ video: true }), Notification: notify, "Game controller": controllers };
for (const [name, go] of Object.entries(TRIES)) {
  const b = document.createElement("button");
  b.textContent = name;
  b.addEventListener("click", async () => {
    report.tried[name] = "trying…";
    rows($("tried"), report.tried);
    try { report.tried[name] = await go(); } catch (e) { report.tried[name] = `${e.name}: ${e.message}`; }
    rows($("tried"), report.tried);
  });
  $("tries").append(b);
}

const down = new Set();
let most = 0;
$("pad").addEventListener("pointerdown", (e) => {
  down.add(e.pointerId);
  most = Math.max(most, down.size);
  report.facts.Touch = { "Most fingers at once": most, Kind: e.pointerType, "Says how hard": e.pressure > 0 && e.pressure !== 0.5 };
  rows($("touch"), report.facts.Touch);
});
for (const lift of ["pointerup", "pointercancel"]) addEventListener(lift, (e) => down.delete(e.pointerId));

async function send(quiet) {
  try {
    const r = await fetch("api/tesla-lab", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(report), signal: AbortSignal.timeout(15000) });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `the server answered ${r.status}`);
    if (!quiet) say("Sent. Open this page on a computer to read it.");
    return true;
  } catch (e) {
    say(`Not sent: ${e.message}. It is still on this page.`);
    return false;
  }
}
$("send").addEventListener("click", () => send());

const SAMPLE_S = 5, SEND_EVERY = 12, MOST = 1440;       // two hours
let driving = null, sampledAt = 0;
async function sample() {
  const now = Date.now(), late = sampledAt ? Math.round((now - sampledAt) / 1000 - SAMPLE_S) : 0;
  sampledAt = now;
  const v = $("video"), row = { t: Math.round(now / 1000), late, seen: !document.hidden, mph: speedMph(), heading: heading(),
    within: gps.coords ? Math.round(gps.coords.accuracy) : null, fixAge: gps.last ? Math.round((now - gps.last) / 1000) : null,
    dark: media("(prefers-color-scheme: dark)"), size: `${innerWidth}x${innerHeight}`, online: nav.onLine, video: playing ? !v.paused : null };
  [row.fps, row.ms] = await Promise.all([frames(500), latency()]);
  report.drive.push(row);
  if (report.drive.length > MOST) report.drive.shift();
  const speeds = report.drive.map((r) => r.mph).filter((s) => s != null), ms = report.drive.map((r) => r.ms);
  facts("Drive log", { Samples: report.drive.length, "Fastest (mph)": speeds.length ? Math.max(...speeds) : null,
    "Longest pause of the page (s)": Math.max(...report.drive.map((r) => r.late)), "Times the server didn't answer": ms.filter((m) => m == null).length,
    "Frames a second, lowest": Math.min(...report.drive.map((r) => r.fps)) });
  if (report.drive.length % SEND_EVERY === 0) send(true).then((ok) => { if (ok) say(`Logging, last sent ${new Date().toLocaleTimeString()}`); });
}
$("drive").addEventListener("click", () => {
  if (driving) {
    clearInterval(driving);
    driving = null;
    lock?.release();
    lock = null;
    $("drive").textContent = "Start drive log";
    event("drive log stopped");
    send();
    return;
  }
  sampledAt = 0;
  watchLocation();
  if (nav.wakeLock && !lock) awake().catch((e) => event(`screen lock: ${e.message}`));
  driving = setInterval(sample, SAMPLE_S * 1000);
  sample();
  $("drive").textContent = "Stop drive log";
  event("drive log started");
  say("Logging. It sends itself every minute.");
});

for (const [target, name] of [[document, "visibilitychange"], [window, "pagehide"], [window, "pageshow"], [window, "online"], [window, "offline"], [document, "freeze"], [document, "resume"]]) {
  target.addEventListener(name, () => event(name === "visibilitychange" ? `page ${document.visibilityState}` : name));
}
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (e) => { event(e.matches ? "the car went dark" : "the car went light"); facts("Screen", screenFacts()); });
addEventListener("resize", () => { event(`page now ${innerWidth} × ${innerHeight}`); facts("Screen", screenFacts()); });

$("load").addEventListener("click", async () => {
  try {
    const { reports } = await (await fetch("api/tesla-lab", { cache: "no-store" })).json();
    $("reports").textContent = reports.length ? JSON.stringify(reports, null, 1) : "None yet.";
    $("copy").hidden = !reports.length;
  } catch (e) { $("reports").textContent = "The server didn't answer: try again."; }
});
$("copy").addEventListener("click", async () => {
  try { await nav.clipboard.writeText($("reports").textContent); say("Copied"); } catch (e) { say("This browser won't copy: select the text instead"); }
});

await probe("Browser", identity);
await probe("Screen", screenFacts);
await probe("Names added by the car", extras);
await probe("Can do", abilities);
await probe("Plays", playable);
await probe("Storage", storage);
await probe("Permissions", permissions);
await probe("Speed", speedFacts);
await probe("Sent with each request", sentHeaders);
document.documentElement.dataset.ready = "yes";
