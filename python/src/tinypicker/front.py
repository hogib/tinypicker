"""Front end: band filters, envelopes and log ratios.

The definition is docs/01-front-end.md, "Exact definition". This file follows
it step by step and checks every stored value against its declared range.
"""

from .arith import abs16_sat, fits, i16, log2q, sat8, sat16, shr
from .constants import Constants


class FrontEnd:
    def __init__(self, c: Constants) -> None:
        self.c = c
        self.nb = c.bands
        # (shift, three_quarters): a smoother's value is Y >> shift
        self.smoothers = [(1, False), (2, False), (3, False), (4, False)]
        if self.nb == 5:
            self.smoothers.insert(0, (2, True))
        self.Y = [0] * self.nb
        self.S = [0] * self.nb
        self.L = [0] * self.nb
        self.rat = [0] * self.nb
        self.n = 0
        self.r = 0

    def step(self, x: int, hold: bool) -> None:
        c = self.c
        i16(x, "sample")
        # 1. smoothers
        y = [0] * self.nb
        for k, (shift, three_quarters) in enumerate(self.smoothers):
            if three_quarters:
                v = shr(self.Y[k], 2) + x + (x << 1)
            else:
                v = self.Y[k] - shr(self.Y[k], shift) + x
            lim = 1 << (16 + shift)
            self.Y[k] = fits(v, -lim + 1, lim - 1, f"Y[{k}]")
            y[k] = shr(self.Y[k], shift)
        # 2. bands
        prev = x
        for j in range(self.nb):
            a = abs16_sat(sat16(prev - y[j]))
            prev = y[j]
            # 3. short envelope
            self.S[j] = fits(self.S[j] - shr(self.S[j], c.s) + a, 0, (1 << (15 + c.s)) - 1, f"S[{j}]")
            # 4. long envelope
            if not hold:
                v = self.L[j] - shr(self.L[j], c.l) + a
            elif c.hold_mode == "slow":
                v = self.L[j] - shr(self.L[j], c.l + 2) + shr(a, 2)
            else:
                v = self.L[j]
            self.L[j] = fits(v, 0, (1 << (15 + c.l)) - 1, f"L[{j}]")
        # 5. one ratio refreshed
        j = self.r
        self.r = 0 if j == self.nb - 1 else j + 1
        base = fits(log2q(self.L[j]) - 8 * c.l, -96, 119, f"base[{j}]")
        self.rat[j] = sat8(self.level(j) - max(base, c.floor))
        # 6. sample counter
        if self.n < (1 << c.l):
            self.n += 1

    def ready(self) -> bool:
        return self.n == (1 << self.c.l)

    def level(self, j: int) -> int:
        return fits(log2q(self.S[j]) - 8 * self.c.s, -56, 119, f"lev[{j}]")
