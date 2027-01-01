"""Tune the baselines on one part of the store, at the screened-noise
operating point of the first attempt.

    uv run python -m tinypicker.tune baselines --part search --gain 4 --target 1

Every setting is compared at the same operating point: its threshold is set
to the most sensitive value whose false-alarm rate on the screened noise is
at or below the target (docs/05-evaluation.md, "Tuning"). For each structural
setting of STA/LTA (band, STA, LTA) and of FilterPicker (windows, second
threshold), the trigger threshold is found by bisection and the recall
recorded.

The search over the trigger's constants lived here for arithmetic version 2
(tag v2-attempt1). For version 3 it is tinypicker.compiled, which uses this
module's bisection and log.

Every scored setting is appended to a log under
`<root>/results/tuning/<part>-g<gain>-n<noise>/`, and a rerun reads that log
first, so an interrupted run resumes without repeating finished settings.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import itertools
import json
import sys
import time
from pathlib import Path

from . import engine, segments, splits, store
from .baselines import FilterPicker, StaLta


STALTA_GRID = dict(band=((1.0, 10.0), (2.0, 10.0), (2.0, 20.0), (3.0, 10.0)), sta=(0.5, 1.0, 2.0), lta=(5.0, 10.0, 20.0, 30.0, 60.0))
FP_WINDOWS = ((3.0, 5.0, 0.2), (6.0, 10.0, 0.4), (1.5, 2.5, 0.1), (6.0, 10.0, 0.2), (6.0, 10.0, 0.8), (12.0, 20.0, 0.4), (12.0, 20.0, 0.8))  # Lomax's, doubled, halved; then around the best of those
FP_SECOND = ("tied", 5.0, 10.0)  # threshold2 equal to threshold1, or fixed

def lowest_passing(fa, lo: float, hi: float, target: float, integer: bool, tol: float = 0.02) -> tuple[float, float, int]:
    """The lowest threshold in [lo, hi] whose false-alarm rate is at or below
    `target`, assuming the rate falls as the threshold rises, with `fa(hi)`
    taken to pass. Returns (threshold, its rate, evaluations)."""
    n = 0
    rate_hi = None
    while (hi - lo > 1) if integer else (hi - lo > tol * max(abs(hi), 1e-9)):
        mid = (lo + hi) // 2 if integer else (lo + hi) / 2
        r = fa(mid)
        n += 1
        if r <= target:
            hi, rate_hi = mid, r
        else:
            lo = mid
    if rate_hi is None:
        rate_hi = fa(hi)
        n += 1
    return hi, rate_hi, n


class Log:
    """Scored settings, appended as they are scored and read back on a restart."""

    def __init__(self, path: Path):
        self.path = path
        self.rows: dict[str, dict] = {}
        if path.exists():
            for line in path.read_text().splitlines():
                r = json.loads(line)
                self.rows[r["key"]] = r
        path.parent.mkdir(parents=True, exist_ok=True)

    def get(self, key: str) -> dict | None:
        return self.rows.get(key)

    def add(self, row: dict) -> dict:
        self.rows[row["key"]] = row
        with self.path.open("a") as f:
            f.write(json.dumps(row) + "\n")
        return row


def out_dir(args) -> Path:
    return store.data_root() / "results" / "tuning" / f"{args.part}-g{args.gain}-n{args.noise:g}"


def score_at(ds: engine.Dataset, detector) -> dict:
    t, _ = ds.tally(detector, with_noise=False)
    s = t.summary()
    return dict(recall=s["recall"], detected=s["detected"], expected=s["expected"], chance_rate=s["chance_rate"],
                refined=s["refined"]["recall"], first=s["first"]["recall"], in_coda=s["in_coda"]["recall"],
                pick_median=s["pick_error"]["median"], pick_spread=s["pick_error"]["spread"], delay_median=s["delay_median"])  # fmt: skip


# --- baselines


def baseline_settings():
    for band, sta, lta in itertools.product(*STALTA_GRID.values()):
        yield f"stalta band {band[0]:g}-{band[1]:g} sta {sta:g} lta {lta:g}", lambda on, b=band, s=sta, lt=lta: StaLta(b, s, lt, on), (1.6, 80.0)
    for (fw, lw, up), second in itertools.product(FP_WINDOWS, FP_SECOND):
        name = f"filterpicker windows {fw:g},{lw:g},{up:g} threshold2 {second}"
        yield name, lambda t1, w=(fw, lw, up), sec=second: FilterPicker(*w, t1, t1 if sec == "tied" else sec), (1.5, 120.0)


def cmd_baselines(args) -> int:
    ds = engine.Dataset(args.part, args.gain, args.noise)
    log = Log(out_dir(args) / f"baselines-fa{args.target:g}.jsonl")
    print(f"{args.part} gain {args.gain} noise {args.noise:g}: {ds.onsets} onsets, {ds.noise_hours:.1f} h of noise; target {args.target:g} false alarms per hour", flush=True)
    settings = list(baseline_settings())
    t_start, fresh = time.time(), 0
    for k, (name, make, (lo, hi)) in enumerate(settings):
        row = log.get(name)
        if row is None:
            thr, rate, n = lowest_passing(lambda v: ds.false_alarm_rate(make(v))[0], lo, hi, args.target, integer=False)
            d = make(thr)
            row = log.add(dict(key=name, threshold=thr, false_alarms_per_hour=rate, evaluations=n, settings=dataclasses.asdict(d),
                               kind=type(d).__name__, **score_at(ds, d)))  # fmt: skip
            fresh += 1
        done = time.time() - t_start
        left = (len(settings) - k - 1) * done / max(fresh, 1) if fresh else 0.0
        print(f"[{k + 1}/{len(settings)}] {name}: threshold {row['threshold']:.2f}, {row['false_alarms_per_hour']:.2f} FA/h, recall {row['recall']:.4f} "
              f"(refined {row['refined']:.3f}, in coda {row['in_coda']:.3f}); elapsed {done / 60:.1f} min, about {left / 60:.0f} min left", flush=True)  # fmt: skip
    for kind in ("StaLta", "FilterPicker"):
        best = max((r for r in log.rows.values() if r["kind"] == kind), key=lambda r: (r["recall"], -r["false_alarms_per_hour"]))
        (out_dir(args) / f"best-{kind.lower()}-fa{args.target:g}.json").write_text(json.dumps(best, indent=1))
        print(f"best {kind}: {best['key']}, threshold {best['threshold']:.2f}, recall {best['recall']:.4f} at {best['false_alarms_per_hour']:.2f} FA/h", flush=True)
    provenance(args, out_dir(args), dict(settings=len(settings), scored_now=fresh))
    return 0


# --- the trigger's constants


def key_of(p: dict) -> str:
    return json.dumps(p, sort_keys=True)


def provenance(args, folder: Path, extra: dict) -> None:
    rec = dict(when=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), argv=sys.argv, commit=store.git_commit(),
               part=args.part, gain=args.gain, noise=args.noise, target=args.target, store_version=store.VERSION, **extra)  # fmt: skip
    with (folder / "provenance.jsonl").open("a") as f:
        f.write(json.dumps(rec) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Tune the baselines at the screened-noise operating point.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("baselines")
    p.add_argument("--part", default="search", choices=["search"], help="tuning uses the search part only")
    p.add_argument("--gain", type=int, required=True, choices=segments.GAINS)
    p.add_argument("--noise", type=float, default=segments.NOISE_WHITE)
    p.add_argument("--target", type=float, default=1.0, help="false alarms per hour of screened noise")
    args = ap.parse_args(argv)
    assert not next(q for q in splits.PARTS if q.name == args.part).test
    return cmd_baselines(args)


if __name__ == "__main__":
    sys.exit(main())
