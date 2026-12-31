# 01 · Front end

Status: draft, 2027-01-01. Nothing here is implemented or measured. Cycle
counts and byte counts are estimates until the code is compiled for the chip.

The front end turns the vertical samples into a few numbers per band that the
decision stage (`02-decision.md`) reads. It is integer from the start, uses no
multiplication and no division, and keeps all its state in about 50 bytes.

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
  11 to 50 Hz may be too coarse for that. A fifth smoother with coefficient
  3/4 (`y += in - y - ((in - y) >> 2)`, corner 22 Hz) would split it, at 12
  more bytes. This is a variant for the search, not part of the default.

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
- **Rate.** The envelopes are updated at every sample. The logarithms are
  taken for one band per sample in turn, so each band's features are 40 ms old
  at most and the cost per sample is bounded.

## Word lengths

| quantity | stored as | why |
|---|---|---|
| sample `x` | 16-bit signed | the converter's word |
| smoother `y_k` | 32-bit, value × 2^k | without the extra bits the filter stops following changes smaller than 2^k counts |
| band `b`, rectified `a` | 16-bit, saturating | a difference of two 16-bit values can need 17 bits; saturation is counted |
| short envelope `S` | 32-bit, value × 2^s | as for the smoothers |
| long envelope `L` | 32-bit, value × 2^l | as for the smoothers |
| `lev`, `rat` | 8-bit signed | 1/8 octave steps |

All right shifts round toward minus infinity. Python's `>>` does this by
definition. In C the result for negative values is left to the compiler, so
the code states the assumption and a test checks it (`04-bit-exactness.md`).

## Memory

| | bytes |
|---|---:|
| 4 smoothers × 4 | 16 |
| 4 short envelopes × 4 | 16 |
| 4 long envelopes × 4 | 16 |
| 4 ratios (levels are recomputed when needed) | 4 |
| band counter, flags | 2 |
| **front end** | **54** |

That leaves 74 bytes for the decision stage, the serial output and the stack.
It is enough only if the interrupt routine calls nothing deep. If it is not
enough, the short envelopes can drop to 16 bits by limiting `a` to 10 bits,
saving 8 bytes at the cost of earlier saturation.

## Processing cost

At a 1 MHz CPU clock and 100 samples per second there are 10,000 clock cycles
per sample. The work per sample is 4 smoother updates, 8 envelope updates and
one logarithm pair, each a few 32-bit additions and shifts. Shifts on this CPU
move one bit per instruction, so a 32-bit shift by 12 is the costliest single
step. The estimate is well under 2,000 cycles per sample. It is measured in
the simulator before it is relied on.

## What is fixed and what is searched

| fixed by this design | searched on development data |
|---|---|
| one-pole smoothers with power-of-two coefficients | number of bands (4, or 5 with the 22 Hz split) |
| bands as differences of neighbours | short-envelope shift `s` (4 to 7) |
| rectification, not squaring | long-envelope shift `l` (8 to 12) |
| logarithm in 1/8 octave steps | whether the long envelope is held or only slowed during an event |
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

1. Four bands by default. The five-band variant with the 22 Hz split stays in
   the search.
2. No medium-length envelope. The "rise over the last few seconds" that
   bandsnet's rule used is covered by trying `l = 8` (2.5 s) for the long
   envelope.
