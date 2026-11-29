"""Everything about how CloudWall stands, as one plain-text report: its problems with what they mean
and what to do, recent incidents, each place's feeds, each station, the radio, the settings that
do nothing, and the recent warnings in the log. For pasting into a message or an AI to ask for
help: nothing secret goes in (no keys, passwords or private links), and each part is gathered on
its own, so one that fails says so and the rest still come.
"""
import socket
import time

from .. import __version__


def _when(t, now):
    if not t:
        return "never"
    ago = now - t
    span = f"{ago:.0f} s" if ago < 120 else f"{ago / 60:.0f} min" if ago < 7200 else f"{ago / 3600:.1f} h" if ago < 172800 else f"{ago / 86400:.0f} days"
    return f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(t))} ({span} ago)"


def _part(out, title, fn):
    out.append(f"\n== {title} ==")
    try:
        lines = fn()
        out.extend(lines if lines else ["(nothing)"])
    except Exception as e:                  # one part failing still leaves the rest
        out.append(f"(couldn't be gathered: {type(e).__name__}: {e})")


def text(admin):
    now = time.time()
    out = [f"CloudWall report, {time.strftime('%Y-%m-%d %H:%M:%S %Z', time.localtime(now))} "
           f"({time.strftime('%H:%MZ', time.gmtime(now))})",
           f"Version {__version__} on {socket.gethostname()}, running for {_when(admin.started, now).split('(')[1].rstrip(')').replace(' ago', '')}"
           + (", demo mode" if admin.demo else "")]

    def problems():
        rep = admin.watch.report() if admin.watch else {"open": []}
        lines = []
        for f in rep.get("open") or []:
            lines.append(f"- [{f.get('state')}] {f.get('summary')}" + (f"  (code {f['code']})" if f.get("code") else "")
                         + (f", for {_when(f.get('since'), now).split('(')[1].rstrip(')').replace(' ago', '')}" if f.get("since") else ""))
            if f.get("detail"):
                lines.append(f"    Means: {f['detail']}")
            for s in f.get("steps") or []:
                lines.append(f"    Step: {s}")
        return lines or ["No problems open."]
    _part(out, "Problems open now", problems)

    def incidents():
        rows = admin.incidents.recent(25) if admin.incidents else []
        return [f"- {_when(r['started'], now)}: [{r['state']}] {r['summary']} ({r['code'] or r['part']})"
                + (f", ended {_when(r['ended'], now)}" if r.get("ended") else ", still open") for r in rows]
    _part(out, "Recent incidents (newest first)", incidents)

    def places():
        ov = admin.overview()
        lines = []
        for p in ov["places"]:
            st = p["status"] or {}
            lines.append(f"- {p['name']} ({p['airport']}): {p['aircraft']} aircraft in range, {p['today']} flyovers today; "
                         f"feed {st.get('source')}, last update {_when(st.get('updated'), now)}, every {st.get('every')} s"
                         + (f"; error: {st['error']}" if st.get("error") else ""))
            for label, v in (p.get("feeds") or {}).items():
                lines.append(f"    {label} ({v.get('host')}): {v.get('count')} aircraft placed, last answer {_when(v.get('ok_at'), now)}"
                             + (f", down since {_when(v['down_since'], now)} ({v.get('error')})" if v.get("down_since") else "")
                             + (f", positions {v['lag_s']:.1f} s old on arrival" if v.get("lag_s") is not None else "")
                             + (f", its clock {v['skew_s']:+.1f} s from ours" if v.get("skew_s") is not None else ""))
        if ov.get("provider"):
            pr = ov["provider"]
            lines.append(f"- Paid routes: {pr.get('label')}, {pr.get('used_today')} used today"
                         + (f", paused: {pr['problem']}" if pr.get("problem") else ""))
        return lines
    _part(out, "Places and feeds", places)

    def stations():
        got = admin.stations_list()
        lines = []
        for st in got.get("stations") or []:
            f = st.get("facts") or {}
            lines.append(f"- {st['name']} ({f.get('host', '?')}, CloudWall {f.get('cloudwall', '?')}): last report {_when(st.get('seen'), now)}")
            bits = []
            if f.get("board"):
                bits.append(f.get("board"))
            if f.get("temp_c") is not None:
                bits.append(f"{f['temp_c']:.0f} °C")
            if f.get("throttled") is not None:
                bits.append(f"power flags {f['throttled']:#x}")
            if (f.get("disk") or {}).get("total"):
                bits.append(f"SD card {100 * (1 - f['disk']['free'] / f['disk']['total']):.0f}% used")
            if bits:
                lines.append("    " + ", ".join(bits))
            jobs = st["desired"].get("jobs") or {}
            for s in f.get("sdr") or []:
                key = s.get("serial") or s.get("id")
                lines.append(f"    stick {key} ({s.get('name') or s.get('id')}): {jobs.get(key, 'no job')}")
            dec = f.get("decoder")
            if dec:
                lines.append(f"    decoder: {dec.get('aircraft')} aircraft, {dec.get('with_pos')} with a position"
                             + (f", gain {dec['gain_db']} dB" if dec.get("gain_db") is not None else ""))
            for name, fd in (f.get("feeders") or {}).items():
                lines.append(f"    {name}: {'connected' if fd.get('connected') else 'not connected'} {fd.get('detail') or ''}".rstrip())
            shared = f.get("sharing") or []
            if shared:
                say = {True: "connected", False: "NOT connected", None: "status unknown"}
                lines.append("    also shared with: " + "; ".join(f"{s['name']}{' (MLAT)' if s['kind'] == 'mlat' else ''} {say[s['connected']]}" for s in shared))
            radio = (st.get("applied") or {}).get("radio") or {}
            if radio:
                lines.append(f"    radio: {radio.get('state')}" + (f", {radio['calls']} calls since it started" if radio.get("calls") is not None else "")
                             + (f", {radio['waiting']} waiting to be sent" if radio.get("waiting") else ""))
                for l in (radio.get("log") or [])[-6:]:
                    lines.append(f"      rtl_airband: {l}")
            for fi in st.get("findings") or []:
                if fi.get("state") != "ok":
                    lines.append(f"    [{fi.get('state')}] {fi.get('summary')}" + (f" (code {fi['code']})" if fi.get("code") else ""))
        return lines or ["No station has joined."]
    _part(out, "Stations", stations)

    def radio():
        r = (admin.saved().get("radio") or {})
        s = admin.scanner()
        listening = [c for c in s["channels"] if c["listening"]]
        return [f"On: {s['on']}; mode {s['mode']}; listening to "
                + (f"the {s['group']} group" if s["group"] else f"{len(s['picked'])} chosen" if s["picked"] else "every channel")
                + f"; gain {r.get('gain')} dB, squelch {r.get('squelch') or 'auto'}, voice filter {'on' if r.get('voice_filter', True) else 'off'}",
                f"{s['today']} calls today; slices heard at once: "
                + (", ".join(f"{x['lo'] / 1e6:.3f}-{x['hi'] / 1e6:.3f} MHz" for x in s["slices"]) or "none"),
                "Channels (heard: inside a stick's slice, or scanned):"] + [
                    f"- {c['mhz']} {c['name']}: " + ("not listened to" if c not in listening else
                                                    "heard" if s["mode"] == "scan" or any(x["lo"] <= float(c["mhz"]) * 1e6 <= x["hi"] for x in s["slices"])
                                                    else "listened to but OUTSIDE the slice: not heard")
                    + f", {c['calls']} calls this hour" for c in s["channels"]]
    _part(out, "The radio", radio)

    def settings():
        got = admin.settings()
        lines = [f"Settings file: {admin.cfg.get('_path') or 'none (built-in defaults)'}"]
        lines += [f"- Doing nothing: [{x['section']}] {x['key']}" + (f" (belongs under [{x['belongs']}])" if x.get("belongs") else "")
                  for x in got.get("strays") or []]
        lines += [f"- {p}" for p in admin.cfg.get("_problems") or []]
        return lines
    _part(out, "Settings", settings)

    def log():
        from ..core import logs
        rows = logs.RECENT.since(0, "warning")[-40:]
        return [f"{time.strftime('%m-%d %H:%M:%S', time.localtime(r['t']))} {r['level'].upper()} {r['name']}: {r['text']}" for r in rows]
    _part(out, "Recent warnings and errors in the log", log)
    return "\n".join(out) + "\n"
