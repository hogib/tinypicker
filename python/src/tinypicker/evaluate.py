"""Score one detector on one part of the store at one gain.

    uv run python -m tinypicker.evaluate run --part search --gain 4 --detector tinypicker [--constants FILE]
    uv run python -m tinypicker.evaluate run --part search --gain 4 --detector stalta
    uv run python -m tinypicker.evaluate run --part search --gain 4 --detector filterpicker
    uv run python -m tinypicker.evaluate show --part search --gain 4

`run` works through the store one file at a time and writes one result file
per store file, under
`<root>/results/<part>/g<gain>-n<noise>/<detector id>/<store file>.json`,
written under a temporary name and renamed when complete. A restart skips
finished files; to resume, run the same command again. Each run appends a
provenance record to `provenance.jsonl` beside them and exits nonzero when it
has produced nothing and skipped nothing.

`show` pools the result files of every detector found and prints a table.

The validation part is scored only with --allow-validation: docs/05 applies
the stopping rule there once, so it is not to be looked at casually.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

from . import baselines, detect, score, segments, splits, store
from .constants import Constants

DEFAULT_TINYPICKER = Constants()  # placeholders: see constants.py


def detector_for(name: str, constants: Constants | None, params: dict):
    """(detector id, description, function(station, [samples]) -> [[Trigger]])."""
    if name == "tinypicker":
        c = constants or DEFAULT_TINYPICKER
        tool = detect.build(c)
        return f"tinypicker-{c.sha256()[:12]}", dict(kind="tinypicker", constants=dataclasses.asdict(c), sha256=c.sha256()), lambda station, xs: detect.run(tool, xs)
    cls = {"stalta": baselines.StaLta, "filterpicker": baselines.FilterPicker}[name]
    d = cls(**params)
    text = json.dumps(dataclasses.asdict(d), sort_keys=True)
    ident = f"{name}-{hashlib.sha256(text.encode()).hexdigest()[:12]}"
    desc = dict(kind=name, settings=dataclasses.asdict(d), ayzek_sha256=baselines.check_binary(), retrigger_s=baselines.RETRIGGER_S)
    return ident, desc, lambda station, xs: baselines.run(d, station, xs)


def score_file(path: Path, gain: int, noise: float, detect_fn) -> dict:
    """Run the detector on one store file and return its scored onsets and counts."""
    segs = list(segments.read_file(path))
    usable = [s for s in segs if s.complete]
    samples = [segments.requantise(s, gain, noise) for s in usable]
    triggers = detect_fn(usable[0].station, samples) if usable else []
    tally = score.Tally()
    for s in segs:
        if not s.complete:
            tally.add(s, [])
    clipped = 0
    for s, x, tr in zip(usable, samples, triggers):
        tally.add(s, tr)
        clipped += int(np.sum((x == 32767) | (x == -32768)))
    return dict(
        store_file=path.name, station=usable[0].station if usable else None,
        onsets=[dict(event_id=m.onset.event_id, mag=m.onset.magnitude, dist=m.onset.dist_km, p_ref=m.onset.p_ref,
                     refined=m.onset.refined, in_coda=m.onset.in_coda, detected=m.trigger is not None,
                     pick_error=m.pick_error, delay=m.delay,
                     strong=m.trigger is not None and m.trigger.strong is not None)
                for m in tally.matches],
        chance={str(k): v for k, v in tally.chance.items()},
        false_alarms=tally.false_alarms, noise_hours=tally.noise_hours,
        skipped_onsets=tally.skipped_onsets, skipped_segments=tally.skipped_segments,
        triggers=sum(len(t) for t in triggers), samples=int(sum(len(x) for x in samples)), clipped_samples=clipped,
    )  # fmt: skip


def pooled(results: list[dict]) -> score.Tally:
    """The tally of several result files together."""
    t = score.Tally()
    for r in results:
        for o in r["onsets"]:
            onset = segments.Onset(o["event_id"], o["mag"], o["dist"], o["p_ref"], o["p_ref"], o["refined"], o["in_coda"])
            trig = score.Trigger(0.0, 0.0) if o["detected"] else None
            t.matches.append(score.Match(onset, trig, o["pick_error"], o["delay"]))
        for k, (n, hit) in r["chance"].items():
            t.chance[float(k)][0] += n
            t.chance[float(k)][1] += hit
        t.false_alarms += r["false_alarms"]
        t.noise_hours += r["noise_hours"]
        t.skipped_onsets += r["skipped_onsets"]
        t.skipped_segments += r["skipped_segments"]
    return t


def results_root(part: str, gain: int, noise: float) -> Path:
    return store.data_root() / "results" / part / f"g{gain}-n{noise:g}"


def cmd_run(args) -> int:
    if args.part == "validation" and not args.allow_validation:
        print("the validation part is scored only with --allow-validation (docs/05, stopping rule)", file=sys.stderr)
        return 2
    constants = Constants.load(args.constants) if args.constants else None
    params = json.loads(args.settings) if args.settings else {}
    ident, desc, fn = detector_for(args.detector, constants, params)
    out_dir = results_root(args.part, args.gain, args.noise) / ident
    files = segments.store_files(args.part, args.station)
    pending = [f for f in files if not (out_dir / f"{f.parent.name}__{f.stem}.json").exists()]
    print(f"{ident} on {args.part}, gain {args.gain}, noise {args.noise:g}: {len(files)} store files, "
          f"{len(files) - len(pending)} already scored, {len(pending)} to score -> {out_dir}", flush=True)  # fmt: skip
    out_dir.mkdir(parents=True, exist_ok=True)
    done, t_start = [], time.time()
    for k, f in enumerate(pending):
        t = time.time()
        r = score_file(f, args.gain, args.noise, fn)
        out = out_dir / f"{f.parent.name}__{f.stem}.json"
        tmp = out.with_name(out.name + ".partial")
        tmp.write_text(json.dumps(r))
        tmp.replace(out)
        done.append(out.name)
        hit = sum(o["detected"] for o in r["onsets"])
        elapsed = time.time() - t_start
        print(f"[{k + 1}/{len(pending)}] {f.parent.name} {f.stem}: {hit}/{len(r['onsets'])} onsets, {r['false_alarms']} false alarms in "
              f"{r['noise_hours']:.1f} h, {time.time() - t:.0f} s; elapsed {elapsed / 60:.1f} min, about "
              f"{(len(pending) - k - 1) * elapsed / (k + 1) / 60:.0f} min left", flush=True)  # fmt: skip
    record = dict(when=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), argv=sys.argv, commit=store.git_commit(),
                  part=args.part, gain=args.gain, noise=args.noise, detector=desc, detector_id=ident, store_version=store.VERSION,
                  scored=done, already_scored=len(files) - len(pending),
                  rules=dict(before_s=score.BEFORE_S, after_s=score.AFTER_S, loose_before_s=score.LOOSE_BEFORE_S,
                             loose_after_s=score.LOOSE_AFTER_S, shifts_s=score.SHIFTS_S, min_lead_s=score.MIN_LEAD_S,
                             min_tail_s=score.MIN_TAIL_S))  # fmt: skip
    with (out_dir / "provenance.jsonl").open("a") as fh:
        fh.write(json.dumps(record) + "\n")
    (out_dir / "detector.json").write_text(json.dumps(desc, indent=1))
    if not done and len(files) == len(pending):
        print("nothing was produced", file=sys.stderr)
        return 1
    return 0


def describe(desc: dict) -> str:
    if desc["kind"] == "tinypicker":
        c = desc["constants"]
        return f"weights {c['weights']} clip {c['clip']} on {c['t_on']} off {c['t_off']} hold {c['hold']} s {c['s']} l {c['l']} floor {c['floor']}"
    return " ".join(f"{k} {v}" for k, v in desc["settings"].items())


def cmd_show(args) -> int:
    root = results_root(args.part, args.gain, args.noise)
    rows = []
    for d in sorted(p for p in root.glob("*") if p.is_dir()):
        results = [json.loads(f.read_text()) for f in sorted(d.glob("*.json")) if f.name != "detector.json"]
        if not results:
            continue
        desc = json.loads((d / "detector.json").read_text())
        s = pooled(results).summary()
        rows.append((d.name, desc, s, len(results), sum(r["clipped_samples"] for r in results), sum(r["samples"] for r in results)))
    if not rows:
        print(f"no results under {root}")
        return 1
    print(f"{args.part}, gain {args.gain} (counts / {1 << args.gain}), converter noise {args.noise:g}\n")
    for name, desc, s, nfiles, clipped, samples in rows:
        pe = s["pick_error"]
        print(f"{name}   [{describe(desc)}]")
        print(f"  files {nfiles}; onsets scored {s['expected']}, left out {s['skipped_onsets']}; clipped samples {clipped} of {samples}")
        print(f"  false alarms: {s['false_alarms']} in {s['noise_hours']:.1f} h of screened noise = {s['false_alarms_per_hour']:.2f} per hour")
        print(f"  recall: all {s['recall']:.3f} ({s['detected']}/{s['expected']}), chance {s['chance_rate']:.3f}, corrected {s['recall_chance_corrected']:.3f}")
        print(f"          refined {s['refined']['recall']:.3f} ({s['refined']['detected']}/{s['refined']['expected']}), "
              f"unrefined {s['unrefined']['recall']:.3f} ({s['unrefined']['detected']}/{s['unrefined']['expected']})")  # fmt: skip
        print(f"          first {s['first']['recall']:.3f} ({s['first']['expected']}), in coda {s['in_coda']['recall']:.3f} ({s['in_coda']['expected']})")
        print("          by magnitude: " + ", ".join(f"M{k} {v['recall']:.3f} ({v['expected']})" for k, v in s["by_magnitude"].items()))
        print(f"  pick error on refined onsets found (n {pe['n']}): median {pe['median']:+.2f} s, spread {pe['spread']:.2f} s, "
              f"within 0.5 s {pe['within_half_second']:.2f}; median delay {s['delay_median']:.2f} s\n")  # fmt: skip
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Score a detector on the store.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "show"):
        p = sub.add_parser(name)
        p.add_argument("--part", required=True, choices=[q.name for q in splits.PARTS if not q.test])
        p.add_argument("--gain", type=int, required=True, choices=segments.GAINS)
        p.add_argument("--noise", type=float, default=segments.NOISE_WHITE, help="converter noise, rms, in sample units")
    r = sub.choices["run"]
    r.add_argument("--detector", required=True, choices=("tinypicker", "stalta", "filterpicker"))
    r.add_argument("--constants", type=Path, help="tinypicker constants file; the placeholder defaults if omitted")
    r.add_argument("--settings", help="baseline settings as JSON, e.g. '{\"on\": 6}'; ayzek's defaults if omitted")
    r.add_argument("--station", action="append")
    r.add_argument("--allow-validation", action="store_true")
    args = ap.parse_args(argv)
    return cmd_run(args) if args.cmd == "run" else cmd_show(args)


if __name__ == "__main__":
    sys.exit(main())
