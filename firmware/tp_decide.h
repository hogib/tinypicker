/* tinypicker decision: score, states and the strong gate, once per frame.
 * Definition: docs/02-decision.md, "Exact definition".
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#ifndef TP_DECIDE_H
#define TP_DECIDE_H

#include <stdint.h>

#define TP_IDLE   0
#define TP_EVENT  1
#define TP_STRONG 2

void     tp_decide_init(void);
void     tp_decide_step(int16_t x); /* once per sample, after tp_front_step */
uint8_t  tp_decide_state(void);
uint16_t tp_decide_age(void);       /* frames since the onset; at most 125 at the trigger, stops at 511 */
int16_t  tp_decide_score(void);     /* of the last frame */

/* The whole trigger: front end, then decision. */
void tp_init(void);
void tp_step(int16_t x);

#endif
