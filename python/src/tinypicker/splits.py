"""The data split of docs/05-evaluation.md as code, and the gate on the test parts.

Every waveform read goes through `require_open`. It refuses:

- a station that is in no part of the split;
- the excluded fortnight (another project's unscored test data), always;
- a test station, in any period, until the repository carries a tag
  `freeze-<n>` with n >= 1 at HEAD or before it.

Search and validation data are open. `part_of` says which part an interval
belongs to, or None when it lies outside every part's period.
"""

from __future__ import annotations

import datetime as dt
import re
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

UTC = dt.timezone.utc


def _t(s: str) -> float:
    return dt.datetime.fromisoformat(s).replace(tzinfo=UTC).timestamp()


@dataclass(frozen=True)
class Part:
    name: str
    stations: frozenset[str]
    t0: float  # POSIX seconds, UTC; the part is [t0, t1)
    t1: float
    test: bool = False


SEARCH = Part("search", frozenset("BKES DURS PURS DEMI MANT BAND KAND SEMS".split()), _t("2024-05-01"), _t("2025-10-01"))
VALIDATION = Part("validation", frozenset("STEP CMH ELBA KIRK".split()), _t("2025-10-01"), _t("2026-02-01"))
TEST = Part("test", frozenset("AKHS VIZE KURT".split()), _t("2026-02-01"), _t("2026-08-20"), test=True)
TEST_VAN = Part("test_van", frozenset("DYDN GEVA TVAN VMUR".split()), _t("2026-01-04"), _t("2026-04-20"), test=True)
PARTS = (SEARCH, VALIDATION, TEST, TEST_VAN)

# 2025-04-16 .. 2025-04-30 inclusive, at every station: bandsnet's Marmara test
# week and the noise week before it, unscored when this split was made.
EXCLUDED = (_t("2025-04-16"), _t("2025-05-01"))

REQUIRED_FREEZE = 1

# Station coordinates (latitude, longitude), copied on 2027-01-01 from
# ayzek_code/models/stations.csv at commit ee304d9 (docs/VENDORED.md).
STATIONS: dict[str, tuple[float, float]] = {
    "AKHS": (38.8788, 27.8138), "BAND": (40.3553, 28.0992), "BKES": (39.733, 27.9293),
    "CMH": (40.0115, 27.9703), "DEMI": (39.0428, 28.7162), "DURS": (39.6011, 28.4742),
    "DYDN": (39.5436, 43.6889), "ELBA": (41.1469, 28.4307), "GEVA": (38.3122, 43.0586),
    "KAND": (41.0943, 30.1922), "KIRK": (41.7817, 27.0972), "KURT": (40.5905, 29.2092),
    "MANT": (38.4908, 28.5579), "PURS": (39.2313, 28.2036), "SEMS": (40.871, 29.7391),
    "STEP": (39.3767, 27.7183), "TVAN": (38.5235, 43.4044), "VIZE": (41.5785, 27.84),
    "VMUR": (38.9894, 43.5716),
}  # fmt: skip

assert all(s in STATIONS for p in PARTS for s in p.stations)
assert sum(len(p.stations) for p in PARTS) == len(frozenset().union(*(p.stations for p in PARTS))), "a station is in two parts"


class Closed(PermissionError):
    """A read that the split does not allow."""


@lru_cache(maxsize=1)
def freeze_level(repo: Path | None = None) -> int:
    """Highest n of a tag freeze-<n> reachable from HEAD; 0 if none."""
    repo = repo or Path(__file__).resolve().parents[3]
    out = subprocess.run(["git", "tag", "--merged", "HEAD"], cwd=repo, capture_output=True, text=True).stdout
    return max((int(m[1]) for m in re.finditer(r"^freeze-(\d+)$", out, re.M)), default=0)


def part_for_station(station: str) -> Part | None:
    return next((p for p in PARTS if station in p.stations), None)


def in_excluded(t0: float, t1: float) -> bool:
    return t0 < EXCLUDED[1] and EXCLUDED[0] < t1


def part_of(station: str, t0: float, t1: float) -> str | None:
    """The part [t0, t1) at `station` belongs to, or None: the station is in no
    part, the interval is not wholly inside its part's period, or it touches
    the excluded fortnight."""
    p = part_for_station(station)
    if p is None or in_excluded(t0, t1) or not (p.t0 <= t0 and t1 <= p.t1):
        return None
    return p.name


def _when(t0: float, t1: float) -> str:
    f = "%Y-%m-%d %H:%M"
    return f"{dt.datetime.fromtimestamp(t0, UTC):{f}} .. {dt.datetime.fromtimestamp(t1, UTC):{f}}"


def require_open(station: str, t0: float, t1: float, level: int | None = None) -> None:
    """Raises Closed if reading [t0, t1) at `station` is not allowed."""
    p = part_for_station(station)
    if p is None:
        raise Closed(f"{station} is in no part of the split")
    if in_excluded(t0, t1):
        raise Closed(f"{station} {_when(t0, t1)} touches the excluded fortnight 2025-04-16 .. 2025-04-30")
    if p.test and (freeze_level() if level is None else level) < REQUIRED_FREEZE:
        raise Closed(f"{station} is a test station ({p.name}); it opens with tag freeze-{REQUIRED_FREEZE}")
