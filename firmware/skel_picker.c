/* Size skeleton: front end and decision on the MSP430F2013.
 *
 * Not the product firmware: no converter, no serial output, no watchdog. It
 * exists to measure flash, RAM and cycles of the processing code
 * (docs/03-firmware.md, "Memory budget"). The sample comes from a volatile
 * variable so the compiler cannot fold the processing away.
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include <msp430.h>
#include <stdint.h>

#include "tp_decide.h"

volatile int16_t skel_sample;
volatile uint8_t skel_state;

int main(void) {
    WDTCTL = WDTPW | WDTHOLD;
    tp_init();
    for (;;) {
        tp_step(skel_sample);
        skel_state = tp_decide_state();
    }
}
