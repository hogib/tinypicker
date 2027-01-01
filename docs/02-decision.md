# 02 · Decision

Status: 2027-01-02. **The code implements arithmetic version 3**, defined in
the section *Version 3* at the end: Python reference
(`python/src/tinypicker/decide.py`) and C (`firmware/tp_decide.c`), which
agree on the desktop and in the simulated chip. Everything before that
section describes version 2, the design of the first attempt
(`08-results.md`), and is kept as the record of it; its code is at the local
tag `v2-attempt1`. The choices under *Decided* were fixed by the user on
2027-01-01.

The decision stage reads the front end's per-band ratios and levels
(`01-front-end.md`) and keeps one of three states: idle, event, strong event.
It is the only learned part of tinypicker.

## Inputs

For each of the four bands, refreshed in turn every fourth sample:

- `rat[k]`: short envelope over long envelope, as a base-2 logarithm in 1/8
  octave steps;
- `lev[k]`: the short envelope's level in the same units.

Band 0 is above 11 Hz, band 3 is 1 to 2 Hz.

## Score

```
c[k] = clip(rat[k], 0, C)                    k = 0..3   single bands
p[j] = min(c[j], c[j+1])                     j = 0..2   neighbouring pairs
z    = sum over the 7 terms of  ± (term << n)
```

- **Single-band terms** say how far one band has risen above its own
  baseline.
- **Pair terms** are large only when two neighbouring bands have both risen.
  bandsnet's rule-based trigger used exactly this condition and recovered
  onsets that its network missed. A minimum costs a comparison, no
  multiplication.
- **Clip.** `C` limits what one band can contribute, as FilterPicker clips its
  characteristic function, so a single large value does not stand in for
  agreement between bands.
- **Weights.** Each term has a sign and a shift `n`, or is switched off. A
  negative weight lets the score count a rise in one band alone against an
  event, for example a spike confined to the top band.
- **No sigmoid.** Only the comparison of `z` with a threshold matters, so the
  logistic function is never evaluated on the chip. "Logistic" below names a
  way of fitting the weights, not something in the firmware.

Seven signed shifts, one clip level and the thresholds below are everything
the chip stores for the decision: about a dozen bytes of constants.

### Special cases inside the family

Two settings reproduce the classical triggers in this front end's terms, and
are scored as reference rows in every table:

- **one ratio:** the pair and single terms set so that `z` follows the largest
  band, the nearest equivalent of FilterPicker's "maximum over bands";
- **sum of bands:** all single terms equal, no pair terms, the nearest
  equivalent of a broadband STA/LTA.

They show how much of any gain comes from the learned combination and how
much from the front end alone. They do not replace the real baselines of
`05-evaluation.md`.

## States

```
          z >= T_on for H decisions            gate passes within W
  IDLE  ------------------------------> EVENT ----------------------> STRONG
   ^                                      |                             |
   |        z < T_off for R seconds       |                             |
   +--------------------------------------+-----------------------------+
```

- **Trigger.** `z` at or above `T_on` for `H` consecutive decisions. `H` is
  the hold; bandsnet's rule used 0.3 s. The declared delay is `H` by
  construction.
- **Onset time.** The chip cannot keep past samples, so the onset is the
  first sample of the run that led to the trigger. The chip reports its
  **age**: a counter started at that sample. The receiver subtracts the age
  from its own clock. A fixed offset between that sample and the reference P,
  measured on the search split, is applied by the receiver, not by the chip.
- **Release.** `z` below `T_off` for `R` seconds returns to idle. A new
  trigger is not accepted until 5 s after the previous trigger. The baselines
  are run with the same interval (`05-evaluation.md`).
- **Long-envelope hold.** In EVENT and STRONG the front end's long envelopes
  are held (`01-front-end.md`). The search also tries slowing them instead.

## Strong event

The on-site question is whether shaking at this station will become strong.
The gate answers it from the first seconds after the trigger.

- **Gate.** Within `W` seconds of the trigger, the state becomes STRONG when
  `lev[k]` reaches `A[k]` in any band for which a level is set.
- **Clipping.** A sample at the converter's limit sets STRONG at once. A
  saturated input is treated as strong motion, not as missing data.
- **What "strong" means for scoring.** The ground truth is the station's own
  later motion: an onset is strong when the peak of the 24-bit vertical
  record in the 60 s after P exceeds a level `Y`. This needs no instrument
  gain, since prediction and truth are in the same station's counts. Giving
  `Y` a physical meaning for the testbed station is left to `07-analog.md`.
- **`Y`, `W`.** `W` is 3 s. `Y` is set on the search split so that about the
  strongest 5% of expected onsets count as strong. Strong
  onsets are few, so this gate is fitted with little data and its scores are
  reported as counts (`05-evaluation.md`).

## Finding the constants

All of this runs on the search split only.

1. **Features once per front-end setting.** For each choice of the envelope
   shifts `s` and `l`, the integer reference computes `rat` and `lev` for all
   search data once and stores them at the decision rate. Any weight setting
   is then scored from the stored features without rerunning the filters.
2. **Threshold from the false-alarm rate, not searched.** For any weights,
   `T_on` is the lowest threshold whose false-alarm rate on the screened noise
   is at or below the target. Every candidate is therefore compared at the
   operating point. The score is in whole steps, so the rate reached is
   usually a little under the target; the rate reached is reported.
3. **Two starting points.**
   - *Fitted:* a logistic regression in floating point on the seven terms,
     onset samples against screened noise, with its weights rounded to signed
     powers of two.
   - *Rule:* bandsnet's rule written in these terms (pair terms on, single
     terms off).
4. **Direct search.** From each start, coordinate descent on recall at the
   target false-alarm rate: change one constant at a time among its few
   allowed values, keep the change when recall improves. With about twelve
   constants of five to eight values each, a pass is cheap.
5. **Output.** The best setting is written as a C header of constants, with a
   provenance record beside it (data hashes, commit, search log).

### The hold makes the features depend on the decision

Holding the long envelope during an event means the features after a trigger
depend on when the trigger happened, so stored features are exact only up to
the first trigger of each stretch of data. The search uses features computed
with the hold driven by the *rule* start's triggers, which is an
approximation. Every number that is reported, and the stopping rule, comes
from a full run of the exact integer reference with the final constants.

## Exact definition

This section is the specification the Python reference and the C implement.
It runs once per sample, after the front end's step. Arithmetic version: 2.

**Constants.** Clip `C`; weights `w[i]` for the 7 terms (`nb` is 4), each one of
0, ±1, ±2, ±4; thresholds `T_on`, `T_off`; hold `H`, release `R`, refractory
`F` and strong window `W`, all in samples; strong levels `A[j]`, each a level
(within `-8*s .. 127 - 8*s`, the range a level can take) or "not set".

**State.** `state` (0 idle, 1 event, 2 strong); `run`; `quiet`; `since`, the
samples since the last trigger, starting at `F` and stopping at 65535; `age`,
stopping at 511.

**Per sample:**

1. Score. `c[j] = clip(rat[j], 0, C)`; `p[j] = min(c[j], c[j+1])`. The terms
   are `c[0] .. c[nb-1]` then `p[0] .. p[nb-2]`, and `z` is the sum of
   `w[i] * term[i]`.
2. Counters. `since` increases by one. If `run > 0` or `state > 0`, `age`
   increases by one.
3. Clipping. If `x` is -32768 or 32767: if `state` is 0, `age` and `since`
   are set to 0; `state` becomes 2 and `quiet` 0.
4. Otherwise, in state 0, when the front end is ready and `since >= F`: if
   `z >= T_on`, `run` increases by one, and `age` is set to 0 when it becomes
   1; else `run` is 0. When `run` reaches `H`: `state` becomes 1, `since` 0,
   `quiet` 0. When the front end is not ready or `since < F`, `run` is 0.
5. In state 1 or 2: if `z < T_off`, `quiet` increases by one, else it is 0.
   When `quiet` reaches `R`: `state` and `run` become 0. In state 1, while
   `since <= W`: if `lev[j] >= A[j]` for any band with a level set, `state`
   becomes 2.
6. The hold flag for the next sample is `state > 0`.

A clipped sample ends at step 3. A sample that is in state 0 at step 4 ends
there, whether or not it triggers.

**Outputs per sample:** `rat[0 .. nb-1]`, `lev[0 .. nb-1]`, `z`, `state`,
`age`, and two flags (ready, clipped).

## Memory and code

As implemented in `firmware/tp_decide.c` (2027-01-01):

| | bytes of RAM |
|---|---:|
| state | 1 |
| run counter for `H` | 1 |
| quiet counter for `R` | 2 |
| samples since the last trigger | 2 |
| age counter | 2 |
| score (kept for the test outputs) | 2 |
| **decision** | **10** |

The first estimate was 7. With the front end's 55 that is 65 of 128 bytes
before start-up variables, the converter and the serial output. The code is
about 460 bytes (the estimate was 300). The weights are compile-time
constants, so each product becomes nothing, a negation or additions, and no
multiply routine is linked; a term with weight 0 costs no code.

## Risks

- **Too few degrees of freedom.** Twelve constants may not express what
  separates an onset from noise. Then tinypicker lands near its own "one
  ratio" reference row, and the stopping rule ends the project.
- **Too many for the data.** Twelve constants are few, but the search
  optimises the reported metric directly. The split by station and the single
  use of the validation split are the guard; the search split's score is
  never reported as a result.
- **Onset labels.** Samples labelled "onset" depend on the reference P, which
  comes from a predicted time refined on the waveform. Wrong labels blur the
  fitted start. The direct search scores triggers against tolerances, so it
  is less sensitive to this than the fit is.
- **The pair term is a guess.** It encodes one finding from another project's
  validation set. If it does not help, the search switches it off, and that
  is reported.
- **Strong gate.** It is fitted on a handful of events. It may not transfer
  to another station or gain, and the document makes no claim that it does.

## Decided

Fixed by the user on 2027-01-01:

1. Strong gate: a 3 s window; "strong" is about the strongest 5% of expected
   onsets on the search split.
2. Two sets of constants: one for 1 false alarm per hour (the headline) and
   one for 0.1 per hour (the alarm setting), reported side by side.
3. Allowed weights: off, ±1, ±2, ±4, that is shifts 0 to 2.

## Version 3

Status: 2027-01-02, implemented. It follows the prototype's rule with the constants its search chose under
per-station thresholds (`05-evaluation.md`, *Second attempt*).

### What changes from version 2

| | version 2 | version 3 |
|---|---|---|
| runs | every sample | every fourth sample (a frame, 40 ms) |
| terms | 4 bands and 3 pairs | `c_lo`, `c_hi` and `min(c_lo, c_hi)` |
| weights | 0, ±1, ±2, ±4 | 0, 1, 2 for the bands; 0, 1, 2, 4 for the pair |
| onset time | first sample of the run that triggered | the frame where the score last rose through `T_on - P` |
| threshold `T_on` | one for all stations | **one per site**; every other constant shared |
| long-envelope flag | sent to the front end | none |

- **Per-site threshold.** `T_on` is the only constant that differs between
  devices. It is the lowest value at which the site's own record gives at
  most 2 unmatched triggers per hour. It is **one byte in the chip's
  information memory** (256 bytes of flash apart from the 2 KB), read at
  start-up; the host can rewrite it without a programmer. Decided by the
  user on 2027-01-01. The byte's address, its value when never written, and
  how the host writes it belong to `03-firmware.md` and `06-seedlink.md`.
- **Hold, not accumulated excess.** The search chose the hold rule under
  per-station thresholds. The accumulated excess is left out of the
  definition; see *Open*.

### Exact definition

Arithmetic version: 3. Steps 1 and 2 run on every sample, after the front
end's step. Steps 3 to 7 run only on frames: samples whose phase `q` is 3
(`01-front-end.md`). All counts are in frames.

**Constants.** Clip `C`; weights `w_lo`, `w_hi` (0, 1 or 2) and `w_pair`
(0, 1, 2 or 4); threshold `T_on` (per site), back-dating margin `P`, release
margin `D` with `T_on - D >= 1`; hold `H`, release `R`, refractory `F` (125,
that is 5 s), strong window `W` (75, that is 3 s); strong levels `A[j]`, each
a level or "not set".

**State.** `state` (0 idle, 1 event, 2 strong), `run`, `quiet`: one byte
each; `since`, frames since the last trigger, one byte, starting at `F` and
stopping at 255; `age`, 16-bit, stopping at 511; `z`, 16-bit.

**Per sample:**

1. Clipping. If `x` is -32768 or 32767: if `state` is 0, `age` and `since`
   are set to 0; `state` becomes 2 and `quiet` 0.
2. If the sample is not a frame, it ends here.

**Per frame:**

3. Score. `c[j] = clip(rat[j], 0, C)`;
   `z = w_lo*c[0] + w_hi*c[1] + w_pair*min(c[0], c[1])`.
4. Counters. `since` increases by one. `age` increases by one; in state 0
   it stops at 125, otherwise at 511.
   A clipped sample's frame ends here.
5. In state 0:
   - if `z < T_on - P`, `age` is set to 0;
   - when the front end is ready and `since >= F`: if `z >= T_on`, `run`
     increases by one, else `run` is 0. When `run` reaches `H`: `state`
     becomes 1, `since` 0, `quiet` 0. Otherwise `run` is 0.
   The frame ends here.
6. In state 1 or 2: if `z < T_on - D`, `quiet` increases by one, else it is
   0. When `quiet` reaches `R`: `state` and `run` become 0.
7. In state 1, while `since <= W`: if `lev[j] >= A[j]` for a band with a
   level set, `state` becomes 2.

At a trigger `age` is the number of frames since the score last rose through
`T_on - P`, at most 125 (5 s). It keeps counting during the event, so a
receiver that reads it later still gets the onset by subtracting it.

**Outputs per sample:** `rat[0..1]`, `lev[0..1]`, `z`, `state`, `age`, and
two flags (ready, clipped). `z` keeps its last frame's value between frames.

**Constants chosen by the prototype's search:** `C = 48` (three octaves),
`w_lo = w_hi = 1`, `w_pair = 0`, `H = 5` (0.2 s), `P = 16`, and in the
prototype's terms `D = 0`, `R = 1`. Per-site `T_on` on the eight search
stations ran from 24 to 71.

### Differences from the prototype that the definition accepts

- The prototype ignores a run that starts inside the refractory interval
  even if it lasts beyond it. Here such a run triggers `H` frames after the
  interval ends.
- The prototype has no event state. With `D = 0` and `R = 1` the event ends
  at the first frame below `T_on`, which is the nearest equivalent.
- Levels come from scaled integers with truncating shifts, not from a
  floating-point logarithm.

The search with the compiled trigger measures what these cost.

### Memory, measured

| | bytes of RAM |
|---|---:|
| state, run, quiet, since | 4 |
| age | 2 |
| score | 2 |
| **decision** | **8** |

With the front end's 45 that is 53 static bytes against version 2's 58 and
the limit of 60 (`01-front-end.md`, *Memory and cost, measured*). In the
test and measurement builds `T_on` is a compile-time constant; reading it
from information memory comes with the product firmware.

### Finding the constants

As in *Finding the constants* above, with these changes: thresholds come
from each station's whole days, not from screened noise; the objective is
the station-average recall among settings whose pick error and declaration
delay are admissible; and since the front end takes no flag from the
decision, the stored features are exact.

### Open

1. **Accumulated excess: left out** (settled 2027-01-02). All eight
   leave-one-station-out folds under per-station thresholds chose the hold.
   A sweep of 24 accumulated-excess settings found none within the pick and
   delay limits above 0.583 station-average recall, against 0.613 for the
   hold; the one that beat the hold (0.621) declared a median 0.84 s after
   P.
2. **Release.** With the prototype's `D = 0` and `R = 1` the event state
   ends at the first frame under the threshold, so it can last tens of
   milliseconds. A receiver polling the state needs it to last; `D` and `R`
   get real values in the search with the compiled trigger.
3. **The 0.5-per-hour alarm setting.** With a per-site threshold it needs
   no constants of its own, only a second `T_on` per site. Whether the other
   constants should differ for it is not tested.
