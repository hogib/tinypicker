"""Triggers that match no expected onset, on whole unscreened days.

    uv run python -m tinypicker.unscreened --part search --gain G --tinypicker BEST.json --stalta BEST.json --filterpicker BEST.json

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

from . import baselines, detect, score, segments, splits, store, verdict, wholedays

AFTER_EVENT_S = 120.0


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


def run(part: str, gain: int, noise: float, best: dict[str, dict]) -> dict:
    root = store.data_root() / wholedays.VERSION / part
    days = []
    for path in sorted(root.glob("*/*.npz")):
        (seg,) = segments.read_file(path)
        days.append((seg, segments.requantise(seg, gain, noise), path))
    if not days:
        raise RuntimeError(f"no whole days under {root}")
    cache = store.data_root() / "cache" / f"wholedays-{part}-g{gain}-n{noise:g}"
    cache.mkdir(parents=True, exist_ok=True)
    out = {}
    for kind in ("tinypicker", "stalta", "filterpicker"):
        make, _, _ = verdict.with_threshold(kind, best[kind])
        det = make(best[kind]["t_on"] if kind == "tinypicker" else best[kind]["threshold"])

        def one(item, det=det, kind=kind):
            seg, x, path = item
            if kind == "tinypicker":
                return detect.run(detect.build(det), [x])[0]
            mseed = cache / f"{seg.station}-{path.stem}.mseed"
            if not mseed.exists():
                tmp = mseed.with_name(mseed.name + ".partial")
                baselines.write_miniseed(tmp, seg.station, [x])
                tmp.replace(mseed)
            return baselines.run_file(det, seg.station, mseed, baselines.layout([len(x)]), [len(x)])[0]

        if kind == "tinypicker":
            detect.build(det)
        with ThreadPoolExecutor(8) as pool:
            found = list(pool.map(one, days))
        rows = [dict(station=seg.station, day=path.stem, **count(seg, tr)) for (seg, _, path), tr in zip(days, found)]
        hours = sum(r["hours"] for r in rows)
        total = {k: sum(r[k] for r in rows) for k in ("triggers", "matched", "after_event", "elsewhere", "onsets")}
        per_station = {}
        for r in rows:
            s = per_station.setdefault(r["station"], dict(hours=0.0, elsewhere=0))
            s["hours"] += r["hours"]
            s["elsewhere"] += r["elsewhere"]
        out[kind] = dict(hours=hours, **total, elsewhere_per_hour=total["elsewhere"] / hours,
                         unmatched_per_hour=(total["elsewhere"] + total["after_event"]) / hours,
                         per_station={k: v["elsewhere"] / v["hours"] for k, v in sorted(per_station.items())}, days=rows)  # fmt: skip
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
    args = ap.parse_args(argv)
    assert not next(q for q in splits.PARTS if q.name == args.part).test
    if args.part == "validation" and not args.allow_validation:
        print("the validation part is read only with --allow-validation, after the verdict", file=sys.stderr)
        return 2
    best = {k: json.loads(getattr(args, k).read_text()) for k in ("tinypicker", "stalta", "filterpicker")}
    res = run(args.part, args.gain, args.noise, best)
    folder = store.data_root() / "results" / "unscreened"
    folder.mkdir(parents=True, exist_ok=True)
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
