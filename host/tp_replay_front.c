/* Desktop replay of the front end alone.
 *
 * Reads raw little-endian 16-bit samples on standard input. For each sample
 * writes 3 * TP_NB + 2 bytes on standard output: the ratios (signed bytes),
 * the levels (int16, little-endian), the ready flag and the phase.
 *
 *     tp_replay_front < samples.i16 > outputs.bin
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include <stdint.h>
#include <stdio.h>

#include "tp_constants.h"
#include "tp_front.h"

int main(void) {
    unsigned char in[2];
    tp_front_init();
    while (fread(in, 1, 2, stdin) == 2) {
        int16_t       x = (int16_t)(uint16_t)((uint16_t)in[0] | ((uint16_t)in[1] << 8));
        unsigned char out[3 * TP_NB + 2];
        uint8_t       j;
        tp_front_step(x);
        for (j = 0; j < TP_NB; j++) {
            uint16_t lev = (uint16_t)tp_front_level(j);
            out[j] = (unsigned char)tp_front_ratio(j);
            out[TP_NB + 2 * j] = (unsigned char)(lev & 0xFF);
            out[TP_NB + 2 * j + 1] = (unsigned char)(lev >> 8);
        }
        out[3 * TP_NB] = tp_front_ready();
        out[3 * TP_NB + 1] = tp_front_phase();
        if (fwrite(out, 1, sizeof out, stdout) != sizeof out) return 1;
    }
    return 0;
}
