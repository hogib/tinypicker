"""Decision, version 3: score, states and the strong gate, once per frame.

The definition is docs/02-decision.md, "Version 3", "Exact definition".
"""

from ..arith import I16_MAX, I16_MIN, i16
from .constants import AGE_IDLE_MAX, AGE_MAX, SINCE_MAX, Constants

IDLE, EVENT, STRONG = 0, 1, 2


class Decision:
    def __init__(self, c: Constants) -> None:
        self.c = c
        self.state = IDLE
        self.run = 0
        self.quiet = 0
        self.since = c.refractory
        self.age = 0
        self.z = 0

    def score(self, rat: list[int]) -> int:
        c = self.c
        lo, hi = (max(0, min(c.clip, r)) for r in rat)
        return i16(c.w_lo * lo + c.w_hi * hi + c.w_pair * min(lo, hi), "z")

    def step(self, x: int, rat: list[int], lev: list[int], ready: bool, frame: bool) -> None:
        c = self.c
        # 1. clipping, on every sample
        if x in (I16_MIN, I16_MAX):
            if self.state == IDLE:
                self.age = 0
                self.since = 0
            self.state = STRONG
            self.quiet = 0
        clipped = x in (I16_MIN, I16_MAX)
        # 2. the rest runs on frames only
        if not frame:
            return
        # 3. score
        self.z = self.score(rat)
        # 4. counters
        if self.since < SINCE_MAX:
            self.since += 1
        if self.age < (AGE_IDLE_MAX if self.state == IDLE else AGE_MAX):
            self.age += 1
        if clipped:  # a clipped frame ends here: it is not released by its own score
            return
        # 5. idle: date the onset, trigger
        if self.state == IDLE:
            if self.z < c.t_on - c.pre:
                self.age = 0
            if ready and self.since >= c.refractory:
                self.run = self.run + 1 if self.z >= c.t_on else 0
                if self.run >= c.hold:
                    self.state = EVENT
                    self.since = 0
                    self.quiet = 0
            else:
                self.run = 0
            return
        # 6. event or strong: release
        self.quiet = self.quiet + 1 if self.z < c.t_on - c.delta else 0
        if self.quiet >= c.release:
            self.state = IDLE
            self.run = 0
            return
        # 7. strong gate
        if self.state == EVENT and self.since <= c.strong_window:
            if any(a is not None and v >= a for a, v in zip(c.strong_level, lev)):
                self.state = STRONG
