# 04 · Bit-exactness

Status: 2027-01-01. Levels 1 and 2 are implemented and pass
(`python/tests/test_c_front.py`, `test_c_picker.py`, `test_sim.py`). Level 2
runs the test build twice in the simulator: with the stack placed outside
the chip's RAM, and with the chip's own memory map, where it uses 118 of 128
bytes. Level 3, the same build on the real chip, was run once on 2027-01-01
and passed (below). Level 4 waits for the product firmware.

The claim in `05-evaluation.md` is scored on the desktop. It is a claim about
the device only if the device computes the same numbers. This document says
how that is established.

## What must agree

Three implementations of `01-front-end.md` and `02-decision.md`:

| | role |
|---|---|
| **Python reference** | the definition. Plain integers, written for clarity, slow. |
| **C on the desktop** | the workhorse. The same source as the firmware, compiled for the PC; computes features and scores over the archive. |
| **C on the chip** | the product. |

For every input sample, all three must give the same value for every output:
the four ratios, the four levels, the score, the state, the onset age and the
flags. "The same" means identical integers, with no tolerance.

What this does not cover: the converter, the sample timing and the serial
output. Those are hardware behaviour and are tested on the bench
(`03-firmware.md`, `07-analog.md`).

## One source of constants

The band shifts, envelope shifts, weights, clip level and thresholds live in
one small data file written by the search. The C header is generated from it,
and the Python reference reads it directly. The header carries a hash of the
file, and a test fails if they differ. No constant is typed twice.

## Where C on two machines can disagree

The desktop's `int` is 32 bits and the chip's is 16. C quietly widens small
values to `int` before arithmetic, so the same line can overflow on the chip
and not on the PC.

| hazard | example | rule |
|---|---|---|
| widening to `int` | the difference of two 16-bit values needs 17 bits: fine in a 32-bit `int`, overflow in a 16-bit one | every operation goes through a small set of typed helpers (`sub16_sat`, `shr32`, ...); no bare `int` or `long` anywhere |
| literals | `1 << 15` is negative on the chip | every literal that takes part in a shift or a 32-bit sum has an explicit width |
| right shift of a negative value | left to the compiler by the C standard | a compile-time assertion in both builds that `-1 >> 1 == -1` |
| left shift of a negative value | undefined in C, though it "works" on both machines | signed values are never shifted left; doubling is done by addition. Found by the sanitizer in the five-band smoother, 2027-01-01 |
| signed overflow | undefined in C | every stored quantity has a declared range (below); sums that could exceed it saturate explicitly |
| absolute value of the most negative number | does not fit | `abs16_sat` returns 32767 |
| shift by the word length or more | undefined | shift counts are constants from the generated header, checked against the word length at compile time |
| plain `char` | unsigned on some targets | `int8_t` and `uint8_t` only |

The desktop build is also compiled with the compiler's conversion warnings as
errors and run under the undefined-behaviour sanitizer in the tests. That
catches overflow and bad shifts that happen to give the right answer on a PC.

### Declared ranges

Every stored quantity has a width stated in `01-front-end.md`. The Python
reference checks each one on every update and stops if a value leaves its
range. Python integers do not overflow, so the reference cannot hide an
overflow the way C can. It is the range checker as well as the definition.

## Test inputs

**Synthetic, generated from a seed.** The generator is a 16-bit shift-and-xor
sequence defined here, so Python, the PC and the chip produce the same samples
without any file. The cases:

- zeros; constant at each end of the range;
- a single impulse; a step; a full-scale square wave;
- alternation between the two extremes at every sample;
- slow ramps, which exercise the dead band of the smoothers;
- seeded noise at several amplitudes, from one count to full scale;
- long quiet noise followed by a burst, then quiet again, for the trigger,
  hold, release and refractory logic;
- a burst that clips, for the strong-event path;
- power-up: the first samples before the long envelope has settled.

**Recorded.** A few short excerpts of requantised archive data: quiet noise, a
small onset, a large onset, an onset inside a coda. These are kept outside the
repository under `~/data/tinypicker`, with their hashes in the repository,
because I have not checked whether AFAD data may be redistributed.

**Random constants.** The tests also draw constant sets at random from the
allowed values and run the synthetic inputs through each. A bug that appears
only for some weight or shift is otherwise found after the search has picked
that value.

## Comparing outputs

Storing every output of every sample is fine on the PC and impossible on the
chip. So the comparison uses a running checksum over all outputs, defined
with additions and rotations only, with no multiplication. All three implementations compute
it. Agreement of the checksum after each block of samples is the test. When a
block disagrees, the PC and Python rerun it with full traces to find the first
differing sample.

The checksum code is in the test build only. It costs no flash in the product.

### Exact definitions

**Generator.** A 16-bit state `g`, never zero, advanced by
`g ^= g << 7; g ^= g >> 9; g ^= g << 8`, each kept to 16 bits. The sample is
`g` read as a signed 16-bit value, shifted right by an amplitude setting.

**Checksum.** Two 16-bit words, both starting at zero. For each output value
`v`, taken to 16 bits: `s1 = s1 + v`, then `s2 = rotl(s2, 1) + s1`, both kept
to 16 bits. The outputs of a sample enter in the order listed in
`02-decision.md`, flags last as one value (ready + 2 × clipped). The
checksum is `s2 * 65536 + s1`.

## Four levels

1. **Python against C on the desktop.** All synthetic cases, all recorded
   excerpts, random constants. Every output of every sample is compared
   directly, not only the checksum. Runs in `make test` in seconds. This level
   alone is enough for the desktop evaluation and the stopping rule.

2. **C on the desktop against the chip's code in a simulator.** A test build
   of the firmware replaces the converter with the on-chip generator, runs a
   fixed number of samples and leaves the checksum in memory. `mspdebug`'s
   simulator runs it and the checksum is read back. Checked on 2027-01-01
   with a test program: the simulator ran F2013 code to a breakpoint, memory
   read back gave the same 32-bit result as Python, `int` was 2 bytes and
   `-1 >> 1` was -1.
   This catches the 16-bit `int` hazards and compiler differences. Runs in
   `make test`. The simulator build places the stack in memory the chip does
   not have, so that this level tests the arithmetic alone; whether the stack
   fits is measured by the same test and reported, and is a separate
   question.

3. **The same test build on the real chip.** Flashed with the stick, run, and
   the checksum read through the debugger. Done by hand before any firmware
   result is reported, and after any compiler change.

   **Not yet run for arithmetic version 3**: levels 1 and 2 pass for it
   (2027-01-02), the chip has not been flashed with it.
   Expected on the chip for version 3, from the reference on the test
   build's 12,288 samples: `d8cc8179` with the default constants (header
   hash `ddcc3c7525f2`), which the simulated chip reproduces.
   Run on 2027-01-01 on an eZ430-F2013 (arithmetic version 2, commit
   `c8bbb48`, constants: `l` 8, hold 10, release 50, refractory 100, strong
   window 100, slow mode, strong levels 60 and 70 on bands 1 and 3; the
   sequence reaches all three states and one clipped sample). The chip's
   memory held the finished flag and the checksum `0bdb1c07`, the value the
   Python reference and the simulator give.

   How it has to be done with this stick: `mspdebug uif` programs and
   verifies the image, but waiting at a breakpoint fails after a while
   ("comport: read error: Connection timed out", "fet: polling failed") and
   the session ends. The program keeps running on the chip. Reconnecting
   about two minutes later halts the chip at its reset address before any
   code runs, so the variables of the finished run are still in RAM and can
   be read with `md 0x0200 6`. The finished flag distinguishes a completed
   run from stale memory.

4. **The product build.** It cannot be fed known samples, so it is not tested
   for bit-exactness directly. Instead the build checks that the front-end and
   decision code in the product image is byte for byte the code in the test
   image. Only the source of samples differs.

### Recorded excerpts on the chip

The excerpts do not fit in 2 KB of flash. Two ways to run them at levels 2
and 3:

- in the simulator, load the excerpt into memory the real chip does not have.
  The simulator models the CPU with a flat 128 KB of memory and has a command
  to load raw data at an address, so this should work; it has not been tried
  with an excerpt yet;
- through the debugger, write one sample into memory, run to a breakpoint,
  repeat. Slow, but a few thousand samples take minutes.

If neither works, levels 2 and 3 rest on the synthetic cases alone. Those are
chosen to reach every branch and every saturation, and coverage of the
desktop build is measured to confirm it.

## Measurements taken with the same test build

- **Cycles per sample**, from the simulator, to replace the estimate in
  `01-front-end.md`. The simulator's tracer device reports the clock count
  (checked 2027-01-01: 223,340 cycles for the test program).
- **Stack depth.** The stack area is filled with a known pattern before the
  run and inspected afterwards. This is the measured counterpart of the
  compiler's estimate used by the budget gate.

## Workflow rule

A change to the front end or the decision is made in this order:

1. the document;
2. the Python reference;
3. the expected checksums, regenerated and committed;
4. the C, until it matches.

The C is never changed first and the reference adjusted to follow. A version
number for the arithmetic is kept in the constants file and the header; stored
features and search results record it, so results computed under an older
definition are not mixed with newer ones.

## Risks

- **The simulator may not do what is needed.** Then level 2 is dropped and
  level 3, on the real chip, carries the check. It is slower and manual, but
  sufficient.
- **A passing checksum on synthetic input is not proof.** It shows agreement
  on the inputs tried. The random constants, the coverage measurement and the
  recorded excerpts reduce the gap; they do not close it.
- **Identical code in the two builds depends on the build flags.** Link-time
  optimisation may compile the same source differently in the two images. If
  the byte comparison at level 4 fails for that reason, the processing code is
  compiled once into a library that both images link, without optimisation
  across its boundary.

## Decided

Fixed by the user on 2027-01-01:

1. Level 1 (Python against C on the desktop) is enough to start the desktop
   evaluation and apply the stopping rule. Levels 2 and 3 are required before
   anything is said about the device.
2. The recorded excerpts stay under `~/data/tinypicker`, with only their
   hashes in the repository, until AFAD's terms have been read.
