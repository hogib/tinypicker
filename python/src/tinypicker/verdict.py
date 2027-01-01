"""The second attempt's look at the validation part, and its rule.

    uv run python -m tinypicker.verdict --part search --gain 2                          a rehearsal
    uv run python -m tinypicker.verdict --part validation --gain 2 --allow-validation   the look, once

docs/05-evaluation.md, "Second attempt". The constants of the trigger and the
structural settings of the two baselines come from the search part
(`best.json` of tinypicker.compiled, `best-*.json` of tinypicker.tune2). On
the part looked at:

1. every detector gets one threshold per station: the lowest whose rate of
   unmatched triggers on that station's own whole days of this part is at or
   below the rate, for each rate of the curve (0.5, 1, 2, 4, 8 per hour);
2. recall on all expected onsets of the event segments is computed for each
   detector at each rate, on the same onsets;
3. at the deciding rate (2 per hour) the bar is the baseline with the higher
   pooled recall; the difference tinypicker minus the bar gets a 90% interval
   from a bootstrap over station-days;
4. the rule: tinypicker is "ahead" when the interval is above zero,
   "equivalent" when it lies within plus or minus MARGIN, "behind" when it is
   below zero and not within the margin, otherwise "undecided". The verdict
   is "continue" when it is ahead or equivalent and its median absolute pick
   error is no worse than FilterPicker's by more than 0.1 s; "stop" otherwise.

The same numbers are given against each baseline, per station, without STEP,
for refined onsets, for onsets in a coda, and with the converter noise at its
no-averaging value. Only the pooled result at the default noise decides.

With `--part search` nothing new is learned about the validation part: the
thresholds and the recall are the search part's, and the result is written as
a rehearsal that can be repeated. With `--part validation` the command needs
`--allow-validation` and refuses to run when the verdict file exists: the
validation part is looked at once per attempt. Finished pieces (one detector
at one rate) are kept in a log beside the result, so an interrupted look
resumes without scoring anything twice.

The first attempt's module (a 3-point margin, a pooled threshold on screened
noise, arithmetic version 2) is at tag v2-attempt1; its result is in
docs/08-results.md.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

from . import baselines, compiled, prototype, segments, store, tune, tune2
from .constants import Constants

ATTEMPT = 2
KINDS = ("tinypicker", "stalta", "filterpicker")
MARGIN = prototype.MARGIN  # 10 recall points, the ayzek manuscript's equivalence margin
RATES = prototype.RATES
PICK_ALLOWANCE_S = 0.1
BOOTSTRAP = 2000
SEED = 20270101


def paired(a: list[dict], b: list[dict], keep=lambda r: True) -> dict:
    """Recall of a and b on the same onsets, their difference, and its 90% and
    95% intervals from a bootstrap over station-days."""
    assert [(r["station"], r["event_id"]) for r in a] == [(r["station"], r["event_id"]) for r in b]
    idx = [k for k, r in enumerate(a) if keep(r)]
    if not idx:
        return dict(n=0)
    da = np.array([a[k]["detected"] for k in idx], float)
    db = np.array([b[k]["detected"] for k in idx], float)
    groups: dict[tuple, list[int]] = {}
    for j, k in enumerate(idx):
        groups.setdefault((a[k]["station"], a[k]["day"]), []).append(j)
    sums = np.array([[da[v].sum(), db[v].sum(), len(v)] for v in groups.values()])
    pick = np.random.default_rng(SEED).integers(0, len(sums), size=(BOOTSTRAP, len(sums)))
    tot = sums[pick].sum(axis=1)
    d = (tot[:, 0] - tot[:, 1]) / tot[:, 2]
    return dict(n=len(idx), station_days=len(sums), recall_a=float(da.mean()), recall_b=float(db.mean()), difference=float(da.mean() - db.mean()),
                interval90=[float(np.percentile(d, 5)), float(np.percentile(d, 95))], interval95=[float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))],
                only_a=int(((da == 1) & (db == 0)).sum()), only_b=int(((da == 0) & (db == 1)).sum()))  # fmt: skip


def classify(lo: float, hi: float, margin: float = MARGIN) -> str:
    """Where the 90% interval of the difference lies."""
    if lo > 0.0:
        return "ahead"
    if -margin < lo and hi < margin:
        return "equivalent"
    return "behind" if hi < 0.0 else "undecided"


def abs_pick_error(rows: list[dict], offset: float | None) -> float:
    """Median absolute pick error on the refined onsets found, after removing
    the detector's own median offset measured on the search part (docs/02:
    the receiver applies a fixed offset)."""
    e = [abs(r["pick_error"] - (offset or 0.0)) for r in rows if r["detected"] and r["refined"]]
    return float(np.median(e)) if e else float("nan")


def ident(best: dict) -> str:
    """A short name for a detector's settings, so that a piece scored with
    other settings is never taken for this one's."""
    return hashlib.sha256(json.dumps(best.get("params") or best["spec"], sort_keys=True).encode()).hexdigest()[:10]


def candidates(data: prototype.Data, best: dict[str, dict]) -> dict[str, compiled.PerStation]:
    return dict(tinypicker=compiled.Candidate(compiled.Files(data), best["tinypicker"]["params"]),
                stalta=tune2.Baseline(data, best["stalta"]["spec"]), filterpicker=tune2.Baseline(data, best["filterpicker"]["spec"]))  # fmt: skip


def compare(tp: list[dict], other: list[dict]) -> dict:
    stations = sorted({r["station"] for r in tp})
    out = dict(all=paired(tp, other), refined=paired(tp, other, lambda r: r["refined"]), in_coda=paired(tp, other, lambda r: r["in_coda"]),
               first=paired(tp, other, lambda r: not r["in_coda"]),
               per_station={s: paired(tp, other, lambda r, s=s: r["station"] == s) for s in stations})  # fmt: skip
    if "STEP" in stations:
        out["without_STEP"] = paired(tp, other, lambda r: r["station"] != "STEP")
    return out


def look(part: str, gain: int, noise: float, target: float, best: dict[str, dict], log: tune.Log, say=print) -> dict:
    data = prototype.Data(gain, noise, part=part)
    cands = candidates(data, best)
    say(f"{part}, gain {gain}, noise {noise:g}: {len(data.events)} event segments, {len(data.days)} whole days ({data.day_hours:.0f} h)")
    curve: dict[str, dict] = {k: {} for k in KINDS}
    t0 = time.time()
    for kind in KINDS:
        for rate in RATES:
            key = f"{part} g{gain} n{noise:g} {len(data.days)} days {kind} {ident(best[kind])} {rate:g}"
            row = log.get(key) or log.add(dict(key=key, **cands[kind].at_rate(rate)))
            curve[kind][f"{rate:g}"] = row
            say(f"  {kind:13s} at {rate:g}/h: {row['unmatched_per_hour']:.2f} unmatched/h, pooled recall {row['pooled']:.4f}, station average {row['macro']:.4f}, "
                f"delay {row['delay_median']:.2f} s, thresholds {prototype.span(row['thresholds'])}; {(time.time() - t0) / 60:.1f} min")  # fmt: skip
    here = {k: curve[k][f"{target:g}"] for k in KINDS}
    rows = {k: cands[k].rows(here[k]["thresholds"]) for k in KINDS}
    picks = {k: abs_pick_error(rows[k], best[k].get("pick_median")) for k in KINDS}
    bar = max(("stalta", "filterpicker"), key=lambda k: here[k]["pooled"])
    return dict(
        part=part, gain=gain, noise=noise, target=target, onsets=len(rows["tinypicker"]), whole_days=len(data.days), whole_day_hours=data.day_hours,
        detectors={k: dict(at_target=here[k], holds_target=all(v <= target for v in here[k]["station_rate"].values()), abs_pick_error=picks[k],
                           search_pick_median=best[k].get("pick_median"), curve=curve[k]) for k in KINDS},
        bar=bar, vs_stalta=compare(rows["tinypicker"], rows["stalta"]), vs_filterpicker=compare(rows["tinypicker"], rows["filterpicker"]),
    )  # fmt: skip


def decide(r: dict) -> dict:
    p = r[f"vs_{r['bar']}"]["all"]
    lo, hi = p["interval90"]
    where = classify(lo, hi)
    pick_tp, pick_fp = r["detectors"]["tinypicker"]["abs_pick_error"], r["detectors"]["filterpicker"]["abs_pick_error"]
    checks = dict(equivalent_or_ahead=where in ("ahead", "equivalent"), pick_time=bool(pick_tp <= pick_fp + PICK_ALLOWANCE_S))
    return dict(bar=r["bar"], difference=p["difference"], interval90=p["interval90"], interval95=p["interval95"], where=where, checks=checks,
                verdict="continue" if all(checks.values()) else "stop", pick_error_tinypicker=pick_tp, pick_error_filterpicker=pick_fp,
                thresholds_hold_target={k: v["holds_target"] for k, v in r["detectors"].items()})  # fmt: skip


def report(r: dict, d: dict, say=print) -> None:
    say(f"{r['part']}, gain {r['gain']}, noise {r['noise']:g}, {r['target']:g} unmatched triggers per hour on each station: {r['onsets']} onsets, {r['whole_days']} whole days")
    for k, v in r["detectors"].items():
        a = v["at_target"]
        say(f"  {k:13s} pooled recall {a['pooled']:.4f} ({a['detected']}/{a['expected']}), station average {a['macro']:.4f}, in coda {a['in_coda']:.3f}, "
            f"{a['unmatched_per_hour']:.2f} unmatched/h, |pick error| {v['abs_pick_error']:.2f} s, delay {a['delay_median']:.2f} s, thresholds {a['thresholds']}"
            + ("" if v["holds_target"] else "  (a station's threshold does not hold the rate)"))  # fmt: skip
    for other in ("stalta", "filterpicker"):
        for name, p in r[f"vs_{other}"].items():
            if name != "per_station" and p.get("n"):
                say(f"  tinypicker - {other}, {name}: {p['difference']:+.4f}, 90% {p['interval90'][0]:+.4f} to {p['interval90'][1]:+.4f} on {p['n']} onsets, {p['station_days']} station-days")
        for s, p in r[f"vs_{other}"]["per_station"].items():
            if p.get("n"):
                say(f"    {s}: {p['difference']:+.4f}, 90% {p['interval90'][0]:+.4f} to {p['interval90'][1]:+.4f} on {p['n']} onsets")
    say(f"  the bar is {d['bar']}: {d['difference']:+.4f}, 90% interval {d['interval90'][0]:+.4f} to {d['interval90'][1]:+.4f}, margin +-{MARGIN:g}: {d['where']}; checks {d['checks']}")
    say(f"  VERDICT: {d['verdict']}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="The second attempt's look at the validation part (or a rehearsal on the search part).")
    ap.add_argument("--part", required=True, choices=["search", "validation"])
    ap.add_argument("--gain", type=int, default=2, choices=segments.GAINS)
    ap.add_argument("--target", type=float, default=2.0, help="the deciding rate of unmatched triggers per hour on each station's whole days")
    ap.add_argument("--tinypicker", type=Path, help="best.json of tinypicker.compiled (default: the search part's)")
    ap.add_argument("--stalta", type=Path, help="best-stalta.json of tinypicker.tune2 (default: the search part's)")
    ap.add_argument("--filterpicker", type=Path, help="best-filterpicker.json of tinypicker.tune2 (default: the search part's)")
    ap.add_argument("--allow-validation", action="store_true", help="the user's go for the one-time look")
    ap.add_argument("--skip-worst-noise", action="store_true", help="rehearsal only: leave out the no-averaging converter noise")
    args = ap.parse_args(argv)
    if f"{args.target:g}" not in {f"{r:g}" for r in RATES}:
        print(f"the deciding rate must be one of the curve's: {RATES}", file=sys.stderr)
        return 2
    the_look = args.part == "validation"
    if the_look and not args.allow_validation:
        print("the validation part is read only with --allow-validation, on the user's go for the one-time look", file=sys.stderr)
        return 2
    if the_look and args.skip_worst_noise:
        print("the look reports both noise values", file=sys.stderr)
        return 2
    folder = store.data_root() / "results" / "verdict"
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"verdict-g{args.gain}-rate{args.target:g}-attempt{ATTEMPT}" if the_look else f"rehearsal-search-g{args.gain}-rate{args.target:g}"
    out = folder / f"{stem}.json"
    if the_look and out.exists():
        print(f"{out} exists: the validation part has been looked at for this gain, rate and attempt", file=sys.stderr)
        return 2
    tag = f"search-g{args.gain}-rate{args.target:g}"
    paths = dict(tinypicker=args.tinypicker or store.data_root() / "results" / "compiled" / tag / "best.json",
                 stalta=args.stalta or tune2.out_dir(args.gain, args.target) / "best-stalta.json",
                 filterpicker=args.filterpicker or tune2.out_dir(args.gain, args.target) / "best-filterpicker.json")  # fmt: skip
    best = {k: json.loads(p.read_text()) for k, p in paths.items()}
    sha = baselines.check_binary()
    log = tune.Log(folder / f"{stem}.pieces.jsonl")

    def say(s: str) -> None:
        print(s, flush=True)

    main_look = look(args.part, args.gain, segments.NOISE_WHITE, args.target, best, log, say)
    result = dict(when=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), argv=sys.argv, commit=store.git_commit(), attempt=ATTEMPT,
                  inputs={k: str(p) for k, p in paths.items()}, constants=best["tinypicker"]["params"],
                  baselines={k: best[k]["spec"] for k in ("stalta", "filterpicker")}, ayzek_sha256=sha, arith_version=Constants().arith_version,
                  rule=dict(margin=MARGIN, pick_allowance_s=PICK_ALLOWANCE_S, rates=RATES, bootstrap=BOOTSTRAP, seed=SEED),
                  decision=decide(main_look), at_default_noise=main_look)  # fmt: skip
    if not args.skip_worst_noise:
        worst = look(args.part, args.gain, segments.NOISE_WORST, args.target, best, log, say)
        result.update(at_worst_noise=worst, decision_at_worst_noise=decide(worst))
    tmp = out.with_name(out.name + ".partial")
    tmp.write_text(json.dumps(result, indent=1))
    tmp.replace(out)
    report(main_look, result["decision"], say)
    if "at_worst_noise" in result:
        say("with the converter noise at its no-averaging value (reported, does not decide):")
        report(result["at_worst_noise"], result["decision_at_worst_noise"], say)
    say(f"written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
