// Run by tests/test_browser.py: node tests/browser_smoke.js http://127.0.0.1:5050 [name,name]; prints JSON facts and
// `errors` per scenario (each named one only, when some are named)
const { chromium, devices } = require("playwright");

const BASE = process.argv[2], ONLY = process.argv[3] ? process.argv[3].split(",") : null;
const SIZES = { desktop: { viewport: { width: 1600, height: 950 } }, kiosk: { viewport: { width: 1024, height: 600 } }, panel: { viewport: { width: 1280, height: 400 }, hasTouch: true },
  wide: { viewport: { width: 2000, height: 730 } }, tall: { viewport: { width: 1600, height: 1050 } }, phone: { ...devices["iPhone 13"] },
  phoneMax: { ...devices["iPhone 14 Pro Max"] }, phoneSE: { ...devices["iPhone SE (3rd gen)"] }, phoneLand: { ...devices["iPhone 13 landscape"] },
  car: { viewport: { width: 1500, height: 850 }, hasTouch: true, userAgent: "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36 Tesla/2024.44.25" } };

function watch(page, errors) {
  page.on("console", (m) => { if (m.type() === "error") errors.push(`console: ${m.text()}`); });
  page.on("pageerror", (e) => errors.push(`page error: ${e.message}`));
  page.on("response", (r) => { if (r.status() >= 400) errors.push(`${r.status()} ${r.url().replace(BASE, "")}`); });
  page.on("request", (r) => { if (!r.url().startsWith(BASE) && !/^(data|blob|about):/.test(r.url())) errors.push(`left the machine: ${r.url()}`); });
  return page;
}
async function open(browser, size, path, errors, tamper, before) {
  const page = await (await browser.newContext(SIZES[size])).newPage();
  if (before) await before(page);
  watch(page, errors);
  if (tamper) {
    await page.route("**/api/state*", async (route) => {
      const answer = await route.fetch(), state = await answer.json();
      tamper(state);
      await route.fulfill({ response: answer, body: JSON.stringify(state) });
    });
  }
  await page.goto(BASE + path);
  // an aircraft on the scope, the card drawn (card-only wall panel), or a phone's Look up
  await page.waitForFunction(() => document.querySelector("#s-craft g.craft")
    || (document.body.classList.contains("card-only") && document.querySelector("#hero > .k-body > *, #hero.em-card"))
    || document.querySelector("#view-look.active :is(#lk-first:not([hidden]) #lk-flight:not(:empty), #lk-none:not([hidden]))"), null, { timeout: 15000 });
  return page;
}
// stand-in tile: nothing fetched from the map provider
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkqP9fDwAEhAGAhKmMIQAAAABJRU5ErkJggg==", "base64");
const fakeTiles = (seen) => (page) => page.route("**/tiles/**", (route) => { if (seen) seen.push(route.request().url()); return route.fulfill({ contentType: "image/png", body: PNG }); });
const count = (page, selector) => page.locator(selector).count();
const text = async (page, selector) => ((await count(page, selector)) ? (await page.locator(selector).first().textContent()).trim() : null);
const tab = async (page, name) => { await page.click(`nav button[data-view="${name}"]`); await page.waitForSelector(`#view-${name}.active`); };
// at least n in view, the same ones in the same order every update (the demo's own order moves)
const seeable = (n) => {
  let kept = [];
  return (state) => {
    const up = [...state.aircraft, ...(state.beyond || [])].filter((a) => !a.on_ground), there = (h) => up.some((a) => a.hex === h);
    kept = kept.filter(there);
    for (const h of [...state.look.map((l) => l.hex), ...up.map((a) => a.hex)]) {
      if (kept.length >= Math.max(n, state.look.length)) break;
      if (there(h) && !kept.includes(h)) kept.push(h);
    }
    state.look = kept.map((h) => state.look.find((l) => l.hex === h) || { hex: h, where: "South, about 20° up", moving: null, sound: null });
  };
};
// a finger dragged across the page, as the browser sees a real one; midway() runs halfway through
// a phone's touches: touch(type, [[x, y], ...]), a point for each finger down
async function touches(page) {
  const cdp = await page.context().newCDPSession(page);
  return (type, pts) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: pts.map(([x, y], id) => ({ x, y, id })) });
}
async function swipe(page, selector, dx, midway) {
  const box = await page.locator(selector).boundingBox(), x = box.x + box.width / 2, y = box.y + box.height / 2;
  const touch = await touches(page);
  await touch("touchStart", [[x, y]]);
  for (let i = 1; i <= 8; i++) {
    await touch("touchMove", [[x + dx * i / 8, y + 2 * i / 8]]);
    if (i === 4 && midway) await midway();
    await page.waitForTimeout(16);
  }
  await touch("touchEnd", []);
}
// one of what can be seen, past the radius or not
const lookedAt = (state, i) => state.look[i] && [...state.aircraft, ...state.beyond].find((x) => x.hex === state.look[i].hex);
const shownDot = (page) => page.evaluate(() => [...document.querySelectorAll(".lk-dot")].findIndex((d) => d.classList.contains("on")));
// clicked in the page: lists redraw every update, and a row can be replaced mid-click
const clickFirst = (page, selector) => page.evaluate((s) => { const e = document.querySelector(s); if (e) e.click(); return !!e; }, selector);

const SCENARIOS = {
  async desktop(browser, errors) {
    const page = await open(browser, "desktop", "/", errors), out = {};
    out.layout = await page.evaluate(() => document.documentElement.className);
    out.place = await text(page, "#station");
    await page.waitForFunction(() => document.getElementById("clock").textContent.trim(), null, { timeout: 5000 });
    out.clock = await text(page, "#clock");
    out.card = await page.evaluate(() => document.getElementById("hero").className);
    out.onScope = await count(page, "#s-craft g.craft");
    out.nearby = await count(page, "#mini-board .tr[data-hex]");
    out.strip = await text(page, "#strip h1");
    out.groups = await count(page, "#mini-board .gh");
    out.profile = await count(page, "#mini-board svg.profile");
    out.phrases = await count(page, "#strip .pic .ph");
    out.stripFits = await page.evaluate(() => { const p = document.querySelector("#strip .pic"); return !p || p.scrollWidth <= p.clientWidth + 1; });
    out.medical = await page.evaluate(() => ({
      badges: [...document.querySelectorAll("#s-craft g.craft .med")].filter((g) => g.style.display !== "none").length,
      helipads: document.querySelectorAll("#s-static .helipad").length,
      named: [...document.querySelectorAll("#s-static .helipad-label")].map((t) => t.textContent),
      listed: document.querySelectorAll("#mini-board .tr .ci.med").length,
    }));
    out.focus = await page.evaluate(async () => {
      const row = document.querySelector("#mini-board .tr[data-hex]");
      if (!row) return null;
      row.focus();
      await new Promise((r) => setTimeout(r, 4500));         // two server updates
      const f = document.activeElement;
      return { same: !!f && f.matches(".tr") && f.dataset.hex === row.dataset.hex, redrawn: f !== row };
    });
    await page.click('#dens-seg button[data-dens="simple"]');
    await page.waitForFunction(() => document.body.classList.contains("d-simple"));
    await page.waitForTimeout(2500);
    out.medicalNote = await page.evaluate(() => [...document.querySelectorAll("#side .ss-note .n-row")].filter((r) => r.querySelector(".ci.med")).map((r) => r.querySelector("b").textContent));
    out.simple = { side: await page.evaluate(() => getComputedStyle(document.getElementById("side")).display !== "none" || document.body.classList.contains("sky-quiet")),
      card: await page.evaluate(() => getComputedStyle(document.getElementById("hero")).display !== "none"),
      radar: await page.evaluate(() => document.getElementById("radar").classList.contains("simple")) };
    await page.click('#dens-seg button[data-dens="detailed"]');
    await tab(page, "board");
    await page.waitForSelector("table.board tbody tr[data-hex]");
    out.boardRows = await count(page, "table.board tbody tr[data-hex]");
    out.heardRows = await count(page, "table.board tbody.heard tr");
    await tab(page, "wx");
    await page.waitForSelector(".wx-head h1");
    out.weather = { headline: await text(page, ".wx-head h1"), landing: await text(page, ".flow-badge b"), figures: await count(page, ".wx-strip .metric"),
      days: await count(page, ".wx-days svg.wd"), rows: await count(page, ".wx-days [data-v]"), flows: await count(page, ".wx-days .wd-flow"),
      rose: await count(page, "#fig-wind svg.rose"), forecast: await count(page, ".taf-list li"), restrictions: await count(page, ".tfr-item") };
    // the forecast side of the 48 hours
    const days = await page.locator(".wx-days svg.wd").boundingBox();
    await page.mouse.move(days.x + days.width * 0.9, days.y + days.height / 2);
    out.weather.readout = await text(page, "#wx-readout");
    await page.click('[data-wxview="sky"]');
    await page.waitForSelector("#sk-scene svg");
    const was = await text(page, "#sk-cap");
    await page.$eval("#sk-time", (r) => { r.value = String(+r.max); r.dispatchEvent(new Event("input")); });
    out.sky = { picture: await count(page, "#sk-scene svg"), almanac: await count(page, "dl.alm > div"), moved: (await text(page, "#sk-cap")) !== was,
      forecast: /^Forecast for/.test(await text(page, "#sk-cap")) };
    await page.click('[data-wxview="reports"]');
    await page.waitForSelector("#rp-rep-dec tr");
    const groups = await count(page, "#rp-rep-dec tr");
    await page.click("#rp-hist button:nth-child(5)");
    await page.waitForFunction(() => /The report from/.test(document.querySelector("#rp-rep-title").textContent));
    const others = await page.$$eval("#rp-airport option", (o) => o.map((x) => x.value));
    await page.selectOption("#rp-airport", others[1]);
    await page.waitForFunction((icao) => document.querySelector("#rp-rep-title").textContent.includes(icao), others[1]);
    out.reports = { groups, forecast: await count(page, "#rp-taf-dec tr.head"), history: await count(page, "#rp-hist button"),
      airports: others.length, ladder: await count(page, "#fig-clouds svg") };
    await page.selectOption("#rp-airport", others[0]);
    await page.click('[data-wxview="now"]');
    await page.waitForSelector(".wx-days svg.wd");
    await tab(page, "log");
    await page.waitForSelector("#log .stats");
    out.logbook = { stats: await count(page, "#log .stat"), hours: await count(page, "#log .hours i"),
      kept: await page.$$eval("#log .stat .label", (l) => l.map((x) => x.textContent)) };
    await tab(page, "scan");
    await page.waitForSelector("#scan .sc-state");
    out.scanner = { said: await text(page, "#scan .sc-state p"), button: await page.$eval("#btn-scan", (b) => b.hidden), band: await count(page, "#scan .sc-band") };
    await page.close();
    return out;
  },

  async follow(browser, errors) {
    const page = await open(browser, "desktop", "/", errors), out = {};
    await tab(page, "board");
    await page.waitForSelector("table.board tbody tr[data-hex]");
    out.picked = await page.evaluate(() => { const r = [...document.querySelectorAll("table.board tbody tr[data-hex]")].pop(); r.click(); return r.dataset.hex; });
    await page.waitForFunction(() => document.getElementById("h-pin") && !document.getElementById("h-pin").hidden, null, { timeout: 8000 });
    out.view = await page.evaluate(() => document.querySelector("nav button.active").dataset.view);
    out.followed = await page.evaluate(() => (document.querySelector("#s-craft g.craft.hero") || { dataset: {} }).dataset.hex);
    out.track = await count(page, "#s-trails .trk polyline, #s-trails .hist circle");
    await page.click("#h-sil .about-btn");
    await page.waitForSelector("#about[open] .ab-here p", { timeout: 8000 });
    out.about = await page.evaluate(() => ({ type: document.querySelector("#h-sil .about-btn").dataset.about, name: document.getElementById("ab-title").textContent.trim(),
      lines: document.querySelectorAll("#about .ab-here p").length, pinned: !document.getElementById("h-pin").hidden }));
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => !document.getElementById("about").open, null, { timeout: 3000 });
    await page.click("#hero");
    await page.waitForFunction(() => !document.getElementById("h-pin") || document.getElementById("h-pin").hidden, null, { timeout: 8000 });
    out.released = true;
    await page.close();
    return out;
  },

  async cardDivider(browser, errors) {
    const page = await open(browser, "desktop", "/?density=detailed", errors), out = {};
    const widths = () => page.evaluate(() => Object.fromEntries(["hero", "scope", "mini-board"].map((id) => [id, Math.round(document.getElementById(id).getBoundingClientRect().width)])));
    const middle = async () => { const r = await page.locator("#card-split").boundingBox(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; };
    out.before = await widths();
    const m = await middle();
    await page.mouse.move(m.x, m.y);
    await page.mouse.down();
    await page.mouse.move(m.x + 100, m.y, { steps: 5 });
    await page.mouse.up();
    out.after = await widths();
    await page.reload();
    await page.waitForSelector("#s-craft g.craft", { state: "attached", timeout: 15000 });
    out.reloaded = await widths();
    const m2 = await middle();
    await page.mouse.dblclick(m2.x, m2.y);
    await page.waitForTimeout(400);
    out.reset = await widths();
    const m3 = await middle();
    await page.mouse.move(m3.x, m3.y);
    await page.mouse.down();
    await page.mouse.move(m3.x + 900, m3.y, { steps: 8 });
    await page.mouse.up();
    out.toolsFit = await page.evaluate(() => {
      const scope = document.getElementById("scope").getBoundingClientRect();
      return [...document.querySelectorAll("#scope .scope-tools > *")].filter((e) => e.offsetWidth)
        .every((e) => e.getBoundingClientRect().right <= scope.right + 0.5 && e.getBoundingClientRect().left >= scope.left - 0.5);
    });
    // a width measured while hidden must not come back as Infinity%
    const kept = () => page.evaluate(() => ({ leftW: document.getElementById("view-now").style.getPropertyValue("--left-w"),
      hero: Math.round(document.getElementById("hero").getBoundingClientRect().width),
      strip: Math.round(document.getElementById("strip").getBoundingClientRect().width), row: document.getElementById("view-now").clientWidth }));
    out.set = await kept();
    await tab(page, "board");
    await tab(page, "now");
    await page.click('#scope-seg button[data-mode="map"]');
    await page.waitForFunction(() => document.getElementById("scope").classList.contains("map"));
    await page.click("#btn-heat");
    await page.waitForTimeout(500);
    out.heated = await kept();
    await page.click("#btn-heat");
    await page.click('#scope-seg button[data-mode="radar"]');
    await page.waitForTimeout(500);
    out.back = await kept();
    // a kept width too narrow for this window
    await page.evaluate(() => { for (const k of Object.keys(localStorage)) if (k.startsWith("cloudwall.cardWidth.")) localStorage.setItem(k, "5"); });
    await page.reload();
    await page.waitForSelector("#s-craft g.craft", { state: "attached", timeout: 15000 });
    out.least = await page.evaluate(() => document.getElementById("hero").getBoundingClientRect().width / parseFloat(getComputedStyle(document.documentElement).fontSize));
    await page.close();
    return out;
  },

  async controls(browser, errors) {
    const tiles = [], page = await open(browser, "desktop", "/", errors, null, fakeTiles(tiles)), out = {};
    const scope = () => page.evaluate(() => document.getElementById("scope").className);
    out.buttons = await page.evaluate(() => [...document.querySelectorAll("#scope-seg button")].map((b) => b.dataset.mode));
    await page.click('#scope-seg button[data-mode="radar"]');
    await page.waitForFunction(() => !document.getElementById("scope").classList.contains("map"));
    out.icons = await page.evaluate(() => [...document.querySelectorAll("#s-craft path.blip")].every((p) => (p.getAttribute("d") || "").length > 20));
    out.ranges = await count(page, "#range-seg button");
    await page.click('#style-seg button[data-style="atc"]');
    await page.waitForFunction(() => document.getElementById("scope").classList.contains("atc"));
    out.atc = { scope: await scope(), status: await count(page, "#radar text.ssa tspan"), blocks: await count(page, "#s-tags .tag") };
    await page.click('#style-seg button[data-style="chart"]');
    await page.waitForFunction(() => !document.getElementById("scope").classList.contains("atc"));
    await page.click('#scope-seg button[data-mode="map"]');
    await page.waitForFunction(() => document.getElementById("scope").classList.contains("map"));
    await page.waitForSelector("#s-tags g.craft .tag", { state: "attached" });
    await page.waitForSelector("#s-base image", { state: "attached" });
    const mapFacts = () => page.evaluate(() => ({
      layers: [...new Set([...document.querySelectorAll("#s-base image")].map((i) => i.getAttribute("href").split("/")[1]))].sort(),
      names: [...document.querySelectorAll("#s-tags .tag")].map((t) => t.textContent).filter(Boolean),
      lines: [...document.querySelectorAll("#s-tags .tag-sub")].map((t) => t.textContent).filter(Boolean),
      box: document.getElementById("radar").getAttribute("viewBox"), home: document.querySelectorAll("#radar .map-home").length,
      note: (document.querySelector("#radar .map-note text") || {}).textContent || "" }));
    out.map = await mapFacts();
    await page.click('#mapstyle-seg button[data-map="streets"]');
    await page.waitForFunction(() => [...document.querySelectorAll("#s-base image")].some((i) => i.getAttribute("href").startsWith("tiles/streets/")));
    out.streets = (await mapFacts()).layers;
    await page.click("#btn-heat");
    await page.waitForSelector("#s-heat image", { state: "attached", timeout: 20000 });
    out.heat = await page.evaluate(() => ({ pressed: document.getElementById("btn-heat").getAttribute("aria-pressed"), drawn: document.querySelectorAll("#s-heat image").length }));
    await page.click('#heat-by button[data-by="height"]');
    await page.waitForSelector("#s-heat.by-height image", { state: "attached", timeout: 10000 });
    out.byHeight = true;
    await page.click('#heat-by button[data-by="count"]');
    await page.click("#btn-heat");
    await page.waitForFunction(() => !document.querySelector("#s-heat image"));
    await page.click('#scope-seg button[data-mode="sky"]');
    await page.waitForFunction(() => document.getElementById("scope").classList.contains("sky") && document.querySelector("#radar .ring.horizon"));
    out.sky = await page.evaluate(() => ({ box: document.getElementById("radar").getAttribute("viewBox"), tiles: document.querySelectorAll("#s-base image").length,
      tools: getComputedStyle(document.querySelector("#scope .scope-tools")).display, legend: (document.querySelector("#radar .legend") || {}).textContent || "" }));
    await page.click('#scope-seg button[data-mode="radar"]');
    await page.waitForFunction(() => !document.getElementById("scope").matches(".map, .sky, .atc") && document.querySelector("#radar .beyond"));
    out.radarFills = await page.evaluate(() => {
      const svg = document.getElementById("radar"), [, , w, h] = svg.getAttribute("viewBox").split(" ").map(Number), r = svg.getBoundingClientRect();
      return Math.abs(w / h - r.width / r.height) < 0.02;
    });
    out.backToRadar = true;
    await page.click("#btn-key");
    await page.waitForSelector("#scope-key li");
    out.key = await page.evaluate(() => [...document.querySelectorAll("#scope-key li span")].map((s) => s.textContent));
    await page.click("#scope-key [data-key-close]");
    out.keyClosed = await page.evaluate(() => document.getElementById("scope-key").hidden);
    const night = () => page.evaluate(() => document.body.classList.contains("night"));
    const before = await night(), seen = new Set([before]);
    await page.click("#btn-settings");
    for (const m of ["on", "off", "auto"]) { await page.click(`#settings-menu [data-night="${m}"]`); seen.add(await night()); }
    out.nightChanges = seen.size === 2;
    out.nightPressed = await page.evaluate(() => [...document.querySelectorAll("#settings-menu [aria-pressed=true]")].map((b) => b.dataset.night || "sound-" + b.dataset.sound));
    await page.keyboard.press("Escape");
    out.settingsCloses = await page.evaluate(() => document.getElementById("settings-menu").hidden && document.activeElement.id === "btn-settings");
    await page.click("#station");
    out.places = await count(page, "#place-menu .pm-row");
    await page.click("#pm-add");
    await page.waitForSelector("#loc-dialog[open]");
    await page.fill("#loc-q", "98683");
    await page.waitForFunction(() => !document.getElementById("loc-save").disabled, null, { timeout: 8000 });
    out.located = { where: await text(page, "#loc-where"), airports: await count(page, "#loc-airports input") };
    await page.click("#loc-cancel");
    await page.close();
    return out;
  },

  async kiosk(browser, errors) {
    // smallest font as a share of screen height; .attrib and .seq (repeated by the radar) left out
    const smallest = (page) => page.evaluate(() => {
      const H = innerHeight, out = { html: 1, radar: 1, where: "" };
      for (const e of document.querySelectorAll("body *")) {
        if (e.closest("svg, .attrib, .seq") || !e.offsetParent) continue;
        if (![...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) continue;
        const f = parseFloat(getComputedStyle(e).fontSize) / H;
        if (f < out.html) { out.html = f; out.where = `${e.className || e.tagName}: ${e.textContent.trim().slice(0, 30)}`; }
      }
      const svg = document.getElementById("radar"), k = Math.min(svg.clientWidth, svg.clientHeight) / 224;
      if (!k) return out;                             // the card alone: no radar
      for (const t of svg.querySelectorAll("#s-tags :is(.tag, .tag-sub), .compass, .apt-label")) {
        if (!t.textContent || t.style.display === "none" || getComputedStyle(t).display === "none") continue;
        out.radar = Math.min(out.radar, (parseFloat(getComputedStyle(t).fontSize) * k) / H);
      }
      return out;
    });
    let page = await open(browser, "kiosk", "/kiosk", errors);
    const out = {};
    out.layout = await page.evaluate(() => document.documentElement.className);
    out.simple = await page.evaluate(() => document.body.classList.contains("d-simple"));
    out.card = await count(page, "#hero .k-card");
    out.scopeShown = await page.evaluate(() => getComputedStyle(document.getElementById("scope")).display !== "none");
    out.radarDrawn = await count(page, "#s-craft g.craft");
    out.tabsShown = await page.evaluate(() => getComputedStyle(document.querySelector("nav")).display !== "none");
    out.caption = await page.evaluate(() => [...document.querySelectorAll("#k-cap > *")].map((e) => e.textContent));
    out.smallest = await smallest(page);
    await page.close();
    page = await open(browser, "kiosk", "/kiosk?density=detailed&view=radar", errors);
    out.scope = await page.evaluate(() => document.getElementById("scope").className);
    out.onScope = await count(page, "#s-craft g.craft");
    out.detailedCard = await count(page, "#hero .k-card");
    out.queue = await count(page, "#hero .q-row");
    out.detailedSmallest = await smallest(page);
    out.labelsInside = await page.evaluate(() => {
      const svg = document.getElementById("radar"), r = svg.getBoundingClientRect(), bad = [];
      for (const t of svg.querySelectorAll("#s-tags :is(.tag, .tag-sub)")) {
        if (t.style.display === "none" || !t.textContent) continue;
        const q = t.getBoundingClientRect();
        if (t.getAttribute("x") == null || q.left < r.left - 2 || q.right > r.right + 2 || q.top < r.top - 2 || q.bottom > r.bottom + 2) bad.push(t.textContent);
      }
      return bad;
    });
    await page.close();
    page = await open(browser, "kiosk", "/kiosk", errors, (state) => {
      const a = state.aircraft.find((x) => x.route && x.route.plausible && x.known && !x.on_ground);
      if (a) { state.hero = a; state.emergency = []; }
    });
    out.routeCraft = await page.evaluate(() => {
      const line = document.querySelector("#hero .k-line"), c = line && line.querySelector(".k-craft svg");
      if (!c) return null;
      const l = line.getBoundingClientRect(), r = c.getBoundingClientRect();
      return { inside: r.left >= l.left - 1 && r.right <= l.right + 1, share: r.width / l.width };
    });
    await page.close();
    return out;
  },

  async kioskMap(browser, errors) {
    const page = await open(browser, "kiosk", "/kiosk", errors, (state) => { state.kiosk.view = "map"; }, fakeTiles()), out = {};
    await page.waitForFunction(() => document.getElementById("scope").classList.contains("map"));
    out.onMap = await count(page, "#s-craft g.craft");
    await page.close();
    return out;
  },

  async glance(browser, errors) {
    const out = {};
    let page = await open(browser, "desktop", "/?density=detailed", errors);
    await page.waitForTimeout(1500);
    out.axis = await page.evaluate(() => ({ marks: document.querySelectorAll("#strip .tl.axis .tl-ev").length,
      inside: [...document.querySelectorAll("#strip .tl.axis .tl-ev")].every((e) => { const t = e.closest(".tl-track").getBoundingClientRect(), r = e.getBoundingClientRect(); return r.left >= t.left - 1 && r.left <= t.right + 1; }) }));
    await page.close();
    page = await open(browser, "desktop", "/?density=simple", errors);
    out.line = await page.evaluate(() => [...document.querySelectorAll("#strip .tl.line .tl-e")].map((e) => e.textContent.trim()));
    await page.close();
    page = await open(browser, "kiosk", "/kiosk", errors);
    out.kioskLine = await count(page, "#next-line .tl-e");
    await page.close();
    // a stalled feed: the same positions every answer, 25 s old and ageing
    let frozen = null, frozenAt = 0;
    page = await open(browser, "desktop", "/", errors, (state) => {
      if (!frozen) { frozen = JSON.stringify(Object.assign(state, { status: { ...state.status, updated: state.now - 25 } })); frozenAt = Date.now(); }
      const again = JSON.parse(frozen);
      for (const k of Object.keys(state)) delete state[k];
      Object.assign(state, again, { now: again.now + (Date.now() - frozenAt) / 1000 });
    });
    await page.waitForTimeout(1200);
    out.old = await page.evaluate(async () => {
      const t = document.querySelector("#mini-board [data-until]"), was = t && t.textContent;
      await new Promise((r) => setTimeout(r, 4300));         // two more server answers
      return { stale: document.body.classList.contains("stale"), note: document.getElementById("link").textContent,
        stopped: !t || t.textContent === was };
    });
    await page.close();
    page = await open(browser, "desktop", "/", errors, (state) => { if (state.hero) state.hero.coasting = state.now - 12; const a = state.hero && state.aircraft.find((x) => x.hex === state.hero.hex); if (a) a.coasting = state.now - 12; });
    await page.waitForTimeout(1200);
    out.estimated = await page.evaluate(() => ({ chip: document.getElementById("h-est") && !document.getElementById("h-est").hidden ? document.getElementById("h-est").textContent : "",
      faded: !!document.querySelector("#s-craft g.craft.hero.coasting") }));
    await page.close();
    // quiet hours with nothing near
    page = await open(browser, "kiosk", "/kiosk?quiet=00:00-23:59", errors, (state) => {
      state.aircraft = state.aircraft.filter((a) => a.dist > 3 && !(a.cpa_s > 0 && a.cpa_s < 90 && a.cpa_nm <= state.tracking.overhead_nm)); });
    await page.waitForTimeout(1500);
    out.hushed = await page.evaluate(() => document.body.classList.contains("hush"));
    await page.mouse.click(500, 300);
    await page.waitForTimeout(500);
    out.woken = await page.evaluate(() => !document.body.classList.contains("hush"));
    await page.close();
    return out;
  },

  async wide(browser, errors) {
    const out = {};
    let page = await open(browser, "wide", "/?density=detailed", errors);
    await page.evaluate(() => { const r = document.querySelector("#mini-board .tr[data-hex]"); if (r) r.click(); });
    await page.waitForTimeout(2500);
    out.card = await page.evaluate(() => {
      const card = document.getElementById("hero").getBoundingClientRect(), parts = [...document.querySelectorAll("#hero > *")].filter((e) => e.offsetHeight);
      const overlaps = [];
      for (let i = 1; i < parts.length; i++) {
        const a = parts[i - 1].getBoundingClientRect(), b = parts[i].getBoundingClientRect();
        if (a.bottom > b.top + 1) overlaps.push(`${parts[i - 1].className} over ${parts[i].className}`);
      }
      const last = parts[parts.length - 1].getBoundingClientRect(), pad = parseFloat(getComputedStyle(document.getElementById("hero")).paddingBottom);
      return { overlaps, inside: last.bottom <= card.bottom + 1, slack: Math.round(card.bottom - pad - last.bottom) };
    });
    out.radar = await page.evaluate(() => { const s = document.getElementById("scope"), r = document.getElementById("radar");
      const pad = parseFloat(getComputedStyle(s).paddingTop) + parseFloat(getComputedStyle(s).paddingBottom);
      return Math.round(s.clientWidth - (s.clientHeight - pad)); });          // spare width beside the disc, px
    await page.close();
    page = await open(browser, "wide", "/?density=simple", errors);
    await page.waitForTimeout(1500);
    out.simple = await page.evaluate(() => { const n = document.getElementById("notes"), s = document.getElementById("scope");
      return { notes: n.offsetWidth > 0 && n.getBoundingClientRect().left > s.getBoundingClientRect().right, rows: n.querySelectorAll(".n-row").length }; });
    await page.close();
    return out;
  },

  async compass(browser, errors) {
    const page = await open(browser, "phone", "/#around", errors, null, (p) => p.addInitScript(() => localStorage.setItem("cloudwall.scope", "sky"))), out = {};
    await page.context().grantPermissions(["accelerometer", "gyroscope", "magnetometer"]);
    await page.$eval("#scope", (e) => e.scrollIntoView());
    await page.waitForSelector("#radar .ring.horizon", { state: "attached" });
    out.before = await page.evaluate(() => document.querySelector("#radar .legend").textContent);
    await page.tap("#btn-compass");
    await page.waitForFunction(() => document.getElementById("btn-compass").getAttribute("aria-pressed") === "true");
    // flat, top toward ENE (Android: alpha counts anticlockwise)
    for (let i = 0; i < 6; i++) {
      await page.evaluate(() => window.dispatchEvent(new DeviceOrientationEvent("deviceorientationabsolute", { alpha: 300, beta: 5, gamma: 0, absolute: true })));
      await page.waitForTimeout(80);
    }
    await page.waitForFunction(() => /Facing/.test(document.querySelector("#radar .legend").textContent));
    out.after = await page.evaluate(() => document.querySelector("#radar .legend tspan").textContent);
    out.north = await page.evaluate(() => { const n = document.querySelector("#radar .compass.north"); return Math.round(Math.atan2(+n.getAttribute("x"), -(+n.getAttribute("y") - 2)) * 180 / Math.PI); });
    await page.tap("#btn-compass");
    await page.waitForFunction(() => !/Facing/.test(document.querySelector("#radar .legend").textContent));
    out.off = true;
    return out;
  },

  async centre(browser, errors) {
    const home = (await (await fetch(BASE + "/api/state")).json()).home, out = {};
    const at = (nmEast) => ({ latitude: home.lat, longitude: home.lon + nmEast / (60 * Math.cos(home.lat * Math.PI / 180)) });
    const page = await open(browser, "phone", "/#around", errors, null, async (p) => {
      await p.context().grantPermissions(["geolocation"]);
      await p.context().setGeolocation(at(3));
    });
    await page.waitForSelector("#radar .me-mark", { state: "attached" });
    out.pressed = await page.getAttribute("#btn-here", "aria-pressed");
    out.legend = await page.evaluate(() => document.querySelector("#radar .legend").textContent);
    out.homeX = await page.evaluate(() => { const t = document.querySelector("#radar .home-label"); return t ? +t.getAttribute("x") : null; });
    out.words = await page.evaluate(() => document.getElementById("view-around").innerText.replace(/\s+/g, " "));
    await page.tap("#btn-here");
    await page.waitForFunction(() => !document.querySelector("#radar .me-mark"));
    out.offLegend = await page.evaluate(() => (document.querySelector("#radar .legend") || {}).textContent || "");
    out.offPressed = await page.getAttribute("#btn-here", "aria-pressed");
    await page.tap("#btn-here");
    await page.waitForSelector("#radar .me-mark", { state: "attached" });
    await page.context().setGeolocation(at(500));
    await page.waitForFunction(() => document.getElementById("here-note").textContent);
    out.far = await page.evaluate(() => ({ note: document.getElementById("here-note").textContent, me: !!document.querySelector("#radar .me-mark") }));
    await page.close();
    return out;
  },

  // a car driven out of every watched place: the sky around it, on the same page, and home's again once back
  async followCar(browser, errors) {
    const home = (await (await fetch(BASE + "/api/state")).json()).home, out = { loads: 0, asked: [] };
    const at = (nmSouth) => ({ latitude: home.lat - nmSouth / 60, longitude: home.lon });
    let seen = null;
    const page = await open(browser, "car", "/#around", errors, null, async (p) => {
      await p.context().grantPermissions(["geolocation"]);
      await p.context().setGeolocation(at(2));
      await p.addInitScript(() => localStorage.setItem("cloudwall.scope", "radar"));
      await p.route("**/maps/*.json", (r) => r.fulfill({ json: {} }));          // only Portland has one
      p.on("load", () => { out.loads += 1; });
      p.on("request", (r) => { const u = new URL(r.url()); if (/api\/(weather|logbook)$/.test(u.pathname)) out.asked.push(u.searchParams.get("place")); });
      p.on("response", async (r) => { if (r.url().includes("/api/state")) { try { seen = await r.json(); } catch (e) { /* page gone */ } } });
    });
    const until = async (want) => { for (let i = 0; i < 120 && !(seen && want(seen)); i++) await page.waitForTimeout(100);
      return { place: seen.place, following: seen.following, from: seen.observer && seen.observer.from, aircraft: seen.aircraft.length > 0, places: seen.places.length }; };
    out.home = await until((s) => s.observer);
    await page.context().setGeolocation(at(60));
    out.away = await until((s) => s.following && s.aircraft.length);
    await page.waitForFunction(() => /Around you/.test(document.getElementById("station").textContent), null, { timeout: 5000 });
    await page.waitForSelector("#radar .me-mark", { state: "attached" });
    out.homeMarks = await count(page, "#radar .home-label");
    out.note = await text(page, "#here-note");
    out.asked = [];
    await tab(page, "log");
    await page.waitForSelector("#log .stats");
    await page.waitForTimeout(300);
    out.logbookFrom = [...new Set(out.asked)];
    await page.click("#station");
    out.menu = await page.evaluate(() => { const b = document.getElementById("pm-follow"); return { checked: b.getAttribute("aria-checked"), words: b.querySelector("span").textContent }; });
    await page.keyboard.press("Escape");
    await page.context().setGeolocation(at(1));
    out.back = await until((s) => !s.following && s.observer && s.observer.from === "you");
    out.station = await page.evaluate(() => new Promise((r) => { const t = setInterval(() => { const s = document.getElementById("station").textContent; if (!/Around/.test(s)) { clearInterval(t); r(s); } }, 50); }));
    await page.close();
    return out;
  },

  // measured from the phone; on to the place that watches where it is, unless one is chosen by hand
  async followPlace(browser, errors) {
    const places = (await (await fetch(BASE + "/api/state")).json()).places, out = { asked: [] };
    const van = places.find((p) => p.id === "vancouver"), home = places.find((p) => p.id !== "vancouver");
    let seen = null;
    const page = await open(browser, "phone", "/#around", errors, null, async (p) => {
      await p.context().grantPermissions(["geolocation"]);
      await p.context().setGeolocation({ latitude: van.lat + 8 / 60, longitude: van.lon });     // inside Vancouver's, at home's edge
      p.on("request", (r) => { if (r.url().includes("/api/state")) out.asked.push(new URL(r.url()).searchParams.get("at")); });
      p.on("response", async (r) => { if (r.url().includes("/api/state")) { try { seen = (await r.json()).observer; } catch (e) { /* page gone */ } } });
    });
    const station = () => text(page, "#station");
    await page.waitForFunction(() => /Vancouver/.test(document.getElementById("station").textContent), null, { timeout: 15000 });
    await page.waitForSelector("#radar .me-mark", { state: "attached" });
    // the page reloads into the place: its first answer comes before the phone has said where it is
    for (let i = 0; i < 100 && !(seen && seen.from === "you"); i++) await page.waitForTimeout(100);
    out.followed = { station: await station(), by: await page.evaluate(() => localStorage.getItem("cloudwall.placeBy")), seen };
    await page.click("#station");
    out.menu = await page.evaluate(() => ({ follow: document.getElementById("pm-follow").getAttribute("aria-checked"),
      checked: [...document.querySelectorAll("#place-menu [aria-checked=true]")].length }));
    await page.click(`#place-menu button[data-place="${home.id}"]`);
    await page.waitForFunction(() => !/Vancouver/.test(document.getElementById("station").textContent), null, { timeout: 15000 });
    await page.waitForFunction(() => /watches where you are/.test(document.getElementById("here-note").textContent), null, { timeout: 15000 });
    out.byHand = { station: await station(), note: await text(page, "#here-note"), by: await page.evaluate(() => localStorage.getItem("cloudwall.placeBy")) };
    await page.click("#station");
    await page.click("#pm-follow");
    await page.waitForFunction(() => /Vancouver/.test(document.getElementById("station").textContent), null, { timeout: 15000 });
    out.again = await station();
    await page.goto(BASE + "/?place=vancouver#around");
    await page.waitForSelector("#radar .me-mark", { state: "attached" });
    await page.click("#station");
    await page.click("#pm-follow");
    await page.waitForURL((url) => !url.searchParams.has("place"));
    await page.waitForSelector("#radar .me-mark", { state: "attached" });
    out.auto = await page.evaluate(() => localStorage.getItem("cloudwall.placeBy"));
    await page.close();
    return out;
  },

  // a place kept from before the menu said how it was chosen; storage that refuses writes; a device that
  // can only tell roughly where it is
  async followEdges(browser, errors) {
    const places = (await (await fetch(BASE + "/api/state")).json()).places, out = {};
    const van = places.find((p) => p.id === "vancouver"), home = places.find((p) => p.id !== "vancouver");
    const at = (p, where, accuracy = 30) => p.context().grantPermissions(["geolocation"])
      .then(() => p.context().setGeolocation({ latitude: where.lat, longitude: where.lon, accuracy }));
    const loads = (p) => { const n = { loads: 0 }; p.on("framenavigated", (f) => { if (f === p.mainFrame()) n.loads++; }); return n; };
    const inVan = { lat: van.lat + 8 / 60, lon: van.lon };
    const watching = (page) => page.waitForFunction(() => /Vancouver watches where you are/.test(document.getElementById("here-note").textContent), null, { timeout: 15000 });
    for (const [name, setup] of [
      ["kept", (p) => p.addInitScript((id) => { localStorage.setItem("cloudwall.place", id); localStorage.removeItem("cloudwall.placeBy"); }, home.id)],
      ["blocked", (p) => p.addInitScript(() => { Storage.prototype.setItem = () => { throw new Error("blocked"); }; })],
    ]) {
      let n = null;
      const page = await open(browser, "phone", "/#around", errors, null, async (p) => { await setup(p); await at(p, inVan); n = loads(p); });
      await watching(page);
      await page.waitForTimeout(2500);
      out[name] = { station: await text(page, "#station"), loads: n.loads };
      await page.close();
    }
    const page = await open(browser, "phone", "/#around", errors, null, async (p) => { await p.clock.install(); await at(p, home, 5000); });
    await page.clock.fastForward(31000);
    await page.waitForFunction(() => document.getElementById("here-note").textContent, null, { timeout: 15000 });
    out.rough = await text(page, "#here-note");
    await page.click("#here-note");
    out.tapped = await text(page, "#here-note");
    await page.close();
    return out;
  },

  // the server's answers are stood in for: the demo has no owner
  async ownerPlace(browser, errors) {
    const seen = [], page = await open(browser, "desktop", "/", seen), out = { asked: [] };
    let refused = false;
    await page.route("**/api/places", (route) => {
      out.asked.push("places");
      if (!refused) { refused = true; return route.fulfill({ status: 403, contentType: "application/json", body: JSON.stringify({ error: "Only the owner can set up places", sign_in: true }) }); }
      return route.fulfill({ contentType: "application/json", body: JSON.stringify({ place: { id: "cabin" } }) });
    });
    await page.route("**/api/admin/signin", (route) => {
      const ok = JSON.parse(route.request().postData()).password === "hunter2";
      out.asked.push(ok ? "signin" : "wrong");
      return route.fulfill({ status: ok ? 200 : 403, contentType: "application/json", body: JSON.stringify(ok ? { ok: true } : { error: "That isn't the owner's password" }) });
    });
    await page.click("#station");
    await page.click("#pm-add");
    await page.fill("#loc-q", "45.60, -122.50");
    await page.waitForSelector("#loc-save:not([disabled])");
    out.before = await page.isVisible("#loc-password");
    await page.click("#loc-save");
    await page.waitForSelector("#loc-password", { state: "visible" });
    out.open = await page.evaluate(() => document.getElementById("loc-dialog").open);
    out.button = await text(page, "#loc-save");
    await page.fill("#loc-password", "wrong");
    await page.click("#loc-save");
    await page.waitForFunction(() => document.getElementById("loc-error").textContent);
    out.wrong = await text(page, "#loc-error");
    await page.fill("#loc-password", "hunter2");
    await Promise.all([page.waitForEvent("framenavigated"), page.click("#loc-save")]);
    out.place = await page.evaluate(() => localStorage.getItem("cloudwall.place"));
    await page.close();
    // the 403s asked for aren't faults
    errors.push(...seen.filter((e) => !/^403 \/api\/(places|admin\/signin)$/.test(e) && !/status of 403/.test(e)));
    return out;
  },

  // Look up first, each screen without scrolling; the board and weather from Around
  async phone(browser, errors) {
    const out = { fit: {} };
    for (const size of ["phone", "phoneMax", "phoneSE", "phoneLand"]) {
      const page = await open(browser, size, "/", errors, seeable(1));
      await page.waitForTimeout(400);
      const look = await page.evaluate(() => ({ bottom: document.getElementById("lk-first").getBoundingClientRect().bottom,
        nav: document.querySelector("nav").getBoundingClientRect().top, more: !!document.querySelector("#lk-more #hero") }));
      await tab(page, "around");
      await page.waitForSelector("#ar-radar #s-craft g.craft", { state: "attached" });
      await page.waitForTimeout(400);
      const around = await page.evaluate(() => ({ over: document.documentElement.scrollHeight - innerHeight,
        radar: Math.round(document.getElementById("radar").getBoundingClientRect().height) }));
      out.fit[size] = { lookFits: look.bottom <= look.nav + 1, more: look.more, ...around };
      await page.close();
    }
    const page = await open(browser, "phone", "/", errors, seeable(2));
    out.layout = await page.evaluate(() => document.documentElement.className);
    out.tabs = await page.evaluate(() => [...document.querySelectorAll("nav button")].filter((b) => b.offsetParent).map((b) => b.dataset.view));
    out.first = await page.evaluate(() => ({ view: document.querySelector("nav button.active").dataset.view, flight: document.getElementById("lk-flight").textContent,
      type: document.getElementById("lk-type").textContent, where: document.getElementById("lk-where").textContent, n: document.querySelectorAll(".lk-dot").length }));
    await page.click('.lk-step[data-step="1"]');
    await page.waitForFunction((was) => document.getElementById("lk-flight").textContent !== was, out.first.flight);
    out.stepped = { flight: await text(page, "#lk-flight"), on: await shownDot(page) };
    await tab(page, "around");
    await page.click("#ar-all");
    await page.waitForSelector("#view-board.active .pboard .pb-row[data-hex]");
    out.boardTab = await page.evaluate(() => document.querySelector("nav button.active").dataset.view);
    out.boardRows = await count(page, ".pboard .pb-row[data-hex]");
    // not the one Look up shows first, which it asks for anyway
    const hex = await page.evaluate(() => {
      const first = document.querySelector(".lk-dot"), rows = [...document.querySelectorAll(".pboard .pb-row[data-hex]")];
      return (rows.find((r) => !first || r.dataset.hex !== first.dataset.look) || rows[0]).dataset.hex;
    });
    // Look up asks for the one it shows whole: the one tapped
    const shown = page.waitForRequest((r) => r.url().includes("/api/state") && new URL(r.url()).searchParams.get("show") === hex, { timeout: 8000 }).then(() => true, () => false);
    await clickFirst(page, `.pboard .pb-row[data-hex="${hex}"]`);
    await page.waitForSelector("#view-look.active");
    await page.waitForFunction((h) => (document.getElementById("lk-flight").textContent || "") && new URLSearchParams(location.hash.slice(1)).get("flight") === h, hex, { timeout: 8000 });
    out.picked = await page.evaluate(() => ({ view: document.querySelector("nav button.active").dataset.view, card: document.getElementById("hero").offsetHeight }));
    out.picked.shown = await shown;
    await tab(page, "around");
    out.picked.around = await text(page, ".ar-next .label");
    await page.close();
    // nothing to see
    const none = await open(browser, "phone", "/", errors, (state) => { state.look = []; state.emergency = []; state.pinned = null; });
    await none.waitForSelector("#lk-none:not([hidden])");
    out.none = await text(none, "#lk-none h1");
    await none.close();
    return out;
  },

  // two fingers zoom the radar closer than the tracking radius, and back; the page itself doesn't zoom
  async pinch(browser, errors) {
    const page = await open(browser, "phone", "/#around", errors), out = {};
    await page.waitForSelector("#ar-radar #radar .ring", { state: "attached" });
    const box = await page.locator("#radar").boundingBox(), cx = box.x + box.width / 2, cy = box.y + box.height / 2;
    const touch = await touches(page);
    const pinch = async (from, to) => {
      await touch("touchStart", [[cx - from, cy], [cx + from, cy]]);
      for (let i = 1; i <= 8; i++) { const d = from + (to - from) * i / 8; await touch("touchMove", [[cx - d, cy], [cx + d, cy]]); await page.waitForTimeout(25); }
      await touch("touchEnd", []);
      await page.waitForTimeout(400);
      return page.evaluate(() => ({ range: localStorage.getItem("cloudwall.range"), on: document.querySelector("#range-seg button.on").textContent,
        rings: [...document.querySelectorAll("#radar .ring:not(.oh)")].length, scale: visualViewport.scale }));
    };
    out.in = await pinch(20, 110);
    out.out = await pinch(110, 22);
    // two fingers on what the radar redraws, dragged off it together: the next pinch still zooms
    await touch("touchStart", [[cx - 40, cy], [cx + 40, cy]]);
    out.redrawn = await page.evaluate(([xs, y]) => xs.map((x) => document.elementFromPoint(x, y))
      .filter((e) => e && e.id !== "radar" && e.closest("#radar")).map((e) => e.remove()).length, [[cx - 40, cx + 40], cy]);
    const down = Math.min(box.height / 2 + 20, page.viewportSize().height - cy - 2);
    for (let i = 1; i <= 8; i++) { await touch("touchMove", [[cx - 40, cy + down * i / 8], [cx + 40, cy + down * i / 8]]); await page.waitForTimeout(25); }
    await touch("touchEnd", []);
    await page.waitForTimeout(300);
    out.after = await pinch(20, 110);
    await page.close();
    return out;
  },

  // a car's screen, driving east: where to look is said from the way it's going, and the sky turns with it
  async car(browser, errors) {
    const home = (await (await fetch(BASE + "/api/state")).json()).home, out = { course: [] };
    const page = await open(browser, "car", "/", errors, null, async (p) => {
      await p.context().grantPermissions(["geolocation"]);
      await p.context().setGeolocation({ latitude: home.lat + 0.02, longitude: home.lon });
      await p.addInitScript(() => {
        const real = navigator.geolocation.watchPosition.bind(navigator.geolocation);
        navigator.geolocation.watchPosition = (ok, bad, o) => real((at) => ok({ timestamp: Date.now(),
          coords: { latitude: at.coords.latitude, longitude: at.coords.longitude, accuracy: 10, speed: 25, heading: 90 } }), bad, o);
      });
      p.on("request", (r) => { if (r.url().includes("/api/state")) out.course.push(new URL(r.url()).searchParams.get("course")); });
    });
    await page.waitForFunction(() => /your (left|right)|^Ahead|Behind you|straight up/m.test(document.getElementById("lk-where").innerText), null, { timeout: 15000 });
    out.layout = await page.evaluate(() => document.documentElement.className);
    out.where = await page.evaluate(() => document.querySelector("#lk-where .lk-look b").textContent);
    out.ahead = await count(page, "#lk-strip .lk-facing");
    out.compass = await page.isVisible("#lk-compass");
    out.mark = await page.isVisible(".car-mark");
    await tab(page, "around");
    await page.waitForFunction(() => /Facing E, 090°/.test((document.querySelector("#radar .legend") || {}).textContent || ""), null, { timeout: 15000 });
    out.sky = await page.evaluate(() => document.querySelector("#radar .legend tspan").textContent);
    out.skyCompass = await page.isVisible("#btn-compass");
    out.expiry = await page.evaluate(async () => {
      const { here, travelling, startHere, freshenHere, stopHere } = await import("./js/here.js");
      let send, fail, asked = 0;
      navigator.geolocation.watchPosition = (ok, bad) => { send = ok; fail = bad; asked += 1; return 99; };
      const started = startHere(() => {}, { precise: true });
      const now = Date.now(), coords = { latitude: 45, longitude: -122, accuracy: 20, speed: 25, heading: 90 }, real = Date.now;
      send({ timestamp: now - 55000, coords });                  // kept by the browser: its heading is too old to use
      await started;
      const out = { cached: travelling() };
      fail({ code: 2, PERMISSION_DENIED: 1 });                   // signal lost a while: the last place is kept
      const at = (s) => { Date.now = () => now + s * 1000; freshenHere(); return { asked, placed: !!here.pos }; };
      try {
        out.quiet = at(70);                                      // asked again, still placed
        out.soon = at(80);                                       // not asked again so soon
        send({ timestamp: now - 55000, coords });                // the same reading handed back isn't news
        out.lost = at(130);                                      // two minutes with nothing new: from home, finding again
        out.finding = here.since === Date.now() && here.failed === "";
        send({ timestamp: Date.now(), coords });
        out.recovered = !!here.pos && travelling() === 90;
        // a car's own GPS: slow, then standing and silent for ten minutes, then lost while moving
        const parked = startHere(() => {}, { precise: true, ofCar: true }), from = Date.now(), later = (s) => { Date.now = () => from + s * 1000; freshenHere(); };
        send({ timestamp: from, coords: { ...coords, speed: 2, heading: 180 } });
        await parked;
        const slow = travelling();
        send({ timestamp: from + 1, coords: { ...coords, speed: 0, heading: 182 } });
        later(600);
        out.parked = { slow, placed: !!here.pos, points: travelling() };
        send({ timestamp: Date.now(), coords: { ...coords, speed: 20, heading: 10 } });
        later(620);
        const stale = travelling();
        later(730);
        out.tunnel = { stale, placed: !!here.pos };
        return out;
      } finally { Date.now = real; stopHere(); }
    });
    await page.close();
    return out;
  },

  // Look up by touch: a swipe steps; an emergency comes first, a swipe or Hide puts it aside; the card's
  // About opens the one shown; a slow logo isn't left on the next; long words push, never overlap
  async lookUp(browser, errors) {
    const out = {};
    let page = await open(browser, "phone", "/", errors, seeable(3));
    const first = await text(page, "#lk-flight");
    await swipe(page, "#lk-photo", -200);
    await page.waitForFunction((was) => document.getElementById("lk-flight").textContent !== was, first, { timeout: 5000 }).catch(() => {});
    out.swiped = { on: await shownDot(page), changed: (await text(page, "#lk-flight")) !== first };
    await swipe(page, "#lk-where", 200);
    await page.waitForFunction((was) => document.getElementById("lk-flight").textContent === was, first, { timeout: 5000 }).catch(() => {});
    out.back = await shownDot(page);
    // an update redraws the card under the finger, which lifts off it at the screen's edge
    const where = await page.locator("#lk-where").boundingBox();
    await swipe(page, "#lk-where", 4 - (where.x + where.width / 2), () => page.evaluate(() => { const w = document.getElementById("lk-where"); w.replaceWith(w.cloneNode(true)); }));
    await page.waitForTimeout(200);
    out.redrawn = await shownDot(page);
    await page.click('.lk-step[data-step="1"]');
    const hex = await page.evaluate(() => document.querySelector(".lk-dot.on").dataset.look);
    await page.waitForSelector("#lk-more .about-btn");
    const about = page.waitForRequest((r) => r.url().includes("/api/type") && new URL(r.url()).searchParams.has("hex"));
    await page.evaluate(() => document.querySelector("#lk-more .about-btn").click());
    out.about = { asked: new URL((await about).url()).searchParams.get("hex"), shown: hex };
    await page.close();

    const three = seeable(3);
    const squawk = (state) => {
      three(state);
      const a = lookedAt(state, 1);
      if (!a) return;
      Object.assign(a, { squawk: "7700", emergency: "EMERGENCY 7700", emergency_code: "7700", emergency_title: "Emergency",
        emergency_meaning: "The crew has declared an emergency.", emergency_since: state.now - 75 });
      state.emergency = [a];
    };
    page = await open(browser, "phone", "/", errors, squawk);
    await page.waitForSelector("#lk-trip .lk-em");
    out.emergency = { words: await text(page, "#lk-trip .lk-em b"), pager: await text(page, ".lk-count"),
      card: { emergency: await count(page, "#lk-more #hero.em-card"), flight: await count(page, "#lk-more #hero.hero-card"), hides: await count(page, "#view-look [data-em-hide], #view-look #em-hide") } };
    await page.click('.lk-step[data-step="1"]');
    await page.waitForFunction(() => !document.querySelector("#lk-trip .lk-em"));
    out.emergency.aside = { pager: await text(page, ".lk-count"), red: await page.evaluate(() => document.body.classList.contains("emergency")) };
    await page.click('.lk-step[data-step="1"]');
    await page.waitForTimeout(300);
    out.emergency.aside.on = await shownDot(page);
    await page.click("#em-chip");
    await page.waitForSelector("#lk-trip .lk-em");
    await page.click("#lk-trip [data-em-hide]");
    await page.waitForFunction(() => !document.querySelector("#lk-trip .lk-em"));
    out.emergency.hidden = !(await page.evaluate(() => document.body.classList.contains("emergency")));
    await page.close();

    // the first's logo comes only once the second, which has none, is on screen
    const two = seeable(2);
    const slowLogo = (state) => {
      two(state);
      state.logos = true;
      for (const a of [...state.aircraft, ...state.beyond, state.hero, state.shown]) {
        if (a && a.hex === state.look[0].hex) a.airline_iata = "AS";
        if (a && a.hex === state.look[1].hex) Object.assign(a, { airline_iata: null, callsign: "N123AB" });
      }
    };
    let release;
    const held = new Promise((r) => { release = r; });
    page = await open(browser, "phone", "/", errors, slowLogo, (p) => p.route("**/logos/**", async (route) => {
      await held;
      await route.fulfill({ contentType: "image/png", body: PNG });
    }));
    await page.waitForFunction(() => document.getElementById("lk-logo-img").getAttribute("src") === "logos/AS");
    await page.click('.lk-step[data-step="1"]');
    // Removing src can cancel the request. Deliver the late event even if Chromium cancelled it.
    out.logo = await page.evaluate(() => {
      const img = document.getElementById("lk-logo-img");
      img.dispatchEvent(new Event("load"));
      return document.querySelector(".lk-dot.on") === document.querySelectorAll(".lk-dot")[1]
        && !img.hasAttribute("src") && document.getElementById("lk-logo").hidden;
    });
    release();
    await page.close();

    const one = seeable(1);
    const wordy = (state) => {
      one(state);
      const a = lookedAt(state, 0);
      if (!a) return;
      Object.assign(a, { badges: ["RARE", "NEW TYPE", "NEW AIRLINE", "MILITARY", "HEAVY"], type_name: "Boeing 747-8 Intercontinental Advanced Freighter Conversion",
        airline: "Very Long Name International Air Cargo Holdings", route: { plausible: true, airline: null, flown_nm: 3000, left_nm: 20,
          origin: { iata: "AMS", city: "Amsterdam-Schiphol International Gateway" }, dest: { iata: "PDX", city: "Portland International Airport Terminal" } } });
      state.look[0].sound = { brg: 180, elev: 10, words: "Its sound takes 14 s to reach you: look about 20° ahead of where you hear it." };
    };
    page = await open(browser, "phoneSE", "/", errors, wordy);
    out.long = await page.evaluate(() => ({ first: document.getElementById("lk-first").getBoundingClientRect().bottom,
      more: document.querySelector("#lk-more h2").getBoundingClientRect().top, photo: document.getElementById("lk-photo").getBoundingClientRect().height }));
    await page.close();
    return out;
  },

  // the wall panel keeps the range it was given: two fingers don't zoom it
  async kioskPinch(browser, errors) {
    const asked = [];
    const page = await open(browser, "panel", "/kiosk?view=radar&range=30", errors, null, (p) => p.on("request", (r) => { if (r.url().includes("/api/state")) asked.push(r.url()); }));
    const box = await page.locator("#radar").boundingBox(), cx = box.x + box.width / 2, cy = box.y + box.height / 2;
    const touch = await touches(page);
    const before = asked.length;
    await touch("touchStart", [[cx - 20, cy], [cx + 20, cy]]);
    for (let i = 1; i <= 10; i++) { const d = 20 + 9 * i; await touch("touchMove", [[cx - d, cy], [cx + d, cy]]); await page.waitForTimeout(25); }
    await touch("touchEnd", []);
    await page.waitForTimeout(400);
    const out = await page.evaluate(() => ({ stored: localStorage.getItem("cloudwall.range"), address: new URLSearchParams(location.search).get("range") }));
    // Regular polls continue through a slow gesture on CI. Check their range, not their number.
    await page.waitForRequest((r) => r.url().includes("/api/state"));
    out.ranges = asked.slice(before).map((url) => new URL(url).searchParams.get("range"));
    await page.close();
    return out;
  },

  // turned from a desktop window to a phone's and back, on the Board: the tab shown lit is the one in use
  async resizeTabs(browser, errors) {
    const page = await open(browser, "desktop", "/", errors), lit = () => page.evaluate(() =>
      [...document.querySelectorAll("nav button.active")].filter((b) => getComputedStyle(b).display !== "none").map((b) => b.dataset.view));
    await tab(page, "board");
    const out = { desktop: await lit() };
    await page.setViewportSize({ width: 390, height: 664 });
    await page.waitForFunction(() => document.documentElement.classList.contains("phone"));
    out.phone = await lit();
    out.mark = await page.isVisible(".car-mark");
    await page.setViewportSize({ width: 1600, height: 950 });
    await page.waitForFunction(() => !document.documentElement.classList.contains("phone"));
    out.back = await lit();
    await page.close();
    return out;
  },

  // what a device's browser says of itself
  async screen(browser, errors) {
    const page = watch(await (await browser.newContext(SIZES.phoneMax)).newPage(), errors);
    await page.goto(BASE + "/screen.html");
    await page.waitForFunction(() => /\d+ × \d+/.test(document.body.innerText));
    const out = await page.evaluate(() => ({ heads: [...document.querySelectorAll("h2")].map((h) => h.textContent),
      car: [...document.querySelectorAll("dt")].find((d) => d.textContent === "A car's browser")?.nextElementSibling.textContent }));
    await page.close();
    return out;
  },

  async quiet(browser, errors) {
    const empty = (state) => { state.hero = null; state.overhead = null; state.pinned = null; };
    const out = {};
    for (const [size, path] of [["desktop", "/?density=detailed"], ["kiosk", "/kiosk?density=detailed"]]) {
      const page = await open(browser, size, path, errors, empty), seen = new Set();
      await page.waitForTimeout(2500);
      for (let i = 0; i < 10; i++) {
        seen.add(await page.evaluate(() => { const h = document.getElementById("hero"), t = h.querySelector("h1, .k-kicker, .k-big, .label");
          return ((t && t.textContent) || h.className).trim().slice(0, 24); }));
        await page.click("#hero");
        await page.waitForTimeout(350);
      }
      out[size] = [...seen];
      await page.close();
    }
    const page = await open(browser, "kiosk", "/kiosk", errors, empty);
    await page.waitForTimeout(1500);
    out.radarSlide = { seen: false, drawn: 0, hiddenAfter: null };
    for (let i = 0; i < 10 && !out.radarSlide.seen; i++) {
      if (await page.evaluate(() => document.body.classList.contains("radar-slide"))) {
        await page.waitForTimeout(400);
        out.radarSlide = { seen: true, shown: await page.evaluate(() => getComputedStyle(document.getElementById("scope")).display !== "none"),
          drawn: await count(page, "#s-craft g.craft"), words: await page.evaluate(() => (document.querySelector("#hero .k-onradar h1") || {}).textContent || "") };
        await page.click("#hero"); await page.waitForTimeout(400);
        out.radarSlide.hiddenAfter = await page.evaluate(() => getComputedStyle(document.getElementById("scope")).display === "none");
        break;
      }
      await page.click("#hero"); await page.waitForTimeout(350);
    }
    await page.close();
    // quiet until the panel follows a flight
    const panel = await open(browser, "panel", "/kiosk", errors, (state) => { if (!state.pinned) empty(state); });
    await panel.waitForTimeout(1500);
    out.sideSlide = { seen: false };
    for (let i = 0; i < 10 && !out.sideSlide.seen; i++) {
      if (await count(panel, "#hero .k-side svg.profile")) {
        const tap = await panel.evaluate(() => { const e = document.querySelector("#hero .k-side .pf-craft .pf-hit"); if (!e) return null;
          const r = e.getBoundingClientRect(); return { hex: e.parentNode.dataset.hex, x: r.x + r.width / 2, y: r.y + r.height / 2 }; });
        out.sideSlide = { seen: true, craft: !!tap, fits: await panel.evaluate(() => { const h = document.getElementById("hero"); return h.scrollHeight <= h.clientHeight + 1; }) };
        if (tap) {
          await panel.touchscreen.tap(tap.x, tap.y);
          await panel.waitForSelector("#hero .k-plane", { timeout: 8000 }).catch(() => {});
          out.sideSlide.tapped = await panel.evaluate((hex) => sessionStorage.getItem("cloudwall.pin") === hex && !!document.querySelector("#hero .k-plane"), tap.hex);
        }
        break;
      }
      await panel.click("#hero"); await panel.waitForTimeout(350);
    }
    await panel.close();
    return out;
  },

  async emergency(browser, errors) {
    const squawk = (state) => {
      const a = state.aircraft.find((x) => !x.on_ground);
      if (!a) return;
      Object.assign(a, { squawk: "7700", spc: "7700", emergency: "EMERGENCY 7700", emergency_code: "7700", emergency_title: "Emergency",
        emergency_meaning: "The crew has declared an emergency.", emergency_since: state.now - 75 });
      state.emergency = [a];
    };
    const page = await open(browser, "desktop", "/?radar=atc", errors, squawk), out = {};
    await page.waitForSelector("#hero .em-title");
    out.red = await page.evaluate(() => document.body.classList.contains("emergency"));
    out.title = await text(page, "#hero .em-title");
    out.chip = await text(page, "#em-chip");
    out.onRadar = await page.evaluate(() => [...document.querySelectorAll("#s-tags .tag-top")].map((t) => t.textContent).filter(Boolean));
    await page.click("#em-hide");
    await page.waitForFunction(() => !document.body.classList.contains("emergency"));
    out.hidden = true;
    await page.close();
    return out;
  },

  // "tall": at 950 px which picture the card keeps depends on the aircraft
  async routeMap(browser, errors) {
    const tiles = [];
    const pacific = (state) => {
      state.charts.layers.world = { enabled: true, style: "satellite", attribution: "Test imagery", zooms: [0, 6], layer: "world" };
      const a = state.hero || state.aircraft.find((x) => !x.on_ground) || state.aircraft[0];
      Object.assign(a, { local: null, local_inferred: false, route_pending: false, route: { flight: "NH6", airline: "ANA", plausible: true, progress: 0.9,
        origin: { iata: "HND", city: "Tokyo", lat: 35.55, lon: 139.78 }, dest: { iata: "PDX", city: "Portland", lat: 45.59, lon: -122.6 },
        flown_nm: 3900, left_nm: 430 } });
      state.hero = a;
    };
    const page = await open(browser, "tall", "/", errors, pacific, fakeTiles(tiles)), out = {};
    await page.waitForSelector("#h-map svg.rm .rm-border", { state: "attached" });
    out.tiles = tiles.length;
    out.zooms = [...new Set(tiles.map((u) => +u.split("/tiles/world/")[1].split("/")[0]))];
    out.drawn = await page.evaluate(() => {
      const box = document.getElementById("h-map").getBoundingClientRect(), dot = document.querySelector("#h-map .rm-craft").getBoundingClientRect();
      const len = (s) => (document.querySelector(s).getAttribute("d") || "").split("L").length;
      return { height: Math.round(box.height), done: len("#h-map .rm-done"), todo: len("#h-map .rm-todo"),
        craftInside: dot.left >= box.left && dot.right <= box.right && dot.top >= box.top && dot.bottom <= box.bottom,
        codes: [...document.querySelectorAll("#h-map .rm-code")].map((t) => t.textContent),
        borders: (document.querySelector("#h-map .rm-border").getAttribute("d") || "").split("M").length - 1,
        cities: [...document.querySelectorAll("#h-map .rm-place")].map((t) => t.textContent), credit: document.querySelector("#h-map .rm-credit").textContent,
        regions: [...document.querySelectorAll("#h-map .rm-region")].map((t) => t.textContent), scale: document.querySelector("#h-map .rm-scale").textContent,
        arrowAt: (() => { const a = document.querySelector("#h-map .rm-arrow").getBoundingClientRect(), to = document.querySelector("#h-map .rm-apt.to").getBoundingClientRect(), from = document.querySelector("#h-map .rm-apt.from").getBoundingClientRect();
          const far = (r) => Math.hypot(a.left + a.width / 2 - (r.left + r.width / 2), a.top + a.height / 2 - (r.top + r.height / 2)); return far(to) < 20 && far(from) > 60; })(),
        turned: /rotate\(/.test(document.querySelector("#h-map .rm-craft").getAttribute("transform") || "") };
    });
    await page.close();
    return out;
  },

  async cardHead(browser, errors) {
    const apt = (iata, lat, lon) => ({ iata, city: iata, lat, lon });
    const PDX = apt("PDX", 45.59, -122.6), JFK = apt("JFK", 40.64, -73.78);
    const pin = (origin, dest, more) => (state) => {
      state.charts.layers.world = { enabled: true, style: "satellite", attribution: "Test imagery", zooms: [0, 6], layer: "world" };
      state.emergency = [];
      const a = state.hero || state.aircraft.find((x) => !x.on_ground) || state.aircraft[0];
      // fixed, whichever demo aircraft is overhead
      Object.assign(a, { local: null, local_inferred: false, route_pending: false, medical: false, hospital: null, type: "B738", type_name: "Boeing 737-800",
        flight_no: "DL178", ident: "DL 178", callsign: "DAL178", reg: "N3765", operated_by: null, badges: [], airline: "Delta Air Lines", airline_iata: "DL", owner: null,
        seats: null, modes: [], contrail: null, year: 2014, age: 12, photo: null, coasting: null, gs: 300, dist: 5, cpa_s: 100, cpa_nm: 1,
        cpa_at: state.now + 100, passes: "1.0 nm to the north, about 26° up, at 3,000 ft",
        route: { flight: "DL178", airline: "Delta", plausible: true, progress: 0.4, origin, dest, flown_nm: 300, left_nm: 400 } }, more);
      state.hero = a;
    };
    const read = (page) => page.evaluate(() => {
      const el = document.getElementById("hero"), shown = (q) => { const e = el.querySelector(q); return !!e && !e.hidden && getComputedStyle(e).display !== "none" && e.getBoundingClientRect().height > 2; };
      const apts = [...el.querySelectorAll(".route .apt")].map((e) => ({ x: e.querySelector(".flaps").getBoundingClientRect().left, words: e.querySelector("small").textContent.trim() })).sort((a, b) => a.x - b.x);
      return { head: el.querySelector("#h-type").textContent.replace("›", "").trim(), about: (el.querySelector("#h-type [data-about]") || { dataset: {} }).dataset.about || null,
        flight: shown("#h-flight") ? el.querySelector("#h-flight").dataset.text : null, sub: el.querySelector("#h-sub").textContent.trim(),
        doing: (el.querySelector("#h-doing") || {}).textContent || "",
        facts: [...el.querySelectorAll("#h-facts dt")].map((d) => d.textContent), airports: apts.map((p) => p.words), rev: !!el.querySelector(".route.rev"),
        // 0: not drawn, -1: facing left
        rider: (() => { const r = el.querySelector(".prog .rider"); if (!r || !r.querySelector("svg")) return 0; const m = new DOMMatrix(getComputedStyle(r).transform); return m.a < 0 ? -1 : 1; })(),
        logoRight: (() => { const l = el.querySelector("#h-logo"), h = el.querySelector("#h-type"); return l.hidden ? null : l.getBoundingClientRect().left > h.getBoundingClientRect().left + 40; })(),
        map: shown(".rmap"), drawing: shown("#h-media"), toggle: shown("#h-pic"), on: (el.querySelector("#h-pic .on") || { dataset: {} }).dataset.pic || null, overflow: el.scrollHeight - el.clientHeight };
    });
    const out = {};
    const cases = [["east", "desktop", PDX, JFK, { activity: "dep" }], ["west", "desktop", JFK, PDX, { callsign: "DAL21K", activity: "arr", seq: 2, rwy: "28L" }],
      ["private", "desktop", PDX, JFK, { flight_no: null, ident: "N3765", callsign: "N3765" }], ["untyped", "desktop", PDX, JFK, { type: null, type_name: null }]];
    for (const [name, size, o, d, more] of cases) {
      const page = await open(browser, size, "/?density=detailed", errors, pin(o, d, more), fakeTiles());
      await page.waitForSelector("#h-map svg.rm", { state: "attached" });
      await page.waitForTimeout(500);
      out[name] = await read(page);
      await page.close();
    }
    // where the card gives a picture up depends on the browser's fonts: shrink until the switch shows
    const page = await open(browser, "desktop", "/?density=detailed", errors, pin(PDX, JFK, {}), fakeTiles());
    await page.waitForSelector("#h-map svg.rm", { state: "attached" });
    out.switchAt = null;
    for (let h = 950; h >= 420 && !out.switchAt; h -= 25) {
      await page.setViewportSize({ width: 1600, height: h });
      await page.waitForTimeout(300);
      if (await page.locator("#h-pic").isVisible()) out.switchAt = h;
    }
    if (out.switchAt) {
      await page.waitForTimeout(500);
      out.one = await read(page);
      await page.click("#h-pic [data-pic=plate]");
      await page.waitForTimeout(1500);                    // through a card update
      out.drawing = await read(page);
      await page.click("#h-pic [data-pic=map]");
      await page.waitForTimeout(300);
      out.back = await read(page);
    }
    await page.click("#h-type [data-about]");
    await page.waitForSelector("#about[open] .ab-here p", { timeout: 8000 });
    out.panel = await page.evaluate(() => ({ title: document.getElementById("ab-title").textContent.trim(),
      heads: [...document.querySelectorAll("#about .ab-here h3")].map((h) => h.textContent), lines: document.querySelectorAll("#about .ab-here p").length,
      now: [...document.querySelectorAll("#about .ab-now dt")].map((d) => d.textContent) }));
    await page.close();
    return out;
  },

  // the server's words, as they come: where the next one passes, when, and a private flight's line
  async cardWords(browser, errors) {
    const out = {};
    const next = (state) => {
      const a = state.aircraft.find((x) => !x.on_ground) || state.aircraft[0];
      Object.assign(state, { hero: null, overhead: null, pinned: null, heard: [], emergency: [],
        next: { ...a, cpa_s: 120, cpa_at: state.now + 120, phase: "level", passes: "3.3 nm to the east, about 17° up, at 6,000 ft" } });
    };
    const card = (state) => {
      const a = state.hero || state.aircraft.find((x) => !x.on_ground) || state.aircraft[0];
      state.hero = Object.assign(a, { gs: 300, cpa_s: 100, cpa_nm: 0.2, cpa_at: state.now + 100, passes: "straight overhead, at 2,100 ft",
        airline: null, owner: null, route: null, route_pending: false, shape: "narrow", callsign: "GABCD", sector: "General aviation" });
      state.emergency = [];
    };
    let page = await open(browser, "desktop", "/?density=detailed", errors, next);
    await page.waitForSelector("#nu-look");
    out.next = await text(page, "#nu-look");
    await page.close();
    page = await open(browser, "desktop", "/?density=detailed", errors, card);
    await page.waitForSelector("#h-facts dt");
    out.overhead = await page.evaluate(() => {
      const row = [...document.querySelectorAll("#h-facts > div")].find((r) => r.querySelector("dt").textContent === "Overhead");
      return row ? row.querySelector("dd").textContent : null;
    });
    out.line = await text(page, "#h-airline");
    await page.close();
    return out;
  },

  async routeShape(browser, errors) {
    const apt = (iata, lat, lon) => ({ iata, city: iata, lat, lon });
    const SEA = apt("SEA", 47.45, -122.31), LAX = apt("LAX", 33.94, -118.41), PDX = apt("PDX", 45.59, -122.6), JFK = apt("JFK", 40.64, -73.78), DEN = apt("DEN", 39.86, -104.67);
    const BOI = apt("BOI", 43.56, -116.22);
    const pin = (origin, dest, followed) => (state) => {
      state.charts.layers.world = { enabled: true, style: "satellite", attribution: "Test imagery", zooms: [0, 6], layer: "world" };
      state.emergency = [];
      const a = state.hero || state.aircraft.find((x) => !x.on_ground) || state.aircraft[0];
      Object.assign(a, { local: null, local_inferred: false, route_pending: false, medical: false, hospital: null,
        route: { flight: "XX1", airline: "Test", plausible: true, progress: 0.4, origin, dest, flown_nm: 300, left_nm: 400 } });
      state.hero = a;
      if (followed) state.pinned = a.hex;
    };
    const out = {};
    for (const [name, size, o, d] of [["north", "desktop", SEA, LAX], ["east", "desktop", PDX, JFK], ["phoneNorth", "phone", SEA, LAX], ["phoneEast", "phone", DEN, PDX], ["boise", "desktop", BOI, PDX]]) {
      const page = await open(browser, size, "/?density=detailed", errors, pin(o, d, size === "phone"), fakeTiles());
      await page.waitForSelector("#h-map svg.rm .rm-border", { state: "attached" });
      await page.waitForTimeout(600);
      out[name] = await page.evaluate(() => {
        const m = document.getElementById("h-map"), box = m.getBoundingClientRect(), path = m.querySelector(".rm-todo").getBoundingClientRect();
        const labels = [...m.querySelectorAll(".rm-place, .rm-code")].map((t) => t.getBoundingClientRect());
        let clash = 0, outside = 0;
        labels.forEach((a, i) => {
          if (a.left < box.left - 1 || a.right > box.right + 1 || a.top < box.top - 1 || a.bottom > box.bottom + 1) outside++;
          for (const b of labels.slice(i + 1)) if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) clash++;
        });
        return { beside: document.getElementById("hero").classList.contains("map-beside"), w: Math.round(box.width), h: Math.round(box.height),
          fillW: +(path.width / box.width).toFixed(2), fillH: +(path.height / box.height).toFixed(2), places: labels.length - 2, clash, outside,
          names: [...m.querySelectorAll(".rm-place")].map((t) => t.textContent), regions: [...m.querySelectorAll(".rm-region")].map((t) => t.textContent) };
      });
      await page.close();
    }
    return out;
  },

  async admin(browser, errors) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } }), out = {};
    // no network: tiles 404, so the maps draw their plain chart
    await page.route("**/tiles/**", (r) => r.fulfill({ status: 404, body: "" }));
    page.on("console", (m) => { if (m.type() === "error" && !/\/tiles\//.test(m.location().url || "")) errors.push(`console: ${m.text()}`); });
    page.on("pageerror", (e) => errors.push(`page: ${e.message}`));
    page.on("request", (r) => { if (!r.url().startsWith(BASE) && !/^(data|blob|about):/.test(r.url())) errors.push(`left the machine: ${r.url()}`); });
    await page.goto(BASE + "/admin");
    await page.waitForSelector(".system .node[data-node]");
    out.nodes = await page.$$eval(".system .node", (n) => n.length);
    out.rail = await page.$$eval("#nav a", (a) => a.map((x) => x.getAttribute("href").slice(1)));
    out.railMarked = await page.$$eval("#nav a.warn, #nav a.fail", (a) => a.map((x) => x.getAttribute("href").slice(1)));
    out.troubles = await page.$$eval(".needs .trouble", (t) => t.length);
    out.pages = {};
    for (const p of ["stations", "adsb", "radio", "feeds", "location", "routes", "panel", "maps", "access", "backups", "health", "settings", "system"]) {
      await page.evaluate((h) => { location.hash = h; }, p);
      await page.waitForSelector(`.page-${p} h1`, { timeout: 8000 });
      out.pages[p] = await page.$$eval(`.page-${p} [data-setting], .page-${p} [data-row]`, (r) => r.length);
    }
    await page.evaluate(() => { location.hash = "feeds"; });
    await page.waitForSelector(".page-feeds .network");
    out.feeds = await page.evaluate(() => ({
      networks: document.querySelectorAll(".page-feeds .network").length,
      readable: document.querySelectorAll(".page-feeds .network:not(.unreadable)").length,
      explained: !!document.querySelector(".page-feeds .explain"),
      check: document.querySelector(".page-feeds .feed-check .btn")?.textContent.trim(),
      keys: document.querySelectorAll('.page-feeds .network [data-setting^="source."]').length,
    }));
    await page.evaluate(() => { location.hash = "health/alerts"; });
    await page.waitForSelector('.page-health [data-view="alerts"]:not([hidden]) .alerts', { timeout: 8000 });
    out.views = await page.$$eval(".page-health .tabs a", (t) => t.map((x) => [x.getAttribute("href"), x.getAttribute("aria-selected")].join(" ")));
    await page.evaluate(() => { location.hash = "radio/heard"; });
    await page.waitForSelector(".page-radio .call-log p", { timeout: 8000 });
    out.callLog = await page.$eval(".page-radio .call-log", (b) => b.textContent.trim());
    await page.evaluate(() => { location.hash = "location"; });
    await page.waitForSelector(".page-location .ring.track .ring-handle");
    out.radiusBefore = await page.$eval('[data-setting="tracking.radius_nm"] input', (i) => i.value);
    await page.focus(".ring.track .ring-handle");
    await page.keyboard.press("ArrowUp");
    await page.keyboard.press("ArrowUp");
    await page.waitForFunction(() => !document.getElementById("dock").hidden, null, { timeout: 8000 });
    out.radiusAfter = await page.$eval('[data-setting="tracking.radius_nm"] input', (i) => i.value);
    out.dock = await page.$eval("#dock-text", (d) => d.textContent);
    await page.keyboard.press("/");
    await page.waitForSelector(".palette[open] input");
    out.firsts = {};
    for (const q of ["radar & maps", "radio: channels", "back up now", "domain name"]) {
      await page.fill(".palette input", q);
      out.firsts[q] = await page.$eval('.palette [aria-selected="true"] b', (b) => b.textContent);
    }
    await page.fill(".palette input", "quiet hours");
    await page.keyboard.press("Enter");
    await page.waitForSelector('.page-panel [data-setting="kiosk.quiet"].found', { timeout: 8000 });
    out.found = await page.evaluate(() => location.hash);
    // a page's old name
    await page.evaluate(() => { location.hash = "safekeeping"; });
    await page.waitForSelector(".page-backups h1", { timeout: 8000 });
    out.old = await page.evaluate(() => location.hash);
    // found on its page, or opened on All settings when its page doesn't show it
    const all = await page.evaluate(async () => (await (await fetch("api/admin/settings")).json()).sections.flatMap((s) => s.settings.map((t) => ({ id: `${s.name}.${t.key}`, page: t.page, label: t.label }))));
    out.lost = [];
    out.renamed = [];
    for (const st of all) {
      await page.evaluate((h) => { location.hash = h; }, `${st.page}/${st.id}`);
      try {
        await page.waitForFunction((id) => document.querySelector(`[data-setting="${id}"].found, .page-settings [data-row="${id}"].open`), st.id, { timeout: 8000 });
      } catch { out.lost.push(st.id); continue; }
      const shown = await page.evaluate((id) => document.querySelector(`[data-setting="${id}"].found .set-label`)?.textContent, st.id);
      if (shown != null && shown !== st.label) out.renamed.push(`${st.id}: ${shown}`);
    }
    const r = out.review = {};
    await page.evaluate(() => { location.hash = "settings"; });
    await page.waitForSelector(".page-settings .row");
    r.rows = await page.$$eval(".page-settings .row", (l) => l.length);
    r.said = await page.$eval(".setup-said", (s) => s.textContent.replace(/\s+/g, " "));
    r.strays = await page.$$eval(".strays li code", (l) => l.map((c) => c.textContent.replace(/ =.*/, "")));
    await page.click('.strays button[data-act="move"]');
    await page.waitForFunction(() => !document.querySelector(".strays"), null, { timeout: 8000 });
    r.straysAfter = await page.$$eval(".strays li", (l) => l.length);
    await page.click("#dock-text");
    await page.waitForSelector("#dock-list:not([hidden]) li");
    r.dock = await page.$$eval("#dock-list li", (l) => l.map((x) => x.textContent.replace(/\s+/g, " ").trim()));
    await page.click('#dock-list [data-undo="0"]');
    await page.waitForFunction(() => document.querySelectorAll("#dock-list li").length === 1, null, { timeout: 8000 });
    r.dockAfterUndo = await page.$$eval("#dock-list li", (l) => l.length);
    await page.click(".explain-toggle");
    r.explained = await page.evaluate(() => [...document.querySelectorAll(".page-settings .row-key")].every((k) => getComputedStyle(k).display !== "none"));
    await page.close();
    return out;
  },

  async scannerCatchUp(browser, errors) {
    // one channel and calls 1..n, paged as memory/calls.py pages them
    let n = 10;
    const radio = (page) => page.route((url) => url.pathname === "/api/radio", async (route) => {
      const answer = await route.fetch(), got = await answer.json(), q = new URL(route.request().url()).searchParams;
      const after = +q.get("after") || 0, below = +q.get("before") || n + 1, limit = +q.get("limit") || 40;
      got.set_up = true;
      got.channels = [{ mhz: "118.700", name: "PDX Tower", kind: "tower", listening: true, calls: 0, last: null, spark: Array(12).fill(0), likely: [] }];
      got.calls = [];
      for (let id = Math.min(n, below - 1); id > after && got.calls.length < limit; id--) {
        got.calls.push({ id, ts: got.now - 900 + id * 5, end: got.now - 898 + id * 5, mhz: "118.700", channel: "PDX Tower", station: "Pi", kind: "tower", level: -20, peaks: null });
      }
      await route.fulfill({ response: answer, body: JSON.stringify(got) });
    });
    const page = await open(browser, "desktop", "/", errors, null, radio), out = {};
    const shown = () => page.$$eval("#scan rect[data-play]", (r) => r.map((x) => +x.dataset.play));
    await page.waitForFunction(() => !document.getElementById("btn-scan").hidden);
    n = 160;                                     // 150 more while the tab was away: more than one catch-up page
    await tab(page, "scan");
    await page.click('#scan [data-view="time"]');
    await page.waitForFunction(() => document.querySelectorAll("#scan rect[data-play]").length >= 100);
    out.caughtUp = (await shown()).length;
    for (let i = 0; i < 10 && (await count(page, "#scan [data-older]")); i++) {
      const had = (await shown()).length;
      await clickFirst(page, "#scan [data-older]");
      await page.waitForFunction((b) => document.querySelectorAll("#scan rect[data-play]").length > b || !document.querySelector("#scan [data-older]"), had);
    }
    const ids = await shown();
    out.missing = Array.from({ length: n }, (_, i) => i + 1).filter((id) => !ids.includes(id)).length;
    await page.close();
    return out;
  },

  // nm east between two points either side of the date line: the short way round
  async dateLine(browser, errors) {
    const page = await open(browser, "desktop", "/", errors);
    const x = await page.evaluate(async () => (await import("./js/util.js")).offset({ lat: 0, lon: 179.99 }, { lat: 0, lon: -179.99 }).x);
    await page.close();
    return { x };
  },

  async offline(browser, errors) {
    const mine = [], page = await open(browser, "desktop", "/", mine), out = {};
    out.chipBefore = await page.evaluate(() => !document.getElementById("link").hidden);
    await page.route("**/api/**", (route) => route.abort());
    await page.waitForFunction(() => !document.getElementById("link").hidden, null, { timeout: 8000 });
    out.chipAfter = await text(page, "#link");
    // the once-a-second tick mustn't hide the chip between requests
    out.chipStays = await page.evaluate(async () => {
      for (let i = 0; i < 60; i++) {
        if (document.getElementById("link").hidden) return false;
        await new Promise((r) => setTimeout(r, 50));
      }
      return true;
    });
    await page.close();
    // the failed requests are expected
    errors.push(...mine.filter((e) => !/Failed to load resource|ERR_FAILED/.test(e)));
    return out;
  },

  // the wall panel never passes missing data off as an empty sky. Time is moved on by Playwright's clock.
  async kioskOffline(browser, errors) {
    const mine = [], clocked = (page) => page.clock.install();
    const none = (s) => Object.assign(s, { aircraft: [], beyond: [], hero: null, next: null, overhead: null, pinned: null, emergency: [],
      headline: `Nothing on the radar within ${s.tracking.radius_nm} nm` });
    const look = (page) => page.evaluate(() => ({ note: document.getElementById("stale-note").hidden ? null : document.getElementById("stale-note").textContent,
      caption: document.getElementById("k-cap").textContent }));
    const slides = async (page) => {          // a tap apiece
      const seen = new Set();
      for (let i = 0; i < 6; i++) {
        seen.add(await page.evaluate(() => (document.querySelector("#hero .k-big, #hero .k-kicker") || {}).textContent));
        await page.click("#hero"); await page.waitForTimeout(300);
      }
      return [...seen];
    };
    const settled = async (page) => { await page.waitForTimeout(1500); const out = { ...(await look(page)), slides: await slides(page) }; await page.close(); return out; };
    const [cold, lost, { empty, failed }] = await Promise.all([
      (async () => {                          // nothing answers from the start
        const page = watch(await (await browser.newContext(SIZES.kiosk)).newPage(), mine);
        await clocked(page);
        await page.route("**/api/**", (route) => route.abort());
        await page.goto(BASE + "/kiosk");
        await page.waitForFunction(() => document.getElementById("clock").textContent);     // running
        const early = (await look(page)).note;
        await page.clock.fastForward(15000);
        await page.waitForFunction(() => !document.getElementById("stale-note").hidden, null, { timeout: 8000 });
        const out = { early, late: (await look(page)).note };
        await page.close();
        return out;
      })(),
      (async () => {                          // lost after traffic, and a minute on
        const page = await open(browser, "kiosk", "/kiosk", mine, null, clocked);
        await page.route("**/api/**", (route) => route.abort());
        await page.waitForFunction(() => !document.getElementById("stale-note").hidden, null, { timeout: 8000 });
        const soon = (await look(page)).note;
        await page.clock.fastForward(61000);
        await page.waitForFunction(() => !document.querySelector("#hero .k-plane"), null, { timeout: 8000 });
        return { soon, ...(await settled(page)) };
      })(),
      (async () => {                          // a healthy empty sky, then the feed failing
        let failing = false;
        const page = await open(browser, "kiosk", "/kiosk", mine, (s) => {
          none(s); s.status = failing ? { ...s.status, ok: false, source: "adsb.fi", error: "timed out", updated: s.now - 90 } : { ...s.status, ok: true };
          if (failing) s.headline = "No flight data"; });
        await page.waitForFunction(() => document.getElementById("k-cap").textContent.includes("Nothing on the radar"), null, { timeout: 8000 });
        const empty = { ...(await look(page)), slides: await slides(page) };
        failing = true;
        await page.waitForFunction(() => !document.getElementById("stale-note").hidden, null, { timeout: 8000 });
        return { empty, failed: await settled(page) };
      })(),
    ]);
    errors.push(...mine.filter((e) => !/Failed to load resource|ERR_FAILED/.test(e)));
    return { cold, lost, empty, failed };
  },

  // another place picked on a tab: the page starts afresh there, on the same tab. Then the server answers
  // for another place (this one removed on another screen): afresh once, the stored choice forgotten.
  async places(browser, errors) {
    let gone = false, reloads = 0;
    const page = await open(browser, "desktop", "/", errors, (s) => { if (gone) s.place = "home"; }), out = {};
    const station = () => page.evaluate(() => document.getElementById("station").textContent);
    await tab(page, "log");
    await page.click("#station");
    await page.click('#place-menu button[data-place="vancouver"]');
    await page.waitForFunction(() => document.getElementById("station").textContent.startsWith("Vancouver"), null, { timeout: 8000 });
    out.picked = { station: await station(), view: await page.evaluate(() => document.querySelector("nav button.active").dataset.view),
      stored: await page.evaluate(() => localStorage.getItem("cloudwall.place")) };
    page.on("framenavigated", (f) => { if (f === page.mainFrame()) reloads++; });
    gone = true;
    await page.waitForFunction(() => document.getElementById("station").textContent.startsWith("Home"), null, { timeout: 8000 });
    await page.waitForTimeout(3000);
    out.gone = { station: await station(), reloads, stored: await page.evaluate(() => localStorage.getItem("cloudwall.place")) };
    await page.close();
    return out;
  },

  // opened at an address: #log in a browser in another zone (the house's times from the first draw), and
  // one that isn't proper (#%)
  async addresses(browser, errors) {
    const out = {}, ts = Math.round(Date.now() / 1000) - 600;
    let page = watch(await (await browser.newContext({ ...SIZES.desktop, timezoneId: "Asia/Tokyo" })).newPage(), errors);
    await page.route(/\/api\/logbook(\?|$)/, async (route) => {
      const answer = await route.fetch(), L = await answer.json();
      L.recent.unshift({ id: 1e9, ts, flight: "DL178", ident: "DL 178", type: "A339", alt_ft: 3000, min_dist_nm: 0.5, badges: [] });
      await route.fulfill({ response: answer, body: JSON.stringify(L) });
    });
    let late = true;              // the first state answered after the logbook
    await page.route("**/api/state*", async (route) => { if (late) { late = false; await new Promise((r) => setTimeout(r, 1000)); } await route.continue(); });
    await page.goto(BASE + "/#log");
    await page.waitForSelector("#log-flyovers .rec", { timeout: 15000 });
    out.log = await page.evaluate(async (ts) => {
      const tz = (await (await fetch("api/state")).json()).airport.tz, at = (zone) => new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", timeZone: zone });
      return { shown: document.querySelector("#log-flyovers .rec > span.dim").textContent.split(",")[0], house: at(tz), here: at(undefined) };
    }, ts);
    await page.close();
    page = await open(browser, "desktop", "/#%", errors);
    await page.evaluate(() => { location.hash = "board"; });
    await page.waitForSelector("#view-board.active", { timeout: 8000 });
    out.malformed = await page.evaluate(() => document.querySelector("nav button.active").dataset.view);
    await page.close();
    return out;
  },

  // the server's words: a variable wind makes no runway claim, an unreported one isn't calm, unknown times aren't "active"
  async weatherWords(browser, errors) {
    const unknown = { id: "6/9999", name: "Somewhere", kind: "Security", dist_nm: 2, shapes: [], active: null, when: "Times not known", title: "Somewhere", modified: "1" };
    const page = await open(browser, "desktop", "/", errors, (state) => {
      if (state.weather) Object.assign(state.weather, { wind_dir: null, wind_kt: null, gust_kt: null, wind_words: "wind not reported" });
      state.tfrs = [unknown];
    }, (p) => p.route(/\/api\/weather(\?|$)/, async (route) => {
      const answer = await route.fetch(), W = await answer.json();
      if (W.now) {
        Object.assign(W.now, { wind: { dir: null, variable: true, speed: 9, gust: null }, clouds: [], ceiling: null, cover: null });
        W.now.words = { ...W.now.words, wind: "Variable at 9 kt", sky: "Sky not reported", ceiling: null };
        W.runway_winds = W.runway_winds.map((r) => ({ ...r, head: null, cross: null, side: null, gust_head: null, gust_cross: null }));
        W.runway_words = "Variable at 9 kt: no steady crosswind to give.";
        W.landing = { dir: "west", runways: "28L / 28R" };
      }
      const last = (W.history || []).at(-1);
      if (last) last.wind = { dir: null, variable: false, speed: 8, gust: null };
      W.tfrs = [unknown];
      await route.fulfill({ response: answer, body: JSON.stringify(W) });
    }));
    await tab(page, "wx");
    await page.waitForSelector("#fig-wind .cap-main");
    await page.waitForFunction(() => (document.querySelector('.wx-days [data-v="dir"]') || {}).textContent);
    const out = await page.evaluate(() => {
      const metric = (label) => { const m = [...document.querySelectorAll(".wx-strip .metric")].find((x) => x.querySelector(".label").textContent === label);
        return m && [m.querySelector(".v").textContent.trim(), m.querySelector(".s").textContent.trim()]; };
      const item = document.querySelector(".tfr-item");
      return { caption: document.querySelector("#fig-wind .cap-main").textContent, figure: document.getElementById("fig-wind").textContent,
        cells: [...document.querySelectorAll("#fig-wind table.rw td.r")].map((c) => c.textContent.trim()), wind: metric("Wind"), ceiling: metric("Ceiling"),
        header: document.getElementById("wx").textContent, tfr: item && item.textContent, active: document.querySelectorAll(".tfr-item .tag.on").length,
        chip: document.getElementById("tfr-chip").hidden, from: document.querySelector('.wx-days [data-v="dir"]').textContent };
    });
    await page.close();
    return out;
  },

  // the feed failing with nothing left: the desktop, Around and the phone's Board say so, not an empty sky
  async noFlightData(browser, errors) {
    const failing = (s) => {
      Object.assign(s, { aircraft: [], beyond: [], look: [], hero: null, next: null, overhead: null, pinned: null, emergency: [], headline: "No flight data" });
      s.status = { ...s.status, ok: false, source: "adsb.fi", error: "timed out", updated: s.now - 90 };
    };
    const out = {}, head = (page, selector) => page.waitForFunction((sel) => (document.querySelector(sel) || {}).textContent, selector, { timeout: 15000 })
      .then(() => text(page, selector));
    let page = watch(await (await browser.newContext(SIZES.desktop)).newPage(), errors);
    await page.route("**/api/state*", async (route) => { const answer = await route.fetch(), state = await answer.json(); failing(state); await route.fulfill({ response: answer, body: JSON.stringify(state) }); });
    await page.goto(BASE + "/");
    out.desktop = await head(page, "#strip .sit h1");
    await page.close();
    page = await open(browser, "phone", "/", errors, failing);
    out.look = await text(page, "#lk-none h1");
    await tab(page, "around");
    out.around = await head(page, "#ar-head .sit h1");
    await page.click("#ar-all");
    await page.waitForSelector("#view-board.active");
    out.board = await head(page, "#board .sit h1");
    await page.close();
    return out;
  },

  // a wind given a speed but no direction is neither from the north nor variable
  async windUnsaid(browser, errors) {
    const page = watch(await (await browser.newContext(SIZES.desktop)).newPage(), errors);
    await page.route("**/api/state*", async (route) => {
      const answer = await route.fetch(), state = await answer.json();
      Object.assign(state, { aircraft: [], beyond: [], hero: null, next: null, overhead: null, pinned: null, emergency: [], heard: [] });
      state.weather = { ...(state.weather || {}), wind_dir: null, wind_kt: 8, gust_kt: null, wind_words: "wind 8 kt, direction not reported" };
      await route.fulfill({ response: answer, body: JSON.stringify(state) });
    });
    await page.goto(BASE + "/");
    await page.waitForFunction(() => (document.querySelector("#hero .idle.quiet .wx") || {}).textContent, null, { timeout: 15000 });
    const out = { words: await page.evaluate(() => document.querySelector("#hero .idle.quiet .wx").textContent) };
    await page.close();
    return out;
  },

  // beside the radar, with no logo, an airline's name takes a second line rather than being cut short
  async kioskName(browser, errors) {
    const page = await open(browser, "kiosk", "/kiosk?view=radar", errors, (state) => {
      const a = state.aircraft.find((x) => !x.on_ground);
      if (a) { Object.assign(a, { airline: "Alaska Airlines", ident: "AS 67", flight_no: "AS67" }); state.hero = { ...a, path: [], trail: [] }; state.emergency = []; }
    });
    await page.waitForFunction(() => document.getElementById("k-airline")?.textContent === "Alaska Airlines", null, { timeout: 8000 });
    await page.evaluate(() => document.fonts.ready);
    // lines counted, not heights compared: a glyph's overhang makes the box a pixel taller on some machines
    const out = await page.evaluate(() => { const e = document.getElementById("k-airline"), h = document.getElementById("hero"), r = document.createRange();
      r.selectNodeContents(e);
      const lines = new Set([...r.getClientRects()].map((x) => Math.round(x.top))).size;
      return { cut: e.scrollWidth > e.clientWidth + 1 || lines > 2, fits: h.scrollHeight <= h.clientHeight + 1 }; });
    await page.close();
    return out;
  },
};

(async () => {
  const browser = await chromium.launch(), report = {};
  // Dozens of active radars at once can starve the browser's input and timer callbacks on CI.
  const queue = Object.entries(SCENARIOS).filter(([name]) => !ONLY || ONLY.includes(name));
  async function scenario([name, run]) {
    const errors = [];
    try {
      report[name] = { ...(await run(browser, errors)), errors };
    } catch (e) {
      // where it stopped, and what Playwright was waiting for, so a failure seen once can be found again
      const said = String((e && e.message) || e).replace(/\u001b\[\d+m/g, "").split("\n"), at = (String(e && e.stack).match(/browser_smoke\.js:(\d+)/) || [])[1];
      const waits = said.filter((l) => /^\s+- /.test(l)).slice(0, 2).map((l) => l.trim().slice(2));
      report[name] = { errors: [...errors, `the scenario stopped${at ? ` at line ${at}` : ""}: ${said[0]}${waits.length ? ` (${waits.join("; ")})` : ""}`] };
    }
  }
  await Promise.all(Array.from({ length: Math.min(3, queue.length) }, async () => {
    while (queue.length) await scenario(queue.shift());
  }));
  await browser.close();
  console.log(JSON.stringify(report));
})().catch((e) => { console.error(e); process.exit(1); });
