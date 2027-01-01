"""Where tinypicker loses recall to STA/LTA: diagnostics on the search part.

    uv run python -m tinypicker.diagnose imitate --gain 2
    uv run python -m tinypicker.diagnose ladder  --gain 2
    uv run python -m tinypicker.diagnose cascade --gain 2
    uv run python -m tinypicker.diagnose tree    --gain 2
    uv run python -m tinypicker.diagnose chain   --gain 2

docs/08-results.md: at 1 false alarm per hour of screened noise the tuned
STA/LTA (3-10 Hz, STA 2 s, LTA 5 s) finds more onsets than the trigger.

- imitate: the compiled trigger with constants that make it as close to that
  STA/LTA as its arithmetic allows (one band or two neighbouring bands, short
  and long envelopes of about 1 s and 5 s, no pair terms).
- ladder: a floating-point STA/LTA, changed one step at a time towards the
  trigger's front end: Butterworth band -> one-pole band differences, squared
  -> rectified, power-of-two time constants, ratio in eighths of an octave.
  Each step's recall at the same false-alarm rate shows what that step costs.
- cascade: the same STA/LTA behind band filters made of repeated one-pole
  stages (shifts only), to see how much of a Butterworth band's recall a
  sharper multiplier-free band recovers.
- tree: three bands from six shared high-pass stages, split by subtraction
  (a first candidate for arithmetic version 3; its 4.6-11 Hz band leaks high
  frequencies and scores poorly), and finer level steps.
- chain: high-pass twice, low-pass twice, then a split: the second candidate.

Both use the search part only and write to `<root>/results/diagnose/`.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np
from scipy.signal import butter, lfilter, sosfilt

from . import engine, score, segments, store, tune

FS = segments.FS
RETRIGGER_S = 5.0


@dataclass(frozen=True)
class Float:
    """A floating-point STA/LTA. `band` is ("butter", low, high) or
    ("onepole", k1, k2): the difference of one-pole smoothers with shifts k1
    and k2 (k1 = 0 is the input itself), as the trigger's bands."""

    band: tuple
    square: bool
    sta: float  # time constants of the exponential averages, samples
    lta: float
    quantise: int = 0  # when set, ratio from levels floored to 1/quantise octave (True: eighths)


def one_pole(x: np.ndarray, k: int) -> np.ndarray:
    if k == 0:
        return x
    a = 2.0**-k
    return lfilter([a], [1.0, a - 1.0], x)


def tree(x: np.ndarray) -> dict:
    """a: above 2.1 Hz (two stages, shift 3); h: above 4.6 Hz (two more, shift
    2); top: above 11 Hz (two more, shift 1); low = a - h; mid = h - top."""

    def hp2(v, k):
        v = v - one_pole(v, k)
        return v - one_pole(v, k)

    a = hp2(x, 3)
    h = hp2(a, 2)
    top = hp2(h, 1)
    return dict(low=a - h, mid=h - top, top=top, above=h)


def chain(x: np.ndarray) -> dict:
    """a: above 2.1 Hz; m = a low-passed twice at 11 Hz (2.1-11 Hz); hi = m
    high-passed twice at 4.6 Hz; lo = m - hi; top = a - m (what the low-pass
    removed)."""
    a = x - one_pole(x, 3)
    a = a - one_pole(a, 3)
    m = one_pole(one_pole(a, 1), 1)
    hi = m - one_pole(m, 2)
    hi = hi - one_pole(hi, 2)
    return dict(m=m, hi=hi, lo=m - hi, top=a - m)


def ratio(d: Float, x: np.ndarray) -> np.ndarray:
    x = x.astype(np.float64)
    if d.band[0] == "butter":
        b = sosfilt(butter(4, d.band[1:], "bandpass", fs=FS, output="sos"), x)
    elif d.band[0] == "cascade":  # high-pass (x - smoother) with shift k_hp, then smoother with shift k_lp, each n times
        _, k_hp, k_lp, n = d.band
        b = x
        for _ in range(n):
            b = b - one_pole(b, k_hp)
        for _ in range(n):
            b = one_pole(b, k_lp)
    elif d.band[0] == "chain":  # high-pass 2.1 Hz twice, low-pass 11 Hz twice, then a split at 4.6 Hz
        b = chain(x)[d.band[1]]
    elif d.band[0] == "tree":  # three bands from six high-pass stages, split by subtraction
        b = tree(x)[d.band[1]]
    else:
        b = one_pole(x, d.band[1]) - one_pole(x, d.band[2])
    cf = b * b if d.square else np.abs(b)
    s = lfilter([1.0 / d.sta], [1.0, 1.0 / d.sta - 1.0], cf)
    lt = lfilter([1.0 / d.lta], [1.0, 1.0 / d.lta - 1.0], cf)
    if d.quantise:
        steps = 8.0 if d.quantise is True else float(d.quantise)
        q = np.floor(steps * np.log2(np.maximum(s, 1e-9))) - np.floor(steps * np.log2(np.maximum(lt, 1e-9)))
        return 2.0 ** (q / steps)
    return s / np.maximum(lt, 1e-9)


def triggers(r: np.ndarray, threshold: float) -> list[score.Trigger]:
    on = r >= threshold
    rise = np.flatnonzero(on[1:] & ~on[:-1]) + 1
    out, last = [], -1e9
    for i in rise:
        t = i / FS
        if t - last >= RETRIGGER_S:
            out.append(score.Trigger(t, t))
            last = t
    return out


class Cached:
    """The ratio traces of one detector over the dataset, so that a threshold
    search does not filter the data again."""

    def __init__(self, ds: engine.Dataset, d: Float):
        self.ds = ds
        with ThreadPoolExecutor(engine.WORKERS) as pool:
            self.noise = list(pool.map(lambda sd: [ratio(d, x).astype(np.float32) for x in sd.noise_samples], ds.stations))
        self.d = d

    def false_alarm_rate(self, threshold: float) -> float:
        n = 0
        for sd, rs in zip(self.ds.stations, self.noise):
            for m, r in zip(sd.noise_meta, rs):
                n += score.noise_false_alarms(m, triggers(r, threshold))[0]
        return n / self.ds.noise_hours

    def tally(self, threshold: float) -> score.Tally:
        def one(sd):
            return [triggers(ratio(self.d, x), threshold) for x in sd.event_samples]

        with ThreadPoolExecutor(engine.WORKERS) as pool:
            found = list(pool.map(one, self.ds.stations))
        t = score.Tally()
        for sd, trig in zip(self.ds.stations, found):
            for m, tr in zip(sd.event_meta, trig):
                t.add(m, tr)
        return t


def station_recalls(t: score.Tally, ds: engine.Dataset) -> dict:
    out = {}
    k = 0
    for sd in ds.stations:
        n = sum(1 for m in sd.event_meta for o in m.onsets if score.eligible(m, o))
        part = t.matches[k : k + n]
        out[sd.station] = sum(m.trigger is not None for m in part) / n if n else float("nan")
        k += n
    return out


LADDER = [
    ("butterworth 3-10 Hz, squared, 2 s / 5 s (as the tuned STA/LTA, exponential averages)", Float(("butter", 3.0, 10.0), True, 200, 500)),
    ("... rectified instead of squared", Float(("butter", 3.0, 10.0), False, 200, 500)),
    ("one-pole band 1 (4.6-11 Hz), rectified, 2 s / 5 s", Float(("onepole", 1, 2), False, 200, 500)),
    ("one-pole bands 1+2 (2.1-11 Hz), rectified, 2 s / 5 s", Float(("onepole", 1, 3), False, 200, 500)),
    ("one-pole bands 0+1 (above 4.6 Hz), rectified, 2 s / 5 s", Float(("onepole", 0, 2), False, 200, 500)),
    ("one-pole band 1, rectified, 1.28 s / 5.12 s", Float(("onepole", 1, 2), False, 128, 512)),
    ("one-pole band 1, rectified, 0.64 s / 5.12 s", Float(("onepole", 1, 2), False, 64, 512)),
    ("one-pole band 1, rectified, 1.28 s / 5.12 s, eighth-octave levels", Float(("onepole", 1, 2), False, 128, 512, True)),
    ("one-pole band 1, rectified, 0.64 s / 20.48 s", Float(("onepole", 1, 2), False, 64, 2048)),
]  # fmt: skip


CASCADES = [
    (f"cascade high-pass shift {hp} ({f_hp} Hz) x{n}, low-pass shift {lp} ({f_lp} Hz) x{n}, rectified, 2 s / 5 s", Float(("cascade", hp, lp, n), False, 200, 500))
    for hp, f_hp in ((2, 4.6), (3, 2.1)) for lp, f_lp in ((1, 11.0), (2, 4.6)) for n in (1, 2, 3) if not (hp == 2 and lp == 2)
]  # fmt: skip


TREE = [
    ("tree mid (4.6-11 Hz), 2 s / 5 s", Float(("tree", "mid"), False, 200, 500)),
    ("tree low (2.1-4.6 Hz), 2 s / 5 s", Float(("tree", "low"), False, 200, 500)),
    ("tree top (above 11 Hz), 2 s / 5 s", Float(("tree", "top"), False, 200, 500)),
    ("tree above 4.6 Hz, 2 s / 5 s", Float(("tree", "above"), False, 200, 500)),
    ("tree mid, 1.28 s / 5.12 s", Float(("tree", "mid"), False, 128, 512)),
    ("tree mid, 0.64 s / 5.12 s", Float(("tree", "mid"), False, 64, 512)),
    ("tree mid, 0.64 s / 20.48 s", Float(("tree", "mid"), False, 64, 2048)),
    ("tree mid, 1.28 s / 5.12 s, eighth-octave levels", Float(("tree", "mid"), False, 128, 512, 8)),
    ("tree mid, 1.28 s / 5.12 s, sixteenth-octave levels", Float(("tree", "mid"), False, 128, 512, 16)),
    ("tree mid, 1.28 s / 5.12 s, thirty-second-octave levels", Float(("tree", "mid"), False, 128, 512, 32)),
]  # fmt: skip


CHAIN = [
    ("chain m (2.1-11 Hz), 2 s / 5 s", Float(("chain", "m"), False, 200, 500)),
    ("chain hi (4.6-11 Hz), 2 s / 5 s", Float(("chain", "hi"), False, 200, 500)),
    ("chain lo (2.1-4.6 Hz), 2 s / 5 s", Float(("chain", "lo"), False, 200, 500)),
    ("chain top (above 11 Hz), 2 s / 5 s", Float(("chain", "top"), False, 200, 500)),
    ("chain m, 1.28 s / 5.12 s", Float(("chain", "m"), False, 128, 512)),
    ("chain m, 0.64 s / 5.12 s", Float(("chain", "m"), False, 64, 512)),
    ("chain m, 1.28 s / 5.12 s, eighth-octave levels", Float(("chain", "m"), False, 128, 512, 8)),
    ("chain hi, 1.28 s / 5.12 s", Float(("chain", "hi"), False, 128, 512)),
]  # fmt: skip


def cmd_ladder(args, ds: engine.Dataset, out) -> None:
    for name, d in dict(cascade=CASCADES, tree=TREE, ladder=LADDER, chain=CHAIN)[args.cmd]:
        c = Cached(ds, d)
        thr, rate, _ = tune.lowest_passing(c.false_alarm_rate, 1.02, 80.0, args.target, integer=False, tol=0.005)
        t = c.tally(thr)
        s = t.summary()
        row = dict(name=name, detector=dataclasses.asdict(d), threshold=thr, false_alarms_per_hour=rate, recall=s["recall"],
                   refined=s["refined"]["recall"], in_coda=s["in_coda"]["recall"], chance_rate=s["chance_rate"],
                   pick_median=s["pick_error"]["median"], pick_spread=s["pick_error"]["spread"], per_station=station_recalls(t, ds))  # fmt: skip
        out.write(json.dumps(row) + "\n")
        out.flush()
        print(f"{name}: threshold {thr:.3f}, {rate:.2f} FA/h, recall {s['recall']:.4f} (refined {s['refined']['recall']:.3f}, in coda {s['in_coda']['recall']:.3f}), "
              f"pick {s['pick_error']['median']:+.2f} s spread {s['pick_error']['spread']:.2f} s", flush=True)  # fmt: skip


def imitations():
    base = dict(hold_mode="hold", floor=0, clip=127, hold=5, release=50, delta=4, w0=0, w1=0, w2=0, w3=0, w4=0, w5=0, w6=0)
    for bands, w in (("band 1", dict(w1=1)), ("bands 1+2", dict(w1=1, w2=1)), ("bands 0+1", dict(w0=1, w1=1)), ("band 2", dict(w2=1))):
        for s, lo in ((7, 9), (6, 9), (7, 10), (6, 11), (5, 9)):
            for mode in ("hold", "slow"):
                yield f"{bands}, s={s} l={lo} {mode}", {**base, **w, "s": s, "l": lo, "hold_mode": mode}


def cmd_imitate(args, ds: engine.Dataset, out) -> None:
    raise SystemExit("imitate compared arithmetic version 2's bands with STA/LTA; it runs at the tag v2-attempt1 only")
    log = tune.Log(out_dir() / f"imitate-log-g{args.gain}-fa{args.target:g}.jsonl")
    for name, p in imitations():
        r = tune.evaluate(ds, log, p, args.target)
        out.write(json.dumps(dict(name=name, **r)) + "\n")
        out.flush()
        print(f"{name}: t_on {r['t_on']}, {r['false_alarms_per_hour']:.2f} FA/h, recall {r['recall']:.4f} (refined {r['refined']:.3f}, in coda {r['in_coda']:.3f}), "
              f"pick {r['pick_median']:+.2f} s spread {r['pick_spread']:.2f} s", flush=True)  # fmt: skip


def out_dir():
    d = store.data_root() / "results" / "diagnose"
    d.mkdir(parents=True, exist_ok=True)
    return d


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Diagnostics on the search part.")
    ap.add_argument("cmd", choices=["imitate", "ladder", "cascade", "tree", "chain"])
    ap.add_argument("--gain", type=int, default=2, choices=segments.GAINS)
    ap.add_argument("--target", type=float, default=1.0)
    args = ap.parse_args(argv)
    ds = engine.Dataset("search", args.gain)
    print(f"search gain {args.gain}: {ds.onsets} onsets, {ds.noise_hours:.1f} h of noise; target {args.target:g} false alarms per hour", flush=True)
    with (out_dir() / f"{args.cmd}-g{args.gain}-fa{args.target:g}.jsonl").open("w") as out:
        (cmd_imitate if args.cmd == "imitate" else cmd_ladder)(args, ds, out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
