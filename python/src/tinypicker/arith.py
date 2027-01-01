"""Checked integer helpers for the reference.

Python integers do not overflow, so the reference can state the width every
quantity is supposed to fit and stop when one does not. The C uses the same
operations on fixed-width types; a value that leaves its range here is an
overflow there. See docs/04-bit-exactness.md.
"""

I8_MIN, I8_MAX = -128, 127
I16_MIN, I16_MAX = -32768, 32767
I32_MIN, I32_MAX = -(2**31), 2**31 - 1


class RangeError(ArithmeticError):
    """A value left the range its storage type can hold."""


def fits(v: int, lo: int, hi: int, what: str) -> int:
    """Return v, or raise if it is outside lo..hi."""
    if not lo <= v <= hi:
        raise RangeError(f"{what} = {v} outside {lo}..{hi}")
    return v


def i16(v: int, what: str = "i16") -> int:
    return fits(v, I16_MIN, I16_MAX, what)


def i32(v: int, what: str = "i32") -> int:
    return fits(v, I32_MIN, I32_MAX, what)


def sat8(v: int) -> int:
    return max(I8_MIN, min(I8_MAX, v))


def sat16(v: int) -> int:
    return max(I16_MIN, min(I16_MAX, v))


def abs16_sat(v: int) -> int:
    """Absolute value of a 16-bit number; 32767 for -32768."""
    i16(v, "abs16_sat argument")
    return I16_MAX if v == I16_MIN else abs(v)


def shr(v: int, k: int) -> int:
    """Right shift rounding toward minus infinity, 0 <= k < 32."""
    if not 0 <= k < 32:
        raise RangeError(f"shift count {k} outside 0..31")
    return v >> k


def log2q(v: int) -> int:
    """Base-2 logarithm in 1/8 octave steps, for 0 <= v < 2**31.

    For v >= 1: 8 * m plus the three bits below the highest set bit, m being
    that bit's position; bits that v does not have count as zero. log2q(0) is 0.
    """
    fits(v, 0, I32_MAX, "log2q argument")
    if v == 0:
        return 0
    m = v.bit_length() - 1
    frac = (v >> (m - 3)) & 7 if m >= 3 else (v << (3 - m)) & 7
    return 8 * m + frac


def log2q16(v: int) -> int:
    """Base-2 logarithm in 1/16 octave steps, for 0 <= v < 2**31 (arithmetic
    version 3).

    For v >= 1: 16 * m plus the four bits below the highest set bit, m being
    that bit's position; bits that v does not have count as zero. log2q16(0) is 0.
    """
    fits(v, 0, I32_MAX, "log2q16 argument")
    if v == 0:
        return 0
    m = v.bit_length() - 1
    frac = (v >> (m - 4)) & 15 if m >= 4 else (v << (4 - m)) & 15
    return 16 * m + frac
