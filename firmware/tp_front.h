/* tinypicker front end: band filters, envelopes and log ratios.
 * Definition: docs/01-front-end.md, "Exact definition".
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#ifndef TP_FRONT_H
#define TP_FRONT_H

#include <stdint.h>

void    tp_front_init(void);
void    tp_front_step(int16_t x, uint8_t hold); /* once per sample */
int8_t  tp_front_ratio(uint8_t band);           /* log2(S/L), 1/8 octave */
int8_t  tp_front_level(uint8_t band);           /* log2(S), 1/8 octave */
uint8_t tp_front_ready(void);                   /* long envelope has settled */

#endif
