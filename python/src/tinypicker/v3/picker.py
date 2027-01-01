"""The whole version 3 trigger, one sample at a time, with its outputs and
checksum. Generator and checksum are those of docs/04-bit-exactness.md."""

from dataclasses import dataclass

from ..arith import I16_MAX, I16_MIN
from ..picker import Checksum, Generator  # noqa: F401  (re-exported)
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


def run(c: Constants, samples) -> tuple[list[Output], int]:
    """Run a whole sequence; return every output and the checksum."""
    p, cs, outs = Picker(c), Checksum(), []
    for x in samples:
        o = p.step(x)
        cs.add_output(o)
        outs.append(o)
    return outs, cs.value()
