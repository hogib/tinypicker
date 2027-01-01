"""The catalogue, the visibility rule and predicted arrivals.

Copied from bandsnet/src/bandsnet/catalog.py at commit 2e2a290 (which adapted
onset/src/onset/catalog.py, commit 5a31ce8); see docs/VENDORED.md. Changes:
the catalogue path can be set with TINYPICKER_CATALOG, station coordinates come
from tinypicker.splits, and `aftermath_of` is left out.
"""

from __future__ import annotations

import csv
import datetime as dt
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np

CATALOG = Path(os.environ.get("TINYPICKER_CATALOG", "/mnt/port/catalogs/turkey_emsc_m1_19980101_20261228.csv"))

P_PHASES = ("p", "P", "Pn", "Pg")
S_PHASES = ("s", "S", "Sn", "Sg")
# (max distance km, min magnitude): an event is visible at a station if any rule
# admits it. The values of docs/05-evaluation.md, "Expected onsets".
VISIBILITY = ((50.0, 0.0), (150.0, 2.0), (400.0, 3.0), (1500.0, 4.5))
MAX_TRAVEL_S = 200.0
CODA_MAX_S = 3600.0


def coda_seconds(magnitude: float, cap: float = CODA_MAX_S) -> float:
    """Signal duration after P from Md = 2 log10(tau) - 0.87: ~25 s at M2, 85 s at M3,
    270 s at M4, 860 s at M5, capped."""
    return float(min(cap, 10.0 ** ((magnitude + 0.87) / 2.0)))


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(np.asarray(lon2) - lon1)
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * 6371.0 * np.arcsin(np.sqrt(a))


class TravelTimes:
    """iasp91 first P and S on a 1 km (distance, depth) grid, cached."""

    def __init__(self, grid_km: float = 1.0):
        from obspy.taup import TauPyModel

        self.model = TauPyModel("iasp91")
        self.grid = grid_km
        self.cache: dict = {}

    def first(self, dist_km: float, depth_km: float, phases=P_PHASES) -> float | None:
        key = (round(dist_km / self.grid), round(max(depth_km, 0.0) / self.grid), phases)
        if key not in self.cache:
            arr = self.model.get_travel_times(
                source_depth_in_km=key[1] * self.grid,
                distance_in_degree=key[0] * self.grid / 111.195,
                phase_list=list(phases),
            )
            self.cache[key] = arr[0].time if arr else None
        return self.cache[key]

    def ps(self, dist_km: float, depth_km: float) -> tuple[float | None, float | None]:
        return self.first(dist_km, depth_km, P_PHASES), self.first(dist_km, depth_km, S_PHASES)


@dataclass(frozen=True)
class Arrival:
    event_id: str
    origin: float
    magnitude: float
    dist_km: float
    depth_km: float
    p: float  # predicted P, POSIX seconds
    s: float | None  # predicted S

    @property
    def coda_end(self) -> float:
        return self.p + coda_seconds(self.magnitude)


class Catalog:
    def __init__(self, path: Path = CATALOG):
        rows = []
        with Path(path).open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                t = dt.datetime.fromisoformat(r["time"].rstrip("Z")).replace(tzinfo=dt.timezone.utc)
                rows.append((t.timestamp(), float(r["latitude"]), float(r["longitude"]),
                             float(r["depth_km"]), float(r["magnitude"]), r["event_id"]))  # fmt: skip
        rows.sort()
        self.t = np.array([r[0] for r in rows])
        self.lat = np.array([r[1] for r in rows])
        self.lon = np.array([r[2] for r in rows])
        self.depth = np.array([r[3] for r in rows])
        self.mag = np.array([r[4] for r in rows])
        self.ids = np.array([r[5] for r in rows])
        self.max_mag = float(self.mag.max()) if len(rows) else 0.0

    def _visible(self, lat, lon, a, b):
        idx = np.arange(a, b)
        d = haversine_km(lat, lon, self.lat[idx], self.lon[idx])
        seen = np.zeros(len(idx), bool)
        for dmax, mmin in VISIBILITY:
            seen |= (d <= dmax) & (self.mag[idx] >= mmin)
        return idx[seen], d[seen]

    def ringing(self, lat: float, lon: float, t0: float, t1: float, taup: TravelTimes,
                coda: bool = True) -> list[Arrival]:  # fmt: skip
        """Visible events whose signal overlaps [t0, t1] at (lat, lon): P by t1 and, with
        `coda`, coda not ended by t0 (without it, P inside the window). Earliest first."""
        look = MAX_TRAVEL_S + (coda_seconds(self.max_mag) if coda else 0.0)
        a, b = np.searchsorted(self.t, [t0 - look, t1])
        out = []
        for i, dist in zip(*self._visible(lat, lon, a, b)):
            tp, ts = taup.ps(float(dist), float(self.depth[i]))
            if tp is None:
                continue
            arr = Arrival(str(self.ids[i]), float(self.t[i]), float(self.mag[i]), float(dist),
                          float(self.depth[i]), float(self.t[i] + tp),
                          None if ts is None else float(self.t[i] + ts))  # fmt: skip
            end = arr.coda_end if coda else arr.p
            if arr.p <= t1 and end >= t0:
                out.append(arr)
        return sorted(out, key=lambda e: e.p)

    def arrivals(self, lat, lon, t0, t1, taup) -> list[Arrival]:
        """Visible P arrivals inside [t0, t1]: the expected onsets."""
        return [a for a in self.ringing(lat, lon, t0, t1, taup, coda=False) if a.p >= t0]

    def any_event(self, lat: float, lon: float, t0: float, t1: float, taup: TravelTimes,
                  radius_km: float = 300.0) -> list[tuple[str, float, float, float]]:  # fmt: skip
        """Catalogued events of any magnitude within `radius_km` whose signal at the
        station overlaps [t0, t1]: [(event_id, magnitude, distance_km, P time)]. The
        catalogue half of the noise screen (bandsnet/src/bandsnet/screen.py, `catalogued`)."""
        a = np.searchsorted(self.t, t0 - CODA_MAX_S - MAX_TRAVEL_S)
        b = np.searchsorted(self.t, t1, side="right")
        out = []
        for i in range(a, b):
            d = float(haversine_km(lat, lon, self.lat[i], self.lon[i]))
            if d > radius_km:
                continue
            tp = taup.first(d, float(self.depth[i]))
            if tp is None:
                continue
            p = float(self.t[i]) + tp
            if p <= t1 and p + coda_seconds(float(self.mag[i])) >= t0:
                out.append((str(self.ids[i]), float(self.mag[i]), round(d, 1), p))
        return out
