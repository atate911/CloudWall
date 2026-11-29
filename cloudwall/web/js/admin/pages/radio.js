// Radio, in views (Heard, Channels, Listening): the VHF airband radio. Its channels, how its sticks listen,
// and the plan of which channels each stick hears at once; every station with a stick given to the radio runs rtl_airband from them and
// sends each call it hears, listed here to play. The picture is the whole airband with the channels
// on it and the slice each stick hears.
import { el, esc, call, save, saveSaid, value, plural, ago, title, redrawer } from "../core.js";
import { icon } from "../icons.js";
import { head, pageTroubles, views } from "../parts.js";
import { toggle, cards, stepper, group, line } from "../controls.js";

const LO = 118.0, HI = 137.0;

/** The airband as a strip: each channel a tick, each stick's slice a band over it. */
function band(plan) {
  const W = 1000, H = 120, x = (mhz) => 8 + (mhz - LO) / (HI - LO) * (W - 16);
  const grid = [118, 120, 122, 124, 126, 128, 130, 132, 134, 136].map((m) => `<path class="rb-grid" d="M${x(m)} 22V${H - 22}"/><text class="rb-lab" x="${x(m)}" y="${H - 6}" text-anchor="${m === 118 ? "start" : "middle"}">${m}</text>`).join("");
  const slices = plan.slices.map((s, i) => `<rect class="rb-slice s${i % 3}" x="${x(s.lo / 1e6)}" y="26" width="${Math.max(3, x(s.hi / 1e6) - x(s.lo / 1e6))}" height="${H - 52}" rx="6"><title>${esc(s.station || "")} ${esc(s.serial || "")}: ${(s.lo / 1e6).toFixed(2)} to ${(s.hi / 1e6).toFixed(2)} MHz</title></rect>
    <text class="rb-slab" x="${x(s.lo / 1e6) + 6}" y="40">${esc(s.station || "stick")} ${i + 1}</text>`).join("");
  const heard = new Set(plan.slices.flatMap((s) => s.channels.map((c) => c.mhz)));
  const ticks = plan.channels.map((c) => `<path class="rb-ch ${heard.has(c.mhz) ? "heard" : ""} k-${esc(c.kind)}" d="M${x(+c.mhz)} 46V${H - 30}"><title>${esc(c.mhz)} ${esc(c.name)}</title></path>`).join("");
  return `<svg class="radio-band" viewBox="0 0 ${W} ${H}" role="img" aria-label="The airband, 118 to 137 MHz: ${plan.channels.length} channels, ${plan.slices.length} slices heard at once">
    <rect class="rb-air" x="8" y="22" width="${W - 16}" height="${H - 44}" rx="8"/>${grid}${slices}${ticks}</svg>`;
}

/** The airports near home with their frequencies, found by the server: a box to tick for each. */
let found = null, reach = 30;
function nearby(page) {
  const box = el(`<div class="near"></div>`);
  const paint = (busy, err) => {
    const list = found?.airports || [];
    box.innerHTML = `<div class="near-top"><span class="dim">Within</span>
        <div class="seg" role="radiogroup">${[15, 30, 60].map((n) => `<button type="button" role="radio" data-nm="${n}" aria-checked="${n === reach}">${n} nm</button>`).join("")}</div>
        <button class="btn small" data-find ${busy ? "disabled" : ""}>${busy ? "Looking…" : found ? "Look again" : "Find channels near home"}</button></div>
      ${err ? `<p class="set-error" role="alert">${esc(err)}</p>` : ""}
      ${found && !list.length ? `<p class="dim">No airport within ${found.nm} nm lists an airband frequency.</p>` : ""}
      ${list.map((a) => `<section class="near-ap"><header><b>${esc(a.code)}</b> ${esc(a.name)}<span class="dim small">${a.nm} nm</span></header>
        <ul>${a.frequencies.map((f) => `<li><label><input type="checkbox" data-mhz="${esc(f.mhz)}" data-name="${esc(f.name)}" ${f.chosen ? "checked" : ""}>
          <b>${esc(f.mhz)}</b><span>${esc(f.name)}</span><span class="dim small">${esc(f.about)}</span></label></li>`).join("")}</ul></section>`).join("")}
      ${found ? `<p class="dim small">From OurAirports (public domain), fetched ${esc(new Date(found.fetched * 1000).toLocaleDateString())}. Check them against a current chart before relying on them.</p>` : ""}`;
  };
  const find = async () => {
    paint(true);
    try { found = await call(`radio/nearby?nm=${reach}`); paint(); }
    catch (e) { if (e.message !== "signed out") paint(false, e.message); }
  };
  box.onclick = (e) => {
    const n = e.target.closest("[data-nm]");
    if (n) { reach = +n.dataset.nm; return find(); }
    if (e.target.closest("[data-find]")) find();
  };
  box.onchange = async (e) => {
    const c = e.target.closest("input[data-mhz]");
    if (!c) return;
    const mhz = c.dataset.mhz, same = (line) => (+String(line).trim().split(/\s+/)[0]).toFixed(3) === (+mhz).toFixed(3);
    const now = value("radio", "channels") || [];
    const list = c.checked ? (now.some(same) ? now : [...now, `${mhz} ${c.dataset.name}`]) : now.filter((line) => !same(line));
    c.disabled = true;
    try {
      await save("radio", "channels", list);
      for (const a of found.airports) for (const f of a.frequencies) if (f.mhz === mhz) f.chosen = c.checked;
      page.redraw();
    } catch (err) { c.checked = !c.checked; c.disabled = false; if (err.message !== "signed out") paint(false, err.message); }
  };
  paint();
  return box;
}

/** The channels, one a line, to add to and take from. */
function channelEditor(page) {
  const box = el(`<div class="chan-edit" data-setting="radio.channels"></div>`);
  const paint = () => {
    const list = value("radio", "channels") || [];
    box.innerHTML = `${list.length ? `<ol class="chan-list">${list.map((c, i) => {
        const [mhz, ...name] = String(c).trim().split(/\s+/);
        return `<li><b>${esc(mhz)}</b><span>${esc(name.join(" "))}</span><button class="icon-btn" data-rm="${i}" title="Take it away">${icon("x")}<span class="sr">Remove</span></button></li>`;
      }).join("")}</ol>` : `<p class="dim">No channels yet. Tower and approach first; 121.5 (guard) is added by itself.</p>`}
      <form class="chan-add"><input name="mhz" placeholder="118.700" inputmode="decimal" required pattern="1(1[89]|2[0-9]|3[0-6])\\.[0-9]{1,3}" aria-label="Frequency in MHz"><input name="name" placeholder="PDX Tower" aria-label="Its name"><button class="btn small">Add</button></form>
      <p class="set-error" role="alert" hidden></p>`;
  };
  const write = async (list) => {
    const err = box.querySelector(".set-error");
    try { await saveSaid("radio", "channels", list); page.redraw(); }
    catch (e) { if (e.message !== "signed out") { err.textContent = e.message; err.hidden = false; } }
  };
  box.onclick = (e) => { const b = e.target.closest("[data-rm]"); if (b) { const list = [...(value("radio", "channels") || [])]; list.splice(+b.dataset.rm, 1); write(list); } };
  box.onsubmit = (e) => {
    e.preventDefault();
    const f = e.target;
    write([...(value("radio", "channels") || []), `${(+f.mhz.value).toFixed(3)} ${f.name.value.trim()}`.trim()]);
  };
  paint();
  return box;
}

const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });

/** One call a line, newest first, each with its play button. Plays one at a time. */
function callLog() {
  const box = el(`<div class="call-log"><p class="dim">Loading…</p></div>`);
  let last = 0, player = null, playing = null;
  const stop = () => {
    if (player) { player.pause(); URL.revokeObjectURL(player.src); }
    player = null;
    box.querySelector(".playing")?.classList.remove("playing");
    playing = null;
  };
  const row = (c) => `<li data-id="${c.id}"><button class="icon-btn play" data-play="${c.id}" title="Play">${icon("play")}${icon("stop")}<span class="sr">Play</span></button>
    <span class="call-t">${clock(c.ts)}</span><b class="call-f">${esc(c.mhz)}</b><span class="call-ch">${esc(c.channel)}</span>
    <span class="call-d">${(c.end - c.ts).toFixed(1)} s</span><span class="call-st dim small">${esc(c.station)}${c.level != null ? ` · ${c.level.toFixed(0)} dB` : ""}</span></li>`;
  box.onclick = async (e) => {
    const b = e.target.closest("[data-play]");
    if (!b) return;
    const id = +b.dataset.play, was = playing;
    stop();
    if (was === id) return;
    playing = id;
    b.closest("li").classList.add("playing");
    try {
      const r = await fetch(`api/admin/radio/calls/${id}`, { credentials: "same-origin" });
      if (!r.ok) throw new Error(`the board's server said ${r.status}`);
      if (playing !== id) return;
      player = document.createElement("audio");
      player.src = URL.createObjectURL(await r.blob());
      player.onended = stop;
      await player.play();
    } catch (err) { stop(); box.querySelector(".set-error")?.remove(); box.prepend(el(`<p class="set-error" role="alert">Couldn't play it: ${esc(err.message)}</p>`)); }
  };
  box.load = async () => {
    const got = await call(`radio/calls?after=${last}&limit=${last ? 100 : 50}`);
    if (got.calls.length) {
      let list = box.querySelector("ol");
      if (!list) { box.innerHTML = ""; list = el(`<ol class="call-list"></ol>`); box.append(list); }
      list.insertAdjacentHTML("afterbegin", got.calls.map(row).join(""));
      while (list.children.length > 200) list.lastElementChild.remove();
      last = Math.max(last, ...got.calls.map((c) => c.id));
    } else if (!last) {
      box.innerHTML = `<p class="dim">${got.kept ? "No calls heard yet. They appear here a few seconds after each one ends." : "Calls aren't kept by this CloudWall: it runs without a logbook folder."}</p>`;
    }
    return got;
  };
  box.stop = stop;
  return box;
}

/** How the radio is on each station with a stick given to it. */
function stationRows(list) {
  if (!list.length) return [line("Stations", `<span class="dim">No station has said how its radio is yet: it says so within a minute of a stick being given to the radio.</span>`)];
  return list.map((r) => {
    const good = r.running;
    const said = r.state === "listening" ? `Listening${r.since ? ` for ${ago(r.since).replace(/ ago$/, "")}` : ""}` : r.state ? r.state[0].toUpperCase() + r.state.slice(1) : "Not reported";
    const tail = [r.calls != null ? plural(r.calls, "call") + " heard since it started" : "", r.last_call ? `last ${ago(r.last_call)}` : "", r.waiting ? `${r.waiting} waiting to be sent` : ""].filter(Boolean).join(" · ");
    const log = !good && r.log?.length ? `<pre class="radio-said">${esc(r.log.slice(-4).join("\n"))}</pre>` : "";
    return line(esc(r.station), `<span class="line-val"><span class="dot ${good ? "ok" : r.state === "off" ? "" : "warn"}"></span> ${esc(said)}</span><span class="dim small">${esc(tail)}</span>${log}${good ? levels(r) : ""}`);
  });
}

/** What rtl_airband says of each channel: its noise floor, the strongest signal now, and how often the squelch opened. */
function levels(r) {
  const rows = Object.entries(r.levels || {}).sort(([a], [b]) => a.localeCompare(b));
  if (!rows.length) return "";
  // dBFS: 0 is the loudest the stick can take; the bar runs from -60 (quiet) to 0
  const at = (v) => Math.max(0, Math.min(100, (v + 60) / 60 * 100));
  return `<ul class="chan-levels" aria-label="Each channel's levels">${rows.map(([mhz, c]) => `<li><b>${esc(mhz)}</b>
    <span class="lv" title="Noise floor ${c.noise ?? "?"} dBFS; signal ${c.signal ?? "?"} dBFS"><i class="lv-noise" style="width:${at(c.noise ?? -60)}%"></i><i class="lv-sig" style="left:${at(c.signal ?? -60)}%"></i></span>
    <span class="dim small">noise ${c.noise ?? "?"} dBFS · squelch opened ${plural(c.opens || 0, "time")}</span></li>`).join("")}</ul>
    <p class="dim small">The bar is the noise floor, the mark the signal. A noise floor near the right means the gain is too high (every channel hisses);
    a squelch that opens often with few calls heard is set too low.${r.levels_age > 60 ? ` Said ${r.levels_age} s ago.` : ""}</p>`;
}

/** Each channel's last hour, as a bar of how much of it was talk. */
function activity(hour) {
  if (!hour.length) return "";
  const most = Math.max(...hour.map((h) => h.seconds), 1);
  return `<ul class="chan-busy">${hour.map((h) => `<li><b>${esc(h.mhz)}</b><span class="bar"><i style="width:${Math.max(2, h.seconds / most * 100)}%"></i></span><span class="dim small">${plural(h.calls, "call")}, ${h.seconds} s</span></li>`).join("")}</ul>`;
}

export default {
  id: "radio", views: [["heard", "Heard"], ["channels", "Channels"], ["listening", "Listening"]],      // for search; drawn below
  async draw(page) {
    page.leave = () => log.stop();
    page.redraw = redrawer(page, this);
    const [plan, heard] = await Promise.all([call("radio/plan"), call("radio/calls?limit=1")]);
    const on = value("radio", "enabled");
    const listening = heard.stations.filter((s) => s.running).length;
    page.append(head(title("radio"), "The VHF airband radio: its channels and sticks, and the calls the stations hear.",
      `<a class="status-link" href="#radio/listening">${!on ? `<span class="status">off</span>` : listening ? `<span class="status ok">listening</span>` : `<span class="status warn">not listening yet</span>`}</a>`));
    const t = pageTroubles("radio");
    if (t) page.append(t);

    const hero = el(`<section class="glass radio-hero">
      <div class="radio-top">${icon("radio", "big-ico")}<div><b>${plan.sticks.length ? plural(plan.sticks.length, "stick") + " given to the radio" : "No stick given to the radio"}</b>
        <p>${plan.sticks.length ? `On ${[...new Set(plan.sticks.map((s) => s.station))].map(esc).join(", ")}. ` : "On the Stations page, set a stick's job to VHF radio. "}${plan.channels.length ? `${plural(plan.channels.length, "channel")}; ${plan.mode === "scan" ? "one stick scans them" : "each stick hears the 2 MHz slice with the most of them, all at once"}.` : "No channels set yet."}</p></div></div>
      ${band(plan)}
      <div class="radio-key"><span class="k heard">Heard at once</span><span class="k other">Scanned or not heard</span></div>
    </section>`);

    const log = callLog();
    const busy = el(`<div class="busy-box">${activity(heard.hour)}</div>`);
    const states = el(`<div></div>`);
    states.append(...stationRows(heard.stations));

    const rows = plan.slices.map((s, i) => line(`Stick ${i + 1}`, `<span class="line-val">${esc(s.station || "")}${s.serial ? ` <code>${esc(s.serial)}</code>` : ""}: ${(s.lo / 1e6).toFixed(2)} to ${(s.hi / 1e6).toFixed(2)} MHz</span>
      <span class="dim small">${s.channels.map((c) => `${esc(c.mhz)} ${esc(c.name)}`).join("; ") || "no channels in its slice"}</span>`));
    if (plan.scanner) rows.push(line("Scanning", `<span class="line-val">${esc(plan.scanner.station || "")} <code>${esc(plan.scanner.serial || "")}</code></span><span class="dim small">${plan.scan.map((c) => `${esc(c.mhz)} ${esc(c.name)}`).join("; ")}</span>`));
    else if (plan.scan.length) rows.push(line("Not heard", `<span class="dim small">${plan.scan.map((c) => `${esc(c.mhz)} ${esc(c.name)}`).join("; ")}: no stick left to scan them</span>`));
    if (!plan.sticks.length) rows.push(line("Given to the radio", `<span class="line-val"><span class="dot"></span> None</span><a class="btn small" href="#stations">Give one on the Stations page</a>`));

    const L = plan.listening;
    const which = L.group ? `the group <b>${esc(L.group)}</b>: ${plural(plan.channels.length, "channel")}`
      : L.picked ? `${L.picked} of the ${plural(L.of, "channel")}, picked one by one` : `every channel (${L.of})`;

    views(page, "radio", [
      { id: "heard", title: "Heard", icon: "play", draw: (body) => body.append(
        group("Heard lately", "Newest first; tap one to play it", [log, busy]),
        group("Stations", "How the radio is on each", [states])) },
      { id: "channels", title: "Channels", icon: "list", draw: (body) => body.append(
        hero,
        group("Channels", "Frequency in MHz, then its name", [channelEditor(page)]),
        group("Find channels", "The frequencies of the airports near home: tick the ones to hear", [nearby(page)]),
        group("On the wall's Scanner", "What the screens have chosen to hear", [
          line("Listening to", `<span class="line-val">${which}</span><span class="dim small">${L.groups.length ? `Groups: ${L.groups.map(esc).join(", ")}. ` : ""}Groups and picks are made on the wall's Scanner tab; the channels above are the list they choose from.</span>`,
            [el(`<a class="btn small" href="${esc(location.pathname.replace(/\/admin\/?$/, ""))}/" target="_blank" rel="noopener">Open the wall</a>`)]),
        ])) },
      { id: "listening", title: "Listening", icon: "radio", draw: (body) => body.append(
        group("Listening", "Each station runs its receiver from these", [
          toggle("radio", "enabled", { on: "On: each station with a stick given to the radio runs rtl_airband and sends the calls it hears.", off: "Off: the stations' sticks are left alone.", saved: () => page.redraw() }),
          cards("radio", "mode", { options: [
            { value: "parked", title: "Parked", body: "Each stick hears the 2 MHz slice holding most of the channels, every one of them at once. Nothing said there is missed.", icon: "radio" },
            { value: "scan", title: "Scan", body: "One stick hops through every channel, one at a time: it hears more of them, but misses the start of calls.", icon: "positions" },
          ], saved: () => page.redraw() }),
          toggle("radio", "voice_filter", { on: "On: each call cut to the voice band (300 Hz to 3 kHz), less rumble and hiss.", off: "Off: the audio as received." }),
          stepper("radio", "gain", { min: 0, max: 49.6, step: 2 }),
          stepper("radio", "squelch", { min: 0, max: 40, step: 1, presets: [[0, "Auto"], [12], [15]] }),
          stepper("radio", "ppm", { min: -200, max: 200, step: 1 }),
          stepper("radio", "keep_days", { min: 1, max: 365, step: 1, presets: [[2], [7], [30]] }),
        ]),
        group("Sticks", "Which channels each hears", rows)) },
    ], on && plan.sticks.length ? "heard" : "listening");

    await log.load();
    const timer = setInterval(async () => {
      if (!page.isConnected) { log.stop(); return clearInterval(timer); }
      if (document.hidden) return;
      try {
        const got = await log.load();
        busy.innerHTML = activity(got.hour);
        states.replaceChildren(...stationRows(got.stations));
      } catch { /* the next try */ }
    }, 4000);
  },
};
