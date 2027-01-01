/* tinypicker front end. Follows docs/01-front-end.md, "Exact definition",
 * step by step, as python/src/tinypicker/front.py does.
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include "tp_front.h"

#include "tp_arith.h"
#include "tp_constants.h" /* generated: TP_NB, TP_FRAC, TP_S, TP_L, TP_FLOOR */

_Static_assert(TP_NB == 2, "two bands");
_Static_assert(TP_FRAC == 6, "six fraction bits: the ranges in docs/01 assume it");
_Static_assert(TP_S >= 4 && TP_S <= 8, "short-envelope shift");
_Static_assert(TP_L >= 8 && TP_L <= 12, "long-envelope shift");

#define TP_READY_AT ((uint16_t)1 << TP_L)
#define TP_CAP      ((int32_t)(((uint32_t)1 << (30 - TP_L)) - 1)) /* largest rectified value, in units */

static int32_t  Y[6];      /* smoothers, value times 2^shift */
static int32_t  S[TP_NB];  /* short envelopes, value times 2^TP_S */
static int32_t  L[TP_NB];  /* long envelopes, value times 2^TP_L */
static int8_t   rat[TP_NB];
static uint16_t n; /* samples seen, stops at TP_READY_AT */
static uint8_t  q; /* phase of the next sample */

uint16_t tp_log2q16(uint32_t v) {
    uint8_t m = 31;
    if (v == 0) return 0;
    while ((v & (uint32_t)0x80000000) == 0) { /* bring the highest set bit to bit 31 */
        v <<= 1;
        m--;
    }
    return (uint16_t)((uint16_t)((uint16_t)m << 4) + (uint16_t)((v >> 27) & 15));
}

void tp_front_init(void) {
    uint8_t j;
    for (j = 0; j < 6; j++) Y[j] = 0;
    for (j = 0; j < TP_NB; j++) {
        S[j] = 0;
        L[j] = 0;
        rat[j] = 0;
    }
    n = 0;
    q = 0;
}

int16_t tp_front_level(uint8_t band) {
    return (int16_t)((int16_t)tp_log2q16((uint32_t)S[band]) - (int16_t)(16 * (TP_S + TP_FRAC)));
}

int8_t tp_front_ratio(uint8_t band) { return rat[band]; }

uint8_t tp_front_ready(void) { return (uint8_t)(n == TP_READY_AT); }

uint8_t tp_front_phase(void) { return (uint8_t)((uint8_t)(q + 3) & 3); }

/* One smoother: Y holds its value times 2^k. Kept out of line for size. */
static __attribute__((noinline)) int32_t smooth(uint8_t i, uint8_t k, int32_t v) {
    Y[i] = Y[i] - (Y[i] >> k) + v;
    return Y[i] >> k;
}

/* Steps 5 and 6 for band j. */
static __attribute__((noinline)) void envelopes(uint8_t j, int32_t b) {
    if (b < 0) b = -b;
    if (b > TP_CAP) b = TP_CAP;
    S[j] = S[j] - (S[j] >> TP_S) + b;
    L[j] = L[j] - (L[j] >> TP_L) + b;
}

void tp_front_step(int16_t x) {
    /* x << TP_FRAC, written on the unsigned value: a left shift of a negative
     * number is undefined in C. |u| < 2^21. */
    int32_t u = (int32_t)((uint32_t)(int32_t)x << TP_FRAC);
    int32_t m, hi;

    /* 1. high-pass at 2.1 Hz, twice */
    u -= smooth(0, 3, u);
    u -= smooth(1, 3, u);
    /* 2. low-pass at 11 Hz, twice */
    m = smooth(3, 1, smooth(2, 1, u));
    /* 3. high-pass at 4.6 Hz, twice */
    hi = m - smooth(4, 2, m);
    hi -= smooth(5, 2, hi);
    /* 4 to 6. the low band is what that high-pass removed; envelopes */
    envelopes(0, m - hi);
    envelopes(1, hi);

    /* 7. one ratio refreshed on phases 0 and 1 */
    if (q < TP_NB) {
        int16_t base = (int16_t)((int16_t)tp_log2q16((uint32_t)L[q]) - (int16_t)(16 * (TP_L + TP_FRAC)));
        if (base < (int16_t)TP_FLOOR) base = (int16_t)TP_FLOOR;
        rat[q] = tp_sat8((int16_t)(tp_front_level(q) - base));
    }

    /* 8. sample counter and phase */
    if (n < TP_READY_AT) n++;
    q = (uint8_t)((uint8_t)(q + 1) & 3);
}
