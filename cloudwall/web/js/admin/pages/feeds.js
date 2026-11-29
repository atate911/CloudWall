// Feeds page: where aircraft positions come from. Your receiver and the public networks in the order
// they're tried, and what each is doing; how feeds work; the check, run by your receiver's station
// from your home address and by this server, with the order it recommends; and every network your
// receiver can share with: who may read it, on what terms, whether yours feeds it. All worked out in
// the server (GET feeds: app/feedboard.py); drawn here.
import { el, esc, S, house, ownFeed, value, saveSaid, ago, plural, num, title, call, toast, button, restart, redrawer } from "../core.js";
import { icon } from "../icons.js";
import { head, pageTroubles } from "../parts.js";
import { toggle, cards, stepper, group, advanced, segmented, secret, shade } from "../controls.js";

const RECEIVER = { name: "Your receiver, through the tunnel", url: "http://127.0.0.1:18080/data/aircraft.json", own: true };
const VERDICT = { main: "Main feed", standby: "Standby", spare: "Works", no: "Not usable" };
let data = { rows: [], states: {}, check: null, station: null, notes: [] };      // GET feeds

const hostOf = (u) => { try { return new URL(u.replace(/[{}]/g, "")).hostname; } catch { return u; } };
const isOwn = (u) => /\/data\/aircraft\.json$/.test(u) || /^https?:\/\/(127\.|localhost|192\.168\.|10\.)/.test(u);
const rowOf = (u) => data.rows.find((r) => r.url === u);
const nameOf = (u) => rowOf(u)?.name || (isOwn(u) ? "Your receiver" : hostOf(u));
const presets = () => [RECEIVER, ...data.rows.filter((r) => r.url && r.readable).map((r) => ({ name: r.name, url: r.url }))];

/** A feed's state now, as the server says it: answering, standing by, resting, or refused. */
function stateOf(u, i, merge) {
  const p = house() || {}, rx = ownFeed(p);
  if (merge && i === 0) return rx ? (rx.down_since ? ["fail", `not answering since ${ago(rx.down_since)}`] : ["ok", `${plural(rx.count, "aircraft")}, ${rx.lag_s != null ? rx.lag_s.toFixed(1) + " s behind" : "answering"}`]) : ["idle", "waiting for a restart"];
  const st = rowOf(u)?.state || data.states?.[u];
  return st ? [st.kind, st.said] : ["idle", "not asked yet: in use after a restart"];
}

function chain(urls, merge) {
  const p = house() || {};
  if (!urls.length || S.overview.demo && !Object.keys(p.feeds || {}).length) {
    return el(`<section class="glass chain demo"><div class="chain-feeds"><div class="feed ok"><span class="feed-n">${icon("feeds")}</span><b>Simulated traffic</b><span>a demonstration: made-up aircraft flying real patterns</span></div></div>
      <div class="chain-out"><b>${plural(p.aircraft || 0, "aircraft")}</b><span>on the wall now</span></div></section>`);
  }
  const rows = urls.map((u, i) => {
    const [st, words] = stateOf(u, i, merge);
    return `<div class="feed ${st} ${merge && i < 2 ? "joined" : ""}"><span class="feed-n">${i + 1}</span><b>${esc(nameOf(u))}</b><span>${esc(words)}</span></div>`;
  }).join("");
  return el(`<section class="glass chain ${merge ? "merged" : "failover"}">
    <div class="chain-feeds">${rows}</div>
    <div class="chain-join"><span>${merge ? "combined" : "first that answers"}</span></div>
    <div class="chain-out"><b>${plural(p.aircraft || 0, "aircraft")}</b><span>${p.status?.ok ? `on the wall, updated ${ago(p.status.updated)}` : "nothing arriving"}</span></div>
  </section>`);
}

async function writeUrls(urls, page, box) {
  const err = box.querySelector(".set-error");
  try { await saveSaid("source", "urls", urls); err.hidden = true; page.repaint(); }
  catch (e) { if (e.message !== "signed out") { err.textContent = e.message; err.hidden = false; } }
}

function editor(page) {
  const box = el(`<div class="feeds-edit" data-setting="source.urls"></div>`);
  const paint = () => {
    const urls = value("source", "urls") || [], merge = value("source", "merge");
    box.innerHTML = `<ol class="feed-list">${urls.map((u, i) => {
      const [st] = stateOf(u, i, merge);
      return `<li class="${st}"><span class="dot ${st}"></span><span class="feed-who"><b>${esc(nameOf(u))}</b><code title="${esc(u)}">${esc(u)}</code></span>
        <span class="feed-acts"><button class="icon-btn" data-up="${i}" ${i ? "" : "disabled"} title="Try it earlier">${icon("up")}<span class="sr">Earlier</span></button>
        <button class="icon-btn" data-down="${i}" ${i < urls.length - 1 ? "" : "disabled"} title="Try it later">${icon("down")}<span class="sr">Later</span></button>
        <button class="icon-btn" data-rm="${i}" ${urls.length > 1 ? "" : "disabled"} title="Take it away">${icon("x")}<span class="sr">Remove</span></button></span></li>`;
    }).join("")}</ol>
    <div class="feed-add"><span class="dim">Add</span>${presets().filter((p) => !urls.includes(p.url)).map((p) => `<button class="chip" data-add="${esc(p.url)}">${icon("plus")}${esc(p.name)}</button>`).join("")}
      <button class="chip" data-other>${icon("plus")}Another address</button></div>
    <form class="feed-other" hidden><input placeholder="https://… with {lat}, {lon} and {radius}" spellcheck="false" required><button class="btn small">Add</button></form>
    <p class="set-error" role="alert" hidden></p>`;
  };
  box.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const urls = [...(value("source", "urls") || [])];
    if (b.dataset.up) { const i = +b.dataset.up; [urls[i - 1], urls[i]] = [urls[i], urls[i - 1]]; writeUrls(urls, page, box); }
    else if (b.dataset.down) { const i = +b.dataset.down; [urls[i + 1], urls[i]] = [urls[i], urls[i + 1]]; writeUrls(urls, page, box); }
    else if (b.dataset.rm) { urls.splice(+b.dataset.rm, 1); writeUrls(urls, page, box); }
    else if (b.dataset.add) { const own = isOwn(b.dataset.add); writeUrls(own ? [b.dataset.add, ...urls] : [...urls, b.dataset.add], page, box); }
    else if ("other" in b.dataset) { const f = box.querySelector(".feed-other"); f.hidden = false; f.querySelector("input").focus(); }
  };
  box.onsubmit = (e) => { e.preventDefault(); const v = box.querySelector(".feed-other input").value.trim(); if (v) writeUrls([...(value("source", "urls") || []), v], page, box); };
  box.render = paint;
  paint();
  return box;
}

/** How it all works, in a few sentences, for someone who hasn't thought about it. */
function explainer() {
  const away = data.station ? "Your receiver's station asks those networks for this wall, from your home address, and passes the answers on." :
    "A wall away from home reads those through your receiver's station, which asks from your home address: join it on the Stations page.";
  return shade("How feeds work", "your receiver, the networks, their limits, and feeders", [el(`<div class="explain">
    <p><b>Your receiver</b> hears the aircraft within radio range of your house: often 150 nm or more for airliners at height, far less for low ones behind hills. Asking it costs nothing, so CloudWall asks it every second or so, even when no screen is open.</p>
    <p><b>The public networks</b> pool thousands of home receivers like yours. CloudWall adds one of them, the <i>main feed</i>, for what your receiver can't hear. If the main feed stops answering, the next one in the list (a <i>standby</i>) takes over, and the main feed is tried again every few minutes.</p>
    <p><b>Limits.</b> Most networks limit how often each internet address may ask. CloudWall reads the limits they report and spaces its requests out so they last the day; one that refuses is left alone for a while.</p>
    <p><b>Feeders.</b> Some networks answer only the people who feed them, recognised by the internet address the feed comes from. ${away}</p>
    <p><b>The check</b> below asks every network a few times, from this server and from your home address, beside your receiver. It counts what each adds to what your receiver hears, how old its positions are and how closely they match your receiver's, then recommends an order.</p>
  </div>`)]);
}

function measure(m) {
  if (!m || !m.asked) return `<span class="dim">not asked</span>`;
  if (!m.answered) return `<span class="dim">${m.refused?.["403"] || m.refused?.["401"] ? "refused" : m.refused?.["429"] ? "too many requests" : /^HTTP \d+$/.test(m.error || "") ? esc(m.error) : "no answer"}</span>`;
  return `<b>${num(m.aircraft)}</b> aircraft${m.adds != null ? `, <b>${num(m.adds)}</b> new` : ""}${m.age_s != null ? `<br><span class="dim">${num(m.age_s, 1)} s old${m.apart_m != null ? `, ${num(m.apart_m)} m off` : ""}</span>` : ""}`;
}

function results(j, page) {
  const listed = value("source", "urls") || [];
  const now = value("source", "merge") ? listed.slice(1) : listed.filter((u) => !isOwn(u));
  const same = j.order.length && j.order.length === now.length && j.order.every((u, i) => u === now[i]);
  const box = el(`<div class="check-results">
    <p class="check-said">${esc(j.said)}</p>
    ${j.receiver?.aircraft != null && j.around ? `<p class="dim small">Your receiver had ${num(j.receiver.aircraft)} of the ${num(j.around)} aircraft any of them saw within the board's radius.</p>` : ""}
    ${(j.notes || []).map((n) => `<p class="dim small">${esc(n)}</p>`).join("")}
    <div class="check-acts"></div>
    <div class="check-table" role="table" aria-label="What each network gave">
      <div class="check-row check-headrow" role="row"><span role="columnheader">Network</span><span role="columnheader">From your home</span><span role="columnheader">From this server</span><span role="columnheader">Verdict</span></div>
      ${j.rows.map((r) => `<div class="check-row ${r.verdict}" role="row">
        <span role="cell"><b>${esc(r.name)}</b>${r.fed ? ` <span class="tag">you feed it</span>` : ""}</span>
        <span role="cell" data-head="From your home">${measure(r.home)}</span><span role="cell" data-head="From this server">${measure(r.here)}</span>
        <span role="cell"><span class="verdict ${r.verdict}">${VERDICT[r.verdict]}</span> <span class="small">${esc(r.say)}</span></span></div>`).join("")}
    </div></div>`);
  if (j.order.length && !same) {
    box.querySelector(".check-acts").append(button("Use this order", async () => {
      const got = await call("feeds/use", {});
      toast(got.said, false, got.restart ? { label: "Restart now", fn: restart } : undefined);
      await page.redraw();
    }));
  }
  return box;
}

function checkPanel(page) {
  const box = el(`<div class="feed-check"></div>`);
  let timer = null;
  const paint = () => {
    const c = data.check, st = data.station;
    const running = c?.state === "running";
    const who = st ? `<span class="dot ${st.ready ? "ok" : "warn"}"></span> ${esc(st.said)}`
      : `<span class="dot"></span> No station of yours reports to this CloudWall, so only this server's address can be checked. Join your receiver's station on the <a href="#stations">Stations</a> page to check from your home address too.`;
    const step = (p) => p ? `round ${p[0] ?? 0} of ${p[1] ?? "?"}` : "waiting";
    box.innerHTML = `<p class="check-who">${who}</p>
      ${running ? `<p class="check-running"><span class="live-dot"></span> Checking: your station ${c.home_error ? "can't" : step(c.home_progress)}, this server ${step(c.here_progress)}. About a minute.</p>` : ""}
      ${c?.home_error && c.state === "done" && st ? `<p class="dim small">${esc(c.home_error)}</p>` : ""}
      ${c?.here_error && c.state === "done" ? `<p class="dim small">${esc(c.here_error)}</p>` : ""}
      ${c?.finished ? `<p class="dim small">Checked ${ago(c.finished)}.</p>` : ""}
      <div class="check-go"></div>`;
    const go = button(running ? "Checking…" : c ? "Check again" : "Run the check", async () => {
      const got = await call("feeds/check", {});
      data.check = got.check;
      paint();
    });
    go.disabled = running;
    box.querySelector(".check-go").append(go);
    if (c?.judged) box.append(results(c.judged, page));
    clearTimeout(timer);
    if (running) timer = setTimeout(async () => {
      if (!box.isConnected) return;
      try { data = await call("feeds"); paint(); } catch { /* looked at again on the next turn */ }
    }, 3000);
  };
  paint();
  return box;
}

function network(r) {
  const fed = r.fed === true ? `<span class="tag ok">your receiver feeds it</span>` : r.fed === false ? `<span class="tag warn">set to feed, not connected</span>` : "";
  const node = el(`<article class="network ${r.readable ? "" : "unreadable"}">
    <div class="network-top"><b><a href="${esc(r.site)}" target="_blank" rel="noopener">${esc(r.name)}</a></b>${fed}
      ${r.listed != null ? `<span class="tag">number ${r.listed + 1} in the list</span>` : ""}</div>
    <p class="network-access">${esc(r.access_said)}${r.limits_said ? `. <span class="dim">${esc(r.limits_said)}.</span>` : ""}</p>
    ${r.about ? `<p class="small">${esc(r.about)}</p>` : ""}
    ${r.url && r.asked ? `<p class="dim small">Asked by ${esc(r.asked)}${r.state ? `: ${esc(r.state.said)}` : ""}.</p>` : ""}
    ${r.terms ? `<p class="dim small">Terms: ${esc(r.terms)}</p>` : ""}
    <div class="network-key"></div></article>`);
  if (r.key) {
    const [section, key] = r.key.setting.split(".");
    node.querySelector(".network-key").append(secret(section, key, { add: "Add a key", setLabel: "Key saved" }));
    if (r.key.page && !r.key.set) node.querySelector(".network-key").append(el(`<p class="dim small">Ask for one at <a href="${esc(r.key.page)}" target="_blank" rel="noopener">${esc(r.key.page.replace(/^https:\/\//, ""))}</a>.</p>`));
  }
  return node;
}

export default {
  id: "feeds", async draw(page) {
    page.redraw = redrawer(page, this);
    try { data = await call("feeds"); } catch (e) { if (e.message !== "signed out") toast(e.message, true); }
    page.append(head(title("feeds"), "Where aircraft positions come from: your receiver, the public networks in the order they're tried, and how often they're asked."));
    const t = pageTroubles("feeds");
    if (t) page.append(t);
    for (const n of data.notes || []) page.append(el(`<p class="page-note">${icon("info")} ${esc(n)}</p>`));
    let hero = chain(value("source", "urls") || [], value("source", "merge"));
    page.append(hero);
    page.append(explainer());
    const ed = editor(page);
    page.repaint = () => { const fresh = chain(value("source", "urls") || [], value("source", "merge")); hero.replaceWith(fresh); hero = fresh; ed.render(); };

    const urls = value("source", "urls") || [];
    page.append(group("Sources", "Tried in order; the next takes over when one stops answering", [
      ed,
      urls.some(isOwn) ? toggle("source", "merge", { on: "Your receiver and the first public feed that answers are both asked every update and combined; your receiver's position wins where both see an aircraft.", off: "Only the first feed that answers is used.", saved: () => page.repaint() }) : null,
      segmented("source", "via_station", { options: [["auto", "Feeders-only networks"], ["all", "Every network"], ["off", "None"]],
        says: (v) => ({ auto: "Networks that answer only their feeders are asked by your receiver's station, from your home address; the rest by this server.", all: "Every public network is asked by your receiver's station, from your home address.", off: "Everything is asked by this server." })[v] || "" }),
    ]));

    page.append(group("Check the networks around you", "Which of them cover your area best, asked from your home address and from this server", [checkPanel(page)]));

    const readable = data.rows.filter((r) => r.readable), other = data.rows.filter((r) => !r.readable);
    const fedOther = other.filter((r) => r.fed != null);
    const list = el(`<div class="networks"></div>`);
    list.append(...readable.map(network));
    const rest = el(`<div class="networks"></div>`);
    rest.append(...other.map(network));
    page.append(group("The networks", "Those a wall can read, and on what terms", [
      list,
      shade("The others", `${plural(other.length, "network")} a wall can't read${fedOther.length ? `, ${num(fedOther.length)} of them fed by your receiver` : ""}`, [rest]),
    ]));

    page.append(group("Polling", "", [
      stepper("tracking", "poll_seconds", { min: 1, max: 60, presets: [[3], [5], [10]], says: (v) => `About ${num(86400 / v)} requests a day to the main feed while a screen is open, fewer where its limits say so.` }),
      cards("tracking", "when_idle", { options: [
        { value: "log", title: "Keep the logbook", body: "Asks your receiver and the public feed every 15 s, so every flyover is logged, even ones your receiver can't hear. No paid lookups or weather.", icon: "logbook" },
        { value: "pause", title: "Pause", body: "Asks only your own receiver, which costs nothing, so what it hears is still logged. No public feeds, paid lookups or weather. With no receiver, asks nothing.", icon: "moon" },
      ] }),
      stepper("tracking", "receiver_seconds", { min: 1, max: 60, says: (v) => `Your receiver's aircraft move on the screens every ${v} s.` }),
      advanced(() => `the feeds every ${value("tracking", "poll_seconds")} s; a screen counts as closed after ${value("tracking", "idle_after_seconds")} s`, [
        stepper("tracking", "idle_after_seconds", { min: 15, max: 3600, step: 15, says: (v) => `A screen that hasn't asked for ${v} s counts as closed.` }),
      ]),
    ]));
  },
};
