"""Triggers that match no expected onset, on whole unscreened days.

    uv run python -m tinypicker.unscreened --part search --gain G --tinypicker BEST.json --stalta BEST.json --filterpicker BEST.json [--equalise RATE]

docs/05-evaluation.md, "False alarms": the screened noise windows leave out the
impulsive noise that separates triggers, so the rate of unmatched triggers on
whole days (tinypicker.wholedays) is reported beside the screened rate. Each
detector runs with the settings and the threshold of its `best-*.json` from
tinypicker.tune; nothing is tuned here.

A trigger is matched when the one-to-one matching of tinypicker.score gives it
to an expected onset. The unmatched ones are split in two: those within
AFTER_EVENT_S after an expected onset (later phases and retriggers in the coda
of a catalogued event), and the rest, which are the false alarms of interest
(they still include earthquakes the catalogue or the visibility rule leaves
out). Rates are per hour of whole-day data.

The validation part's whole days are read only with --allow-validation, after
the verdict.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import baselines, detect, engine, score, segments, splits, store, tune, verdict, wholedays
from .constants import Constants

AFTER_EVENT_S = 120.0
KINDS = ("tinypicker", "stalta", "filterpicker")


def count(seg: segments.Segment, triggers: list[score.Trigger]) -> dict:
    onsets = [o for o in seg.onsets if score.eligible(seg, o)]
    times = [(o.p_ref - seg.t0, *score.window(o)) for o in onsets]
    used = {k for k in score.match(times, triggers) if k is not None}
    every = [o.p_ref - seg.t0 for o in seg.onsets]
    body = [k for k, tr in enumerate(triggers) if tr.declared >= store.LEAD_S]
    unmatched = [k for k in body if k not in used]
    after = sum(1 for k in unmatched if any(0.0 <= triggers[k].onset - p <= AFTER_EVENT_S for p in every))
    return dict(hours=(seg.seconds - store.LEAD_S) / 3600.0, triggers=len(body), matched=len(body) - len(unmatched),
                after_event=after, elsewhere=len(unmatched) - after, onsets=len(onsets))  # fmt: skip


class Days:
    """The whole days of one part at one gain, in memory."""

    def __init__(self, part: str, gain: int, noise: float):
        root = store.data_root() / wholedays.VERSION / part
        self.days = []
        for path in sorted(root.glob("*/*.npz")):
            (seg,) = segments.read_file(path)
            self.days.append((seg, segments.requantise(seg, gain, noise), path))
        if not self.days:
            raise RuntimeError(f"no whole days under {root}")
        self.cache = store.data_root() / "cache" / f"wholedays-{part}-g{gain}-n{noise:g}"
        self.cache.mkdir(parents=True, exist_ok=True)

    def score(self, det) -> dict:
        tiny = isinstance(det, Constants)
        tool = detect.build(det) if tiny else None

        def one(item):
            seg, x, path = item
            if tiny:
                return detect.run(tool, [x])[0]
            mseed = self.cache / f"{seg.station}-{path.stem}.mseed"
            if not mseed.exists():
                tmp = mseed.with_name(mseed.name + ".partial")
                baselines.write_miniseed(tmp, seg.station, [x])
                tmp.replace(mseed)
            return baselines.run_file(det, seg.station, mseed, baselines.layout([len(x)]), [len(x)])[0]

        with ThreadPoolExecutor(8) as pool:
            found = list(pool.map(one, self.days))
        rows = [dict(station=seg.station, day=path.stem, **count(seg, tr)) for (seg, _, path), tr in zip(self.days, found)]
        hours = sum(r["hours"] for r in rows)
        total = {k: sum(r[k] for r in rows) for k in ("triggers", "matched", "after_event", "elsewhere", "onsets")}
        per_station: dict[str, dict] = {}
        for r in rows:
            s = per_station.setdefault(r["station"], dict(hours=0.0, elsewhere=0))
            s["hours"] += r["hours"]
            s["elsewhere"] += r["elsewhere"]
        return dict(hours=hours, **total, elsewhere_per_hour=total["elsewhere"] / hours,
                    unmatched_per_hour=(total["elsewhere"] + total["after_event"]) / hours,
                    per_station={k: v["elsewhere"] / v["hours"] for k, v in sorted(per_station.items())}, days=rows)  # fmt: skip


def threshold_of(kind: str, best: dict) -> float:
    return best["t_on"] if kind == "tinypicker" else best["threshold"]


def run(part: str, gain: int, noise: float, best: dict[str, dict]) -> dict:
    """Each detector at the threshold of its best-*.json."""
    days = Days(part, gain, noise)
    return {kind: days.score(verdict.with_threshold(kind, best[kind])[0](threshold_of(kind, best[kind]))) for kind in KINDS}


def equalise(gain: int, noise: float, best: dict[str, dict], rate: float) -> dict:
    """Search part only. Each detector's threshold is set to the most sensitive
    value whose rate of unmatched triggers elsewhere on the whole days is at or
    below `rate`; its recall on the search part's event segments is then
    computed. A second operating point beside the screened one: the structural
    settings are still those chosen at the screened operating point."""
    days = Days("search", gain, noise)
    ds = engine.Dataset("search", gain, noise)
    out = {}
    for kind in KINDS:
        make, (lo, hi), integer = verdict.with_threshold(kind, best[kind])
        thr, got, n = tune.lowest_passing(lambda v: days.score(make(v))["elsewhere_per_hour"], lo, hi, rate, integer=integer)
        det = make(thr)
        s = ds.tally(det, with_noise=False)[0].summary()
        out[kind] = dict(threshold=float(thr), elsewhere_per_hour=got, evaluations=n, screened_false_alarms_per_hour=ds.false_alarm_rate(det)[0],
                         recall=s["recall"], detected=s["detected"], expected=s["expected"], refined=s["refined"]["recall"],
                         in_coda=s["in_coda"]["recall"], pick_error=s["pick_error"], delay_median=s["delay_median"])  # fmt: skip
        print(f"{kind:13s} threshold {thr:g}: {got:.2f} unmatched per hour on whole days, {out[kind]['screened_false_alarms_per_hour']:.2f} FA/h on screened noise, "
              f"recall {s['recall']:.4f} (refined {s['refined']['recall']:.3f}, in coda {s['in_coda']['recall']:.3f})", flush=True)  # fmt: skip
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Unmatched triggers on whole unscreened days.")
    ap.add_argument("--part", required=True, choices=["search", "validation"])
    ap.add_argument("--gain", type=int, required=True, choices=segments.GAINS)
    ap.add_argument("--noise", type=float, default=segments.NOISE_WHITE)
    ap.add_argument("--tinypicker", type=Path, required=True)
    ap.add_argument("--stalta", type=Path, required=True)
    ap.add_argument("--filterpicker", type=Path, required=True)
    ap.add_argument("--tag", default="", help="suffix of the result file's name")
    ap.add_argument("--allow-validation", action="store_true")
    ap.add_argument("--equalise", type=float, default=None, metavar="RATE",
                    help="search part only: set every threshold to RATE unmatched triggers per hour on the whole days, then give recall")
    args = ap.parse_args(argv)
    assert not next(q for q in splits.PARTS if q.name == args.part).test
    if args.part == "validation" and not args.allow_validation:
        print("the validation part is read only with --allow-validation, after the verdict", file=sys.stderr)
        return 2
    best = {k: json.loads(getattr(args, k).read_text()) for k in ("tinypicker", "stalta", "filterpicker")}
    folder = store.data_root() / "results" / "unscreened"
    folder.mkdir(parents=True, exist_ok=True)
    if args.equalise is not None:
        if args.part != "search":
            print("--equalise sets thresholds: search part only", file=sys.stderr)
            return 2
        res = equalise(args.gain, args.noise, best, args.equalise)
        out = folder / f"equalised-{args.equalise:g}-search-g{args.gain}-n{args.noise:g}{args.tag}.json"
        out.write_text(json.dumps(dict(when=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), argv=sys.argv, commit=store.git_commit(),
                                       gain=args.gain, noise=args.noise, rate=args.equalise, after_event_s=AFTER_EVENT_S,
                                       inputs={k: str(getattr(args, k)) for k in best}, detectors=res), indent=1))  # fmt: skip
        print(f"written to {out}")
        return 0
    res = run(args.part, args.gain, args.noise, best)
    out = folder / f"{args.part}-g{args.gain}-n{args.noise:g}{args.tag}.json"
    rec = dict(when=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), argv=sys.argv, commit=store.git_commit(),
               part=args.part, gain=args.gain, noise=args.noise, after_event_s=AFTER_EVENT_S,
               inputs={k: str(getattr(args, k)) for k in best}, detectors=res)  # fmt: skip
    tmp = out.with_name(out.name + ".partial")
    tmp.write_text(json.dumps(rec, indent=1))
    tmp.replace(out)
    for kind, r in res.items():
        print(f"{kind:13s} {r['hours']:.0f} h: {r['triggers']} triggers, {r['matched']} matched to {r['onsets']} expected onsets, "
              f"{r['after_event']} within {AFTER_EVENT_S:g} s after one, {r['elsewhere']} elsewhere = {r['elsewhere_per_hour']:.2f} per hour; "
              f"per station {', '.join(f'{k} {v:.2f}' for k, v in r['per_station'].items())}")  # fmt: skip
    print(f"written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
