/* Size skeleton: the front end alone on the MSP430F2013.
 *
 * Not the product firmware. It exists to measure how much flash and RAM the
 * front end takes (docs/03-firmware.md, "Memory budget"). The sample comes
 * from a volatile variable so the compiler cannot fold the processing away.
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include <msp430.h>
#include <stdint.h>

#include "tp_constants.h"
#include "tp_front.h"

volatile int16_t skel_sample;
volatile uint8_t skel_hold;
volatile int8_t  skel_out;

int main(void) {
    WDTCTL = WDTPW | WDTHOLD;
    tp_front_init();
    for (;;) {
        uint8_t j;
        int8_t  acc = 0;
        tp_front_step(skel_sample, skel_hold);
        for (j = 0; j < TP_NB; j++) acc = (int8_t)(acc ^ tp_front_ratio(j) ^ tp_front_level(j));
        skel_out = (int8_t)(acc ^ (int8_t)tp_front_ready());
    }
}
