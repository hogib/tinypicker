"""Vertical-component samples from the TDVMS archive on the portable drive.

Copied from bandsnet/src/bandsnet/waveforms.py at commit 2e2a290; see
docs/VENDORED.md. Changes: the vertical component only; HH at 100 Hz only
(other rates are refused, not resampled); one archive root; no extraction
cache (a zip's miniSEED is read in memory); every read passes
tinypicker.splits.require_open.

- Files: `STA_YYYY-MM-DD.zip` holds one miniSEED file with all three
  components, whose own name gives the span (usually 21 days from that date,
  but some hold one day or nine).
- Records overlap and repeat in these files; traces are merged with obspy's
  method 1, and gaps become missing samples, never interpolated.
"""

from __future__ import annotations

import datetime as dt
import io
import os
import re
import zipfile
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import splits

FS = 100.0
ROOT = Path(os.environ.get("TINYPICKER_ARCHIVE", "/mnt/port/data/stations"))
ZIP = re.compile(r"^([A-Z0-9]+)_(\d{4}-\d{2}-\d{2})\.zip$")
SPAN = re.compile(r"([A-Z0-9]+)_([A-Z0-9]+)_(\d{8})_(\d{6})_(\d{8})_(\d{6})_[A-Z]{2}\.mseed")
UTC = dt.timezone.utc


class UnsupportedRate(ValueError):
    """The station's vertical channel is not HH at 100 Hz."""


def _zip_span(z: Path, station: str) -> tuple[float, float] | None:
    """The span in the name of the miniSEED inside a zip (from the zip's directory, no
    unpacking). Some TDVMS zips hold one day or nine, not the 21 their name suggests."""
    try:
        with zipfile.ZipFile(z) as zf:
            for n in zf.namelist():
                if (m := SPAN.search(n)) and m[2] == station:
                    a = dt.datetime.strptime(m[3] + m[4], "%d%m%Y%H%M%S").replace(tzinfo=UTC)
                    b = dt.datetime.strptime(m[5] + m[6], "%d%m%Y%H%M%S").replace(tzinfo=UTC)
                    return a.timestamp(), b.timestamp()
    except zipfile.BadZipFile:
        return None
    return None


@lru_cache(maxsize=None)
def index(station: str) -> list[tuple[float, float, Path]]:
    """[(t0, t1, zip path)] for a station, from file names and zip directories only.
    Refused for a closed station: even the spans of test data stay unread."""
    if (p := splits.part_for_station(station)) is None:
        raise splits.Closed(f"{station} is in no part of the split")
    if p.test and splits.freeze_level() < splits.REQUIRED_FREEZE:
        raise splits.Closed(f"{station} is a test station ({p.name}); it opens with tag freeze-{splits.REQUIRED_FREEZE}")
    out = []
    d = ROOT / station
    if d.is_dir():
        for f in d.iterdir():
            if m := ZIP.match(f.name):
                span = _zip_span(f, station)
                if span is None:  # no span in the inner name: the archive's usual 21 days
                    a = dt.datetime.fromisoformat(m[2]).replace(tzinfo=UTC).timestamp()
                    span = (a, a + 21 * 86400.0)
                out.append((*span, f))
    return sorted(out)


def zip_bytes(z: Path) -> bytes:
    """The miniSEED inside a zip, in memory."""
    with zipfile.ZipFile(z) as zf:
        (name,) = [n for n in zf.namelist() if n.endswith(".mseed")]
        return zf.read(name)


class Chunk:
    """[t0, t1) of one miniSEED file (its bytes), read and merged once, for the
    windows inside it. Every window passes the gate."""

    def __init__(self, station: str, source: bytes, t0: float, t1: float):
        from obspy import UTCDateTime
        from obspy import read as obspy_read

        splits.require_open(station, t0, t1)
        self.station = station
        st = obspy_read(io.BytesIO(source), format="MSEED", starttime=UTCDateTime(t0) - 1, endtime=UTCDateTime(t1) + 1)
        st = st.select(channel="HHZ")
        self.trace = None
        if len(st):
            rates = {tr.stats.sampling_rate for tr in st}
            if rates != {FS}:
                raise UnsupportedRate(f"{station}: HHZ sampling rates {sorted(rates)}, not {FS}")
            st.merge(method=1, fill_value=None, interpolation_samples=0)
            (self.trace,) = st

    def vertical(self, t0: float, t1: float) -> tuple[np.ndarray, np.ndarray] | None:
        """Samples in [t0, t1) on a 100 Hz grid starting at t0: (counts as float64 with 0
        where missing, missing as bool). None if the file holds nothing there."""
        from obspy import UTCDateTime

        splits.require_open(self.station, t0, t1)
        if self.trace is None:
            return None
        tr = self.trace.slice(UTCDateTime(t0) - 1, UTCDateTime(t1) + 1)
        if tr.stats.npts == 0:
            return None
        n = int(round((t1 - t0) * FS))
        x, missing = np.zeros(n), np.ones(n, bool)
        data = tr.data
        masked = np.ma.isMaskedArray(data)
        mask = np.ma.getmaskarray(data) if masked else np.zeros(len(data), bool)
        vals = np.ma.filled(data.astype(np.float64), 0.0) if masked else data.astype(np.float64)
        off = int(round((tr.stats.starttime.timestamp - t0) * FS))
        lo, hi = max(off, 0), min(off + len(vals), n)
        if hi > lo:
            x[lo:hi] = vals[lo - off : hi - off]
            missing[lo:hi] = mask[lo - off : hi - off]
        x[missing] = 0.0
        return (x, missing) if not missing.all() else None


def covering(station: str, t0: float, t1: float) -> Path | None:
    """The one file that holds all of [t0, t1), if there is one."""
    for a, b, p in index(station):
        if a <= t0 and t1 <= b:
            return p
    return None
