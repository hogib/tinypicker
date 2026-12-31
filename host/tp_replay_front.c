/* Desktop replay of the front end alone.
 *
 * Reads raw little-endian 16-bit samples on standard input. For each sample
 * writes 2 * TP_NB + 1 bytes on standard output: the ratios, the levels and
 * the ready flag. The hold flag is set for samples HOLD_FROM <= i < HOLD_TO
 * (both optional arguments), which stands in for the decision stage until
 * that exists in C.
 *
 *     tp_replay_front [HOLD_FROM HOLD_TO] < samples.i16 > outputs.bin
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include "tp_constants.h"
#include "tp_front.h"

int main(int argc, char **argv) {
    unsigned long hold_from = 0, hold_to = 0, i = 0;
    unsigned char in[2];
    if (argc == 3) {
        hold_from = strtoul(argv[1], NULL, 10);
        hold_to = strtoul(argv[2], NULL, 10);
    } else if (argc != 1) {
        fprintf(stderr, "usage: %s [HOLD_FROM HOLD_TO] < samples.i16 > outputs.bin\n", argv[0]);
        return 2;
    }
    tp_front_init();
    while (fread(in, 1, 2, stdin) == 2) {
        int16_t x = (int16_t)(uint16_t)((uint16_t)in[0] | ((uint16_t)in[1] << 8));
        unsigned char out[2 * TP_NB + 1];
        uint8_t j;
        tp_front_step(x, (uint8_t)(i >= hold_from && i < hold_to));
        for (j = 0; j < TP_NB; j++) {
            out[j] = (unsigned char)tp_front_ratio(j);
            out[TP_NB + j] = (unsigned char)tp_front_level(j);
        }
        out[2 * TP_NB] = tp_front_ready();
        if (fwrite(out, 1, sizeof out, stdout) != sizeof out) return 1;
        i++;
    }
    return 0;
}
