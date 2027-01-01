"""Search the trigger's constants with the compiled trigger, on the search part.

    uv run python -m tinypicker.compiled search  --gain 2 [--passes 3]
    uv run python -m tinypicker.compiled compare --gain 2

The objective is the second attempt's (docs/05-evaluation.md, "Second
attempt"), as in tinypicker.prototype: every station has its own threshold,
the lowest whose rate of unmatched triggers on that station's whole days is
at or below the target; settings are compared by recall on the event
segments averaged over stations, among those whose pick error and
declaration delay are admissible. Here the triggers come from the C trigger
(host/tp_triggers.c, the code the chip runs) on the 16-bit samples, so the
numbers are exact for the integer definition.

- search: coordinate descent from the prototype's constants.
- compare: the best setting against the prototype's tuned floating-point
  STA/LTA: recall against the rate of unmatched triggers, and the paired
  difference with the equivalence test at the target rate.

One build of the tool serves every threshold: the threshold is the only
per-site constant and the tool takes it on its command line. Every scored
setting is appended to a log and read back on a restart.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import struct
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import detect, prototype, score, segments, store, tune, unscreened
from .constants import FRAME, Constants

FS = segments.FS
WORKERS = 8
LATCHED = 0.25  # a threshold at which the trigger is in an event for more than this share of the time is refused

SPACE = dict(
    s=(5, 6, 7, 8), l=(9, 10, 11, 12), floor=(-96, -64, -32), clip=(16, 24, 32, 48, 64),
    w_lo=(0, 1, 2), w_hi=(0, 1, 2), w_pair=(0, 1, 2, 4),
    hold=(1, 3, 5, 10, 15, 25), pre=(0, 4, 8, 16, 32), delta=(0, 4, 8, 16), release=(1, 5, 12, 25),
)  # fmt: skip
# The prototype's constants (prototype.py, per-station thresholds), with a
# release of half a second so that the event state lasts unless a shorter one
# scores better.
START = dict(s=7, l=10, floor=-64, clip=48, w_lo=1, w_hi=1, w_pair=0, hold=5, pre=16, delta=8, release=12)


def constants_from(p: dict) -> Constants:
    """The threshold in the constants is a placeholder: the tool is given one per station."""
    return Constants(**p, t_on=255)


def z_max(p: dict) -> int:
    return p["clip"] * (p["w_lo"] + p["w_hi"] + p["w_pair"])


class Files:
    """Each station's whole days and event segments, written once in the
    trigger tool's input format."""

    def __init__(self, data: prototype.Data):
        self.data = data
        self.dir = store.data_root() / "cache" / f"compiled-search-g{data.gain}"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.stations = sorted({s for s, _, _ in data.days})
        self.index = {w: {st: [k for k, it in enumerate(items) if it[0] == st] for st in self.stations}
                      for w, items in (("days", data.days), ("events", data.events))}  # fmt: skip
        for which, items in (("days", data.days), ("events", data.events)):
            for st in self.stations:
                path = self.path(st, which)
                if not path.exists():
                    tmp = path.with_name(path.name + ".partial")
                    with tmp.open("wb") as f:
                        for k in self.index[which][st]:
                            x = np.ascontiguousarray(items[k][2], dtype="<i2")
                            f.write(struct.pack("<I", len(x)) + x.tobytes())
                    tmp.replace(path)

    def path(self, station: str, which: str) -> Path:
        return self.dir / f"{station}-{which}.bin"


def run_tool(tool: Path, path: Path, t_on: int, n_segments: int) -> tuple[list[list[score.Trigger]], float]:
    """Triggers per segment, and the samples spent in an event."""
    with path.open("rb") as f:
        done = subprocess.run([str(tool), str(t_on)], stdin=f, check=True, capture_output=True)
    out: list[list[score.Trigger]] = [[] for _ in range(n_segments)]
    busy = 0
    for line in done.stdout.decode().splitlines():
        seg, declared, onset, strong, released = (int(v) for v in line.split())
        out[seg].append(score.Trigger(onset=onset / FS, declared=declared / FS, strong=None if strong < 0 else strong / FS))
        busy += (released - declared) if released >= 0 else 0
    return out, busy


class Candidate:
    """One constants set, compiled; thresholds are tried on it. The interface
    is that of prototype.Candidate where the two are compared."""

    def __init__(self, files: Files, p: dict):
        self.files, self.data, self.p = files, files.data, p
        self.tool = detect.build(constants_from(p))
        self.lo, self.hi = p["delta"], min(255, max(z_max(p) + 1, p["delta"] + 1))

    def station_rate(self, station: str, t_on: float) -> float:
        idx = self.files.index["days"][station]
        trig, busy = run_tool(self.tool, self.files.path(station, "days"), int(t_on), len(idx))
        total = sum(len(self.data.days[k][2]) for k in idx)
        if busy > LATCHED * total:
            return float("inf")
        rows = [unscreened.count(self.data.days[k][1], tr) for k, tr in zip(idx, trig)]
        return sum(r["elsewhere"] for r in rows) / sum(r["hours"] for r in rows)

    def thresholds(self, target: float) -> tuple[dict, dict, int]:
        def one(st):
            return tune.lowest_passing(lambda v: self.station_rate(st, v), self.lo, self.hi, target, integer=True)

        with ThreadPoolExecutor(WORKERS) as pool:
            got = list(pool.map(one, self.files.stations))
        return ({st: int(g[0]) for st, g in zip(self.files.stations, got)}, {st: g[1] for st, g in zip(self.files.stations, got)}, sum(g[2] for g in got))

    def event_triggers(self, thr: dict) -> list[list[score.Trigger]]:
        """Triggers of every event segment, in the order of data.events."""
        def one(st):
            idx = self.files.index["events"][st]
            return idx, run_tool(self.tool, self.files.path(st, "events"), thr[st], len(idx))[0]

        found: list = [None] * len(self.data.events)
        with ThreadPoolExecutor(WORKERS) as pool:
            for idx, trig in pool.map(one, self.files.stations):
                for k, tr in zip(idx, trig):
                    found[k] = tr
        return found

    def recall(self, thr: dict) -> dict:
        per: dict[str, score.Tally] = {}
        for (station, m, _), tr in zip(self.data.events, self.event_triggers(thr)):
            per.setdefault(station, score.Tally()).add(m, tr)
        hit = sum(t.recall()[1] for t in per.values())
        n = sum(t.recall()[2] for t in per.values())
        found = [m for t in per.values() for m in t.matches if m.trigger is not None and m.onset.refined]
        errors, delays = np.array([m.pick_error for m in found]), np.array([m.delay for m in found])
        med = float(np.median(errors)) if len(errors) else float("nan")
        coda = [m.trigger is not None for t in per.values() for m in t.matches if m.onset.in_coda]
        return dict(station_recall={k: t.recall()[0] for k, t in sorted(per.items())}, macro=float(np.mean([t.recall()[0] for t in per.values()])),
                    pooled=hit / n, detected=hit, expected=n, in_coda=float(np.mean(coda)) if coda else float("nan"),
                    pick_median=med, pick_abs=float(np.median(np.abs(errors - med))) if len(errors) else 9.0,
                    delay_median=float(np.median(delays)) if len(delays) else 9.0)  # fmt: skip

    def outcomes(self, thr: dict) -> list[tuple]:
        rows = []
        for (station, m, _), tr in zip(self.data.events, self.event_triggers(thr)):
            t = score.Tally()
            t.add(m, tr)
            rows += [(station, int(mt.onset.p_ref // 86400), mt.onset.event_id, mt.trigger is not None) for mt in t.matches]
        return rows

    def at_rate(self, target: float) -> dict:
        thr, rate, n = self.thresholds(target)
        hours = {st: sum((self.data.days[k][1].seconds - store.LEAD_S) / 3600.0 for k in self.files.index["days"][st]) for st in thr}
        pooled_rate = sum(rate[st] * hours[st] for st in thr) / sum(hours.values())
        return dict(thresholds=thr, station_rate=rate, unmatched_per_hour=pooled_rate, evaluations=n, **self.recall(thr))


def admissible(r: dict, target: float) -> bool:
    """Pick error and declaration delay within their limits, and every
    station's threshold actually holds the target (a byte may not reach it)."""
    return prototype.admissible(r) and all(v <= target for v in r["station_rate"].values())


def better(a: dict, b: dict, target: float) -> bool:
    ok_a, ok_b = admissible(a, target), admissible(b, target)
    return (ok_a, a["macro"] if ok_a == ok_b else 0.0) > (ok_b, b["macro"] if ok_a == ok_b else 0.0)


def evaluate(files: Files, log: tune.Log, p: dict, target: float) -> dict:
    key = tune.key_of(p)
    row = log.get(key)
    if row is None:
        if z_max(p) < 2:
            row = dict(key=key, params=p, thresholds={}, station_rate={"none": float("inf")}, unmatched_per_hour=0.0, macro=0.0, pooled=0.0,
                       pick_abs=9.0, pick_median=0.0, delay_median=9.0, in_coda=0.0, station_recall={})  # fmt: skip
        else:
            row = dict(key=key, params=p, **Candidate(files, p).at_rate(target))
        log.add(row)
    return row


def line(r: dict, target: float) -> str:
    return (f"station-average recall {r['macro']:.4f}, pooled {r['pooled']:.4f}, pick {r['pick_abs']:.2f} s, delay {r['delay_median']:.2f} s, "
            f"{r['unmatched_per_hour']:.2f} unmatched/h, thresholds {prototype.span(r['thresholds'])}, admissible {admissible(r, target)}")  # fmt: skip


def out_dir(args) -> Path:
    d = store.data_root() / "results" / "compiled" / f"search-g{args.gain}-rate{args.target:g}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cmd_search(args, files: Files) -> int:
    log = tune.Log(out_dir(args) / "search.jsonl")
    p, t0 = dict(START), time.time()
    best = evaluate(files, log, p, args.target)
    print(f"start ({len(log.rows)} settings already scored): {line(best, args.target)}", flush=True)
    for sweep in range(1, args.passes + 1):
        changed = 0
        for name, values in SPACE.items():
            for v in values:
                if v == p[name] or (name == "delta" and v >= 255):
                    continue
                cand = evaluate(files, log, {**p, name: v}, args.target)
                if better(cand, best, args.target):
                    print(f"pass {sweep}: {name} {p[name]} -> {v}: {best['macro']:.4f} -> {cand['macro']:.4f}; {line(cand, args.target)}; {(time.time() - t0) / 60:.1f} min", flush=True)
                    p, best, changed = {**p, name: v}, cand, changed + 1
            print(f"pass {sweep}: {name} done, {best['macro']:.4f}; {len(log.rows)} settings scored, {(time.time() - t0) / 60:.1f} min", flush=True)
        print(f"pass {sweep} finished with {changed} changes; station-average recall {best['macro']:.4f}", flush=True)
        if changed == 0:
            break
    (out_dir(args) / "best.json").write_text(json.dumps(best, indent=1))
    print(f"best: {line(best, args.target)}; per station {best['station_recall']}; thresholds {best['thresholds']}; constants {best['params']}", flush=True)
    return 0


def cmd_compare(args, files: Files) -> int:
    """The compiled trigger against the prototype's tuned STA/LTA: the
    trade-off curve, and at the target rate the paired difference with the
    equivalence test (the 90% interval inside +-MARGIN)."""
    folder = out_dir(args)
    best = json.loads((folder / "best.json").read_text())
    proto = store.data_root() / "results" / "prototype" / f"search-g{args.gain}-rate{args.target:g}-perstation"
    sl = json.loads((proto / "best-stalta.json").read_text())
    ct, cs = Candidate(files, best["params"]), prototype.stalta_candidate(files.data, sl["key"])
    curve = []
    for rate in prototype.RATES:
        a = ct.at_rate(rate)
        b = prototype.at_rate(cs, 1.02, 80.0, rate, integer=False)
        curve.append(dict(rate=rate, tinypicker=a, stalta=b))
        print(f"{rate:g} unmatched/h: tinypicker {a['unmatched_per_hour']:.2f}/h pooled {a['pooled']:.4f} station-average {a['macro']:.4f} pick {a['pick_abs']:.2f} s delay {a['delay_median']:.2f} s | "
              f"STA/LTA {b['unmatched_per_hour']:.2f}/h pooled {b['pooled']:.4f} station-average {b['macro']:.4f} pick {b['pick_abs']:.2f} s delay {b['delay_median']:.2f} s", flush=True)  # fmt: skip
    here = next(c for c in curve if c["rate"] == args.target)
    d = prototype.paired(ct.outcomes(here["tinypicker"]["thresholds"]), prototype.outcomes(cs, here["stalta"]["thresholds"]))
    lo, hi = d["interval90"]
    m = prototype.MARGIN
    verdict = "ahead" if lo > 0 else "equivalent" if -m < lo and hi < m else "behind" if hi < 0 else "undecided"
    print(f"at {args.target:g}/h, tinypicker - STA/LTA ({sl['key']}): {d['difference']:+.4f}, 90% interval {lo:+.4f} to {hi:+.4f}, 95% {d['interval95'][0]:+.4f} to {d['interval95'][1]:+.4f} "
          f"on {d['onsets']} onsets, {d['station_days']} station-days; only tinypicker {d['only_a']}, only STA/LTA {d['only_b']}; margin +-{m:g}: {verdict}", flush=True)  # fmt: skip
    (folder / "compare.json").write_text(json.dumps(dict(constants=best["params"], stalta=sl["key"], curve=curve, paired=d, margin=m, verdict=verdict), indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Search the trigger's constants with the compiled trigger, search part only.")
    ap.add_argument("cmd", choices=["search", "compare"])
    ap.add_argument("--gain", type=int, default=2, choices=segments.GAINS)
    ap.add_argument("--target", type=float, default=2.0, help="unmatched triggers per hour on each station's whole days")
    ap.add_argument("--passes", type=int, default=3)
    args = ap.parse_args(argv)
    data = prototype.Data(args.gain)
    files = Files(data)
    print(f"search part, gain {args.gain}: {len(data.events)} event segments, {len(data.days)} whole days ({data.day_hours:.0f} h); "
          f"target {args.target:g} unmatched triggers per hour on each station; frame {FRAME} samples", flush=True)  # fmt: skip
    rc = dict(search=cmd_search, compare=cmd_compare)[args.cmd](args, files)
    with (out_dir(args) / "provenance.jsonl").open("a") as f:
        f.write(json.dumps(dict(when=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), argv=sys.argv, commit=store.git_commit(),
                                gain=args.gain, target=args.target, whole_days=len(data.days), arith_version=Constants().arith_version)) + "\n")  # fmt: skip
    return rc


if __name__ == "__main__":
    sys.exit(main())
