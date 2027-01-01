"""STA/LTA and FilterPicker baselines, run with the ayzek binary.

docs/05-evaluation.md, "Baselines": the ayzek v1.0.0 release binary is used as
a program, on the same 16-bit samples the trigger sees. Its per-station
detections are read from the `D` lines of its `--record` file; its network
stage is ignored.

What the binary needs, found by trying it (2027-01-01):

- all three components. It does not advance on a vertical alone. The
  horizontals are written as zeros; both baselines use the vertical only.
- a models folder (`--models`), even for detectors that use no model.
- segments are laid on an artificial time line, one after another with
  GAP_S between them. A gap restarts the binary's filters and averages, as a
  reset restarts the trigger.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .score import Trigger
from .segments import FS

AYZEK = Path(os.environ.get("TINYPICKER_AYZEK", "/home/oguzb/Projects/ayzek_and_friends/ayzek/ayzek_code/build-linux/app/ayzek"))
AYZEK_MODELS = Path(os.environ.get("TINYPICKER_AYZEK_MODELS", AYZEK.parents[2] / "models"))
AYZEK_SHA256 = "a40e7d23a1dfca7a4a2baf38b4b93c11056241d34d61aa046d703279a1da6899"  # v1.0.0 release
EPOCH = 1_600_000_000.0  # start of the artificial time line
GAP_S = 300.0
RETRIGGER_S = 5.0


@dataclass(frozen=True)
class StaLta:
    band: tuple[float, float] = (2.0, 20.0)
    sta: float = 1.0
    lta: float = 30.0
    on: float = 8.0
    off: float = 1.5

    def args(self) -> list[str]:
        return ["--detector", "stalta", "--stalta-band", f"{self.band[0]:g},{self.band[1]:g}", "--sta", f"{self.sta:g}",
                "--lta", f"{self.lta:g}", "--stalta-on", f"{self.on:g}", "--stalta-off", f"{self.off:g}"]  # fmt: skip


@dataclass(frozen=True)
class FilterPicker:
    filter_window: float = 3.0
    long_window: float = 5.0
    t_up: float = 0.2
    threshold1: float = 10.0
    threshold2: float = 10.0

    def args(self) -> list[str]:
        return ["--detector", "filterpicker", "--fp-windows", f"{self.filter_window:g},{self.long_window:g},{self.t_up:g}",
                "--fp-thresholds", f"{self.threshold1:g},{self.threshold2:g}"]  # fmt: skip


def check_binary() -> str:
    """The binary's SHA-256; raises if it is not the pinned v1.0.0 release."""
    sha = hashlib.sha256(AYZEK.read_bytes()).hexdigest()
    if sha != AYZEK_SHA256:
        raise RuntimeError(f"{AYZEK} is not the ayzek v1.0.0 release binary (sha256 {sha})")
    return sha


def layout(lengths: list[int]) -> list[float]:
    """Start time of each segment on the artificial time line."""
    starts, t = [], EPOCH
    for n in lengths:
        starts.append(t)
        t += n / FS + GAP_S
    return starts


def write_miniseed(path: Path, station: str, samples: list[np.ndarray]) -> list[float]:
    """Writes the segments as three-component miniSEED (zero horizontals) and
    returns their start times."""
    from obspy import Stream, Trace, UTCDateTime

    starts = layout([len(x) for x in samples])
    st = Stream()
    for t0, x in zip(starts, samples):
        for channel, data in (("HHZ", x.astype(np.int32)), ("HHN", np.zeros(len(x), np.int32)), ("HHE", np.zeros(len(x), np.int32))):
            tr = Trace(data)
            tr.stats.network, tr.stats.station, tr.stats.channel = "XX", station, channel
            tr.stats.sampling_rate, tr.stats.starttime = FS, UTCDateTime(t0)
            st += tr
    st.write(str(path), format="MSEED", encoding="STEIM2", reclen=512)
    return starts


def detections(record: Path) -> list[tuple[float, float, float]]:
    """(onset time, declaration time, detector value) of each `D` line."""
    out = []
    for line in record.read_text().splitlines():
        f = line.split("\t")
        if f[0] != "D":
            continue
        window_start, declared, value = float(f[2]), float(f[3]), float(f[4])
        onset = float(f[7]) if len(f) > 7 else window_start + 3.5
        out.append((onset, declared, value))
    return out


def run_file(detector: StaLta | FilterPicker, station: str, mseed: Path, starts: list[float], lengths: list[int]) -> list[list[Trigger]]:
    """Triggers of each segment from one ayzek baseline, on a miniSEED file
    written by `write_miniseed` (segment start times and lengths in samples)."""
    with tempfile.TemporaryDirectory() as tmp:
        record = Path(tmp) / "run.rec"
        # The station is not in ayzek's own list: give it coordinates of its own.
        stations = Path(tmp) / "stations.csv"
        stations.write_text(f"code,lat,lon\n{station},0,0\n")
        done = subprocess.run(
            [str(AYZEK), "--speed", "0", "--no-pick", "--no-magnitude", "--no-color", "--retrigger", f"{RETRIGGER_S:g}",
             "--models", str(AYZEK_MODELS), "--stations", str(stations), *detector.args(), "--record", str(record), str(mseed)],
            capture_output=True, text=True, timeout=3600,
        )  # fmt: skip
        if done.returncode != 0 or not record.exists():
            raise RuntimeError(f"ayzek failed ({done.returncode}): {(done.stderr or done.stdout)[-500:]}")
        if "processor behind" in done.stdout:
            raise RuntimeError(f"ayzek did not consume the data: {done.stdout[-300:]}")
        found = detections(record)
    ends = [t0 + n / FS for t0, n in zip(starts, lengths)]
    out: list[list[Trigger]] = [[] for _ in lengths]
    for onset, declared, _ in found:
        k = int(np.searchsorted(starts, declared, side="right")) - 1
        if 0 <= k < len(lengths) and declared <= ends[k] + 1.0:
            out[k].append(Trigger(onset=onset - starts[k], declared=declared - starts[k]))
    return out


def run(detector: StaLta | FilterPicker, station: str, samples: list[np.ndarray], workdir: Path | None = None) -> list[list[Trigger]]:
    """Triggers of each segment (16-bit samples) from one ayzek baseline."""
    with tempfile.TemporaryDirectory(dir=workdir) as tmp:
        mseed = Path(tmp) / f"{station}.mseed"
        starts = write_miniseed(mseed, station, samples)
        return run_file(detector, station, mseed, starts, [len(x) for x in samples])
