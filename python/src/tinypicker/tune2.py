"""Tune the baselines at the second attempt's operating point, search part only.

    uv run python -m tinypicker.tune2 --gain 2 [--target 2]

docs/05-evaluation.md, "Second attempt": every detector has one threshold per
station, the lowest whose rate of unmatched triggers on that station's own
whole days is at or below the target. Here the structural settings of
ayzek's STA/LTA (band, STA, LTA) and of its FilterPicker (windows, second
threshold) are compared under that rule, by recall on the event segments
averaged over stations, as the trigger's constants were (tinypicker.compiled).
The baselines have no pick-error or delay condition: those limit the
trigger's search only.

Both run through the ayzek release binary (tinypicker.baselines) on the same
16-bit samples as the trigger.

- STA/LTA: the binary resets a trigger below `--stalta-off`, 1.5 in the first
  attempt. With short long-term windows a station's threshold can be wanted
  below 1.6, so the search goes down to 1.05 and the reset follows it: the
  lower of 1.5 and halfway between 1 and the threshold.
- The refusal of latched thresholds (docs/05) cannot be applied to the
  binary, which does not report how long it stays triggered. Every rate
  tried during a bisection is logged instead (`tried`), so a rate that does
  not fall as the threshold rises can be seen.

Every scored setting is appended to
`<root>/results/tuning2/search-g<gain>-rate<target>/baselines.jsonl` and read
back on a restart, so an interrupted run resumes where it stopped.
"""

from __future__ import annotations

import argparse
import datetime as dt
import itertools
import json
import sys
import time
from pathlib import Path

from . import baselines, compiled, prototype, segments, store, tune, unscreened
from .baselines import FilterPicker, StaLta
from .constants import Constants

STALTA_GRID = dict(band=((1.0, 10.0), (2.0, 10.0), (2.0, 15.0), (2.0, 20.0), (3.0, 10.0)), sta=(0.5, 1.0, 2.0, 3.0), lta=(5.0, 10.0, 30.0, 60.0))
STALTA_RANGE = (1.05, 80.0)
FP_RANGE = (1.5, 120.0)


def specs() -> list[dict]:
    out = [dict(kind="stalta", band=list(band), sta=sta, lta=lta) for band, sta, lta in itertools.product(*STALTA_GRID.values())]
    out += [dict(kind="filterpicker", windows=list(w), second=sec) for w, sec in itertools.product(tune.FP_WINDOWS, tune.FP_SECOND)]
    return out


def name_of(spec: dict) -> str:
    if spec["kind"] == "stalta":
        return f"stalta band {spec['band'][0]:g}-{spec['band'][1]:g} sta {spec['sta']:g} lta {spec['lta']:g}"
    return f"filterpicker windows {','.join(f'{v:g}' for v in spec['windows'])} threshold2 {spec['second']}"


def maker(spec: dict):
    """(threshold -> detector, the range the threshold is searched in)."""
    if spec["kind"] == "stalta":
        band, sta, lta = tuple(spec["band"]), spec["sta"], spec["lta"]
        return (lambda on: StaLta(band, sta, lta, float(on), min(1.5, (1.0 + float(on)) / 2.0))), STALTA_RANGE
    w, sec = spec["windows"], spec["second"]
    return (lambda t1: FilterPicker(*w, float(t1), float(t1) if sec == "tied" else float(sec))), FP_RANGE


class Baseline(compiled.PerStation):
    """One structural setting of an ayzek baseline; thresholds are tried on it."""

    integer = False

    def __init__(self, data: prototype.Data, spec: dict):
        super().__init__(data)
        self.spec = spec
        self.make, (self.lo, self.hi) = maker(spec)
        self.sd = {sd.station: sd for sd in data.ds.stations}

    def day_file(self, k: int) -> Path:
        station, _, x = self.data.days[k]
        path = self.data.day_cache / f"{station}-{self.data.day_stems[k]}.mseed"
        if not path.exists():
            tmp = path.with_name(path.name + ".partial")
            baselines.write_miniseed(tmp, station, [x])
            tmp.replace(path)
        return path

    def station_rate(self, station: str, threshold: float) -> float:
        det, rows = self.make(threshold), []
        for k in self.index["days"][station]:
            _, seg, x = self.data.days[k]
            rows.append(unscreened.count(seg, baselines.run_file(det, station, self.day_file(k), baselines.layout([len(x)]), [len(x)])[0]))
        return sum(r["elsewhere"] for r in rows) / sum(r["hours"] for r in rows)

    def station_events(self, station: str, threshold: float) -> list:
        sd = self.sd.get(station)
        if sd is None or not sd.event_samples:
            return []
        path, starts = self.data.ds._mseed_for(sd, "event")
        return baselines.run_file(self.make(threshold), station, path, starts, [len(x) for x in sd.event_samples])


def out_dir(gain: int, target: float) -> Path:
    d = store.data_root() / "results" / "tuning2" / f"search-g{gain}-rate{target:g}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def line(r: dict) -> str:
    return (f"thresholds {prototype.span(r['thresholds'])}, {r['unmatched_per_hour']:.2f} unmatched/h, station-average recall {r['macro']:.4f}, "
            f"pooled {r['pooled']:.4f}, in coda {r['in_coda']:.3f}, pick {r['pick_median']:+.2f} s abs {r['pick_abs']:.2f} s, delay {r['delay_median']:.2f} s")  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Tune the baselines with one threshold per station, search part only.")
    ap.add_argument("--gain", type=int, default=2, choices=segments.GAINS)
    ap.add_argument("--target", type=float, default=2.0, help="unmatched triggers per hour on each station's whole days")
    args = ap.parse_args(argv)
    sha = baselines.check_binary()
    data = prototype.Data(args.gain)
    folder = out_dir(args.gain, args.target)
    log = tune.Log(folder / "baselines.jsonl")
    todo = specs()
    print(f"search part, gain {args.gain}: {len(data.events)} event segments, {len(data.days)} whole days ({data.day_hours:.0f} h); "
          f"target {args.target:g} unmatched triggers per hour on each station; {len(todo)} settings, {len(log.rows)} already scored", flush=True)  # fmt: skip
    t0, fresh = time.time(), 0
    for k, spec in enumerate(todo):
        key = name_of(spec)
        row = log.get(key)
        if row is None:
            row = log.add(dict(key=key, spec=spec, **Baseline(data, spec).at_rate(args.target)))
            fresh += 1
        done = time.time() - t0
        left = (len(todo) - k - 1) * done / fresh if fresh else 0.0
        print(f"[{k + 1}/{len(todo)}] {key}: {line(row)}; elapsed {done / 60:.1f} min, about {left / 60:.0f} min left", flush=True)
    for kind in ("stalta", "filterpicker"):
        best = max((r for r in log.rows.values() if r["spec"]["kind"] == kind), key=lambda r: r["macro"])
        (folder / f"best-{kind}.json").write_text(json.dumps(best, indent=1))
        print(f"best {kind}: {best['key']}: {line(best)}; thresholds {best['thresholds']}", flush=True)
    with (folder / "provenance.jsonl").open("a") as f:
        f.write(json.dumps(dict(when=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), argv=sys.argv, commit=store.git_commit(),
                                gain=args.gain, target=args.target, whole_days=len(data.days), settings=len(todo), scored_now=fresh,
                                ayzek_sha256=sha, store_version=store.VERSION, arith_version=Constants().arith_version)) + "\n")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
