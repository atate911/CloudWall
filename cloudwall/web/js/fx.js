import { store } from "./util.js";

// no flip board: a new name fades in once
export function flap(el, text, animate = true) {
  text = String(text ?? "");
  if (el.dataset.text === text) return;
  const had = el.dataset.text !== undefined;
  el.dataset.text = text;
  el.textContent = text;
  if (animate && had) {
    el.classList.remove("changed");
    void el.offsetWidth;                                     // restarts the animation
    el.classList.add("changed");
  }
}

// no counting up: with a position every second it would never stop
export function roll(el, value, format = (v) => Math.round(v).toLocaleString("en-US")) {
  if (value == null) { el.textContent = "–"; el._v = null; return; }
  el._v = value;
  el.textContent = format(value);
}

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
    else { note(783.99, t, 0.9, 0.14); note(1046.5, t + 0.16, 1.2, 0.12); }
  } catch (e) { /* no audio */ }
}
