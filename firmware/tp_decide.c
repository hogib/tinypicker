/* tinypicker decision. Follows docs/02-decision.md, "Exact definition", step
 * by step, as python/src/tinypicker/decide.py does.
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include "tp_decide.h"

#include "tp_arith.h"
#include "tp_constants.h" /* generated */
#include "tp_front.h"

#define TP_AGE_IDLE_MAX ((uint16_t)125)
#define TP_AGE_MAX      ((uint16_t)511)
#define TP_SINCE_MAX    ((uint8_t)255)

_Static_assert(TP_NB == 2, "two bands");
_Static_assert(TP_CLIP >= 0 && TP_CLIP <= 127, "clip");
_Static_assert(TP_T_ON >= 1 && TP_T_ON <= 255, "the threshold is one byte");
_Static_assert(TP_DELTA >= 0 && TP_T_ON - TP_DELTA >= 1, "the release threshold must be at least 1");
_Static_assert(TP_PRE >= 0 && TP_PRE <= 255, "back-dating margin");
_Static_assert(TP_HOLD >= 1 && TP_HOLD <= 255, "hold must fit the run counter");
_Static_assert(TP_RELEASE >= 1 && TP_RELEASE <= 255, "release must fit the quiet counter");
_Static_assert(TP_REFRACTORY >= 0 && TP_REFRACTORY <= 255, "refractory must fit one byte");
_Static_assert(TP_STRONG_WINDOW >= 0 && TP_STRONG_WINDOW <= 254, "strong window must fit one byte");

/* The threshold is the one constant that differs between sites
 * (docs/02-decision.md). A build may name where it is read from: the product
 * firmware a byte of information memory, the desktop trigger tool a variable.
 * Without that it is the compile-time constant. */
#ifndef TP_T_ON_VALUE
#define TP_T_ON_VALUE TP_T_ON
#else
extern uint8_t TP_T_ON_VALUE;
#endif
#define T_ON ((int16_t)TP_T_ON_VALUE)

static uint8_t  state;
static uint8_t  run;
static uint8_t  quiet;
static uint8_t  since;
static uint16_t age;
static int16_t  z;

static int16_t clipped(uint8_t band) {
    int16_t v = (int16_t)tp_front_ratio(band);
    if (v < 0) return 0;
    if (v > (int16_t)TP_CLIP) return (int16_t)TP_CLIP;
    return v;
}

/* One term of the score. The weight is a compile-time constant among 0, 1, 2
 * and 4, so the product becomes nothing or additions; no multiply routine is
 * linked. The sum stays under 2^10. */
#define TP_TERM(w, t) ((int16_t)((int16_t)(w) * (int16_t)(t)))

static int16_t score(void) {
    int16_t lo = clipped(0), hi = clipped(1);
    return (int16_t)(TP_TERM(TP_W_LO, lo) + TP_TERM(TP_W_HI, hi) + TP_TERM(TP_W_PAIR, lo < hi ? lo : hi));
}

/* The strong gate: a band with a level set has reached it. A level never
 * reaches TP_NO_LEVEL, so a band without one never passes. */
static uint8_t strong_level_reached(void) {
    if (TP_A0 != TP_NO_LEVEL && tp_front_level(0) >= (int16_t)TP_A0) return 1;
    if (TP_A1 != TP_NO_LEVEL && tp_front_level(1) >= (int16_t)TP_A1) return 1;
    return 0;
}

void tp_decide_init(void) {
    state = TP_IDLE;
    run = 0;
    quiet = 0;
    since = (uint8_t)TP_REFRACTORY;
    age = 0;
    z = 0;
}

uint8_t  tp_decide_state(void) { return state; }
uint16_t tp_decide_age(void) { return age; }
int16_t  tp_decide_score(void) { return z; }

void tp_decide_step(int16_t x) {
    uint8_t clip = (uint8_t)(x == INT16_MIN || x == INT16_MAX);
    /* 1. clipping, on every sample */
    if (clip) {
        if (state == TP_IDLE) {
            age = 0;
            since = 0;
        }
        state = TP_STRONG;
        quiet = 0;
    }
    /* 2. the rest runs on frames only */
    if (tp_front_phase() != 3) return;
    /* 3. score */
    z = score();
    /* 4. counters; a clipped sample's frame ends after them */
    if (since < TP_SINCE_MAX) since++;
    if (age < (state == TP_IDLE ? TP_AGE_IDLE_MAX : TP_AGE_MAX)) age++;
    if (clip) return;
    /* 5. idle: date the onset, trigger */
    if (state == TP_IDLE) {
        if (z < (int16_t)(T_ON - TP_PRE)) age = 0;
        if (tp_front_ready() && since >= (uint8_t)TP_REFRACTORY) {
            if (z >= T_ON) {
                run++;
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
    /* 6. event or strong: release */
    if (z < (int16_t)(T_ON - TP_DELTA)) {
        quiet++;
    } else {
        quiet = 0;
    }
    if (quiet >= (uint8_t)TP_RELEASE) {
        state = TP_IDLE;
        run = 0;
        return;
    }
    /* 7. strong gate */
    if (state == TP_EVENT && since <= (uint8_t)TP_STRONG_WINDOW && strong_level_reached()) {
        state = TP_STRONG;
    }
}

void tp_init(void) {
    tp_front_init();
    tp_decide_init();
}

void tp_step(int16_t x) {
    tp_front_step(x);
    tp_decide_step(x);
}
