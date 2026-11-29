// Shared by every page of the control board: the board's data (from /api/admin/, app/admin.py),
// reading and saving settings, the toast, the restart, and small helpers.

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const md = (s) => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>");

export function el(html) {
  const t = document.createElement("template");
  t.innerHTML = html.trim();
  return t.content.firstElementChild;
}

// -- numbers and times
export const num = (n, d = 0) => n == null || Number.isNaN(+n) ? "–" : (+n).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: 0 });
export function ago(t) {
  if (!t) return "never";
  const s = Date.now() / 1000 - t;
  if (s < 0) return "just now";
  return s < 45 ? "just now" : s < 5400 ? `${Math.round(s / 60) || 1} min ago` : s < 129600 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} days ago`;
}
export const lasted = (s) => s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : s < 172800 ? `${(s / 3600).toFixed(s < 36000 ? 1 : 0)} h` : `${Math.round(s / 86400)} days`;
export const bytes = (b) => b == null ? "–" : b >= 1e12 ? `${(b / 1e12).toFixed(1)} TB` : b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b >= 1e6 ? `${Math.round(b / 1e6)} MB` : b >= 1e3 ? `${Math.round(b / 1e3)} kB` : `${b} B`;
export const when = (t) => new Date(t * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
export const day = (t) => new Date(t * 1000).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
export const plural = (n, one, many = /aircraft$/.test(one) ? one : one + "s") => `${num(n)} ${n === 1 ? one : many}`;

// -- the board's data
export const S = { who: null, overview: null, settings: null, catalogue: null, doctor: null, sky: null };
export const bus = new EventTarget();
export const on = (name, fn) => bus.addEventListener(name, fn);
// a page's own listeners: removed when the next page is drawn, so they don't pile up
const pageFns = [];
export const onPage = (name, fn) => { pageFns.push([name, fn]); bus.addEventListener(name, fn); };
export const leavePage = () => { for (const [name, fn] of pageFns.splice(0)) bus.removeEventListener(name, fn); };
export const emit = (name) => bus.dispatchEvent(new Event(name));

let signedOut = () => {};
export const whenSignedOut = (fn) => { signedOut = fn; };

export async function call(path, body, method) {
  const r = await fetch(`api/admin/${path}`, {
    method: method || (body === undefined ? "GET" : "POST"),
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body), credentials: "same-origin",
  });
  const got = (r.headers.get("Content-Type") || "").includes("json") ? await r.json() : null;
  if (r.status === 401) { signedOut(got || {}); throw new Error("signed out"); }
  if (!r.ok) throw new Error((got && got.error) || `the board's server said ${r.status}`);
  return got;
}

/** The same /api/state the screens use. */
export async function sky() {
  try { S.sky = await (await fetch("api/state", { credentials: "same-origin" })).json(); } catch { /* the pages say so */ }
  return S.sky;
}

export async function loadOverview() { S.overview = await call("overview"); emit("overview"); return S.overview; }
export async function loadSettings() { S.settings = await call("settings"); emit("settings"); return S.settings; }

// -- settings
/** A setting: its description (core/schema.py), what's saved, what's running and whether it waits for a restart. */
export function setting(section, key) {
  const sec = S.settings?.sections.find((s) => s.name === section);
  const s = sec?.settings.find((x) => x.key === key);
  return s ? { ...s, section, sectionLabel: sec.label } : null;
}
export const value = (section, key) => setting(section, key)?.value;

/** Every saved setting CloudWall isn't yet running with. */
export function waiting() {
  const out = [];
  for (const sec of S.settings?.sections || []) for (const s of sec.settings) {
    const st = setting(sec.name, s.key);
    if (st?.waiting) out.push(st);
  }
  return out;
}

export async function save(section, key, v) {
  const got = await call("settings", { section, key, value: v });
  await loadSettings();
  return got;
}

/** A page's `redraw`: drawn afresh in place, the reader kept where they were (scroll, open shades, the view). */
export function redrawer(page, mod) {
  return async () => {
    const open = [...page.querySelectorAll("details")].map((d) => d.open), y = scrollY;
    page.leave?.();
    leavePage();
    const fresh = el(`<div class="${page.className}"></div>`);
    await mod.draw(fresh);
    if (!page.isConnected) return;
    page.replaceWith(fresh);
    const now = [...fresh.querySelectorAll("details")];
    if (now.length === open.length) now.forEach((d, i) => { d.open = open[i]; });
    scrollTo({ top: y });
    emit("redrawn");
  };
}

/** `action`: {label, fn}, a button on the toast (Undo). Toasts stack, so a second doesn't take the first's Undo away. */
export function toast(text, bad, action) {
  const box = $("#toast");
  const t = el(`<div class="toast-one${bad ? " bad" : ""}"></div>`);
  t.textContent = text;
  if (action) {
    const b = el(`<button type="button" class="toast-act">${esc(action.label)}</button>`);
    b.onclick = async () => { t.remove(); box.hidden = !box.children.length; try { await action.fn(); } catch (e) { if (e.message !== "signed out") toast(e.message, true); } };
    t.append(b);
  }
  while (box.children.length >= 3) box.firstElementChild.remove();
  box.append(t); box.hidden = false;
  setTimeout(() => { t.remove(); box.hidden = !box.children.length; }, bad ? 9000 : action ? 8000 : 4500);
}

/** A question asked in the board's own words before something that can't be taken back with Undo. */
export function ask(text, yes = "Yes", danger = false) {
  return new Promise((done) => {
    const d = el(`<dialog class="ask-box" role="alertdialog"><p></p><div class="ask-acts"><button type="button" class="btn quiet" value="no">Cancel</button><button type="button" class="btn ${danger ? "danger" : ""}" value="yes"></button></div></dialog>`);
    d.querySelector("p").textContent = text;
    d.querySelector('[value="yes"]').textContent = yes;
    d.onclick = (e) => { if (e.target.value) d.close(e.target.value); };
    d.onclose = () => { d.remove(); done(d.returnValue === "yes"); };
    document.body.append(d);
    d.showModal();
    d.querySelector('[value="no"]').focus();
  });
}

/** Save a setting from an editor of the page's own, said as the controls say it: with Undo, and when it takes effect. */
export async function saveSaid(section, key, v, what) {
  const before = setting(section, key);
  await save(section, key, v);
  toast(`${what || before.label} saved${before.live ? "" : ". In use once CloudWall restarts"}`, false, { label: "Undo", fn: async () => { await save(section, key, before.value); emit("page"); } });
}

/** A button that runs `fn`, disabled while it does, toasting its error. */
export function button(label, fn, cls = "") {
  const b = el(`<button class="btn ${cls}" type="button">${label}</button>`);
  b.onclick = async (e) => {
    b.disabled = true;
    try { await fn(e, b); } catch (err) { if (err.message !== "signed out") toast(err.message, true); } finally { b.disabled = false; }
  };
  return b;
}

export async function restart() {
  if (!S.overview?.under_systemd) return toast("CloudWall is running by hand here: stop it and start it again for the new settings.", true);
  if (!await ask("Restart CloudWall now? The screens reconnect by themselves in a few seconds.", "Restart")) return;
  try { await call("restart", {}); } catch (e) { return toast(e.message, true); }
  toast("Restarting…");
  for (let i = 0; i < 40; i++) {
    await new Promise((r) => setTimeout(r, 1500));
    try {
      await call("whoami");
      await Promise.all([loadSettings(), loadOverview()]);
      toast("CloudWall is back, with the new settings");
      emit("page");
      return;
    } catch { /* still starting */ }
  }
  toast("CloudWall hasn't come back yet: sudo systemctl status cloudwall at the machine says why", true);
}

// -- the whole machine's check, and the root helper
export async function runDoctor() {
  toast("Checking the whole machine: it asks each feed, so it takes a few seconds…");
  S.doctor = await call("doctor?fresh=1");
  await loadOverview();
  const bad = S.doctor.findings.filter((f) => f.state === "warn" || f.state === "fail").length;
  toast(bad ? `Checked: ${plural(bad, "thing")} to look at` : "Checked: all well");
  emit("page");
}

export async function waitFor(rid) {
  toast("Asked the root helper…");
  for (let i = 0; i < 30; i++) {
    await new Promise((r) => setTimeout(r, 1000));
    const got = await call(`requests/${rid}`);
    if (got.done) { toast(got.said, !got.ok); await loadOverview(); emit("page"); return; }
  }
  toast("The root helper hasn't answered: is cloudwall-helper.path running? (sudo systemctl status cloudwall-helper.path)", true);
}

/** Every open problem: the watcher's and the last doctor run's, deduplicated. */
export function problems() {
  const h = S.overview?.health || {};
  const list = [...(h.open || []), ...(S.doctor?.findings || []).filter((f) => f.state === "warn" || f.state === "fail")];
  const seen = new Set(), docked = waiting().length > 0;
  // a change saved here and waiting is said by the dock, not as a problem too
  return list.filter((f) => !(docked && f.code === "settings.changed")).filter((f) => { const k = (f.code || "") + "|" + f.summary; if (seen.has(k)) return false; seen.add(k); return true; })
    .sort((a, b) => (b.major - a.major) || (a.state === "fail" ? -1 : b.state === "fail" ? 1 : 0));
}

/** The house is the first place. */
export const house = () => S.overview?.places?.[0];
export function ownFeed(p = house()) {
  const feeds = Object.entries(p?.feeds || {});
  return feeds.find(([label]) => /receiver/i.test(label))?.[1] || null;
}

// the board's map (core/schema.py, sent with the catalogue): its pages, and which shows each problem
export const board = () => S.catalogue?.board || { groups: [], parts: {}, codes: {} };
export const pagesList = () => board().groups.flatMap((g) => g.pages);
export const title = (id) => pagesList().find((p) => p.id === id)?.title || id;
export const pagesOf = (f) => board().codes[f.code] || board().parts[(f.part || "").replace(/^running: /, "")] || [];
export const problemsOf = (...pages) => problems().filter((f) => pagesOf(f).some((p) => pages.includes(p)));
export function pageState(page) {
  const mine = page === "overview" ? problems() : problemsOf(page);
  return mine.some((f) => f.state === "fail") ? "fail" : mine.length ? "warn" : "";
}
