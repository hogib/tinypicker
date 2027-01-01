"""Read the store and turn its segments into what the chip would see.

The store (tinypicker.store) holds low-passed samples in digitiser counts.
`requantise` applies the gain and the converter's noise and rounds to the
16-bit word (docs/05-evaluation.md, "Input: what the chip would see").
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import numpy as np

from . import splits, store

FS = store.FS
GAINS = (2, 4, 6)

# Converter noise in units of the 16-bit sample, rms. From the datasheet's
# typical SINAD of 85 dB (SLAS491I: oversampling 1024, gain 1, 500 mV test
# tone) a conversion carries about 19.9 uV rms of noise and distortion, 1.09 of
# its own counts (one count is 0.6 V / 32768). A sample is the sum of ten
# conversions shifted right by 3 (docs/03-firmware.md), so if the noise is
# white it is 1.09 * sqrt(10) / 8 = 0.43 of a sample's unit. If it does not
# average at all it is 1.09 * 10 / 8 = 1.36. The white figure is the default;
# the bench measurement with the input shorted (docs/07-analog.md, test 1)
# replaces both.
NOISE_WHITE = 0.43
NOISE_WORST = 1.36


@dataclass(frozen=True)
class Onset:
    event_id: str
    magnitude: float
    dist_km: float
    p_pred: float  # predicted P, POSIX seconds
    p_ref: float  # reference P: refined on the waveform, or the prediction
    refined: bool
    in_coda: bool


@dataclass(frozen=True)
class Segment:
    station: str
    t0: float  # POSIX seconds of sample 0
    kind: int  # store.EVENT or store.NOISE
    data: np.ndarray  # int32, digitiser counts after the low-pass
    missing: np.ndarray  # bool
    onsets: tuple[Onset, ...]
    source: str  # the store file it came from

    @property
    def seconds(self) -> float:
        return len(self.data) / FS

    @property
    def complete(self) -> bool:
        return not self.missing.any()


def store_files(part: str, stations: list[str] | None = None) -> list[Path]:
    root = store.data_root() / store.VERSION / part
    p = next(q for q in splits.PARTS if q.name == part)
    out = []
    for station in sorted(stations or p.stations):
        out += sorted((root / station).glob("*.npz"))
    return out


def read_file(path: Path) -> Iterator[Segment]:
    z = np.load(path)
    meta = json.loads(str(z["meta"]))
    off, ln, kind, t0 = z["seg_off"], z["seg_len"], z["seg_kind"], z["seg_t0"]
    data, missing = z["data"], z["missing"]
    by_segment: dict[int, list[Onset]] = {}
    for k in range(len(z["on_segment"])):
        by_segment.setdefault(int(z["on_segment"][k]), []).append(
            Onset(str(z["on_event_id"][k]), float(z["on_mag"][k]), float(z["on_dist"][k]), float(z["on_p_pred"][k]),
                  float(z["on_p_ref"][k]), bool(z["on_refined"][k]), bool(z["on_in_coda"][k]))  # fmt: skip
        )
    for i in range(len(off)):
        a, b = int(off[i]), int(off[i] + ln[i])
        yield Segment(meta["station"], float(t0[i]), int(kind[i]), data[a:b], missing[a:b],
                      tuple(sorted(by_segment.get(i, []), key=lambda o: o.p_ref)), path.name)  # fmt: skip


def segments(part: str, stations: list[str] | None = None) -> Iterator[Segment]:
    for path in store_files(part, stations):
        yield from read_file(path)


def requantise(seg: Segment, gain: int, noise: float = NOISE_WHITE) -> np.ndarray:
    """The segment as 16-bit samples at gain setting `gain` (counts divided by
    2**gain), with converter noise of `noise` rms added before rounding, clipped
    to the word. The noise is seeded by the segment and the gain, so a segment
    always gives the same samples."""
    if gain not in GAINS:
        raise ValueError(f"gain must be one of {GAINS}")
    seed = int.from_bytes(hashlib.sha256(f"{seg.station}:{seg.t0:.3f}:{gain}:{noise}".encode()).digest()[:8], "little")
    x = seg.data.astype(np.float64) / (1 << gain)
    if noise > 0:
        x = x + np.random.default_rng(seed).normal(0.0, noise, len(x))
    return np.clip(np.rint(x), -32768, 32767).astype(np.int16)
