/* Desktop run of the whole trigger over many independent segments.
 *
 *     tp_triggers [T_ON] < segments
 *
 * T_ON, 1 to 255, replaces the constants' threshold: the threshold is the
 * one constant set per site, and the search tries many on one build.
 *
 * Standard input: segments one after another, each a little-endian uint32
 * sample count followed by that many little-endian int16 samples. The trigger
 * is reset before each segment, as the chip would be at power-up.
 *
 * Standard output: one line per episode (idle -> event or strong -> idle):
 *
 *     SEGMENT DECLARED ONSET STRONG RELEASED
 *
 * all but SEGMENT in samples from the start of the segment: DECLARED is the
 * sample at which the state left idle; ONSET is the first frame after the
 * score was last below the back-dating threshold, that is DECLARED minus
 * four samples for each frame of the onset age but one (DECLARED itself when
 * the age is 0, after a clipped sample); STRONG the sample at which the state became strong (-1 if
 * it never did), RELEASED the sample at which it returned to idle (-1 if the
 * segment ended first).
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include "tp_constants.h"
#include "tp_decide.h"

uint8_t tp_t_on = TP_T_ON;

static int read_u32(uint32_t *v) {
    unsigned char b[4];
    if (fread(b, 1, 4, stdin) != 4) return 0;
    *v = (uint32_t)b[0] | ((uint32_t)b[1] << 8) | ((uint32_t)b[2] << 16) | ((uint32_t)b[3] << 24);
    return 1;
}

int main(int argc, char **argv) {
    uint32_t       n, segment = 0;
    unsigned char *buf = NULL;
    size_t         cap = 0;
    if (argc == 2) {
        long t = strtol(argv[1], NULL, 10);
        if (t < 1 || t > 255 || t - TP_DELTA < 1) {
            fprintf(stderr, "threshold %s: must be 1..255 and above the release margin\n", argv[1]);
            return 2;
        }
        tp_t_on = (uint8_t)t;
    } else if (argc != 1) {
        fprintf(stderr, "usage: %s [T_ON] < segments\n", argv[0]);
        return 2;
    }
    while (read_u32(&n)) {
        long declared = -1, onset = -1, strong = -1;
        uint8_t last = TP_IDLE;
        uint32_t i;
        if ((size_t)n * 2 > cap) {
            cap = (size_t)n * 2;
            buf = realloc(buf, cap);
            if (buf == NULL) return 1;
        }
        if (fread(buf, 2, n, stdin) != n) {
            fprintf(stderr, "segment %u: short read\n", (unsigned)segment);
            return 1;
        }
        tp_init();
        for (i = 0; i < n; i++) {
            int16_t x = (int16_t)(uint16_t)((uint16_t)buf[2 * i] | ((uint16_t)buf[2 * i + 1] << 8));
            uint8_t s;
            tp_step(x);
            s = tp_decide_state();
            if (last == TP_IDLE && s != TP_IDLE) {
                declared = (long)i;
                onset = tp_decide_age() > 0 ? (long)i - 4 * ((long)tp_decide_age() - 1) : (long)i;
                strong = s == TP_STRONG ? (long)i : -1;
            } else if (last != TP_IDLE && s == TP_STRONG && strong < 0) {
                strong = (long)i;
            } else if (last != TP_IDLE && s == TP_IDLE) {
                printf("%u %ld %ld %ld %ld\n", (unsigned)segment, declared, onset, strong, (long)i);
                declared = -1;
            }
            last = s;
        }
        if (last != TP_IDLE) printf("%u %ld %ld %ld -1\n", (unsigned)segment, declared, onset, strong);
        segment++;
    }
    free(buf);
    return 0;
}
