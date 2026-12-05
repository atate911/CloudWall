// Safekeeping page: backups of what can't be downloaded again (logbooks, settings, keys, stations), made daily, the
// disk as one bar, and where things are kept.
import { el, esc, S, call, toast, value, button, bytes, ago, when, day, plural, loadOverview, title, redrawer } from "../core.js";
import { icon } from "../icons.js";
import { diskBar } from "../draw.js";
import { head, pageTroubles, copyable } from "../parts.js";
import { stepper, text, group, line, advanced } from "../controls.js";

function strip(list) {
  const now = Date.now() / 1000, span = 30 * 86400, W = 600;
  const x = (t) => 6 + (1 - (now - t) / span) * (W - 12);
  const weeks = [0, 7, 14, 21, 28].map((d) => `<path class="bk-grid" d="M${x(now - d * 86400)} 6v26"/><text class="bk-lab" x="${x(now - d * 86400)}" y="46" text-anchor="${d ? "middle" : "end"}">${d ? `${d} days ago` : "today"}</text>`).join("");
  const dots = list.filter((b) => now - b.made < span).map((b, i) => `<circle class="bk-dot ${i === 0 ? "newest" : ""}" cx="${x(b.made)}" cy="19" r="${i === 0 ? 7 : 5}"><title>${when(b.made)}: ${bytes(b.size)}</title></circle>`).join("");
  return `<svg class="bk-strip" viewBox="0 0 ${W} 50" role="img" aria-label="${plural(list.length, "backup")} in the last 30 days"><path class="bk-axis" d="M6 19H${W - 6}"/>${weeks}${dots}</svg>`;
}

function fileName(name) {
  const places = S.overview.places || [];
  const m = /^place-(.+)\.db$/.exec(name);
  if (m) return `${places.find((p) => p.id === m[1])?.name || m[1]}'s logbook`;
  if (/health/.test(name)) return "Problems recorded";
  if (/shared|lookup/.test(name)) return "Lookups and sessions";
  return `${places[0]?.name || "The house"}'s logbook`;
}

export default {
  id: "backups", async draw(page) {
    const o = S.overview, st = o.storage, b = await call("backups");
    const last = b.backups[0];
    const stale = !last || Date.now() / 1000 - last.made > 14 * 86400;
    page.append(head(title("backups"), "Backups of the settings and logbooks, restoring one, and disk use."));
    const t = pageTroubles("backups");
    if (t) page.append(t);

    const hero = el(`<section class="safe-hero">
      <div class="glass backup-now ${stale ? "stale" : ""}">
        <div class="bk-top"><div>${icon("safekeeping", "big-ico")}</div>
          <div><span class="fact-label">Last backed up</span><b class="fact-huge">${last ? ago(last.made) : "Never"}</b>
          <span class="fact-sub">${last ? `${when(last.made)}, ${bytes(last.size)}: the settings, keys, stations and every logbook` : "Nothing is copied yet: a full disk or a failed card would lose every logbook"}</span></div>
          <div class="bk-act"></div></div>
        ${strip(b.backups)}
      </div>
      <div class="disk-side"><h2>The disk</h2>${st.disk ? `<b class="fact-big">${bytes(st.disk.free)} free</b><span class="fact-sub">of ${bytes(st.disk.total)}</span>` : `<b class="fact-big">${o.demo ? "In memory" : "Unknown"}</b>`}
        <div class="disk-slot"></div></div>
    </section>`);
    hero.querySelector(".bk-act").append(button(`${icon("safekeeping")} Back up now`, async () => {
      const got = await call("backups", {}); toast(got.said.replace(/^./, (c) => c.toUpperCase())); await loadOverview(); page.redraw();
    }, stale ? "" : "quiet"));
    if (st.disk) {
      const logbooks = Object.values(st.files || {}).reduce((a, n) => a + n, 0), cache = st.cache || 0, calls = st.calls || 0;
      const used = st.disk.total - st.disk.free;
      hero.querySelector(".disk-slot").innerHTML = diskBar([
        { label: "logbooks", bytes: logbooks, cls: "s-log" }, { label: "map tiles and logos", bytes: cache, cls: "s-cache" },
        ...(calls ? [{ label: "radio calls", bytes: calls, cls: "s-calls" }] : []),
        { label: "everything else", bytes: Math.max(0, used - logbooks - cache - calls), cls: "s-other" }, { label: "free", bytes: st.disk.free, cls: "s-free" },
      ]);
    }
    page.append(hero);
    page.redraw = redrawer(page, this);

    const copies = el(`<div class="copies">${b.backups.length ? `<ol class="copy-list">${b.backups.map((x, i) => `<li>
        <span class="copy-when"><b>${day(x.made)}</b> ${new Date(x.made * 1000).toLocaleTimeString([], { timeStyle: "short" })}${i === 0 ? ` <span class="tag">newest</span>` : ""}</span>
        <span class="copy-size">${bytes(x.size)}</span>
        <a class="icon-btn" href="api/admin/backups/${encodeURIComponent(x.name)}" download title="Download ${esc(x.name)}">${icon("download")}<span class="sr">Download</span></a></li>`).join("")}</ol>` : `<p class="dim">None yet. Back up now makes the first, or at the machine: <code>sudo cloudwall backup</code>.</p>`}</div>`);
    page.append(group("Backups", "The last seven are kept; keep a downloaded copy off this disk", [
      stepper("storage", "backup_days", { min: 0, max: 30, step: 1, unitLabel: "days", presets: [[0, "Never"], [1], [7]],
        says: (v) => v ? `A backup is made by itself when the newest is ${plural(v, "day")} old. Download one now and then: a copy on this disk is lost with it.` : "Only when you make one: Back up now, or <code>sudo cloudwall backup</code>." }),
      line("Kept in", `<code>${esc(b.folder)}</code>`),
      line("Copies", copies),
      line("Restore", copyable(`sudo cloudwall restore ${b.folder}/${last?.name || "<file>"} --yes`)),
    ]));

    const files = Object.entries(st.files || {}).sort((a, z) => z[1] - a[1]), biggest = Math.max(1, ...files.map((f) => f[1]));
    page.append(group("Storage", "", [
      files.length ? line("Logbooks", el(`<ul class="kept">${files.map(([n, size]) => `<li><span><b>${esc(fileName(n))}</b><code>${esc(n)}</code></span><span class="kept-bar"><i style="width:${Math.max(2, size / biggest * 100)}%"></i></span><span>${bytes(size)}</span></li>`).join("")}</ul>`)) : null,
      line("Types seen", `<p class="dim">Every aircraft type the logbooks have seen, how often, and what CloudWall lacks for each (its drawing, measurements, wake category, seats, write-up), as a JSON file. At the machine: <code>sudo cloudwall types</code>.</p>`,
        [el(`<a class="btn quiet small" href="api/admin/types" download>${icon("download")} Download</a>`)]),
      stepper("storage", "keep_days", { min: 0, max: 3650, step: 30, unitLabel: "days", presets: [[0, "For ever"], [90], [365]],
        says: (v) => v ? `Flyovers older than ${plural(v, "day")} are deleted from the logbook a few times a day, and the space given back to the disk.` : "Every flyover is kept for ever: the logbook grows with each one." }),
      stepper("map", "cache_mb", { step: 250, min: 100, unitLabel: "MB", presets: [[500], [2000], [5000]], says: (v) => `${bytes(st.cache)} used. Past ${v} MB, the oldest tiles are removed once a day.` }),
      advanced(() => value("storage", "db_path") || value("storage", "cache_dir") ? "folders of your own" : "the install's own folders", [
        text("storage", "db_path", { mono: true, empty: `The install's own: ${st.folder}` }),
        text("storage", "cache_dir", { mono: true, empty: "The install's own" }),
      ]),
    ]));
  },
};
