# 03 · Firmware

Status: 2027-01-01. The processing code exists and is measured (*Memory
budget*). The product firmware around it (converter, serial output, main
loop) does not exist, and its byte counts are estimates. Items marked
**(verify)** have not been checked;
most of them need the MSP430x2xx Family User's Guide (SLAU144), which has not
been read yet. The datasheet (SLAS491I) and the eZ430-F2013 user guide
(SLAU176) were read on 2027-01-01.

This document covers what runs on the chip around the front end
(`01-front-end.md`) and the decision (`02-decision.md`): the converter, the
timing, the outputs, the budgets and the build.

## Clock

The CPU and the converter run from the internal oscillator at its
factory-calibrated 1 MHz setting. No crystal.

- **Accuracy.** The datasheet gives ±1% at 25 °C and ±2.5% from 0 to 85 °C.
  The sample rate moves with it.
- **Why that is acceptable.** Every corner frequency scales with the sample
  rate, so a 2.5% clock error moves them by 2.5%, far less than the width of a
  one-pole band. The onset age is counted in samples over a few seconds, so
  its error is a few tens of milliseconds at most. The receiver's clock, not
  the chip's, dates the alarm.
- **Why 1 MHz.** The converter's noise figure is specified at a 1 MHz
  modulator clock, and the processing estimate fits in a fifth of the cycles
  available. A faster clock would cost current for no gain.

## Converter

| setting | value |
|---|---|
| input | one differential pair, the vertical component |
| gain | 1 (±500 mV for specified performance) |
| reference | internal |
| modulator clock | 1 MHz |
| oversampling | 1024 |
| mode | continuous conversion, one interrupt per conversion |
| conversions | 976.6 per second |

- **One sample is ten conversions.** The interrupt adds each conversion to a
  32-bit sum. Every tenth conversion the sample is `sum >> 3` and the sum is
  cleared. The rate is 97.66 samples per second.
- **Why `>> 3` and not a division by ten.** The datasheet says the input
  should stay within 80% of full scale. Ten conversions at 80% sum to 8 times
  full scale, so `sum >> 3` uses the whole 16-bit word exactly at that limit.
  No division is needed and no resolution is thrown away.
- **Why not 100 Hz.** No setting of this clock and oversampling gives 100 Hz
  exactly. The 2.3% difference is inside the oscillator's own tolerance, so
  the evaluation runs the 100 Hz archive through the front end sample for
  sample and does not resample it. This replaces the plan in
  `05-evaluation.md` to repeat the evaluation at the chip's rate.
- **Start.** The converter's digital filter needs a few conversions to settle
  after it is switched on. The first samples are discarded; the front end
  does not report ready until its long envelope has settled anyway.
- **Clipping.** A conversion at either end of the range sets a flag that the
  decision stage reads as strong motion.
- **Register settings (verify).** Output format, the clock dividers and the
  number of conversions to discard come from SLAU144.

## Pins

The 14-pin package has ten I/O pins. Proposed use:

| pin | function | use |
|---|---|---|
| P1.4, P1.5 | A2+, A2− | vertical component, differential |
| P1.0 | I/O | alarm output (event) |
| P1.6 | I/O | strong-event output |
| P1.1 | Timer_A output TA0 | serial transmit |
| P1.3 | VREF | reference decoupling, if the reference needs it (verify) |
| P1.2, P1.7, P2.6, P2.7 | | spare |
| TEST, RST | Spy-Bi-Wire | programming and debugging |

- **Why input pair A2.** The target board connects one I/O pin to an LED. I
  believe it is P1.0, which is also input A0+ **(verify on the board)**. Pair
  A2 avoids that pin whichever it is, and if the LED is on P1.0 the alarm
  output lights it for free.
- **Two output pins, not one.** "Event" and "strong event" each get a pin, so
  a relay or siren can be wired to the strong one alone with no decoding.

## Serial output

The chip has no UART. One byte is sent by Timer_A at 9600 baud, 8 data bits,
no parity.

- **Method.** The timer's compare output drives the pin, so each bit edge is
  placed by hardware. The interrupt only loads the next bit. A late interrupt
  therefore does not move an edge, as long as it is served within one bit.
- **When.** A status message of two bytes is sent at every state change and
  once a second otherwise, so the receiver can tell a silent chip from a dead
  one. The layout is in `06-host-seedlink.md`.
- **Clock tolerance.** A ±2.5% oscillator is within what an asynchronous
  receiver accepts at 8 bits.
- **On the bench.** The F2013 stick's 4-pin connector carries Spy-Bi-Wire
  only, so the serial output cannot be read through the stick
  **(verify)**. Reading it on a PC needs a separate 3.3 V USB serial adapter.

## Program structure

```
reset -> stop nothing, set clock, pins, timer, converter, watchdog
main loop:
    sleep (CPU off, clocks on)
    woken by the converter interrupt when a sample is complete
    front end step
    decision step
    set output pins, queue status message if due
    restart watchdog

converter interrupt (976.6 per second):  add conversion to sum, count;
                                         on the tenth: store sample, wake main
timer interrupt (while a byte is being sent): load next bit
```

- **Interrupts do almost nothing.** All filtering and the decision run in the
  main loop. That keeps the interrupt routines short and the stack shallow,
  which matters with 128 bytes of RAM.
- **Timing.** A sample arrives every 10.24 ms. Front end and decision
  together were measured at about 3.75 ms at 1 MHz (*Memory budget*). Conversions keep arriving during processing; their
  interrupt only adds to the sum.
- **Overrun.** If a new sample is complete before the previous one has been
  processed, a counter is incremented and reported in the status. It should
  never happen; the counter is how we would know.
- **Watchdog.** The watchdog timer is left running and restarted once per
  sample. If sampling or processing stalls, the chip resets. The receiver
  sees the restart as a "not ready" status.
- **Sleep.** Between samples the CPU is off and the clocks stay on, since the
  converter needs its clock.

## Memory budget

Figures are measured in `mspdebug`'s simulator unless marked as estimates.
State on 2027-01-01, after the savings below were applied; these are
**arithmetic version 2's**. Version 3 (2027-01-02): front end 45, decision 8,
stack 40, 1,346 bytes of code, 2,540 cycles per sample
(`01-front-end.md`, *Memory and cost, measured*), which leaves about 12
bytes of RAM where the table below leaves 8.

**RAM, 128 bytes.**

| | bytes | |
|---|---:|---|
| front end | 47 | measured |
| decision | 10 | measured |
| conversion sum, count, sample, flags | 9 | estimate |
| serial: bytes being sent, bit count, interval counter | 4 | estimate |
| **static total** | **about 70** | |
| stack, processing with a small main loop | 40 | measured |
| stack, one interrupt on top | about 10 | estimate |
| **together** | **about 120 of 128** | |

That leaves about 8 bytes. It is enough to build on and not enough to be
careless with: the two estimated rows are a fifth of the total.

**How it got there.** The first measurement, of the code as first written,
gave about 132 of 128. The test build, with 10 more bytes of its own
variables, overflowed in the simulator: its stack ran into its variables and
the checksum came out wrong, while the same code with the stack placed
elsewhere matched the reference. Candidate savings were then measured one at
a time:

| change | code | static | stack | cycles per sample | changes results | |
|---|---:|---:|---:|---:|---|---|
| per-band work in its own function | −10 | 0 | −6 | 0 | no | applied |
| own minimal start-up (`tp_start.c`) | −84 | 0 | 0 | 0 | no | applied |
| 16-bit short envelope | −56 | −8 | 0 | −200 | yes | applied, as arithmetic version 2 |
| front end compiled for speed (`-O2`) | +184 | 0 | −6 | −990 | no | not applied; available if time runs short |
| link-time optimisation | +56 | 0 | +12 | −490 | no | rejected |
| more registers treated as scratch | +24 to +86 | 0 | +2 to +4 | +110 to +230 | no | rejected |

A fifth band was dropped at the same time: it needed 90 bytes of variables
and 62 of stack.

An earlier version of this section listed about 10 bytes of start-up and C
library variables. There are none; the symbols counted were labels.

**Flash, 2,048 bytes including the 32-byte interrupt vector table.**

| | bytes | |
|---|---:|---|
| processing: front end, decision, start-up, skeleton loop | 1,334 | measured |
| converter set-up and interrupt | 100 | estimate |
| serial transmit | 130 | estimate |
| outputs, watchdog, main loop | 100 | estimate |
| vector table | 32 | |
| **total** | **about 1,700** | |

**Time.** About 3,750 clock cycles per sample for front end and decision, of
10,240 available at 1 MHz.

**The budget gate.** `make check` builds the measurement skeleton
(`firmware/skel_picker.c`: the processing code and a loop, no peripherals),
runs it in the simulator and fails when a limit is exceeded or when the image
has initialised data, which the minimal start-up does not support.

| | limit | measured | what the limit leaves for the rest |
|---|---:|---:|---|
| code | 1,400 | 1,334 | 648 bytes for peripherals and the vector table, estimated at 362 |
| static RAM | 60 | 58 | with 13 for the peripherals: 73 |
| stack | 42 | 40 | 128 − 73 − 42 = 13 for an interrupt, estimated at 10 |
| cycles per sample | 5,000 | 3,743 | half a sample period |

These limits are for the processing code alone. When the product firmware
exists, the gate moves to it, with limits for the whole image. The stack
limit of 40 bytes for the whole image agreed earlier is not reachable: the
processing alone needs 40.

## Build

- **Compiler.** `msp430-elf-gcc` with TI's device headers, `-mmcu=msp430f2013`,
  optimising for size, with unused sections removed and link-time
  optimisation. Warnings are errors.
- **No C library calls.** The firmware uses no library function. The start-up
  code that clears and initialises memory is kept; whether the compiler's
  helper routines for 32-bit shifts are pulled in is checked in the map file.
- **One Makefile**:
  - `make host`: the replay tools on the desktop, with the same sources;
  - `make check`: the budget gate (*Memory budget* above);
  - `make test`: the Python tests, which build what they need;
  - the product firmware image does not exist yet.
- **Own start-up.** The images are linked without the compiler's start-up
  files. `firmware/tp_start.c` sets the stack, clears the variables and runs
  main. It does not copy initialised data, so no variable may have a non-zero
  initial value; the gate checks this.
- **Flashing and debugging.** `mspdebug uif -d /dev/ttyUSB0` with the eZ430
  stick; the user must be in group `uucp` to open that device. Programming,
  verifying and reading memory work. Waiting at a breakpoint during a long
  run does not: the link times out (`04-bit-exactness.md`, level 3). The chip
  has two hardware breakpoints.
- **Toolchain as installed, 2027-01-01.** `msp430-elf-gcc` 15.2.0, binutils
  2.45, newlib 4.5.0, TI's device files 9.3.1.2, mspdebug 0.26. GCC 15.2 was
  built from the AUR recipes with `CXX="x86_64-pc-linux-gnu-g++ -std=gnu++17"`
  added, because the system's GCC 16 does not compile one of its libraries
  otherwise. TI's support files have to be downloaded in a browser; TI's
  server refuses makepkg's download.
- **First compile.** A 30-line test program for the F2013 (the test
  generator, a 32-bit sum with a shift) compiles with warnings as errors and
  links to 432 bytes of code. That includes the start-up code and the
  compiler's helper routine for 32-bit shifts, so the helper question in the
  flash estimate is real: a variable or multi-bit 32-bit shift pulls in
  library code. The linker prints a harmless warning about segment
  permissions with TI's linker script.

## Testing on the chip

The converter cannot be fed recorded data, so the bit-exactness check needs a
second firmware build in which samples come from a short table or from the
debugger instead of the converter. With 2 KB of flash that table is short.
How the golden vectors reach the chip or its simulator is the subject of
`04-bit-exactness.md`.

## Risks

- **Flash.** If the measured front end is much above the estimate, the
  options are 24-bit state in place of 32-bit, fewer bands, or hand-written
  shift routines.
- **Stack.** 54 bytes is thin. A single unexpected library helper with a
  deep frame would break it. The budget gate is there to catch this at build
  time, not on the bench.
- **Converter behaviour.** The noise figure is for a 100 Hz test tone at full
  scale. Its noise spectrum at low level, which is what matters for small
  onsets, is not in the datasheet and has to be measured with the input
  shorted.
- **Oscillator drift with temperature.** Acceptable for the reasons above, but
  a station enclosure in winter is outside the 0 to 85 °C range the ±2.5%
  figure covers.

## Decided

Fixed by the user on 2027-01-01:

1. Stack limit for the budget gate: 40 bytes. (Superseded on 2027-01-01 by
   the measured limits in *Memory budget*; 40 bytes for the whole image is
   not reachable.)
2. No crystal. Nothing in the design needs one.
3. Serial speed: 9600 baud.
