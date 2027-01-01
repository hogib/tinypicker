/* Measurement skeleton: front end and decision on the MSP430F2013.
 *
 * Not the product firmware: no converter, no serial output, no watchdog. It
 * generates SKEL_SAMPLES samples on the chip (quiet, with a loud quarter and
 * one clipped sample), runs the whole trigger on them and stops in
 * skel_done(). `make check` builds it and measures code size, static RAM,
 * stack depth and cycles per sample in the simulator
 * (python/src/tinypicker/budget.py; docs/03-firmware.md, "Memory budget").
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include <msp430.h>
#include <stdint.h>

#include "tp_decide.h"

#define SKEL_SAMPLES 4096

volatile uint8_t skel_state;

__attribute__((noinline)) void skel_done(void) {
    for (;;) {
    }
}

int main(void) {
    uint16_t g = 1, i;
    WDTCTL = WDTPW | WDTHOLD;
    tp_init();
    for (i = 0; i < SKEL_SAMPLES; i++) {
        int16_t x;
        g ^= (uint16_t)(g << 7);
        g ^= (uint16_t)(g >> 9);
        g ^= (uint16_t)(g << 8);
        x = (int16_t)((int16_t)g >> (((i >> 8) & 3) == 2 ? 1 : 9));
        if (i == 3000) x = INT16_MAX;
        tp_step(x);
        skel_state = tp_decide_state();
    }
    skel_done();
    return 0;
}
