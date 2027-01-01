# 01 · Front end

Status: 2027-01-01. Implemented in Python (`python/src/tinypicker/front.py`)
and C (`firmware/tp_front.c`), which agree on the desktop and in the
simulated chip. Sizes and cycle counts are measured. No constant is tuned and
no waveform has been processed; the sections before *Exact definition*
describe the design as first drafted, with later changes noted in place.

The front end turns the vertical samples into a few numbers per band that the
decision stage (`02-decision.md`) reads. It is integer from the start, uses no
multiplication and no division, and keeps all its state in 47 bytes.

## What the chip gives us

From the datasheet (SLAS491I) and TI's product page, read 2027-01-01:

| | value |
|---|---|
| flash | 2 KB, plus 256 B of information memory |
| RAM | 128 B |
| CPU clock | up to 16 MHz |
| hardware multiplier | none listed |
| serial | USI (SPI, I2C); no UART |
| timer | one 16-bit Timer_A with two capture/compare registers |
| converter input, gain 1 | ±500 mV differential for specified performance |
| converter input impedance, gain 1 | 200 kΩ (one pin to ground, 1 MHz modulator clock) |
| converter noise | SINAD typically 85 dB at oversampling 1024, gain 1, 1 MHz: about 13.8 effective bits |
| converter supply current | typically 0.73 mA at gain 1 |
| CPU supply current | 0.22 mA at 1 MHz, 2.2 V |

Two consequences for this document. The "16-bit" converter delivers about 14
bits per conversion, so the lowest two bits of each sample are mostly noise.
And the whole device draws about 1 mA, a few milliwatts: small, but not
microwatts.

## Sample rate

The front end is specified in samples. Frequencies below are for 100 Hz.

At a 1 MHz modulator clock and oversampling 1024 the converter produces 976.6
conversions per second. Summing 10 of them gives one sample at 97.66 Hz. That
is 2.3% below 100 Hz, which moves every corner frequency by the same 2.3% and
is ignored in the design. If the converter's noise is white, the sum also
gains up to 10 dB, about 1.6 bits; distortion does not average away, so the
real gain is measured, not assumed. The clock and summing are settled in
`03-firmware.md`. The chip's oscillator is itself only good to ±2.5%, so the
evaluation feeds the 100 Hz archive sample for sample and does not resample
it (`05-evaluation.md`).

## Signal chain

```
x (16-bit sample)
 |
 |  smoothers:  y1 .. y4   one-pole low-passes, coefficients 1/2, 1/4, 1/8, 1/16
 |
 |  bands:      b0 = x  - y1        above 11 Hz
 |              b1 = y1 - y2        4.6 - 11 Hz
 |              b2 = y2 - y3        2.1 - 4.6 Hz
 |              b3 = y3 - y4        1.0 - 2.1 Hz
 |
 |  per band:   a  = |b|
 |              S += (a - S) >> s   short envelope
 |              L += (a - L) >> l   long envelope  (held while triggered)
 |
 |  features:   lev = log2(S)       level,   1/8 octave steps
 |              rat = log2(S) - log2(L)      ratio, 1/8 octave steps
 v
decision stage
```

### Bands

Each smoother is `y += (in - y) >> k`. The corner frequency of such a filter
is `-ln(1 - 2^-k) · fs / 2π`: 11.0, 4.6, 2.1 and 1.0 Hz for k = 1 to 4 at
100 Hz. A band is the difference of two neighbouring smoothers.

- **No separate offset removal.** Every band is a difference, so the
  converter's offset and everything below about 1 Hz, the microseism
  included, cancel.
- **Selectivity is poor.** One-pole slopes are 6 dB per octave, so the bands
  overlap heavily. FilterPicker's bands are no steeper; it uses many more of
  them. Whether four leaky bands carry enough is what the evaluation tests.
- **The top band is wide.** bandsnet's diagnostics found that most missed
  onsets were high-frequency arrivals under low-frequency coda. One band from
  11 to 50 Hz may be too coarse for that. A fifth band, splitting it at 22 Hz,
  was implemented and then dropped on 2027-01-01: it needs 90 bytes of
  variables and 62 of stack, which the chip's 128 bytes of RAM cannot hold
  (`03-firmware.md`).

### Envelopes

The rectified band value `a = |b|` stands in for the squared value that
STA/LTA and FilterPicker use. Squaring needs a multiplier and doubles the word
length. The absolute value needs neither.

- **Short envelope.** `s = 5` gives a time constant of 0.32 s; `s = 6`, 0.64 s.
- **Long envelope.** `l = 11` gives 20 s; `l = 12`, 41 s. bandsnet's
  rule-based trigger compared each band with its own past 3 s, which
  corresponds to `l = 8`. The value is searched.
- **Hold.** While the decision stage reports an event, the long envelopes are
  not updated, so a long event does not raise its own baseline. The front end
  takes this as one flag from the decision stage.
- **Start.** After power-up no feature is valid until the long envelope has
  run for `2^l` samples. The decision stage does not trigger before that.

### Features

The decision stage needs ratios of envelopes. Division is not available, so
both envelopes are converted to a base-2 logarithm and subtracted.

- **Logarithm.** The integer part is the position of the highest set bit. The
  next three bits below it are the fraction, so one step is 1/8 octave, about
  0.75 dB. No table and no multiplication.
- **Outputs per band.** `lev`, the logarithm of the short envelope, for the
  amplitude gate. `rat`, short minus long, for detection. Each fits in one
  signed byte.
- **Baseline floor.** The long envelope's level is never taken as lower than
  a constant `floor` (default 0, which is one count). Without it a band that
  sits below one count, which happens at low gain on a quiet station and on
  an all-zero test input, has a baseline of nearly nothing, and the first
  stray count looks like an enormous rise. The floor says that a rise is
  measured against at least one count of background. Found by the first test
  of the reference (2027-01-01): all-zero input triggered.
- **Rate.** The envelopes are updated at every sample. The logarithms are
  taken for one band per sample in turn, so each band's features are 40 ms old
  at most and the cost per sample is bounded.

## Word lengths

| quantity | stored as | why |
|---|---|---|
| sample `x` | 16-bit signed | the converter's word |
| smoother `y_k` | 32-bit, value × 2^k | without the extra bits the filter stops following changes smaller than 2^k counts |
| band `b` | 16-bit, saturating | a difference of two 16-bit values can need 17 bits |
| rectified `a` | 16-bit, capped at `2^(16-s) - 1` | so that the short envelope fits in 16 bits |
| short envelope `S` | 16-bit unsigned, value × 2^s | the rectified value is capped so that this fits; see *Rectified value* |
| long envelope `L` | 32-bit, value × 2^l | as for the smoothers |
| `lev`, `rat` | 8-bit signed | 1/8 octave steps |

All right shifts round toward minus infinity. Python's `>>` does this by
definition. In C the result for negative values is left to the compiler, so
the code states the assumption and a test checks it (`04-bit-exactness.md`).

## Memory

| | bytes |
|---|---:|
| 4 smoothers × 4 | 16 |
| 4 short envelopes × 2 | 8 |
| 4 long envelopes × 4 | 16 |
| 4 ratios (levels are recomputed when needed) | 4 |
| sample counter, band index | 3 |
| **front end** | **47** |

## Processing cost

Measured in `mspdebug`'s simulator with `make check` (2027-01-01,
`msp430-elf-gcc` 15.2 at `-Os`, default constants), for front end and
decision together: about 3,750 clock cycles per sample, of 10,240 in a sample
period at a 1 MHz CPU clock.

- **The first estimate, under 2,000 for the front end, was too low.** The CPU
  shifts one bit per instruction and a 32-bit shift is a library loop
  (`__mspabi_sral`). The front end makes twelve such shifts per sample (two per
  smoother, one per long envelope), by up to 11 or 12 bits, and four 16-bit
  ones for the short envelopes.
- **Compiling the front end for speed** cuts about 1,000 cycles for 184 bytes
  of flash. Not applied; it is there if time runs short.
- **Code and RAM** are in `03-firmware.md`, *Memory budget*.

## What is fixed and what is searched

| fixed by this design | searched on development data |
|---|---|
| one-pole smoothers with power-of-two coefficients, four bands | short-envelope shift `s` (4 to 7) |
| bands as differences of neighbours | long-envelope shift `l` (8 to 12) |
| rectification, not squaring | whether the long envelope is held or only slowed during an event |
| logarithm in 1/8 octave steps | baseline floor |
| vertical component only | |

The search over these few structural choices runs together with the search
over the decision weights, on the search split only.

## Interface

```c
void    tp_front_init(void);
void    tp_front_step(int16_t x, uint8_t hold);  /* once per sample */
int8_t  tp_front_ratio(uint8_t band);            /* log2(S/L), 1/8 octave */
int8_t  tp_front_level(uint8_t band);            /* log2(S), 1/8 octave */
uint8_t tp_front_ready(void);                    /* long envelope has settled */
```

The same source is compiled for the desktop and for the chip. The Python
reference implements the same five functions and must agree with it on every
output for every input sample.

## Exact definition

This section is the specification the Python reference and the C implement.
`>>` rounds toward minus infinity. `nb` is the number of bands, 4.
Arithmetic version: 2 (version 1 had a 32-bit short envelope without the cap,
and an optional fifth band).

**State.** Smoothers `Y[k]` and long envelopes `L[j]`, 32-bit signed; short
envelopes `S[j]`, 16-bit unsigned; all stored scaled (below); ratios
`rat[j]`, 8-bit signed; a sample counter `n` and a band index `r`; all zero
at start.

**Per sample `x`** (16-bit signed), with the hold flag from the previous
sample's decision:

1. Smoothers, with shifts `k` = 1, 2, 3, 4. `Y[k]` holds the smoother's value
   times `2^k`: `Y[k] = Y[k] - (Y[k] >> k) + x`, and its value is
   `y[k] = Y[k] >> k`.
2. Bands. With `y[0] = x`, `b[j] = sat16(y[j] - y[j+1])` for `j = 0 .. 3`.
   Rectified value: `a[j] = min(abs(b[j]), 2^(16-s) - 1)`.
3. Short envelope, held times `2^s`: `S[j] = S[j] - (S[j] >> s) + a[j]`.
4. Long envelope, held times `2^l`. When the hold flag is clear:
   `L[j] = L[j] - (L[j] >> l) + a[j]`. When it is set: no change in *hold*
   mode; in *slow* mode `L[j] = L[j] - (L[j] >> (l+2)) + (a[j] >> 2)`.
5. One ratio is refreshed, for band `j = r`; then `r` moves to the next
   band, returning to 0 after the last:
   `rat[j] = sat8(lev[j] - max(base[j], floor))`, with `lev[j]` as below and
   `base[j] = log2q(L[j]) - 8*l`, the long envelope's level. `floor` is a
   constant.
6. `n` increases by one, stopping at `2^l`. The front end is ready when
   `n = 2^l`.

**Logarithm.** `log2q(v)` for `v >= 1`: with `m` the position of the highest
set bit, `8*m` plus the three bits below it (taken as zero where `v` has
none). `log2q(0) = 0`. It is applied to the scaled envelopes, which keeps
the precision below one count.

**Level.** `lev[j] = log2q(S[j]) - 8*s`, computed from the current `S[j]`
whenever it is needed. It is not stored.

**Ranges.** `|Y[k]| < 2^(16+k)`, `0 <= S[j] < 2^16`,
`0 <= L[j] < 2^(16-s+l)`; all fit their types for `s` from 4 to 7 and `l`
from 8 to 12. `lev` lies in `-8*s .. 127 - 8*s`, at most -32 .. 95. The
reference checks every one of these on every update.

**Rectified value.** The cap `2^(16-s) - 1` is what lets the short envelope
live in 16 bits: 4,095 counts for `s = 4`, 2,047 for `s = 5`, 1,023 for
`s = 6`, 511 for `s = 7`. A band larger than the cap reads as the cap. The
same capped value feeds both envelopes, so the ratio compares like with
like. The cost is that the strong gate cannot tell levels above the cap
apart; a signal that large is at least "strong" by any level set below it,
and a sample at the converter's limit is strong regardless. Adopted on
2027-01-01 to save 8 bytes of RAM (`03-firmware.md`).

## Risks

- **Four leaky bands may not carry enough.** Then the result is no better than
  STA/LTA on a 1 to 50 Hz band, and the stopping rule ends the project.
- **Rectification against squaring.** The absolute value responds less sharply
  to an impulsive onset than the square does. The baselines keep their
  squares, so if this costs detections it shows in the comparison.
- **Low bits are noise.** At small gains the smallest onsets sit inside the
  converter's noise. The evaluation adds that noise before scoring, so the
  desktop result does not flatter the device.
- **Memory.** 54 bytes of 128 is a large share before the decision stage
  exists. The first compiled skeleton settles whether the stack fits.

## Decided

Fixed by the user on 2027-01-01:

1. Four bands. (The five-band variant was dropped on 2027-01-01: it does
   not fit in RAM.)
2. No medium-length envelope. The "rise over the last few seconds" that
   bandsnet's rule used is covered by trying `l = 8` (2.5 s) for the long
   envelope.

## Version 3 (draft, not implemented)

Status: 2027-01-01, draft for review. The code still implements version 2
above. This section replaces *Exact definition* once it is accepted and the
reference and the C follow it. It is the integer form of the floating-point
prototype (`python/src/tinypicker/prototype.py`) with the constants its
search chose under per-station thresholds (`05-evaluation.md`, *Second
attempt*; `09-redesign.md`).

### What changes from version 2

| | version 2 | version 3 |
|---|---|---|
| bands | four, differences of four smoothers | two, `lo` (2.1–4.6 Hz) and `hi` (4.6–11 Hz), from six smoothers in a chain |
| below 2 Hz and above 11 Hz | two of the four bands | removed before the bands, by two stages each |
| level step | 1/8 octave | 1/16 octave |
| resolution inside the filters | whole counts | 1/64 of a count (six fraction bits) |
| short envelope | 16-bit, rectified value capped at 511 to 4,095 counts | 32-bit, capped at 4,096 to 65,536 counts |
| long envelope during an event | held or slowed | runs freely; the front end takes no flag from the decision |
| ratios refreshed | one band per sample in turn | band `lo` and band `hi` on two of every four samples |

- **Two bands, no `top`.** The prototype carried a third band (what the
  11 Hz low-pass removed) as evidence against bursts. Under per-station
  thresholds the search gave it weight zero. Leaving it out saves 10 bytes
  of RAM, which pays for the uncapped short envelopes.
- **Free-running long envelope.** The prototype was measured this way. It
  also removes the dependence of the features on the decision, so stored
  features are exact and the search needs no approximation
  (`02-decision.md`).
- **1/16 octave.** The prototype was measured with it. With 1/8 octave a
  single band could not reach the operating point (`09-redesign.md`).
- **Six fraction bits.** Measured on one whole day per search station at
  gain 2 (2027-01-02): the bands' median levels lie between 0.15 counts
  (`hi` at KAND) and 15 counts (`lo` at BAND), and are at or under one count
  at five of the eight stations. A chain that passes whole counts from stage
  to stage would bury those in its own rounding. The sample is therefore
  shifted left by 6 on entry, and everything after it is in units of 1/64 of
  a count. The states are 32-bit already, so this costs no RAM; it makes
  every intermediate value 32-bit, which costs cycles.

### Exact definition

`>>` rounds toward minus infinity. Arithmetic version: 3. `FRAC` is 6: values
inside the front end are in units of 1/64 of a count.

**State.** Six smoothers `Y[1..6]`, two short envelopes `S[j]` and two long
envelopes `L[j]` (`j` = 0 for `lo`, 1 for `hi`), all 32-bit signed and
stored scaled; two ratios `rat[j]`, 8-bit signed; a sample counter `n`,
16-bit; a phase `q`, one byte. All zero at start.

**Smoother.** `smooth(i, k, v)`: `Y[i] = Y[i] - (Y[i] >> k) + v`, and the
result is `Y[i] >> k`. `Y[i]` holds the smoother's value times `2^k`.

**Per sample `x`** (16-bit signed), with `u = x << FRAC`:

1. High-pass at 2.1 Hz, twice (shift 3):
   `h = u - smooth(1, 3, u)`; `a = h - smooth(2, 3, h)`.
2. Low-pass at 11 Hz, twice (shift 1):
   `m = smooth(4, 1, smooth(3, 1, a))`.
3. High-pass at 4.6 Hz, twice (shift 2):
   `g = m - smooth(5, 2, m)`; `hi = g - smooth(6, 2, g)`.
4. `lo = m - hi`.
5. Rectified values: `r[0] = min(abs(lo), cap)`, `r[1] = min(abs(hi), cap)`,
   with `cap = 2^(30-l) - 1`.
6. Envelopes: `S[j] = S[j] - (S[j] >> s) + r[j]`;
   `L[j] = L[j] - (L[j] >> l) + r[j]`.
7. When the phase `q` is 0 or 1, the ratio of band `j = q` is refreshed:
   `rat[j] = sat8(lev[j] - max(base[j], floor))`.
8. `n` increases by one, stopping at `2^l`; the front end is ready when
   `n = 2^l`. The phase of this sample is `q`; then `q` moves on, returning
   to 0 after 3.

The decision stage runs on the samples where `q` is 3 (`02-decision.md`),
so a decision always reads ratios that are 2 and 3 samples old.

**Logarithm.** `log2q(v)` for `v >= 1`: with `m` the position of the highest
set bit, `16*m` plus the four bits below it (zero where `v` has none).
`log2q(0) = 0`.

**Level and baseline.** `lev[j] = log2q(S[j]) - 16*(s + FRAC)`;
`base[j] = log2q(L[j]) - 16*(l + FRAC)`. Level 0 is one count. Both are
16-bit signed and computed when needed, not stored. `floor` is a constant,
default -64 (1/16 of a count, the prototype's floor; four units).

**Ranges.** No value saturates except at the cap. A high-pass stage can at
most double its input, so with `|u| < 2^21`: `|h| < 2^22`, `|a|` and
`|m| < 2^23`, `|g| < 2^24`, `|hi| < 2^25`, `|lo| < 2^26`; each `|Y[i]|` is
below its input's bound times `2^k`, at most `2^26`. `0 <= S[j] <
2^(30-l+s)` and `0 <= L[j] < 2^30`, for `s` from 4 to 8 and `l` from 8 to
12. `lev` lies in `-16*(s+6) .. 16*(24-l) - 1`. The reference checks every
bound on every update.

**Cap.** The rectified value is capped so that the long envelope fits 32
bits: 16,384 counts for `l = 10`, 4,096 for `l = 12`. Version 2's cap was
511 to 4,095 counts. A band above the cap reads as the cap in both
envelopes.

**Constants chosen by the prototype's search:** `s = 7` (1.28 s),
`l = 10` (10.24 s). The search with the compiled trigger may move them.

### Memory, estimated

| | bytes |
|---|---:|
| 6 smoothers × 4 | 24 |
| 2 short envelopes × 4 | 8 |
| 2 long envelopes × 4 | 8 |
| 2 ratios | 2 |
| sample counter, phase | 3 |
| **front end** | **45** |

Version 2 measured 47. The shifts per sample are twelve 32-bit shifts for
the smoothers (by 1, 2 or 3 bits, against 1 to 4 in version 2) and four for
the envelopes (two by `s`, two by `l`; version 2 had four 32-bit and four
16-bit). The logarithm now searches 32 bits for the short envelope too. The
real figures come from `make check`.

### Interface

```c
void    tp_front_init(void);
void    tp_front_step(int16_t x);       /* once per sample */
int8_t  tp_front_ratio(uint8_t band);   /* 0 lo, 1 hi; log2(S/L), 1/16 octave */
int16_t tp_front_level(uint8_t band);   /* log2(S), 1/16 octave; 0 is one count */
uint8_t tp_front_ready(void);
uint8_t tp_front_phase(void);           /* q of the sample just taken */
```

### Open

1. **The `top` band.** Left out above. If the leave-one-station-out rerun
   under per-station thresholds gives it a weight in most folds, it comes
   back as a third band, and the short envelopes return to 16 bits with the
   cap to pay for it.
2. **Floor.** Settled by the reference's tests (2027-01-02): with the six
   fraction bits, all-zero, constant, alternating and rare one-count inputs
   never trigger at the default of -64, and steady noise from one count to
   full scale does not either. The floor stays at -64.
