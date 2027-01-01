/* tinypicker: fixed-width arithmetic helpers.
 *
 * The same source is compiled for the desktop (int is 32 bits) and for the
 * MSP430 (int is 16 bits). Every operation that could depend on the width of
 * int goes through one of these, with explicit types. No bare int or long is
 * used anywhere in the processing code. See docs/04-bit-exactness.md.
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#ifndef TP_ARITH_H
#define TP_ARITH_H

#include <stdint.h>

/* Right shift of a negative value is left to the compiler by the C standard.
 * The arithmetic definition (docs/01) needs rounding toward minus infinity. */
_Static_assert((-1 >> 1) == -1, "right shift of a negative value must be arithmetic");
_Static_assert(((int32_t)-3 >> 1) == -2, "32-bit right shift must round toward minus infinity");

static inline int16_t tp_sat16(int32_t v) {
    if (v > (int32_t)INT16_MAX) return INT16_MAX;
    if (v < (int32_t)INT16_MIN) return INT16_MIN;
    return (int16_t)v;
}

static inline int8_t tp_sat8(int16_t v) {
    if (v > (int16_t)INT8_MAX) return INT8_MAX;
    if (v < (int16_t)INT8_MIN) return INT8_MIN;
    return (int8_t)v;
}

/* Absolute value of a 16-bit number; 32767 for -32768. */
static inline int16_t tp_abs16_sat(int16_t v) {
    if (v == INT16_MIN) return INT16_MAX;
    return (int16_t)(v < 0 ? -v : v);
}

/* Base-2 logarithm in 1/16 octave steps, for 0 <= v < 2^31: 16 * m plus the
 * four bits below the highest set bit, m being that bit's position. 0 for 0. */
uint16_t tp_log2q16(uint32_t v);

#endif
