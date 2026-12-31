/* tinypicker: running checksum over the outputs, for test builds only.
 * Definition: docs/04-bit-exactness.md, "Exact definitions". Not linked into
 * the product firmware.
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#ifndef TP_CHECK_H
#define TP_CHECK_H

#include <stdint.h>

#include "tp_constants.h"
#include "tp_decide.h"
#include "tp_front.h"

static uint16_t tp_check_s1, tp_check_s2;

static inline void tp_check_add(uint16_t v) {
    tp_check_s1 = (uint16_t)(tp_check_s1 + v);
    tp_check_s2 = (uint16_t)((uint16_t)((uint16_t)(tp_check_s2 << 1) | (uint16_t)(tp_check_s2 >> 15)) + tp_check_s1);
}

/* The outputs of the sample just processed, in the order of docs/02. */
static inline void tp_check_sample(int16_t x) {
    uint8_t j;
    for (j = 0; j < TP_NB; j++) tp_check_add((uint16_t)(int16_t)tp_front_ratio(j));
    for (j = 0; j < TP_NB; j++) tp_check_add((uint16_t)(int16_t)tp_front_level(j));
    tp_check_add((uint16_t)tp_decide_score());
    tp_check_add((uint16_t)tp_decide_state());
    tp_check_add(tp_decide_age());
    tp_check_add((uint16_t)(tp_front_ready() + 2u * (uint16_t)(x == INT16_MIN || x == INT16_MAX)));
}

#endif
