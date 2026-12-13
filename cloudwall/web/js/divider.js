import { $, clamp, store } from "./util.js";

const PAIR = 1.85;            // fr: the radar's and the list's columns together
const DEFAULT = 0.85;         // fr
const MIN_LIST = 13;          // rem; dragged to half that, the list closes
const MIN_RADAR = 18;         // rem
const MIN_LEFT = { detailed: 24, simple: 20 };     // rem
const STEP = 2;               // rem per arrow key
const ANIMATE_MS = 220;       // as the stylesheet's transition
const CARD = 1.3;             // fr
const RADAR_ASPECT = 1.04;    // width / height: the disc, and a little room either side

const Q = {
  land: matchMedia("(min-aspect-ratio: 1/1)"), wide: matchMedia("(min-width: 1500px)"),
  laptop: matchMedia("(min-width: 1200px)"), simpleWide: matchMedia("(min-width: 1500px) and (min-aspect-ratio: 19/10)"),
};
// null: no card divider
function layout() {
  const html = document.documentElement.classList;
  if (!html.contains("desk") || html.contains("phone") || !Q.land.matches) return null;
  if (document.body.classList.contains("d-simple")) return Q.simpleWide.matches ? null : "simple";
  return Q.wide.matches ? "wide" : Q.laptop.matches ? "laptop" : "narrow";
}

export function paneDividers(shown) {
  const grid = $("view-now"), bar = $("pane-split"), btn = $("ps-toggle"), cbar = $("card-split");
  let share = clamp(+store("nearbyShare") || DEFAULT, 0.1, PAIR - 0.1), open = store("nearby") !== "closed", hideTimer = null, drawn = false;
  let lay = null, left = null;      // left: the card's width, % of the row (null: the stylesheet's)
  let given = null;                 // narrower than `left` while the radar needs the room; null: as chosen
  const rem = () => parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
  // or as wide as its row of buttons, which can't wrap
  function minRadar() {
    const tools = document.querySelector("#scope .scope-tools"), shown = tools ? [...tools.children].filter((c) => c.offsetWidth) : [];
    const gap = tools ? parseFloat(getComputedStyle(tools).columnGap) || 0 : 0;
    return Math.max(MIN_RADAR * rem(), shown.reduce((w, c) => w + c.offsetWidth, 0) + gap * Math.max(0, shown.length - 1) + 0.8 * rem());
  }
  const pairPx = () => grid.getBoundingClientRect().right - $("scope").getBoundingClientRect().left - bar.offsetWidth;

  function apply(animate) {
    clearTimeout(hideTimer);
    grid.classList.toggle("animate", animate);
    const m = open ? share : 0;
    grid.style.setProperty("--mb-w", `${m.toFixed(3)}fr`);
    grid.style.setProperty("--scope-w", `${(PAIR - m).toFixed(3)}fr`);
    fit(m);
    // closing: the list stays drawn while its column narrows
    if (open || !animate) grid.classList.toggle("nearby-closed", !open);
    else hideTimer = setTimeout(() => grid.classList.add("nearby-closed"), ANIMATE_MS);
    btn.setAttribute("aria-expanded", String(open));
    btn.title = open ? "Hide the traffic list" : "Show the traffic list";
    btn.setAttribute("aria-label", btn.title);
    bar.setAttribute("aria-valuenow", String(Math.round((m / PAIR) * 100)));
    bar.setAttribute("aria-valuetext", open ? `Traffic list, ${Math.round((m / PAIR) * 100)}% of the room beside the card` : "Traffic list hidden");
    if (open && !drawn) shown();            // now, not at the next update
    drawn = open;
  }
  // the radar's column held to its disc: when it would be wider, the card and the list grow in step
  function fit(m) {
    const r = PAIR - m, scope = $("scope"), sc = getComputedStyle(scope);
    // (never narrower than its row of buttons, or the card would give way to room the list then took)
    const want = Math.max(minRadar(), (scope.clientHeight - parseFloat(sc.paddingTop) - parseFloat(sc.paddingBottom)) * RADAR_ASPECT + parseFloat(sc.paddingLeft) + parseFloat(sc.paddingRight));
    if (left != null && (lay === "wide" || lay === "laptop")) {
      // the card's width is the dragged one: the list alone takes what the radar doesn't need
      grid.style.removeProperty("--card-w");
      const room = pairPx();
      if (m > 0 && want > 0 && room > 0 && (r / PAIR) * room > want) grid.style.setProperty("--mb-w", `${(r * room / want - r).toFixed(3)}fr`);
      return;
    }
    const style = getComputedStyle(grid), gaps = parseFloat(style.columnGap) || 0;
    const fixed = [...grid.children].filter((e) => e.classList.contains("pane-split")).reduce((w, e) => w + e.offsetWidth, 0) + rem() * 1.4;
    const room = grid.clientWidth - parseFloat(style.paddingLeft || 0) - parseFloat(style.paddingRight || 0) - fixed - gaps * 4;
    let f = 1;
    if (want > 0 && room > 0 && (r / (CARD + r + m)) * room > want) f = (r * room / want - r) / (CARD + m);
    grid.style.setProperty("--card-w", `${(CARD * f).toFixed(3)}fr`);
    if (f !== 1) grid.style.setProperty("--mb-w", `${(m * f).toFixed(3)}fr`);
  }
  // the window, or the strip above growing a line
  const refit = new ResizeObserver(() => {
    relayout();
    if (grid.classList.contains("dragging")) return;
    showLeft();
    keepRadar();
    fit(open ? share : 0);
  });
  refit.observe(grid);
  refit.observe($("scope"));

  function save() {
    store("nearby", open ? "open" : "closed");
    store("nearbyShare", share.toFixed(3));
  }
  function setList(px) {
    const r = rem(), room = pairPx();
    if (px < (MIN_LIST * r) / 2 || room <= 0) { open = false; return; }
    open = true;
    share = (PAIR * clamp(px, MIN_LIST * r, Math.max(MIN_LIST * r, room - minRadar()))) / room;
  }

  btn.addEventListener("click", () => { open = !open; apply(true); save(); });
  bar.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || e.target.closest("#ps-toggle")) return;
    e.preventDefault();
    bar.setPointerCapture(e.pointerId);
    const right = grid.getBoundingClientRect().right, grab = e.clientX - bar.getBoundingClientRect().left;
    grid.classList.add("dragging");
    const move = (ev) => { setList(right - (ev.clientX - grab) - bar.offsetWidth); apply(false); };
    const done = () => {
      bar.removeEventListener("pointermove", move);
      bar.removeEventListener("pointerup", done);
      bar.removeEventListener("pointercancel", done);
      grid.classList.remove("dragging");
      save();
    };
    bar.addEventListener("pointermove", move);
    bar.addEventListener("pointerup", done);
    bar.addEventListener("pointercancel", done);
  });
  bar.addEventListener("dblclick", (e) => {
    if (e.target.closest("#ps-toggle")) return;
    open = true; share = DEFAULT; apply(true); save();
  });
  bar.addEventListener("keydown", (e) => {
    if (e.target !== bar) return;
    if (e.key === "Enter" || e.key === " ") { open = !open; apply(true); }
    else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      const r = rem(), w = open ? (share / PAIR) * pairPx() : 0;      // where it's going, not where an animation has it
      if (e.key === "ArrowLeft") setList(open ? w + STEP * r : MIN_LIST * r);      // from closed: its narrowest
      else if (w - STEP * r < MIN_LIST * r - 1) open = false;
      else setList(w - STEP * r);
      apply(true);
    } else return;
    e.preventDefault();
    save();
  });

  const box = () => {
    const r = grid.getBoundingClientRect(), st = getComputedStyle(grid);
    return { left: r.left + parseFloat(st.paddingLeft), width: grid.clientWidth - parseFloat(st.paddingLeft) - parseFloat(st.paddingRight) };
  };
  const leftPx = () => cbar.getBoundingClientRect().left - box().left;
  const minLeft = () => MIN_LEFT[lay === "simple" ? "simple" : "detailed"] * rem();
  const listW = () => ((lay === "wide" || lay === "laptop") && open ? $("mini-board").getBoundingClientRect().width : 0);
  function showLeft() {
    // never under its narrowest, though a share kept from a wider window may be
    const w = given ?? left, row = box().width, least = row > 0 ? (minLeft() / row) * 100 : 0;
    // a width that isn't a number would void the whole row's columns
    if (w == null || !lay || !Number.isFinite(w)) grid.style.removeProperty("--left-w");
    else grid.style.setProperty("--left-w", `${Math.max(w, least).toFixed(2)}%`);
    const what = lay === "simple" ? "the side panel" : "the flight card";
    cbar.title = `Drag to give ${what} more or less room. Double-click for the usual width.`;
    cbar.setAttribute("aria-label", `Width of ${what}`);
    if (lay && box().width > 0) cbar.setAttribute("aria-valuenow", String(Math.round((leftPx() / box().width) * 100)));
  }
  function relayout() {
    const now = layout();
    if (now === lay) return;
    lay = now;
    const saved = lay ? +store(`cardWidth.${lay}`) : 0;
    left = saved > 0 && saved < 100 ? saved : null;
    given = null;
    showLeft();
  }
  // the card gives way while the radar would be under its narrowest, and takes its width back
  // once there's room. Not while the view is hidden: it measures nothing.
  function keepRadar() {
    if (left == null || !lay) return;
    const row = box().width, scope = $("scope").getBoundingClientRect().width;
    if (row <= 0 || scope <= 0) return;
    const now = given ?? left, spare = scope - minRadar();
    let next = now;
    if (spare < -1) next = Math.max((minLeft() / row) * 100, now + (spare / row) * 100);
    else if (now < left && spare > 1) next = Math.min(left, now + (spare / row) * 100);
    if (Math.abs(next - now) < 0.01) return;
    given = next >= left - 0.01 ? null : next;
    showLeft();
  }
  function setLeft(px, max, list) {
    if (box().width <= 0) return;
    left = (clamp(px, minLeft(), Math.max(minLeft(), max)) / box().width) * 100;
    given = null;
    showLeft();
    if (list) { setList(list); apply(false); } else fit(open ? share : 0);
  }
  const most = () => leftPx() + $("scope").getBoundingClientRect().width - minRadar();
  cbar.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || !lay) return;
    e.preventDefault();
    cbar.setPointerCapture(e.pointerId);
    const grab = e.clientX - cbar.getBoundingClientRect().left, list = listW(), max = most(), x0 = box().left;
    grid.classList.add("dragging");
    cbar.classList.add("held");
    const move = (ev) => setLeft(ev.clientX - grab - x0, max, list);
    const done = () => {
      cbar.removeEventListener("pointermove", move);
      cbar.removeEventListener("pointerup", done);
      cbar.removeEventListener("pointercancel", done);
      grid.classList.remove("dragging");
      cbar.classList.remove("held");
      if (left != null) store(`cardWidth.${lay}`, left.toFixed(2));
      if (list) save();
    };
    cbar.addEventListener("pointermove", move);
    cbar.addEventListener("pointerup", done);
    cbar.addEventListener("pointercancel", done);
  });
  cbar.addEventListener("dblclick", () => {
    if (!lay) return;
    const list = listW();
    left = given = null;
    store(`cardWidth.${lay}`, "");
    showLeft();
    if (list) setList(list);
    apply(true);
  });
  cbar.addEventListener("keydown", (e) => {
    if (!lay || (e.key !== "ArrowLeft" && e.key !== "ArrowRight")) return;
    e.preventDefault();
    const list = listW();
    setLeft(leftPx() + (e.key === "ArrowLeft" ? -1 : 1) * STEP * rem(), most(), list);
    if (left != null) store(`cardWidth.${lay}`, left.toFixed(2));
    if (list) save();
  });
  // Simple and Detailed switch the layout without a resize
  new MutationObserver(relayout).observe(document.body, { attributes: true, attributeFilter: ["class"] });
  new MutationObserver(relayout).observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });

  relayout();
  apply(false);
}
