"""The whole trigger, one sample at a time, with its outputs and checksum.

Generator and checksum are defined in docs/04-bit-exactness.md, "Exact
definitions"; the order of the outputs in docs/02-decision.md.
"""

from dataclasses import dataclass

from .arith import I16_MAX, I16_MIN
from .constants import BANDS, Constants
from .decide import Decision
from .front import FrontEnd


@dataclass(frozen=True)
class Output:
    rat: tuple[int, ...]
    lev: tuple[int, ...]
    z: int
    state: int
    age: int
    ready: bool
    clipped: bool

    def values(self) -> list[int]:
        """The values in checksum order, flags last as one value."""
        return [*self.rat, *self.lev, self.z, self.state, self.age, int(self.ready) + 2 * int(self.clipped)]


class Picker:
    def __init__(self, c: Constants) -> None:
        self.front = FrontEnd(c)
        self.decision = Decision(c)

    def step(self, x: int) -> Output:
        f, d = self.front, self.decision
        f.step(x)
        lev = [f.level(j) for j in range(BANDS)]
        ready = f.ready()
        d.step(x, f.rat, lev, ready, f.phase == 3)
        return Output(tuple(f.rat), tuple(lev), d.z, d.state, d.age, ready, x in (I16_MIN, I16_MAX))


class Checksum:
    def __init__(self) -> None:
        self.s1 = 0
        self.s2 = 0

    def add(self, v: int) -> None:
        self.s1 = (self.s1 + (v & 0xFFFF)) & 0xFFFF
        rot = ((self.s2 << 1) | (self.s2 >> 15)) & 0xFFFF
        self.s2 = (rot + self.s1) & 0xFFFF

    def add_output(self, out: Output) -> None:
        for v in out.values():
            self.add(v)

    def value(self) -> int:
        return self.s2 * 65536 + self.s1


class Generator:
    """The 16-bit shift-and-xor sequence used for synthetic test input."""

    def __init__(self, seed: int = 1) -> None:
        if not 1 <= seed <= 0xFFFF:
            raise ValueError("seed must be 1..65535")
        self.g = seed

    def next(self, amplitude_shift: int = 0) -> int:
        g = self.g
        g ^= (g << 7) & 0xFFFF
        g ^= g >> 9
        g ^= (g << 8) & 0xFFFF
        self.g = g
        signed = g - 0x10000 if g & 0x8000 else g
        return signed >> amplitude_shift


def run(c: Constants, samples) -> tuple[list[Output], int]:
    """Run a whole sequence; return every output and the checksum."""
    p, cs, outs = Picker(c), Checksum(), []
    for x in samples:
        o = p.step(x)
        cs.add_output(o)
        outs.append(o)
    return outs, cs.value()
