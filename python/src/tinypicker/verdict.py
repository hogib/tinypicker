"""The one-time look at the validation part, and the stopping rule.

    uv run python -m tinypicker.verdict --gain G --tinypicker BEST.json --stalta BEST.json --filterpicker BEST.json

docs/05-evaluation.md, "Stopping rule". The structural settings of the three
detectors come from the search part (the `best-*.json` files of
tinypicker.tune). Here, on the validation part:

1. each detector's threshold is set to the most sensitive value whose
   false-alarm rate on the validation noise is at or below the target;
2. recall on all expected onsets is computed for each, on the same onsets;
3. the difference tinypicker minus FilterPicker gets a 95% interval from a
   bootstrap over station-days (the same onsets resampled together);
4. the rule: continue when the difference is at least 3 points, the interval
   is above zero, and tinypicker's median absolute pick error is no worse
   than FilterPicker's by more than 0.1 s.

The same numbers are also given without STEP, per station, and with the
converter noise at its no-averaging value. Only the pooled result at the
default noise decides.

The result is written to `<root>/results/verdict/`. The command refuses to run
when a verdict for the same gain and target exists: the validation part is to
be looked at once.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np

from . import engine, segments, store, tune
from .baselines import FilterPicker, StaLta

MARGIN = 0.03
PICK_ALLOWANCE_S = 0.1
BOOTSTRAP = 2000
SEED = 20270101


def with_threshold(kind: str, best: dict):
    """(function threshold -> detector, search range, integer?) from a best-*.json of tinypicker.tune."""
    if kind == "tinypicker":
        raise SystemExit("this module scored the first attempt (arithmetic version 2, tag v2-attempt1) and is not yet written for version 3 "
                         "and the second attempt's per-station thresholds")
    s = best["settings"]
    if kind == "stalta":
        return (lambda on: StaLta(tuple(s["band"]), s["sta"], s["lta"], on, s["off"])), (1.6, 80.0), False
    tied = abs(s["threshold1"] - s["threshold2"]) < 1e-9
    return (lambda t1: FilterPicker(s["filter_window"], s["long_window"], s["t_up"], t1, t1 if tied else s["threshold2"])), (1.5, 120.0), False


def run_detector(ds: engine.Dataset, kind: str, best: dict, target: float) -> dict:
    make, (lo, hi), integer = with_threshold(kind, best)
    thr, rate, _ = tune.lowest_passing(lambda v: ds.false_alarm_rate(make(v))[0], lo, hi, target, integer=integer)
    det = make(thr)
    tally, rows = ds.tally(det, with_noise=False)
    return dict(kind=kind, threshold=float(thr), false_alarms_per_hour=rate, detector=dataclasses.asdict(det),
                summary=tally.summary(), rows=rows, search_pick_median=best.get("pick_median"))  # fmt: skip


def recall(rows: list[dict]) -> float:
    return float(np.mean([r["detected"] for r in rows])) if rows else float("nan")


def paired(a: list[dict], b: list[dict], keep=lambda r: True) -> dict:
    """Recall of a and b on the same onsets, their difference, and its 95%
    interval from a bootstrap over station-days."""
    assert [(r["station"], r["event_id"]) for r in a] == [(r["station"], r["event_id"]) for r in b]
    idx = [k for k, r in enumerate(a) if keep(r)]
    if not idx:
        return dict(n=0)
    da = np.array([a[k]["detected"] for k in idx], float)
    db = np.array([b[k]["detected"] for k in idx], float)
    groups: dict[tuple, list[int]] = {}
    for j, k in enumerate(idx):
        groups.setdefault((a[k]["station"], a[k]["day"]), []).append(j)
    g = [np.array(v) for v in groups.values()]
    sums = np.array([[da[v].sum(), db[v].sum(), len(v)] for v in g])
    rng = np.random.default_rng(SEED)
    pick = rng.integers(0, len(g), size=(BOOTSTRAP, len(g)))
    s = sums[pick].sum(axis=1)
    diffs = (s[:, 0] - s[:, 1]) / s[:, 2]
    return dict(n=len(idx), station_days=len(g), recall_a=float(da.mean()), recall_b=float(db.mean()),
                difference=float(da.mean() - db.mean()), interval=[float(np.percentile(diffs, 2.5)), float(np.percentile(diffs, 97.5))],
                only_a=int(((da == 1) & (db == 0)).sum()), only_b=int(((da == 0) & (db == 1)).sum()))  # fmt: skip


def abs_pick_error(res: dict) -> float:
    """Median absolute pick error on refined onsets found, after removing the
    detector's own median offset measured on the search part (docs/02: the
    receiver applies a fixed offset)."""
    off = res["search_pick_median"] or 0.0
    e = [abs(r["pick_error"] - off) for r in res["rows"] if r["detected"] and r["refined"]]
    return float(np.median(e)) if e else float("nan")


def look(gain: int, noise: float, target: float, best: dict[str, dict]) -> dict:
    ds = engine.Dataset("validation", gain, noise)
    res = {k: run_detector(ds, k, best[k], target) for k in ("tinypicker", "stalta", "filterpicker")}
    tp, fp, sl = res["tinypicker"]["rows"], res["filterpicker"]["rows"], res["stalta"]["rows"]
    stations = sorted({r["station"] for r in tp})
    out = dict(
        gain=gain, noise=noise, target=target, onsets=len(tp), noise_hours=ds.noise_hours,
        detectors={k: dict(threshold=v["threshold"], false_alarms_per_hour=v["false_alarms_per_hour"], detector=v["detector"],
                           summary=v["summary"], abs_pick_error=abs_pick_error(v)) for k, v in res.items()},
        vs_filterpicker=dict(
            all=paired(tp, fp), without_STEP=paired(tp, fp, lambda r: r["station"] != "STEP"),
            refined=paired(tp, fp, lambda r: r["refined"]), in_coda=paired(tp, fp, lambda r: r["in_coda"]),
            first=paired(tp, fp, lambda r: not r["in_coda"]),
            per_station={s: paired(tp, fp, lambda r, s=s: r["station"] == s) for s in stations}),
        vs_stalta=dict(all=paired(tp, sl), without_STEP=paired(tp, sl, lambda r: r["station"] != "STEP")),
    )  # fmt: skip
    return out


def decide(r: dict) -> dict:
    p = r["vs_filterpicker"]["all"]
    pick_tp, pick_fp = r["detectors"]["tinypicker"]["abs_pick_error"], r["detectors"]["filterpicker"]["abs_pick_error"]
    checks = dict(margin=p["difference"] >= MARGIN, interval_above_zero=p["interval"][0] > 0.0,
                  pick_time=bool(pick_tp <= pick_fp + PICK_ALLOWANCE_S))  # fmt: skip
    return dict(checks=checks, verdict="continue" if all(checks.values()) else "stop",
                difference=p["difference"], interval=p["interval"], pick_error_tinypicker=pick_tp, pick_error_filterpicker=pick_fp)  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="The one-time look at the validation part, and the stopping rule.")
    ap.add_argument("--gain", type=int, required=True, choices=segments.GAINS)
    ap.add_argument("--target", type=float, default=1.0)
    ap.add_argument("--tinypicker", type=Path, required=True)
    ap.add_argument("--stalta", type=Path, required=True)
    ap.add_argument("--filterpicker", type=Path, required=True)
    ap.add_argument("--attempt", type=int, default=1, help="1 for the first design; 2 for the one allowed redesign")
    args = ap.parse_args(argv)
    folder = store.data_root() / "results" / "verdict"
    out = folder / f"verdict-g{args.gain}-fa{args.target:g}-attempt{args.attempt}.json"
    if out.exists():
        print(f"{out} exists: the validation part has been looked at for this gain, target and attempt", file=sys.stderr)
        return 2
    best = {k: json.loads(getattr(args, k).read_text()) for k in ("tinypicker", "stalta", "filterpicker")}
    main_look = look(args.gain, segments.NOISE_WHITE, args.target, best)
    worst_look = look(args.gain, segments.NOISE_WORST, args.target, best)
    result = dict(when=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), argv=sys.argv, commit=store.git_commit(),
                  attempt=args.attempt, inputs={k: str(getattr(args, k)) for k in ("tinypicker", "stalta", "filterpicker")},
                  rule=dict(margin=MARGIN, pick_allowance_s=PICK_ALLOWANCE_S, bootstrap=BOOTSTRAP, seed=SEED),
                  decision=decide(main_look), at_default_noise=main_look, at_worst_noise=worst_look,
                  decision_at_worst_noise=decide(worst_look))  # fmt: skip
    folder.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".partial")
    tmp.write_text(json.dumps(result, indent=1))
    tmp.replace(out)
    d = result["decision"]
    print(f"validation, gain {args.gain}, {args.target:g} false alarms per hour: {main_look['onsets']} onsets, {main_look['noise_hours']:.1f} h of noise")
    for k, v in main_look["detectors"].items():
        s = v["summary"]
        print(f"  {k:13s} recall {s['recall']:.4f} ({s['detected']}/{s['expected']}), refined {s['refined']['recall']:.3f}, in coda {s['in_coda']['recall']:.3f}, "
              f"{v['false_alarms_per_hour']:.2f} FA/h at threshold {v['threshold']:g}, |pick error| {v['abs_pick_error']:.2f} s")  # fmt: skip
    for name, p in main_look["vs_filterpicker"].items():
        if name != "per_station" and p.get("n"):
            print(f"  tinypicker - filterpicker, {name}: {p['difference']:+.4f} [{p['interval'][0]:+.4f}, {p['interval'][1]:+.4f}] on {p['n']} onsets")
    for s, p in main_look["vs_filterpicker"]["per_station"].items():
        print(f"    {s}: {p['difference']:+.4f} [{p['interval'][0]:+.4f}, {p['interval'][1]:+.4f}] on {p['n']} onsets")
    print(f"  checks: {d['checks']}")
    print(f"  VERDICT: {d['verdict']}  (at the no-averaging noise: {result['decision_at_worst_noise']['verdict']}, "
          f"difference {result['decision_at_worst_noise']['difference']:+.4f})")  # fmt: skip
    print(f"  written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
