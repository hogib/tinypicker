"""Decision: score, states and the strong gate.

The definition is docs/02-decision.md, "Exact definition".
"""

from .arith import I16_MAX, I16_MIN, i16
from .constants import Constants

IDLE, EVENT, STRONG = 0, 1, 2
AGE_MAX = 511
SINCE_MAX = 65535


class Decision:
    def __init__(self, c: Constants) -> None:
        self.c = c
        self.state = IDLE
        self.run = 0
        self.quiet = 0
        self.since = min(c.refractory, SINCE_MAX)
        self.age = 0
        self.z = 0

    def score(self, rat: list[int]) -> int:
        c = self.c
        clipped = [max(0, min(c.clip, r)) for r in rat]
        pairs = [min(a, b) for a, b in zip(clipped, clipped[1:])]
        return i16(sum(w * t for w, t in zip(c.weights, clipped + pairs)), "z")

    def step(self, x: int, rat: list[int], lev: list[int], ready: bool) -> None:
        c = self.c
        # 1. score
        self.z = self.score(rat)
        # 2. counters
        if self.since < SINCE_MAX:
            self.since += 1
        if (self.run > 0 or self.state != IDLE) and self.age < AGE_MAX:
            self.age += 1
        # 3. clipping
        if x in (I16_MIN, I16_MAX):
            if self.state == IDLE:
                self.age = 0
                self.since = 0
            self.state = STRONG
            self.quiet = 0
            return
        # 4. idle: trigger
        if self.state == IDLE:
            if ready and self.since >= c.refractory:
                if self.z >= c.t_on:
                    self.run += 1
                    if self.run == 1:
                        self.age = 0
                else:
                    self.run = 0
                if self.run >= c.hold:
                    self.state = EVENT
                    self.since = 0
                    self.quiet = 0
            else:
                self.run = 0
            return
        # 5. event or strong: release, strong gate
        if self.z < c.t_off:
            self.quiet += 1
        else:
            self.quiet = 0
        if self.quiet >= c.release:
            self.state = IDLE
            self.run = 0
            return
        if self.state == EVENT and self.since <= c.strong_window:
            if any(a is not None and v >= a for a, v in zip(c.strong_level, lev)):
                self.state = STRONG

    def hold(self) -> bool:
        return self.state != IDLE
