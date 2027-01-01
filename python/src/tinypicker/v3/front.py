"""Front end, version 3: a chain of six one-pole smoothers, two bands,
envelopes and log ratios.

The definition is docs/01-front-end.md, "Version 3", "Exact definition". This
file follows it step by step and checks every stored value against its range.
"""

from ..arith import fits, i16, log2q16, sat8, shr
from .constants import BANDS, FRAC, Constants

SHIFTS = (3, 3, 1, 1, 2, 2)  # smoothers 1..6
# Largest magnitude each smoother's input can take, in units: the sample is
# below 2^(15+FRAC), and each high-pass stage can double its input.
IN_BITS = (15 + FRAC, 16 + FRAC, 17 + FRAC, 17 + FRAC, 17 + FRAC, 18 + FRAC)


class FrontEnd:
    def __init__(self, c: Constants) -> None:
        self.c = c
        self.cap = (1 << (30 - c.l)) - 1  # largest rectified value the envelopes take, in units
        self.Y = [0] * 6
        self.S = [0] * BANDS
        self.L = [0] * BANDS
        self.rat = [0] * BANDS
        self.n = 0
        self.q = 0
        self.phase = 0  # q of the sample just taken

    def _smooth(self, i: int, v: int) -> int:
        k, lim = SHIFTS[i - 1], 1 << IN_BITS[i - 1]
        fits(v, -lim, lim, f"input of smoother {i}")
        self.Y[i - 1] = fits(self.Y[i - 1] - shr(self.Y[i - 1], k) + v, -(lim << k), lim << k, f"Y[{i}]")
        return shr(self.Y[i - 1], k)

    def step(self, x: int) -> None:
        c = self.c
        u = i16(x, "sample") << FRAC
        # 1. high-pass at 2.1 Hz, twice
        h = u - self._smooth(1, u)
        a = h - self._smooth(2, h)
        # 2. low-pass at 11 Hz, twice
        m = self._smooth(4, self._smooth(3, a))
        # 3. high-pass at 4.6 Hz, twice
        g = m - self._smooth(5, m)
        hi = g - self._smooth(6, g)
        # 4. the low band is what that high-pass removed
        lo = m - hi
        # 5, 6. rectified values and envelopes
        for j, b in enumerate((lo, hi)):
            r = min(abs(fits(b, -(1 << (20 + FRAC)), 1 << (20 + FRAC), f"band {j}")), self.cap)
            self.S[j] = fits(self.S[j] - shr(self.S[j], c.s) + r, 0, (1 << (30 - c.l + c.s)) - 1, f"S[{j}]")
            self.L[j] = fits(self.L[j] - shr(self.L[j], c.l) + r, 0, (1 << 30) - 1, f"L[{j}]")
        # 7. one ratio refreshed on phases 0 and 1
        if self.q < BANDS:
            j = self.q
            self.rat[j] = sat8(self.level(j) - max(self.base(j), c.floor))
        # 8. counter and phase
        if self.n < (1 << c.l):
            self.n += 1
        self.phase = self.q
        self.q = 0 if self.q == 3 else self.q + 1

    def ready(self) -> bool:
        return self.n == (1 << self.c.l)

    def level(self, j: int) -> int:
        """Level of the short envelope: 0 is one count."""
        top = 16 * (30 - self.c.l - FRAC) - 1
        return fits(log2q16(self.S[j]) - 16 * (self.c.s + FRAC), -16 * (self.c.s + FRAC), top, f"lev[{j}]")

    def base(self, j: int) -> int:
        top = 16 * (30 - self.c.l - FRAC) - 1
        return fits(log2q16(self.L[j]) - 16 * (self.c.l + FRAC), -16 * (self.c.l + FRAC), top, f"base[{j}]")
