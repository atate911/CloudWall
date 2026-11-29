// Motion and sound: new names fading in, figures set straight, chimes.
import { store } from "./util.js";

// A flight's or an airport's name: set as it is, a new one fading in once (no flip board: the
// screens are a chart, and names change only when the aircraft does).
export function flap(el, text, animate = true) {
  text = String(text ?? "");
  if (el.dataset.text === text) return;
  const had = el.dataset.text !== undefined;
  el.dataset.text = text;
  el.textContent = text;
  if (animate && had) {
    el.classList.remove("changed");
    void el.offsetWidth;                                     // start the fade again
    el.classList.add("changed");
  }
}

// A figure (altitude, speed, distance): set as it is. With positions every second, counting
// from the old figure to the new one would never stop moving.
export function roll(el, value, format = (v) => Math.round(v).toLocaleString("en-US")) {
  if (value == null) { el.textContent = "–"; el._v = null; return; }
  el._v = value;
  el.textContent = format(value);
}

// ---- sound: short synthesised chimes, no audio files ----
let ctx = null;
export const soundOn = () => store("sound") === "on";
export function setSound(on) {
  store("sound", on ? "on" : "off");
  if (on) { chime("arrival"); }
}
function note(freq, at, dur, gain) {
  const o = ctx.createOscillator(), g = ctx.createGain();
  o.type = "sine";
  o.frequency.value = freq;
  g.gain.setValueAtTime(0, at);
  g.gain.linearRampToValueAtTime(gain, at + 0.015);
  g.gain.exponentialRampToValueAtTime(0.0001, at + dur);
  o.connect(g).connect(ctx.destination);
  o.start(at);
  o.stop(at + dur + 0.05);
}
export function chime(kind) {
  if (!soundOn()) return;
  try {
    ctx = ctx || new (window.AudioContext || window.webkitAudioContext)();
    if (ctx.state === "suspended") ctx.resume();
    const t = ctx.currentTime + 0.02;
    if (kind === "alert") [0, 0.5, 1].forEach((d) => { note(880, t + d, 0.35, 0.2); note(659.3, t + d + 0.2, 0.35, 0.2); });
    else if (kind === "rare") [659.3, 830.6, 987.8, 1318.5].forEach((f, i) => note(f, t + i * 0.13, 1.1, 0.16));
    else { note(783.99, t, 0.9, 0.14); note(1046.5, t + 0.16, 1.2, 0.12); }   // cabin-style two-tone
  } catch (e) { /* audio not available: stay silent */ }
}
