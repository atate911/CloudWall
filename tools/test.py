"""Runs the test suite on every core: python3 tools/test.py [-j N] [names...]

A class with setUpClass is never split: its setup would run once per share.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import unittest
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "cloudwall" / "test-times.json"
GUESS_S = 0.4      # per test never timed
FAILED = re.compile(r"^(FAIL|ERROR): \S+ \((\S+)\)", re.M)     # unittest's line for each test that failed
SHOWN = 6          # failed tests named on the last line


def cases(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from cases(t)
        else:
            yield t


def classes(names):
    """{class id: (class, [test ids])}"""
    sys.path[:0] = [str(TESTS), str(ROOT)]
    loader = unittest.TestLoader()
    try:
        suite = loader.loadTestsFromNames(names) if names else loader.discover(str(TESTS), top_level_dir=str(TESTS))
    except (ImportError, AttributeError) as e:
        raise SystemExit(f"no such test: {e}")
    found = defaultdict(list)
    kinds = {}
    for t in cases(suite):
        tid = t.id()
        if tid.startswith("unittest.loader._FailedTest"):
            raise SystemExit(f"a test module didn't import: {tid.rsplit('.', 1)[-1]}\n{t._exception}")
        cid = tid.rsplit(".", 1)[0]
        found[cid].append(tid)
        kinds[cid] = type(t)
    return {cid: (kinds[cid], ids) for cid, ids in found.items()}


def shared_setup(cls):
    return any("setUpClass" in vars(k) for k in cls.__mro__ if k is not unittest.TestCase)


def plan(found, times, jobs):
    """[(label, class id, [test ids], estimated s)], longest first."""
    est = {cid: times.get(cid, GUESS_S * len(ids)) for cid, (_, ids) in found.items()}
    target = max(sum(est.values()) / jobs, 1.0)
    units = []
    for cid, (cls, ids) in found.items():
        n = 1 if shared_setup(cls) or len(ids) < 4 else min(len(ids) // 2, max(1, round(est[cid] / target * 1.5)))
        for i in range(n):
            share = ids[i::n]
            units.append((cid if n == 1 else f"{cid} [{i + 1}/{n}]", cid, share, est[cid] * len(share) / len(ids)))
    return sorted(units, key=lambda u: -u[3])


def run(unit, env):
    label, cid, ids, _ = unit
    t0 = time.monotonic()
    p = subprocess.run([sys.executable, "-m", "unittest", *ids], cwd=ROOT, env=env, capture_output=True, text=True)
    took = time.monotonic() - t0
    out = p.stderr + p.stdout
    ran = int((re.search(r"^Ran (\d+) tests?", out, re.M) or [0, 0])[1])
    skipped = int((re.search(r"skipped=(\d+)", out) or [0, 0])[1])
    return label, cid, len(ids), p.returncode == 0, ran, skipped, took, out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("-j", "--jobs", type=int, default=len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count(),
                    help="processes at once (default: every core this process may use)")
    ap.add_argument("names", nargs="*", help="test modules, classes or methods, as unittest takes them (default: all)")
    a = ap.parse_args()
    try:
        times = json.loads(CACHE.read_text())
    except (OSError, ValueError):
        times = {}
    found = classes(a.names)
    units = plan(found, times, a.jobs)
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(TESTS), str(ROOT), os.environ.get("PYTHONPATH")])), PYTHONDONTWRITEBYTECODE="1")
    t0, spent, total, skipped, bad = time.monotonic(), defaultdict(float), 0, 0, []
    print(f"{sum(len(ids) for _, ids in found.values())} tests in {len(units)} units on {a.jobs} processes", flush=True)
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        for f in as_completed([pool.submit(run, u, env) for u in units]):
            label, cid, n, ok, ran, skip, took, out = f.result()
            spent[cid] += took
            total += ran
            skipped += skip
            print(f"{'ok  ' if ok else 'FAIL'} {took:6.1f}s  {label}", flush=True)
            if not ok:
                bad.append((label, out))
    wall = time.monotonic() - t0
    for label, out in bad:
        print(f"\n{'=' * 70}\n{label}\n{'=' * 70}\n{out.rstrip()}")
    times.update({cid: round(s, 2) for cid, s in spent.items()})
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(times, indent=1, sort_keys=True))
    except OSError:
        pass
    # the tests by name, so a failure seen once can be found again; a unit that stopped short, by its own
    failed = [t for label, out in bad for t in ([m[1] for m in FAILED.findall(out)] or [label])]
    said = ", ".join(failed[:SHOWN]) + (f" and {len(failed) - SHOWN} more" if len(failed) > SHOWN else "")
    print(f"\nRan {total} tests in {wall:.1f}s ({sum(spent.values()):.1f}s of work on {a.jobs} processes)"
          + (f", {skipped} skipped" if skipped else "") + (f": FAILED: {said}" if bad else ": OK"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
