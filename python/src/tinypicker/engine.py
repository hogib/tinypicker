"""One part of the store at one gain, held in memory, for scoring many detector
settings quickly (tuning the baselines, searching the trigger's constants).

The scoring rules are those of tinypicker.score; this module only avoids
rereading and requantising the store for every setting, and runs the stations
in parallel. Event and noise segments are kept apart, so a false-alarm rate can
be had from the noise alone.
"""

from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import baselines, detect, score, segments, store
from .constants import Constants

WORKERS = 8


@dataclass(frozen=True)
class Meta:
    """A segment without its samples; what tinypicker.score needs of it."""

    station: str
    t0: float
    kind: int
    seconds: float
    onsets: tuple
    day: int  # UTC day number of the segment's start, for the bootstrap
    complete: bool = True


@dataclass
class StationData:
    station: str
    event_meta: list[Meta]
    event_samples: list[np.ndarray]
    noise_meta: list[Meta]
    noise_samples: list[np.ndarray]
    skipped_segments: int
    skipped_onsets: int


class Dataset:
    def __init__(self, part: str, gain: int, noise: float = segments.NOISE_WHITE, stations: list[str] | None = None):
        self.part, self.gain, self.noise = part, gain, noise
        self.stations: list[StationData] = []
        by_station: dict[str, StationData] = {}
        for path in segments.store_files(part, stations):
            for seg in segments.read_file(path):
                sd = by_station.setdefault(seg.station, StationData(seg.station, [], [], [], [], 0, 0))
                if not seg.complete:
                    sd.skipped_segments += 1
                    sd.skipped_onsets += len(seg.onsets)
                    continue
                meta = Meta(seg.station, seg.t0, seg.kind, seg.seconds, seg.onsets, int(seg.t0 // 86400))
                x = segments.requantise(seg, gain, noise)
                if seg.kind == store.NOISE:
                    sd.noise_meta.append(meta)
                    sd.noise_samples.append(x)
                else:
                    sd.event_meta.append(meta)
                    sd.event_samples.append(x)
        self.stations = [by_station[k] for k in sorted(by_station)]
        self.cache = store.data_root() / "cache" / f"{part}-g{gain}-n{noise:g}"
        self._mseed: dict[tuple[str, str], tuple[Path, list[float]]] = {}

    # --- sizes

    @property
    def noise_hours(self) -> float:
        return sum((m.seconds - store.LEAD_S) / 3600.0 for sd in self.stations for m in sd.noise_meta)

    @property
    def onsets(self) -> int:
        return sum(1 for sd in self.stations for m in sd.event_meta for o in m.onsets if score.eligible(m, o))

    # --- running a detector

    def _map(self, fn):
        with ThreadPoolExecutor(WORKERS) as pool:
            return list(pool.map(fn, self.stations))

    def _tiny(self, c: Constants, which: str):
        tool = detect.build(c)
        return self._map(lambda sd: detect.run(tool, getattr(sd, f"{which}_samples")) if getattr(sd, f"{which}_samples") else [])

    def _mseed_for(self, sd: StationData, which: str) -> tuple[Path, list[float]]:
        key = (sd.station, which)
        if key not in self._mseed:
            samples = getattr(sd, f"{which}_samples")
            path = self.cache / f"{sd.station}-{which}.mseed"
            starts = baselines.layout([len(x) for x in samples])
            if not path.exists():
                self.cache.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name(path.name + ".partial")
                baselines.write_miniseed(tmp, sd.station, samples)
                tmp.replace(path)
            self._mseed[key] = (path, starts)
        return self._mseed[key]

    def _baseline(self, d, which: str):
        def one(sd: StationData):
            samples = getattr(sd, f"{which}_samples")
            if not samples:
                return []
            path, starts = self._mseed_for(sd, which)
            return baselines.run_file(d, sd.station, path, starts, [len(x) for x in samples])

        return self._map(one)

    def triggers(self, detector, which: str):
        """Per station, per segment, the detector's triggers on the event or noise segments."""
        return self._tiny(detector, which) if isinstance(detector, Constants) else self._baseline(detector, which)

    def false_alarm_rate(self, detector) -> tuple[float, int]:
        """(false alarms per hour of screened noise, their count)."""
        n = 0
        for sd, trig in zip(self.stations, self.triggers(detector, "noise")):
            for m, t in zip(sd.noise_meta, trig):
                n += score.noise_false_alarms(m, t)[0]
        return n / self.noise_hours, n

    def tally(self, detector, with_noise: bool = True) -> tuple[score.Tally, list[dict]]:
        """The pooled tally, and one row per scored onset (station, day, event id,
        detected, ...) for paired comparisons between detectors."""
        t = score.Tally()
        rows = []
        for sd, trig in zip(self.stations, self.triggers(detector, "event")):
            t.skipped_segments += sd.skipped_segments
            t.skipped_onsets += sd.skipped_onsets
            for m, tr in zip(sd.event_meta, trig):
                before = len(t.matches)
                t.add(m, tr)
                for mt in t.matches[before:]:
                    rows.append(dict(station=sd.station, day=int(mt.onset.p_ref // 86400), event_id=mt.onset.event_id,
                                     mag=mt.onset.magnitude, dist=mt.onset.dist_km, refined=mt.onset.refined,
                                     in_coda=mt.onset.in_coda, detected=mt.trigger is not None,
                                     pick_error=mt.pick_error, delay=mt.delay))  # fmt: skip
        if with_noise:
            for sd, trig in zip(self.stations, self.triggers(detector, "noise")):
                for m, tr in zip(sd.noise_meta, trig):
                    t.add(m, tr)
        return t, rows


def detector_id(detector) -> str:
    if isinstance(detector, Constants):
        return f"tinypicker-{detector.sha256()[:12]}"
    import dataclasses
    import json

    text = json.dumps(dataclasses.asdict(detector), sort_keys=True)
    return f"{type(detector).__name__.lower()}-{hashlib.sha256(text.encode()).hexdigest()[:12]}"
