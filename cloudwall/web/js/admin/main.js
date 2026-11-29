// The control board (/admin): the rail with each part's state, page routing, sign-in, and the dock
// of saved settings waiting for a restart.
import { $, el, esc, S, call, on, leavePage, toast, waiting, restart, loadOverview, loadSettings, setting, whenSignedOut, plural, pageState, save, title, board } from "./core.js";
import { say } from "./words.js";
import { icon } from "./icons.js";
import { finder, reveal } from "./finder.js";
import { jumps } from "./parts.js";
import overview from "./pages/overview.js";
import adsb from "./pages/adsb.js";
import feeds from "./pages/feeds.js";
import whereabouts from "./pages/location.js";      // not `location`: that is the address bar
import routes from "./pages/routes.js";
import panel from "./pages/panel.js";
import maps from "./pages/maps.js";
import access from "./pages/access.js";
import backups from "./pages/backups.js";
import health from "./pages/health.js";
import system from "./pages/system.js";
import settings from "./pages/settings.js";
import stations from "./pages/stations.js";
import radio from "./pages/radio.js";

// what draws each page of the board's map (core/schema.py, which orders and names them)
const PAGES = [overview, stations, adsb, radio, whereabouts, feeds, routes, panel, maps, access, health, backups, system, settings];
// the old pages' addresses, for bookmarks
const MOVED = { home: "overview", receiver: "adsb", positions: "feeds", places: "location", safekeeping: "backups", server: "system",
                look: "panel", display: "panel", screens: "panel", storage: "backups", log: "system", problems: "health" };

let current = null, drawing = 0;

function rail() {
  const nav = $("#nav");
  nav.innerHTML = board().groups.map((g) => (g.label ? `<h2 class="nav-group">${esc(g.label)}</h2>` : "") + g.pages.map((p) => {
    const st = p.id === "settings" ? ((S.settings?.strays || []).length + (S.settings?.left_out || []).length ? "warn" : "") : pageState(p.id);
    return `<a href="#${p.id}" class="${current?.id === p.id ? "on" : ""} ${st}" ${current?.id === p.id ? 'aria-current="page"' : ""}>
      ${icon(p.icon)}<span class="nav-name">${esc(p.title)}</span>${st ? `<i class="nav-mark ${st}" title="${st === "fail" ? "Something here has stopped working" : "Something here needs a look"}"></i>` : ""}</a>`;
  }).join("")).join("");
  // on a phone the tabs are one scrolling row: keep the open one in view
  if (nav.scrollWidth > nav.clientWidth) nav.querySelector("a.on")?.scrollIntoView({ block: "nearest", inline: "center" });
  $("#version").textContent = S.overview ? `CloudWall ${S.overview.version}` : "";
}

// Saved settings waiting for a restart, each with an Undo
function dock() {
  const list = waiting();
  const d = $("#dock");
  d.hidden = !list.length;
  if (!list.length) { $("#dock-list").hidden = true; return; }
  const names = list.map((s) => s.label.toLowerCase());
  $("#dock-text").innerHTML = `<b>${plural(list.length, "change")} waiting for a restart</b> <span>${esc(names.slice(0, 2).join(", "))}${names.length > 2 ? ` and ${names.length - 2} more` : ""}${S.overview?.under_systemd ? "" : ": restart CloudWall by hand to use them"}</span><span class="dock-more">Review</span>`;
  $("#dock-restart").hidden = !S.overview?.under_systemd;
  $("#dock-list").innerHTML = `<ul>${list.map((st, i) => `<li><span class="dl-what"><b>${esc(st.label)}</b><small>${esc(st.sectionLabel)}</small></span>
      <span class="dl-change">${st.secret ? "replaced" : `<s>${esc(say(st, st.running))}</s> <span aria-hidden="true">to</span> <b>${esc(say(st))}</b>`}</span>
      ${st.secret ? "" : `<button class="btn small quiet" data-undo="${i}" title="Put back ${esc(say(st, st.running))}, which CloudWall is running with">Undo</button>`}</li>`).join("")}</ul>`;
  $("#dock-list").onclick = async (e) => {
    const b = e.target.closest("[data-undo]");
    if (!b) return;
    const st = list[+b.dataset.undo];
    b.disabled = true;
    try { await save(st.section, st.key, st.running); toast(`${st.label}: back to ${say(st, st.running)}`); }
    catch (err) { if (err.message !== "signed out") toast(err.message, true); b.disabled = false; }
  };
}

async function go(redo) {
  const [want, target] = (location.hash || "#overview").slice(1).split("/");
  const main = $("#main");
  let page = overview;
  try {
    if (!S.overview) await loadOverview();
    if (!S.settings) await loadSettings();
    // an address naming a setting goes to that setting's page, whatever page it names (old addresses do)
    const [sec, key] = (target || "").split("."), at = key && setting(sec, key);
    if (at && want !== at.page && want !== "settings" && PAGES.some((p) => p.id === at.page)) { location.replace(`#${at.page}/${target}`); return; }
    if (MOVED[want]) { location.replace(`#${MOVED[want]}`); return; }
    page = PAGES.find((p) => p.id === want) || overview;
  } catch (e) {
    if (e.message !== "signed out") main.replaceChildren(el(`<div class="page"><div class="empty bad"><h1>The board couldn't load this page</h1><p>${esc(e.message)}</p><p><button class="btn" onclick="location.reload()">Try again</button></p></div></div>`));
    return;
  }
  // the same page, another part of it: shown, not drawn again
  const shown = main.querySelector(":scope > .page");
  if (current === page && target && shown?.isConnected && !redo) {
    if (!shown.show?.(target) && !reveal(target) && page.id !== "settings" && target.includes(".")) location.replace(`#settings/${target}`);
    jumps(shown);
    return;
  }
  const changed = current !== page, mine = ++drawing;
  current = page;
  rail();
  try {
    const fresh = el(`<div class="page page-${page.id}"></div>`);
    leavePage();
    await page.draw(fresh);
    if (mine !== drawing) return;        // a later address was asked for while this one was being drawn
    main.replaceChildren(fresh);
    document.title = `${title(page.id)}: CloudWall control board`;
    if (changed && !target) { main.focus({ preventScroll: true }); scrollTo({ top: 0 }); }
    rail(); dock(); jumps(fresh);
    // a setting its page isn't showing just now (a provider's before it has a key) opens on All settings
    if (target && !fresh.view) requestAnimationFrame(() => { if (!reveal(target) && page.id !== "settings" && target.includes(".")) location.replace(`#settings/${target}`); });
    else if (target?.includes(".")) requestAnimationFrame(() => { if (!reveal(target)) location.replace(`#settings/${target}`); });
  } catch (e) {
    if (e.message === "signed out") return;
    console.warn(e);
    main.replaceChildren(el(`<div class="page"><div class="empty bad"><h1>The board couldn't load this page</h1><p>${esc(e.message)}</p><p><button class="btn" onclick="location.reload()">Try again</button></p></div></div>`));
  }
}

function signIn(who) {
  current = null;
  $("#nav").innerHTML = ""; $("#signout").hidden = true; $("#dock").hidden = true;
  document.body.classList.add("signed-out");
  const main = $("#main");
  main.replaceChildren(el(who.owner_set === false
    ? `<div class="signin"><div class="signin-card">${icon("lock", "signin-ico")}<h1>Set an owner password first</h1>
       <p>CloudWall can only be changed from the machine it runs on until its owner has a password.</p>
       <p>At the machine, run <code>sudo cloudwall owner</code>, then sign in here. Or open this page in a browser on that machine.</p></div></div>`
    : `<div class="signin"><form class="signin-card" id="signin">${icon("lock", "signin-ico")}<h1>Sign in to the control board</h1>
       <p class="dim">As CloudWall's owner.</p>
       <label for="password">Password</label><input id="password" type="password" autocomplete="current-password" required autofocus>
       <button class="btn wide">Sign in</button>
       <p class="dim small">Forgotten it? Set a new one at the machine: <code>sudo cloudwall owner</code></p></form></div>`));
  const f = $("#signin");
  if (f) f.onsubmit = async (e) => {
    e.preventDefault();
    try { await call("signin", { password: $("#password").value }); document.body.classList.remove("signed-out"); start(); }
    catch (err) { if (err.message !== "signed out") toast(err.message, true); }
  };
}
whenSignedOut(signIn);

async function start() {
  try { S.who = await call("whoami"); } catch { return; }
  if (S.who.role !== "owner") return signIn(S.who);
  document.body.classList.remove("signed-out");
  $("#signout").hidden = !S.who.owner_set;
  try { S.catalogue = await call("catalogue"); }      // the board's map too: nothing to draw without it
  catch (e) { if (e.message !== "signed out") $("#main").replaceChildren(el(`<div class="page"><div class="empty bad"><h1>The board couldn't load</h1><p>${esc(e.message)}</p><p><button class="btn" onclick="location.reload()">Try again</button></p></div></div>`)); return; }
  await go();
  clearInterval(start.timer);
  start.timer = setInterval(async () => {          // the rail and the open page keep up by themselves
    if (document.hidden) return;
    try { await loadOverview(); rail(); current?.tick?.(); } catch { /* said on the next action */ }
  }, 30000);
}

on("settings", () => { dock(); rail(); });
on("overview", () => rail());
on("page", () => go(true));
on("redrawn", () => { const p = $("#main > .page"); if (p) jumps(p); });
document.querySelector(".rail nav").before(finder(PAGES));
$("#signout").onclick = async () => { await call("signout", {}); location.reload(); };
$("#dock-restart").onclick = restart;
$("#dock-text").onclick = () => {
  const l = $("#dock-list"), open = l.hidden;
  l.hidden = !open; $("#dock-text").setAttribute("aria-expanded", String(open));
};
// show every setting's explanation under it (remembered in localStorage)
const explain = (on) => { document.body.classList.toggle("explain", on); $("#explain").checked = on; try { localStorage.setItem("cloudwall.explain", on ? "1" : ""); } catch { /* fine */ } };
$("#explain").onchange = (e) => explain(e.target.checked);
try { explain(!!localStorage.getItem("cloudwall.explain")); } catch { /* fine */ }
addEventListener("hashchange", () => go());
start();
