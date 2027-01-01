/* tinypicker front end: a chain of one-pole smoothers, two bands, envelopes
 * and log ratios. Definition: docs/01-front-end.md, "Exact definition".
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#ifndef TP_FRONT_H
#define TP_FRONT_H

#include <stdint.h>

void    tp_front_init(void);
void    tp_front_step(int16_t x);     /* once per sample */
int8_t  tp_front_ratio(uint8_t band); /* 0 lo, 1 hi; log2(S/L), 1/16 octave */
int16_t tp_front_level(uint8_t band); /* log2(S), 1/16 octave; 0 is one count */
uint8_t tp_front_ready(void);         /* long envelope has settled */
uint8_t tp_front_phase(void);         /* 0..3, of the sample just taken; the decision runs on 3 */

#endif
