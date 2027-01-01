"""The constants of one tinypicker: front-end shifts and decision settings.

One file of these is the single source for the Python reference and for the
generated C header (docs/04-bit-exactness.md, "One source of constants").
Arithmetic version 3; version 2 is at the tag v2-attempt1.
"""

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

ARITH_VERSION = 3
BANDS = 2  # 0: lo, 2.1-4.6 Hz; 1: hi, 4.6-11 Hz
FRAME = 4  # samples per decision
FRAC = 6  # fraction bits carried through the filters: one unit is 1/64 of a count
BAND_WEIGHTS = (0, 1, 2)
PAIR_WEIGHTS = (0, 1, 2, 4)
AGE_IDLE_MAX = 125  # frames: the onset is dated at most 5 s before the trigger
AGE_MAX = 511
SINCE_MAX = 255


@dataclass(frozen=True)
class Constants:
    # front end (docs/01-front-end.md, "Exact definition")
    s: int = 7  # short-envelope shift
    l: int = 10  # long-envelope shift
    floor: int = -64  # lowest level the long envelope is taken to have, 1/16 octave
    # decision (docs/02-decision.md, "Exact definition"); counts are in frames
    clip: int = 48  # C, 1/16 octave
    w_lo: int = 1
    w_hi: int = 1
    w_pair: int = 0
    t_on: int = 40  # per site: one byte in information memory
    pre: int = 16  # P: the onset is dated where z last rose through t_on - P
    delta: int = 0  # D: release below t_on - D
    hold: int = 5  # H
    release: int = 1  # R
    refractory: int = 125  # F
    strong_window: int = 75  # W
    strong_level: tuple[int | None, ...] = (None, None)  # A, per band
    arith_version: int = field(default=ARITH_VERSION)

    def __post_init__(self) -> None:
        def need(ok: bool, msg: str) -> None:
            if not ok:
                raise ValueError(msg)

        need(4 <= self.s <= 8, "s must be 4..8")
        need(8 <= self.l <= 12, "l must be 8..12")
        need(-16 * (self.l + FRAC) <= self.floor <= 127, f"floor must be {-16 * (self.l + FRAC)}..127")
        need(0 <= self.clip <= 127, "clip must be 0..127")
        need(self.w_lo in BAND_WEIGHTS and self.w_hi in BAND_WEIGHTS, f"band weights must be among {BAND_WEIGHTS}")
        need(self.w_pair in PAIR_WEIGHTS, f"w_pair must be among {PAIR_WEIGHTS}")
        need(1 <= self.t_on <= 255, "t_on must be 1..255 (one byte)")
        need(0 <= self.pre <= 255, "pre must be 0..255")
        need(self.delta >= 0 and self.t_on - self.delta >= 1, "t_on - delta must be at least 1, or the trigger never releases")
        need(1 <= self.hold <= 255, "hold must be 1..255 frames")
        need(1 <= self.release <= 255, "release must be 1..255 frames")
        need(0 <= self.refractory <= SINCE_MAX, f"refractory must be 0..{SINCE_MAX} frames")
        need(0 <= self.strong_window <= SINCE_MAX - 1, f"strong_window must be 0..{SINCE_MAX - 1} frames")
        need(len(self.strong_level) == BANDS, "strong_level: one entry per band")
        lo, hi = -16 * (self.s + FRAC), 16 * (30 - self.l - FRAC) - 1
        need(all(a is None or lo <= a <= hi for a in self.strong_level), f"strong_level entries must be {lo}..{hi}, the range of a level for this s")
        need(self.arith_version == ARITH_VERSION, f"arith_version {self.arith_version} is not {ARITH_VERSION}")

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":")) + "\n"

    def sha256(self) -> str:
        return hashlib.sha256(self.to_json().encode()).hexdigest()

    def save(self, path: Path) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(self.to_json())
        tmp.replace(path)

    @classmethod
    def from_json(cls, text: str) -> "Constants":
        d = json.loads(text)
        d["strong_level"] = tuple(d["strong_level"])
        return cls(**d)

    @classmethod
    def load(cls, path: Path) -> "Constants":
        return cls.from_json(path.read_text())
