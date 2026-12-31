/* tinypicker decision. Follows docs/02-decision.md, "Exact definition", step
 * by step, as python/src/tinypicker/decide.py does.
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include "tp_decide.h"

#include "tp_arith.h"
#include "tp_constants.h" /* generated */
#include "tp_front.h"

#define TP_AGE_MAX   ((uint16_t)511)
#define TP_SINCE_MAX ((uint16_t)65535)

_Static_assert(TP_HOLD >= 1 && TP_HOLD <= 255, "hold must fit the run counter");
_Static_assert(TP_RELEASE >= 1 && TP_RELEASE <= 65535, "release must fit the quiet counter");
_Static_assert(TP_REFRACTORY >= 0 && TP_REFRACTORY <= 65535, "refractory must fit 16 bits");
_Static_assert(TP_STRONG_WINDOW >= 0 && TP_STRONG_WINDOW <= 65535, "strong window must fit 16 bits");
_Static_assert(TP_CLIP >= 0 && TP_CLIP <= 127, "clip");

static uint8_t  state;
static uint8_t  run;
static uint16_t quiet;
static uint16_t since;
static uint16_t age;
static int16_t  z;

static int16_t clipped(uint8_t band) {
    int16_t v = (int16_t)tp_front_ratio(band);
    if (v < 0) return 0;
    if (v > (int16_t)TP_CLIP) return (int16_t)TP_CLIP;
    return v;
}

static int16_t lower(int16_t a, int16_t b) { return a < b ? a : b; }

/* One term of the score. The weight is a compile-time constant among 0, +-1,
 * +-2, +-4, so the compiler turns the product into nothing, a negation or
 * additions; no multiply routine is linked. |sum| stays under 2^12. */
#define TP_TERM(w, t) ((int16_t)((int16_t)(w) * (int16_t)(t)))

static int16_t score(void) {
    int16_t c0 = clipped(0), c1 = clipped(1), c2 = clipped(2), c3 = clipped(3);
    int16_t s;
#if TP_NB == 5
    int16_t c4 = clipped(4);
    s = (int16_t)(TP_TERM(TP_W0, c0) + TP_TERM(TP_W1, c1) + TP_TERM(TP_W2, c2) + TP_TERM(TP_W3, c3) +
                  TP_TERM(TP_W4, c4));
    s = (int16_t)(s + TP_TERM(TP_W5, lower(c0, c1)) + TP_TERM(TP_W6, lower(c1, c2)) +
                  TP_TERM(TP_W7, lower(c2, c3)) + TP_TERM(TP_W8, lower(c3, c4)));
#else
    s = (int16_t)(TP_TERM(TP_W0, c0) + TP_TERM(TP_W1, c1) + TP_TERM(TP_W2, c2) + TP_TERM(TP_W3, c3));
    s = (int16_t)(s + TP_TERM(TP_W4, lower(c0, c1)) + TP_TERM(TP_W5, lower(c1, c2)) +
                  TP_TERM(TP_W6, lower(c2, c3)));
#endif
    return s;
}

/* The strong gate: any band with a level set has reached it. A level never
 * reaches TP_NO_LEVEL, so a band without one never passes. */
static uint8_t strong_level_reached(void) {
    if (TP_A0 != TP_NO_LEVEL && (int16_t)tp_front_level(0) >= (int16_t)TP_A0) return 1;
    if (TP_A1 != TP_NO_LEVEL && (int16_t)tp_front_level(1) >= (int16_t)TP_A1) return 1;
    if (TP_A2 != TP_NO_LEVEL && (int16_t)tp_front_level(2) >= (int16_t)TP_A2) return 1;
    if (TP_A3 != TP_NO_LEVEL && (int16_t)tp_front_level(3) >= (int16_t)TP_A3) return 1;
#if TP_NB == 5
    if (TP_A4 != TP_NO_LEVEL && (int16_t)tp_front_level(4) >= (int16_t)TP_A4) return 1;
#endif
    return 0;
}

void tp_decide_init(void) {
    state = TP_IDLE;
    run = 0;
    quiet = 0;
    since = (uint16_t)TP_REFRACTORY;
    age = 0;
    z = 0;
}

uint8_t  tp_decide_state(void) { return state; }
uint16_t tp_decide_age(void) { return age; }
int16_t  tp_decide_score(void) { return z; }

void tp_decide_step(int16_t x) {
    /* 1. score */
    z = score();
    /* 2. counters */
    if (since < TP_SINCE_MAX) since++;
    if ((run > 0 || state != TP_IDLE) && age < TP_AGE_MAX) age++;
    /* 3. clipping */
    if (x == INT16_MIN || x == INT16_MAX) {
        if (state == TP_IDLE) {
            age = 0;
            since = 0;
        }
        state = TP_STRONG;
        quiet = 0;
        return;
    }
    /* 4. idle: trigger */
    if (state == TP_IDLE) {
        if (tp_front_ready() && since >= (uint16_t)TP_REFRACTORY) {
            if (z >= (int16_t)TP_T_ON) {
                run++;
                if (run == 1) age = 0;
            } else {
                run = 0;
            }
            if (run >= (uint8_t)TP_HOLD) {
                state = TP_EVENT;
                since = 0;
                quiet = 0;
            }
        } else {
            run = 0;
        }
        return;
    }
    /* 5. event or strong: release, strong gate */
    if (z < (int16_t)TP_T_OFF) {
        quiet++;
    } else {
        quiet = 0;
    }
    if (quiet >= (uint16_t)TP_RELEASE) {
        state = TP_IDLE;
        run = 0;
        return;
    }
    if (state == TP_EVENT && since <= (uint16_t)TP_STRONG_WINDOW && strong_level_reached()) {
        state = TP_STRONG;
    }
}

void tp_init(void) {
    tp_front_init();
    tp_decide_init();
}

void tp_step(int16_t x) {
    tp_front_step(x, (uint8_t)(state != TP_IDLE)); /* 6. the hold flag is last sample's state */
    tp_decide_step(x);
}
