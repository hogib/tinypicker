"""Triggers that match no expected onset, on whole unscreened days.

docs/05-evaluation.md, "False alarms": the screened noise windows leave out the
impulsive noise that separates triggers, so the rate of unmatched triggers on
whole days (tinypicker.wholedays) is reported beside the screened rate, and
in the second attempt it sets every detector's threshold. This module counts;
the commands that used it for the first attempt are at tag v2-attempt1.

A trigger is matched when the one-to-one matching of tinypicker.score gives it
to an expected onset. The unmatched ones are split in two: those within
AFTER_EVENT_S after an expected onset (later phases and retriggers in the coda
of a catalogued event), and the rest, which are the false alarms of interest
(they still include earthquakes the catalogue or the visibility rule leaves
out). Rates are per hour of whole-day data.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from . import baselines, detect, score, segments, store, wholedays
from .constants import Constants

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
