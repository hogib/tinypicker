"""Floating-point prototype of the redesign (docs/09-redesign.md), search part only.

    uv run python -m tinypicker.prototype stalta --gain 2
    uv run python -m tinypicker.prototype search --gain 2 [--start NAME] [--passes 3]
    uv run python -m tinypicker.prototype loso   --gain 2 --from BEST.json
    uv run python -m tinypicker.prototype compare --gain 2

The second attempt's objective (docs/05-evaluation.md, "Second attempt"):
every detector has one threshold per station, the most sensitive one whose
rate of unmatched triggers on that station's whole days is at or below the
target; what is compared is recall on the event segments, averaged over
stations, among settings whose pick error and declaration delay are
admissible. Constants other than the threshold are shared by all stations.

- stalta: a floating-point STA/LTA over a grid of bands and windows, tuned
  under that objective. It stands in for ayzek's STA/LTA here (the two agreed
  to half a point at the screened operating point, docs/09).
- search: coordinate descent over the prototype trigger's constants.
- loso: the search repeated with each station left out, scored on it.
- compare: the best prototype against the best STA/LTA: recall against the
  rate of unmatched triggers, and the equivalence test at the target rate.

The prototype is not the integer trigger. Its front end is the proposed one
(three bands from six one-pole stages) in floating point, with levels in 1/16
octave, features every fourth sample, and a long envelope that runs freely
(the integer trigger slows it during an event). It exists to decide whether
the integer definition is worth writing.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy.signal import lfilter

from . import diagnose, engine, score, segments, store, tune, unscreened

FS = segments.FS
FRAME = 4  # features every fourth sample
RETRIGGER_S = 5.0
STEPS = 16  # level steps per octave
PICK_LIMIT_S = 0.13  # admissible median absolute pick error: FilterPicker's 0.03 s on the search part plus 0.1 s
LATCHED = 0.25  # a threshold the score exceeds for more than this share of the time is refused
DELAY_LIMIT_S = 0.5  # admissible median delay from the reference P to the declaration (user's decision, 2027-01-01)
WORKERS = engine.WORKERS


def ema(v: np.ndarray, n: float) -> np.ndarray:
    return lfilter([1.0 / n], [1.0, 1.0 / n - 1.0], v)


def bands(x: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(lo, hi, top) of docs/09-redesign.md."""
    c = diagnose.chain(x.astype(np.float64))
    return c["lo"], c["hi"], c["top"]


def levels(x: np.ndarray, shifts: tuple[int, ...]) -> dict[int, np.ndarray]:
    """For each envelope shift, the three bands' levels in 1/16 octave at the
    frame rate, as uint8 [3, frames] (level + 64, clamped)."""
    out = {k: [] for k in shifts}
    for b in bands(x):
        r = np.abs(b)
        for k in shifts:
            e = ema(r, float(1 << k))[FRAME - 1 :: FRAME]
            q = np.floor(STEPS * np.log2(np.maximum(e, 2.0**-4))) + 64
            out[k].append(np.clip(q, 0, 255).astype(np.uint8))
    return {k: np.stack(v) for k, v in out.items()}


def trig_hold(z: np.ndarray, t_on: float, hold: int, pre: float) -> list[score.Trigger]:
    """z at or above t_on for `hold` frames; the onset is dated at the frame
    where z last rose through t_on - pre."""
    on = z >= t_on
    if not on.any():
        return []
    edge = np.diff(on.astype(np.int8), prepend=0, append=0)
    starts, ends = np.flatnonzero(edge == 1), np.flatnonzero(edge == -1)
    keep = ends - starts >= hold
    if not keep.any():
        return []
    below = np.where(z < t_on - pre, np.arange(len(z)), -1)
    last_below = np.maximum.accumulate(below)
    out, last = [], -1e9
    for i in starts[keep]:
        declared = ((i + hold - 1) * FRAME + FRAME - 1) / FS
        if declared - last < RETRIGGER_S:
            continue
        onset = ((last_below[i] + 1) * FRAME + FRAME - 1) / FS
        out.append(score.Trigger(max(onset, declared - 5.0), declared))
        last = declared
    return out


def trig_accum(z: np.ndarray, t_on: float, level: float) -> list[score.Trigger]:
    """The excess z - t_on summed, floored at zero, reaching `level`; the
    onset is dated at the frame where the sum left zero."""
    p = np.cumsum(z.astype(np.float64) - t_on)
    floor_ = np.minimum.accumulate(np.minimum(p, 0.0))
    acc = p - floor_
    on = acc >= level
    if not on.any():
        return []
    rise = np.flatnonzero(on[1:] & ~on[:-1]) + 1
    if on[0]:
        rise = np.concatenate([[0], rise])
    zero = np.where(acc <= 0.0, np.arange(len(z)), -1)
    last_zero = np.maximum.accumulate(zero)
    out, last = [], -1e9
    for i in rise:
        declared = (i * FRAME + FRAME - 1) / FS
        if declared - last < RETRIGGER_S:
            continue
        onset = ((last_zero[i] + 1) * FRAME + FRAME - 1) / FS
        out.append(score.Trigger(max(onset, declared - 5.0), declared))
        last = declared
    return out


class Data:
    """One part's event segments and whole days at one gain. The prototype
    reads the search part only; tinypicker.verdict reads the validation part
    through this class for the one-time look."""

    def __init__(self, gain: int, noise: float = segments.NOISE_WHITE, leave_out: str | None = None, only: str | None = None, part: str = "search"):
        ds = engine.Dataset(part, gain, noise)
        days = unscreened.Days(part, gain, noise)
        self.gain, self.noise, self.part, self.ds = gain, noise, part, ds
        self.day_stems, self.day_cache = [path.stem for _, _, path in days.days], days.cache
        self.events = [(sd.station, m, x) for sd in ds.stations for m, x in zip(sd.event_meta, sd.event_samples)]
        self.days = [(seg.station, seg, x) for seg, x, _ in days.days]
        self.day_hours = sum((seg.seconds - store.LEAD_S) / 3600.0 for _, seg, _ in self.days)
        self._levels: dict[tuple[str, int], list] = {}

    def levels(self, which: str, shifts: tuple[int, ...]) -> dict[int, list]:
        """Levels of every segment for the shifts asked, computed once per shift."""
        need = tuple(k for k in shifts if (which, k) not in self._levels)
        if need:
            items = self.events if which == "events" else self.days
            with ThreadPoolExecutor(WORKERS) as pool:
                got = list(pool.map(lambda it: levels(it[2], need), items))
            for k in need:
                self._levels[(which, k)] = [g[k] for g in got]
        return {k: self._levels[(which, k)] for k in shifts}

    def drop_levels(self, keep: set[int]) -> None:
        for key in [k for k in self._levels if k[1] not in keep]:
            del self._levels[key]


def z_of(short: np.ndarray, long: np.ndarray, p: dict) -> np.ndarray:
    rat = short.astype(np.int16) - long.astype(np.int16)
    c = np.clip(rat, 0, p["clip"])
    z = p["w_lo"] * c[0] + p["w_hi"] * c[1] + p["w_top"] * c[2] + p["w_pair"] * np.minimum(c[0], c[1])
    return z.astype(np.int16)


def triggers_of(z: np.ndarray, p: dict, t_on: float) -> list[score.Trigger]:
    if p["mode"] == "hold":
        return trig_hold(z, t_on, p["hold"], p["pre"])
    return trig_accum(z, t_on, p["level"])


def at(t_on, station: str) -> float:
    return t_on[station] if isinstance(t_on, dict) else t_on


class Candidate:
    """One setting's score traces over the data; thresholds are tried on them."""

    def __init__(self, data: Data, p: dict | None = None, traces: tuple[list, list] | None = None, trig=None, stations: set[str] | None = None):
        self.data, self.stations = data, stations
        if traces is None:
            s, lo = p["s"], p["l"]
            ev = data.levels("events", (s, lo))
            dy = data.levels("days", (s, lo))
            with ThreadPoolExecutor(WORKERS) as pool:
                self.z_events = list(pool.map(lambda a: z_of(a[0], a[1], p), zip(ev[s], ev[lo])))
                self.z_days = list(pool.map(lambda a: z_of(a[0], a[1], p), zip(dy[s], dy[lo])))
            self.trig = lambda z, t: triggers_of(z, p, t)
        else:
            self.z_events, self.z_days = traces
            self.trig = trig

    def _use(self, station: str) -> bool:
        return self.stations is None or station in self.stations

    def used(self) -> list[str]:
        return sorted({s for s, _, _ in self.data.days if self._use(s)})

    def station_rate(self, station: str, t_on: float) -> float:
        """Unmatched triggers per hour on one station's whole days. A threshold
        the score sits above for more than a quarter of the time is refused
        (infinite rate): there the trigger latches and fires rarely, which
        would pass for a low rate."""
        items = [(seg, z) for (st, seg, _), z in zip(self.data.days, self.z_days) if st == station]
        if sum(int((z >= t_on).sum()) for _, z in items) > LATCHED * sum(len(z) for _, z in items):
            return float("inf")
        with ThreadPoolExecutor(WORKERS) as pool:
            rows = list(pool.map(lambda a: unscreened.count(a[0], self.trig(a[1], t_on)), items))
        return sum(r["elsewhere"] for r in rows) / sum(r["hours"] for r in rows)

    def thresholds(self, lo: float, hi: float, target: float, integer: bool) -> tuple[dict, dict, int]:
        """Per station: the lowest threshold whose rate on its own whole days
        is at or below the target. Returns (thresholds, rates, evaluations)."""
        thr, rate, n = {}, {}, 0
        for st in self.used():
            t, r, k = tune.lowest_passing(lambda v, st=st: self.station_rate(st, v), lo, hi, target, integer=integer, tol=0.005)
            thr[st], rate[st], n = float(t), r, n + k
        return thr, rate, n

    def unmatched_rate(self, t_on) -> float:
        """Pooled over the stations in use; t_on is one threshold or one per station."""
        def one(a):
            (station, seg, _), z = a
            return unscreened.count(seg, self.trig(z, at(t_on, station))) if self._use(station) else None

        with ThreadPoolExecutor(WORKERS) as pool:
            rows = [r for r in pool.map(one, zip(self.data.days, self.z_days)) if r is not None]
        return sum(r["elsewhere"] for r in rows) / sum(r["hours"] for r in rows)

    def recall(self, t_on) -> dict:
        def one(a):
            (station, m, _), z = a
            return self.trig(z, at(t_on, station)) if self._use(station) else None

        with ThreadPoolExecutor(WORKERS) as pool:
            found = list(pool.map(one, zip(self.data.events, self.z_events)))
        per: dict[str, score.Tally] = {}
        for (station, m, _), tr in zip(self.data.events, found):
            if tr is not None:
                per.setdefault(station, score.Tally()).add(m, tr)
        hit = sum(t.recall()[1] for t in per.values())
        n = sum(t.recall()[2] for t in per.values())
        errors = np.array([m.pick_error for t in per.values() for m in t.matches if m.trigger is not None and m.onset.refined])
        delays = np.array([m.delay for t in per.values() for m in t.matches if m.trigger is not None and m.onset.refined])
        med = float(np.median(errors)) if len(errors) else float("nan")
        coda = [m.trigger is not None for t in per.values() for m in t.matches if m.onset.in_coda]
        return dict(station_recall={k: t.recall()[0] for k, t in sorted(per.items())}, macro=float(np.mean([t.recall()[0] for t in per.values()])),
                    pooled=hit / n, detected=hit, expected=n, in_coda=float(np.mean(coda)) if coda else float("nan"),
                    pick_median=med, pick_abs=float(np.median(np.abs(errors - med))) if len(errors) else float("nan"),
                    delay_median=float(np.median(delays)) if len(delays) else float("nan"))  # fmt: skip


def outcomes(c: Candidate, t_on) -> list[tuple]:
    """(station, day, event id, detected) for every scored onset, in a fixed order."""
    with ThreadPoolExecutor(WORKERS) as pool:
        found = list(pool.map(lambda a: c.trig(a[1], at(t_on, a[0][0])), zip(c.data.events, c.z_events)))
    rows = []
    for (station, m, _), tr in zip(c.data.events, found):
        t = score.Tally()
        t.add(m, tr)
        rows += [(station, int(mt.onset.p_ref // 86400), mt.onset.event_id, mt.trigger is not None) for mt in t.matches]
    return rows


def paired(a: list[tuple], b: list[tuple], seed: int = 20270101, n: int = 2000) -> dict:
    """Recall of a minus recall of b on the same onsets, with 90% and 95%
    intervals from a bootstrap over station-days."""
    assert [r[:3] for r in a] == [r[:3] for r in b]
    groups: dict[tuple, list[int]] = {}
    for k, r in enumerate(a):
        groups.setdefault(r[:2], []).append(k)
    da, db = np.array([r[3] for r in a], float), np.array([r[3] for r in b], float)
    sums = np.array([[da[v].sum(), db[v].sum(), len(v)] for v in groups.values()])
    pick = np.random.default_rng(seed).integers(0, len(sums), size=(n, len(sums)))
    tot = sums[pick].sum(axis=1)
    d = (tot[:, 0] - tot[:, 1]) / tot[:, 2]
    return dict(onsets=len(a), station_days=len(sums), recall_a=float(da.mean()), recall_b=float(db.mean()), difference=float(da.mean() - db.mean()),
                interval90=[float(np.percentile(d, 5)), float(np.percentile(d, 95))], interval95=[float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))],
                only_a=int(((da == 1) & (db == 0)).sum()), only_b=int(((da == 0) & (db == 1)).sum()))  # fmt: skip


def at_rate(c: Candidate, lo: float, hi: float, target: float, integer: bool) -> dict:
    thr, rate, n = c.thresholds(lo, hi, target, integer)
    return dict(thresholds=thr, station_rate=rate, unmatched_per_hour=c.unmatched_rate(thr), evaluations=n, **c.recall(thr))


def span(thr: dict) -> str:
    return f"{min(thr.values()):g} to {max(thr.values()):g}" if thr else "none"


def admissible(r: dict) -> bool:
    return r["pick_abs"] <= PICK_LIMIT_S and r.get("delay_median", 9.0) <= DELAY_LIMIT_S


def better(a: dict, b: dict) -> bool:
    """An admissible setting (pick error and declaration delay within their
    limits) beats an inadmissible one; otherwise the station-average recall decides."""
    ok_a, ok_b = admissible(a), admissible(b)
    return (ok_a, a["macro"] if ok_a == ok_b else 0.0) > (ok_b, b["macro"] if ok_a == ok_b else 0.0)


# --- the prototype trigger's constants

SPACE = dict(
    s=(5, 6, 7), l=(9, 10, 11), clip=(16, 24, 32, 48, 64),
    w_lo=(0, 1, 2), w_hi=(0, 1, 2), w_top=(-2, -1, 0, 1), w_pair=(0, 1, 2, 4),
    mode=("hold", "accum"), hold=(1, 3, 5, 10, 15, 25), pre=(0, 4, 8, 16), level=(8, 16, 32, 64, 128, 256),
)  # fmt: skip
STARTS = dict(
    sum=dict(s=6, l=9, clip=48, w_lo=1, w_hi=1, w_top=0, w_pair=0, mode="hold", hold=3, pre=4, level=32),
    pair=dict(s=6, l=9, clip=48, w_lo=0, w_hi=0, w_top=0, w_pair=2, mode="hold", hold=3, pre=4, level=32),
)  # fmt: skip


def z_max(p: dict) -> int:
    return p["clip"] * (max(p["w_lo"], 0) + max(p["w_hi"], 0) + max(p["w_top"], 0) + p["w_pair"]) + 1


def evaluate(data: Data, log: tune.Log, p: dict, target: float, stations: set[str] | None = None) -> dict:
    key = tune.key_of(p)
    row = log.get(key)
    if row is None:
        if z_max(p) <= 2:
            row = dict(key=key, params=p, thresholds={}, unmatched_per_hour=0.0, macro=0.0, pooled=0.0, pick_abs=9.0, pick_median=0.0, in_coda=0.0, station_recall={})
        else:
            row = dict(key=key, params=p, **at_rate(Candidate(data, p, stations=stations), 0, z_max(p), target, integer=True))
        log.add(row)
    return row


def descend(data: Data, log: tune.Log, start: dict, target: float, passes: int, stations: set[str] | None = None, say=print) -> dict:
    p = dict(start)
    t0 = time.time()
    best = evaluate(data, log, p, target, stations)
    say(f"start: thresholds {span(best['thresholds'])}, {best['unmatched_per_hour']:.2f} unmatched/h, station-average recall {best['macro']:.4f}, pooled {best['pooled']:.4f}, pick {best['pick_abs']:.2f} s, "
        f"delay {best.get('delay_median', 9.0):.2f} s, admissible {admissible(best)}")
    for sweep in range(1, passes + 1):
        changed = 0
        for name, values in SPACE.items():
            if (name in ("hold", "pre") and p["mode"] != "hold") or (name == "level" and p["mode"] != "accum"):
                continue
            for v in values:
                if v == p[name]:
                    continue
                cand = evaluate(data, log, {**p, name: v}, target, stations)
                if better(cand, best):
                    say(f"pass {sweep}: {name} {p[name]} -> {v}: {best['macro']:.4f} -> {cand['macro']:.4f} (pooled {cand['pooled']:.4f}, pick {cand['pick_abs']:.2f} s, delay {cand.get('delay_median', 9.0):.2f} s, "
                        f"{cand['unmatched_per_hour']:.2f}/h); {(time.time() - t0) / 60:.1f} min")  # fmt: skip
                    p, best, changed = {**p, name: v}, cand, changed + 1
            data.drop_levels({p["s"], p["l"]})
        say(f"pass {sweep} finished with {changed} changes; station-average recall {best['macro']:.4f}; {len(log.rows)} settings scored, {(time.time() - t0) / 60:.1f} min")
        if changed == 0:
            break
    return best


# --- commands


def out_dir(args) -> Path:
    d = store.data_root() / "results" / "prototype" / f"search-g{args.gain}-rate{args.target:g}-perstation"
    d.mkdir(parents=True, exist_ok=True)
    return d


STALTA_GRID = [
    (name, band, sta, lta)
    for name, band in (("butterworth 3-10 Hz", ("butter", 3.0, 10.0)), ("butterworth 2-10 Hz", ("butter", 2.0, 10.0)), ("chain 2.1-11 Hz", ("chain", "m")),
                       ("butterworth 1-10 Hz", ("butter", 1.0, 10.0)), ("butterworth 2-15 Hz", ("butter", 2.0, 15.0)))
    for sta, lta in ((0.5, 5.0), (1.0, 5.0), (2.0, 5.0), (0.5, 10.0), (1.0, 10.0), (2.0, 10.0), (1.0, 30.0), (2.0, 30.0), (1.0, 60.0), (2.0, 60.0), (1.0, 3.0), (2.0, 3.0), (3.0, 5.0), (3.0, 10.0))
]  # fmt: skip


def cmd_stalta(args, data: Data) -> int:
    log = tune.Log(out_dir(args) / "stalta.jsonl")
    for name, band, sta, lta in STALTA_GRID:
        key = f"{name}, STA {sta:g} s, LTA {lta:g} s"
        row = log.get(key)
        if row is None:
            d = diagnose.Float(band, band[0] == "butter", sta * FS, lta * FS)

            def trace(it, d=d):
                return diagnose.ratio(d, it[2])[FRAME - 1 :: FRAME].astype(np.float32)

            with ThreadPoolExecutor(WORKERS) as pool:
                ze, zd = list(pool.map(trace, data.events)), list(pool.map(trace, data.days))
            c = Candidate(data, traces=(ze, zd), trig=lambda z, t: trig_hold(z, t, 1, 0.0))
            row = log.add(dict(key=key, **at_rate(c, 1.02, 80.0, args.target, integer=False)))
        print(f"{key}: thresholds {span(row['thresholds'])}, {row['unmatched_per_hour']:.2f} unmatched/h, station-average recall {row['macro']:.4f}, pooled {row['pooled']:.4f}, "
              f"in coda {row['in_coda']:.3f}, pick {row['pick_median']:+.2f} s, abs {row['pick_abs']:.2f} s", flush=True)  # fmt: skip
    best = max(log.rows.values(), key=lambda r: r["macro"])
    (out_dir(args) / "best-stalta.json").write_text(json.dumps(best, indent=1))
    print(f"best: {best['key']}: station-average recall {best['macro']:.4f}, pooled {best['pooled']:.4f}", flush=True)
    return 0


def stalta_candidate(data: Data, key: str) -> Candidate:
    name, band, sta, lta = next(g for g in STALTA_GRID if f"{g[0]}, STA {g[2]:g} s, LTA {g[3]:g} s" == key)
    d = diagnose.Float(band, band[0] == "butter", sta * FS, lta * FS)

    def trace(it):
        return diagnose.ratio(d, it[2])[FRAME - 1 :: FRAME].astype(np.float32)

    with ThreadPoolExecutor(WORKERS) as pool:
        ze, zd = list(pool.map(trace, data.events)), list(pool.map(trace, data.days))
    return Candidate(data, traces=(ze, zd), trig=lambda z, t: trig_hold(z, t, 1, 0.0))


MARGIN = 0.10  # equivalence margin, as a share of the scored onsets (the ayzek manuscript's, Table of endpoints)
RATES = (0.5, 1.0, 2.0, 4.0, 8.0)


def cmd_compare(args, data: Data) -> int:
    """The prototype against the tuned STA/LTA: the trade-off curve, and at the
    target rate the paired difference with the equivalence test (two one-sided
    tests at 5%: the 90% interval inside +-MARGIN)."""
    folder = out_dir(args)
    proto = json.loads((folder / f"best-prototype-{args.start}.json").read_text())
    sl = json.loads((folder / "best-stalta.json").read_text())
    cp, cs = Candidate(data, proto["params"]), stalta_candidate(data, sl["key"])
    curve = []
    for rate in RATES:
        a = at_rate(cp, 0, z_max(proto["params"]), rate, integer=True)
        b = at_rate(cs, 1.02, 80.0, rate, integer=False)
        curve.append(dict(rate=rate, prototype=a, stalta=b))
        print(f"{rate:g} unmatched/h: prototype {a['unmatched_per_hour']:.2f}/h pooled {a['pooled']:.4f} station-average {a['macro']:.4f} pick {a['pick_abs']:.2f} s delay {a['delay_median']:.2f} s | "
              f"STA/LTA {b['unmatched_per_hour']:.2f}/h pooled {b['pooled']:.4f} station-average {b['macro']:.4f} pick {b['pick_abs']:.2f} s delay {b['delay_median']:.2f} s", flush=True)  # fmt: skip
    here = next(c for c in curve if c["rate"] == args.target)
    d = paired(outcomes(cp, here["prototype"]["thresholds"]), outcomes(cs, here["stalta"]["thresholds"]))
    lo, hi = d["interval90"]
    verdict = "ahead" if lo > 0 else "equivalent" if -MARGIN < lo and hi < MARGIN else "behind" if hi < 0 else "undecided"
    print(f"at {args.target:g}/h, prototype - STA/LTA: {d['difference']:+.4f}, 90% interval {lo:+.4f} to {hi:+.4f}, 95% {d['interval95'][0]:+.4f} to {d['interval95'][1]:+.4f} "
          f"on {d['onsets']} onsets, {d['station_days']} station-days; only prototype {d['only_a']}, only STA/LTA {d['only_b']}; margin +-{MARGIN:g}: {verdict}", flush=True)  # fmt: skip
    (folder / f"compare-{args.start}.json").write_text(json.dumps(dict(prototype=proto["params"], stalta=sl["key"], curve=curve, paired=d, margin=MARGIN, verdict=verdict), indent=1))
    return 0


def cmd_search(args, data: Data) -> int:
    log = tune.Log(out_dir(args) / "search.jsonl")
    print(f"start {args.start}; {len(log.rows)} settings already scored", flush=True)
    best = descend(data, log, STARTS[args.start], args.target, args.passes, say=lambda s: print(s, flush=True))
    (out_dir(args) / f"best-prototype-{args.start}.json").write_text(json.dumps(best, indent=1))
    print(f"best: station-average recall {best['macro']:.4f}, pooled {best['pooled']:.4f}, in coda {best['in_coda']:.3f}, pick {best['pick_median']:+.2f} s abs {best['pick_abs']:.2f} s, "
          f"{best['unmatched_per_hour']:.2f} unmatched/h at thresholds {best['thresholds']}; per station {best['station_recall']}; constants {best['params']}", flush=True)  # fmt: skip
    return 0


def cmd_accum(args, data: Data) -> int:
    """The accumulated-excess rule around the best hold setting: every level,
    for two short and two long envelopes. The descent scored it at one level
    only, having already settled on the hold."""
    folder = out_dir(args)
    base = json.loads((folder / f"best-prototype-{args.start}.json").read_text())
    log = tune.Log(folder / "search.jsonl")
    rows = []
    for s in (6, 7):
        for lo in (9, 10):
            for level in SPACE["level"]:
                r = evaluate(data, log, {**base["params"], "mode": "accum", "s": s, "l": lo, "level": level}, args.target)
                rows.append(r)
                print(f"s {s} l {lo} level {level}: station-average recall {r['macro']:.4f}, pooled {r['pooled']:.4f}, pick {r['pick_abs']:.2f} s, delay {r.get('delay_median', 9.0):.2f} s, "
                      f"admissible {admissible(r)}", flush=True)  # fmt: skip
            data.drop_levels({base["params"]["s"], base["params"]["l"]})
    ok = [r for r in rows if admissible(r)]
    top = max(ok, key=lambda r: r["macro"]) if ok else None
    (folder / "accum.json").write_text(json.dumps(dict(hold=base, best_accum=top, rows=rows), indent=1))
    print(f"hold: {base['macro']:.4f}; best admissible accumulated excess: " + (f"{top['macro']:.4f} with {top['params']}" if top else "none"), flush=True)
    return 0


def cmd_loso(args, data: Data) -> int:
    start = json.loads(Path(args.start_from).read_text())["params"]
    stations = sorted({s for s, _, _ in data.events})
    rows = []
    for left in stations:
        rest = set(stations) - {left}
        log = tune.Log(out_dir(args) / f"loso-{left}.jsonl")
        best = descend(data, log, start, args.target, args.passes, stations=rest, say=lambda s, left=left: print(f"[without {left}] {s}", flush=True))
        held = at_rate(Candidate(data, best["params"], stations={left}), 0, z_max(best["params"]), args.target, integer=True)
        rows.append(dict(station=left, fitted_macro=best["macro"], held_out_recall=held["pooled"], held_out_unmatched_per_hour=held["unmatched_per_hour"], params=best["params"], threshold=held["thresholds"][left]))
        print(f"left out {left}: recall on it {held['pooled']:.4f} at {held['unmatched_per_hour']:.2f} unmatched/h (constants from the other seven, threshold from its own whole days; their average {best['macro']:.4f})", flush=True)
    (out_dir(args) / "loso.json").write_text(json.dumps(rows, indent=1))
    print(f"average held-out recall {np.mean([r['held_out_recall'] for r in rows]):.4f}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Floating-point prototype of the redesign, search part only.")
    ap.add_argument("cmd", choices=["stalta", "search", "loso", "compare", "accum"])
    ap.add_argument("--gain", type=int, default=2, choices=segments.GAINS)
    ap.add_argument("--target", type=float, default=2.0, help="unmatched triggers per hour on whole days")
    ap.add_argument("--start", default="sum", choices=sorted(STARTS))
    ap.add_argument("--from", dest="start_from", help="loso: a best-prototype-*.json to start from")
    ap.add_argument("--passes", type=int, default=3)
    args = ap.parse_args(argv)
    data = Data(args.gain)
    print(f"search part, gain {args.gain}: {len(data.events)} event segments, {len(data.days)} whole days ({data.day_hours:.0f} h); "
          f"target {args.target:g} unmatched triggers per hour on each station", flush=True)  # fmt: skip
    rc = dict(stalta=cmd_stalta, search=cmd_search, loso=cmd_loso, compare=cmd_compare, accum=cmd_accum)[args.cmd](args, data)
    with (out_dir(args) / "provenance.jsonl").open("a") as f:
        f.write(json.dumps(dict(when=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), argv=sys.argv, commit=store.git_commit(),
                                gain=args.gain, target=args.target, whole_days=len(data.days))) + "\n")  # fmt: skip
    return rc


if __name__ == "__main__":
    sys.exit(main())
