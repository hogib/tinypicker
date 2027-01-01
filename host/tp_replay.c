/* Desktop replay of the whole trigger.
 *
 * Reads raw little-endian 16-bit samples on standard input. For each sample
 * writes one record on standard output:
 *
 *     ratios      TP_NB signed bytes
 *     levels      TP_NB int16, little-endian
 *     score       int16, little-endian
 *     state       1 byte
 *     age         uint16, little-endian
 *     flags       1 byte: ready + 2 * clipped
 *
 * and, after the last sample, the checksum of docs/04 as 8 hex digits and a
 * newline on standard error.
 *
 *     tp_replay < samples.i16 > outputs.bin 2> checksum.txt
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include <stdint.h>
#include <stdio.h>

#include "tp_check.h"
#include "tp_constants.h"
#include "tp_decide.h"
#include "tp_front.h"

int main(void) {
    unsigned char in[2];
    tp_init();
    while (fread(in, 1, 2, stdin) == 2) {
        int16_t       x = (int16_t)(uint16_t)((uint16_t)in[0] | ((uint16_t)in[1] << 8));
        unsigned char out[3 * TP_NB + 6];
        uint16_t      zz, age;
        uint8_t       j;
        tp_step(x);
        tp_check_sample(x);
        for (j = 0; j < TP_NB; j++) {
            uint16_t lev = (uint16_t)tp_front_level(j);
            out[j] = (unsigned char)tp_front_ratio(j);
            out[TP_NB + 2 * j] = (unsigned char)(lev & 0xFF);
            out[TP_NB + 2 * j + 1] = (unsigned char)(lev >> 8);
        }
        zz = (uint16_t)tp_decide_score();
        age = tp_decide_age();
        out[3 * TP_NB + 0] = (unsigned char)(zz & 0xFF);
        out[3 * TP_NB + 1] = (unsigned char)(zz >> 8);
        out[3 * TP_NB + 2] = tp_decide_state();
        out[3 * TP_NB + 3] = (unsigned char)(age & 0xFF);
        out[3 * TP_NB + 4] = (unsigned char)(age >> 8);
        out[3 * TP_NB + 5] = (unsigned char)(tp_front_ready() + 2 * (x == INT16_MIN || x == INT16_MAX));
        if (fwrite(out, 1, sizeof out, stdout) != sizeof out) return 1;
    }
    fprintf(stderr, "%04x%04x\n", (unsigned)tp_check_s2, (unsigned)tp_check_s1);
    return 0;
}
