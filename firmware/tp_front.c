/* tinypicker front end. Follows docs/01-front-end.md, "Exact definition",
 * step by step, as python/src/tinypicker/front.py does.
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include "tp_front.h"

#include "tp_arith.h"
#include "tp_constants.h" /* generated: TP_NB, TP_S, TP_L, TP_HOLD_SLOW, TP_FLOOR */

_Static_assert(TP_NB == 4 || TP_NB == 5, "4 or 5 bands");
_Static_assert(TP_S >= 4 && TP_S <= 7, "short-envelope shift");
_Static_assert(TP_L >= 8 && TP_L <= 12, "long-envelope shift");

#define TP_READY_AT ((uint16_t)1 << TP_L)

static int32_t  Y[TP_NB]; /* smoothers, value times 2^shift */
static int32_t  S[TP_NB]; /* short envelopes, value times 2^TP_S */
static int32_t  L[TP_NB]; /* long envelopes, value times 2^TP_L */
static int8_t   rat[TP_NB];
static uint16_t n; /* samples seen, stops at TP_READY_AT */
static uint8_t  r; /* band whose ratio is refreshed next */

uint8_t tp_log2q(uint32_t v) {
    uint8_t m = 31;
    if (v == 0) return 0;
    while ((v & (uint32_t)0x80000000) == 0) { /* bring the highest set bit to bit 31 */
        v <<= 1;
        m--;
    }
    return (uint8_t)((uint8_t)(m << 3) + (uint8_t)((v >> 28) & 7));
}

void tp_front_init(void) {
    uint8_t j;
    for (j = 0; j < TP_NB; j++) {
        Y[j] = 0;
        S[j] = 0;
        L[j] = 0;
        rat[j] = 0;
    }
    n = 0;
    r = 0;
}

int8_t tp_front_level(uint8_t band) {
    return (int8_t)((int16_t)tp_log2q((uint32_t)S[band]) - (int16_t)(8 * TP_S));
}

int8_t tp_front_ratio(uint8_t band) { return rat[band]; }

uint8_t tp_front_ready(void) { return (uint8_t)(n == TP_READY_AT); }

void tp_front_step(int16_t x, uint8_t hold) {
    int16_t prev = x;
    uint8_t j;

    for (j = 0; j < TP_NB; j++) {
        int16_t y, a;
        /* 1. smoother j */
#if TP_NB == 5
        if (j == 0) {
            /* 3x by addition: a left shift of a negative value is undefined in C */
            Y[0] = (Y[0] >> 2) + (int32_t)x + (int32_t)x + (int32_t)x;
            y = (int16_t)(Y[0] >> 2);
        } else {
            Y[j] = Y[j] - (Y[j] >> j) + (int32_t)x;
            y = (int16_t)(Y[j] >> j);
        }
#else
        Y[j] = Y[j] - (Y[j] >> (j + 1)) + (int32_t)x;
        y = (int16_t)(Y[j] >> (j + 1));
#endif
        /* 2. band j */
        a = tp_abs16_sat(tp_sat16((int32_t)prev - (int32_t)y));
        prev = y;
        /* 3. short envelope */
        S[j] = S[j] - (S[j] >> TP_S) + (int32_t)a;
        /* 4. long envelope */
        if (!hold) {
            L[j] = L[j] - (L[j] >> TP_L) + (int32_t)a;
        }
#if TP_HOLD_SLOW
        else {
            L[j] = L[j] - (L[j] >> (TP_L + 2)) + (int32_t)(a >> 2);
        }
#endif
    }

    /* 5. one ratio refreshed */
    j = r;
    r = (uint8_t)(j == TP_NB - 1 ? 0 : j + 1);
    {
        int16_t base = (int16_t)((int16_t)tp_log2q((uint32_t)L[j]) - (int16_t)(8 * TP_L));
        if (base < (int16_t)TP_FLOOR) base = (int16_t)TP_FLOOR;
        rat[j] = tp_sat8((int16_t)((int16_t)tp_front_level(j) - base));
    }

    /* 6. sample counter */
    if (n < TP_READY_AT) n++;
}
