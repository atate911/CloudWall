// A station's machine, drawn the same wherever it appears (the ADS-B page, the Stations page): a
// row for each part it reports, with its state's dot, and the commands to run on it.
import { el, esc, num, ago, lasted, bytes, plural, S } from "./core.js";
import { line, advanced } from "./controls.js";
import { copyable } from "./parts.js";
import { icon } from "./icons.js";

const dot = (st) => `<span class="dot ${st}"></span>`;
export const JOBS = [["adsb", "ADS-B"], ["vhf", "VHF radio"], ["spare", "Spare"]];

/** Rows for what a station's machine says about itself (sense/station.py's facts). */
export function machineRows(f, wallCode) {
  const rows = [];
  const up = f.uptime_s != null ? lasted(f.uptime_s) : null;
  rows.push(line("Machine", `<span class="line-val">${esc(f.board || f.host || "Receiver")}</span>
    <span class="dim small">${[f.host, f.os, f.image ? `${f.image} image` : "", up ? `up ${up}` : "", f.cloudwall && !f.code ? `CloudWall ${f.cloudwall}` : ""].filter(Boolean).map(esc).join("; ")}</span>`));
  if (wallCode) {
    const same = f.code === wallCode;
    rows.push(line("Code", `<span class="line-val">${dot(same ? "ok" : "warn")} ${same ? "The same as the wall's" : f.code ? "Not the wall's" : "From before the code was reported"}</span>
      <span class="dim small">${f.code ? `<code>${esc(f.code)}</code>` : ""}${same ? "" : `; the wall runs <code>${esc(wallCode)}</code>. On it: <code>cd ~/CloudWall &amp;&amp; git pull</code>, then <code>sudo cloudwall upgrade</code>.`}</span>`));
  }
  if (f.throttled != null) {
    const now = f.throttled & 0x1, since = f.throttled & 0x10000, slow = f.throttled & 0x4;
    rows.push(line("Power", `<span class="line-val">${dot(now ? "fail" : since ? "warn" : "ok")} ${now ? "Under-voltage now" : since ? "Under-voltage has happened since it started" : "No under-voltage since it started"}</span>
      ${slow ? `<span class="dim small">It is slowing itself down now (heat or power).</span>` : ""}`));
  }
  if (f.temp_c != null) rows.push(line("Temperature", `<span class="line-val">${dot(f.temp_c >= 80 ? "fail" : f.temp_c >= 70 ? "warn" : "ok")} ${num(f.temp_c)} °C</span>`));
  if (f.clock_synced != null) rows.push(line("Clock", `<span class="line-val">${dot(f.clock_synced ? "ok" : "warn")} ${f.clock_synced ? "Synchronised" : "Not synchronised: MLAT positions need it"}</span>`));
  if (f.disk?.total) {
    const used = 100 * (1 - f.disk.free / f.disk.total);
    rows.push(line("SD card", `<span class="line-val">${dot(used >= 97 ? "fail" : used >= 90 ? "warn" : "ok")} ${num(used)}% used</span>
      <span class="meter-bar"><i style="width:${used.toFixed(1)}%" class="${used >= 90 ? "warn" : ""}"></i></span><span class="dim small">${bytes(f.disk.free)} free of ${bytes(f.disk.total)}</span>`));
  }
  if (f.memory?.total) rows.push(line("Memory", `<span class="line-val">${bytes(f.memory.available)} free</span><span class="dim small">of ${bytes(f.memory.total)}${f.load ? `; load ${f.load.map((x) => x.toFixed(2)).join(", ")} on ${f.cpus || "?"} cores` : ""}</span>`));
  const dec = f.decoder;
  if (dec || f.image || ["readsb", "dump1090-fa", "dump1090-mutability"].some((n) => f.units?.[n])) {
    rows.push(line("ADS-B decoder", dec ? `<span class="line-val">${dot(f.checked - dec.now > 60 ? "fail" : "ok")} ${num(dec.aircraft)} aircraft, ${num(dec.with_pos)} with a position</span>
        <span class="dim small">${esc(dec.where)}${dec.gain_db != null ? `; gain ${dec.gain_db} dB${f.gain_control?.auto ? ", automatic" : ""}` : ""}${dec.dropped_pct != null ? `; ${dec.dropped_pct}% of samples dropped in 15 min` : ""}</span>`
      : `<span class="line-val">${dot("off")} No decoder's data on this machine</span>`));
  }
  const mlats = (f.sharing || []).filter((s) => s.kind === "mlat");
  if (dec && (mlats.length || dec.mlat)) {
    // MLAT places aircraft without ADS-B by timing at several receivers: it needs this one synced with its neighbours
    const synced = mlats.filter((s) => s.synced === true), known = mlats.filter((s) => s.synced != null);
    rows.push(line("MLAT", `<span class="line-val">${dot(dec.mlat || synced.length ? "ok" : known.length ? "warn" : "idle")} ${dec.mlat ? `${plural(dec.mlat, "aircraft")} placed by MLAT now` : "None placed by MLAT just now"}</span>
      <span class="dim small">${known.length ? mlats.filter((s) => s.synced != null).map((s) => `${esc(s.name)}: ${s.synced ? `synced${s.peers ? ` with ${s.peers} receivers` : ""}` : "not synced"}`).join("; ")
        : `${mlats.length ? `${plural(mlats.length, "service")} doing MLAT. ` : ""}An empty sky (at night) places none; with traffic about and none placed for long, check MLAT in adsb.im.`}</span>`));
  }
  const im = f.adsbim;
  if (im) {
    rows.push(line("adsb.im", `<span class="line-val">${dot(im.update ? "warn" : "ok")} ${esc(im.version)}${im.update ? `: ${esc(im.latest)} is out` : ""}</span>
      ${im.update ? `<span class="dim small">Update it from adsb.im's own page, under System${f.lan ? `: <a class="out" href="http://${esc(f.lan)}/" target="_blank" rel="noopener">open adsb.im ${icon("open")}</a> (on your home network)` : ""}.</span>`
        : `<span class="dim small">${im.latest ? "The newest release." : "Its newest release isn't known yet."}</span>`}`));
  }
  const units = Object.entries(f.units || {}), boxes = Object.entries(f.containers || {});
  if (units.length || boxes.length) {
    rows.push(line("Services", `<ul class="chips svc">${units.map(([n, st]) => `<li class="${st === "active" ? "ok" : st === "failed" ? "fail" : "off"}">${esc(n)} <b>${esc(st)}</b></li>`).join("")}
      ${boxes.map(([n, st]) => `<li class="${/^Up/.test(st) ? "ok" : "fail"}">${esc(n)} <b>${esc(st.replace(/\s*\(.*\)/, ""))}</b></li>`).join("")}</ul>`));
  }
  const fd = Object.entries(f.feeders || {}), shared = f.sharing || [];
  if (fd.length || shared.length) {
    // FlightAware and Flightradar24 first; then everything else the decoder sends to, folded away
    const say = (c) => c === true ? "connected" : c === false ? "not connected" : "status unknown";
    const up = shared.filter((s) => s.connected === true).length, known = shared.filter((s) => s.connected != null).length;
    const more = shared.length ? `<details class="sharing"><summary>${icon("down", "chev")} Also shared with ${shared.length} other${shared.length === 1 ? "" : "s"}${known ? `: ${up} of ${known} connected` : ""}</summary>
      <ul>${shared.map((s) => `<li>${dot(s.connected === true ? "ok" : s.connected === false ? "warn" : "idle")} <b>${esc(s.name)}</b>${s.kind === "mlat" ? " <span class=\"dim\">MLAT</span>" : ""} <span class="dim small">${say(s.connected)}${s.synced != null ? (s.synced ? `, synced${s.peers ? ` with ${s.peers}` : ""}` : ", not synced") : ""}</span></li>`).join("")}</ul></details>` : "";
    const change = f.lan ? `<a class="out small" href="http://${esc(f.lan)}/" target="_blank" rel="noopener">Turn them on or off in adsb.im ${icon("open")}</a><span class="dim small">on your home network; under its Setup menu</span>` : "";
    rows.push(line("Sharing", change + fd.map(([n, x]) => `<span class="line-val">${dot(x.connected ? "ok" : "warn")} ${{ flightaware: "FlightAware", flightradar24: "Flightradar24" }[n] || esc(n)}: ${say(x.connected)}</span>`).join("") + more));
  }
  if (f.units?.["adsb-tunnel"]) rows.push(line("Tunnel", `<span class="line-val">${dot(f.units["adsb-tunnel"] === "active" ? "ok" : "fail")} adsb-tunnel ${esc(f.units["adsb-tunnel"])}</span>`));
  const progs = Object.entries(f.radio || {}).filter(([, v]) => v);
  if (progs.length) rows.push(line("Radio programs", `<span class="line-val">${progs.map(([n]) => esc(n)).join(", ")} installed</span><span class="dim small">rtl_airband is run by the station while the radio listens (the Radio page).</span>`));
  return rows;
}

/** The commands for what's done at the machine itself (the station only reads). */
export function commandRows(f) {
  const decoderUnit = ["readsb", "dump1090-fa", "dump1090-mutability"].find((n) => f?.units?.[n]);
  return [
    line("Check it", copyable("cloudwall station --check")),
    f?.decoder || decoderUnit || f?.image ? line("Restart the decoder", copyable(decoderUnit ? `sudo systemctl restart ${decoderUnit}` : f.image === "adsb.im" ? "sudo docker restart ultrafeeder" : "sudo systemctl restart readsb")) : null,
    line("Update it", copyable("cd ~/CloudWall && git pull && sudo python3 -m cloudwall upgrade")),
    line("Restart it", copyable("sudo reboot")),
  ].filter(Boolean);
}

/** The facts, then the commands under an Advanced row: as the ADS-B page shows a receiver. */
export function machineGroupRows(f) {
  return [...machineRows(f), advanced(() => "commands to run on this machine", commandRows(f))];
}

const thisMachine = (h) => h === "localhost" || /^127\./.test(h) || h === "[::1]";

/** The address a station joins this wall at: as this board is reached, with its private link if any;
 * opened on the wall's own machine (localhost), its name on the internet instead, where one is set. */
export const wallAddress = () => {
  const path = location.pathname.replace(/\/admin\/?$/, "");
  if (thisMachine(location.hostname) && S.overview?.address) return `https://${S.overview.address}${path}`;
  return `${location.origin}${path}`;
};

/** The steps that bring a machine onto this wall, with the code the board made. */
export function joinSteps(code) {
  const box = el(`<ol class="steps big station-steps">
    <li><b>On the Pi</b>, update CloudWall and install the station (a new Pi: clone CloudWall into ~/CloudWall first, as on the others):<div data-copy="cd ~/CloudWall && git pull && sudo python3 -m cloudwall install --role station"></div></li>
    <li><b>On the Pi</b>, join it to this wall${code ? "" : " (make a code first)"}:<div data-copy="sudo cloudwall station join ${esc(wallAddress())} ${esc(code || "<code>")}"></div>
      ${thisMachine(new URL(wallAddress()).hostname) ? `<p class="dim small">This board is open on the wall's own machine, so the address above only works there. Put in the address the Pi reaches the wall at (its https:// name, or its address on the home network), or set it once under Access, <i>Name on the internet</i>.</p>` : ""}</li>
  </ol>`);
  box.querySelectorAll("[data-copy]").forEach((d) => d.replaceWith(copyable(d.dataset.copy)));
  return box;
}

export { ago };
