"""The constants of one tinypicker: front-end shifts and decision settings.

One file of these is the single source for the Python reference and for the
generated C header (docs/04-bit-exactness.md, "One source of constants").
"""

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

ARITH_VERSION = 2
WEIGHTS = (0, 1, -1, 2, -2, 4, -4)
HOLD_MODES = ("hold", "slow")


@dataclass(frozen=True)
class Constants:
    # front end (docs/01-front-end.md)
    bands: int = 4  # fixed; a fifth band does not fit in the chip's RAM
    s: int = 5  # short-envelope shift
    l: int = 11  # long-envelope shift
    hold_mode: str = "hold"  # long envelope during an event: "hold" or "slow"
    floor: int = 0  # lowest level the long envelope is taken to have, 1/8 octave
    # decision (docs/02-decision.md)
    clip: int = 32  # C, in 1/8 octave
    weights: tuple[int, ...] = (0, 0, 0, 0, 1, 1, 1)  # singles, then pairs
    t_on: int = 24
    t_off: int = 8
    hold: int = 30  # H, samples
    release: int = 200  # R, samples
    refractory: int = 500  # F, samples
    strong_window: int = 300  # W, samples
    strong_level: tuple[int | None, ...] = (None, None, None, None)  # A, per band
    arith_version: int = field(default=ARITH_VERSION)

    def __post_init__(self) -> None:
        def need(ok: bool, msg: str) -> None:
            if not ok:
                raise ValueError(msg)

        need(self.bands == 4, "bands must be 4")
        need(4 <= self.s <= 7, "s must be 4..7")
        need(8 <= self.l <= 12, "l must be 8..12")
        need(self.hold_mode in HOLD_MODES, f"hold_mode must be one of {HOLD_MODES}")
        need(-96 <= self.floor <= 119, "floor must be -96..119")
        need(0 <= self.clip <= 127, "clip must be 0..127")
        need(len(self.weights) == 2 * self.bands - 1, "weights: one per single band, then one per pair")
        need(all(w in WEIGHTS for w in self.weights), f"weights must be among {WEIGHTS}")
        need(self.t_off <= self.t_on, "t_off must not exceed t_on")
        need(1 <= self.hold <= 255, "hold must be 1..255 samples")
        need(1 <= self.release <= 65535, "release must be 1..65535 samples")
        need(0 <= self.refractory <= 65535, "refractory must be 0..65535 samples")
        need(0 <= self.strong_window <= 65535, "strong_window must be 0..65535 samples")
        need(len(self.strong_level) == self.bands, "strong_level: one entry per band")
        top = 127 - 8 * self.s
        need(all(a is None or -8 * self.s <= a <= top for a in self.strong_level), f"strong_level entries must be {-8 * self.s}..{top}, the range of a level for this s")
        need(self.arith_version == ARITH_VERSION, f"arith_version {self.arith_version} is not {ARITH_VERSION}")

    def to_json(self) -> str:
        """Canonical text: sorted keys, no spare whitespace, newline at the end."""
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
        d["weights"] = tuple(d["weights"])
        d["strong_level"] = tuple(d["strong_level"])
        return cls(**d)

    @classmethod
    def load(cls, path: Path) -> "Constants":
        return cls.from_json(path.read_text())
