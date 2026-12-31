/* Test build for levels 2 and 3 of docs/04-bit-exactness.md.
 *
 * Not the product firmware. The converter is replaced by the test generator
 * of docs/04: TEST_BLOCKS blocks of 512 samples, the amplitude of each block
 * taken from a fixed table, with a full-scale sample forced now and then in
 * the full-scale blocks so that the clipping path runs. The whole trigger runs on them and the checksum
 * of every output is left in test_checksum, after which the program stops in
 * test_done(). A debugger or the simulator reads test_checksum and compares
 * it with the Python reference run on the same samples
 * (python/tests/test_sim.py).
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include <msp430.h>
#include <stdint.h>

#include "tp_check.h"
#include "tp_decide.h"

#ifndef TEST_BLOCKS
#define TEST_BLOCKS 24
#endif

/* Right shift applied to the generator's value in each block: quiet, bursts
 * of several sizes, and full scale (which clips now and then). */
static const uint8_t test_shift[8] = {9, 9, 1, 9, 9, 3, 0, 10};

volatile uint16_t test_checksum[2]; /* s1, s2 */
volatile uint8_t  test_finished;

__attribute__((noinline)) void test_done(void) {
    for (;;) {
    }
}

int main(void) {
    uint16_t g = 1;
    uint8_t  block;
    WDTCTL = WDTPW | WDTHOLD;
    tp_init();
    for (block = 0; block < TEST_BLOCKS; block++) {
        uint8_t  shift = test_shift[block & 7];
        uint16_t i;
        for (i = 0; i < 512; i++) {
            int16_t x;
            g ^= (uint16_t)(g << 7);
            g ^= (uint16_t)(g >> 9);
            g ^= (uint16_t)(g << 8);
            x = (int16_t)((int16_t)g >> shift);
            if (shift == 0 && (g & 0x03FF) == 0) x = INT16_MAX; /* a clip now and then */
            tp_step(x);
            tp_check_sample(x);
        }
    }
    test_checksum[0] = tp_check_s1;
    test_checksum[1] = tp_check_s2;
    test_finished = 1;
    test_done();
    return 0;
}
