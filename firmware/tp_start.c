/* tinypicker: minimal start-up for the MSP430F2013.
 *
 * Replaces the compiler's start-up files (the images are linked with
 * -nostartfiles): set the stack pointer, clear the variables, run main.
 * It is 84 bytes smaller than the standard start-up.
 *
 * Initialised variables are NOT supported: nothing copies .data from flash.
 * Every variable must start at zero or be set in code. `make check` fails
 * when an image has a non-empty .data section.
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
extern int main(void);

__attribute__((naked, used, section(".crt_0000start"))) void _start(void) {
    __asm__("mov #__stack, r1\n"
            "mov #__bssstart, r12\n"
            "mov #__bsssize, r13\n"
            "tst r13\n"
            "jz 2f\n"
            "1: clr.b 0(r12)\n"
            "inc r12\n"
            "dec r13\n"
            "jnz 1b\n"
            "2: call #main\n"
            "3: jmp 3b\n");
}

__attribute__((used, section(".resetvec"))) void (*const tp_reset_vector)(void) = _start;
