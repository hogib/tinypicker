# 09 · Redesign

Status: 2027-01-01. The proposals under *For the author to decide* were
accepted by the user on 2027-01-01 and are recorded in `05-evaluation.md`.
The front end and decision below are still proposals, to be settled by the
prototype. This describes the one redesign that the stopping rule allows after the first
evaluation (`08-results.md`). No exact definition is given yet: the proposal
is to prototype in floating point first and write the integer definition only
when the prototype shows a gain. Everything below was measured on the search
part; the validation part has not been read again.

## What the diagnostics found

All numbers: search part, gain 2, recall on all expected onsets at 1 false
alarm per hour of screened noise (`python -m tinypicker.diagnose`).

**The loss to STA/LTA is in the band filter.** A floating-point STA/LTA moved
step by step towards the version 2 front end:

| Step | Recall |
|---|---:|
| Butterworth 3–10 Hz, squared, 2 s / 5 s (the tuned STA/LTA) | 0.752 |
| rectified instead of squared | 0.752 |
| one-pole difference band 4.6–11 Hz (version 2's band 1) | 0.710 |
| power-of-two time constants 1.28 s / 5.12 s | 0.703 |
| levels in 1/8 octave | 0.692 |

**The compiled trigger agrees.** Set up as a one-band STA/LTA it reaches
0.708. With all seven searched weights it reached 0.724: the learned
combination added 1.6 points.

**Two one-pole stages per edge recover the loss.** Shifts only:

| Band | 1 stage | 2 stages | 3 stages |
|---|---:|---:|---:|
| high-pass 4.6 Hz, low-pass 11 Hz | 0.710 | 0.747 | 0.756 |
| high-pass 2.1 Hz, low-pass 11 Hz | 0.690 | 0.744 | 0.755 |
| high-pass 2.1 Hz, low-pass 4.6 Hz | 0.654 | 0.712 | 0.716 |

**The low-pass on the top edge is what matters.** Bands that let energy above
11 Hz through score 0.53 to 0.67. A band split off by subtraction alone
(`h − highpass(h)`) leaks it and scored 0.669 where real low-pass stages gave
0.747.

**Other findings.**

- Slowing the long envelope during an event beats holding it, in every pair
  tried, mostly in codas.
- A short envelope of 0.64 s behind the sharper band keeps recall (0.735) and
  brings the pick spread down to 0.13 s, from 0.21 s at 2 s.
- With levels in 1/8 octave a single band cannot reach the operating point:
  the threshold sits only five or six steps above a ratio of 1, and the
  nearest step gave 0.20 false alarms per hour and 0.713. Either finer levels
  or a score summed over several bands is needed.
- On whole unscreened days the version 2 trigger and STA/LTA fire 8 to 9
  unmatched triggers per hour at the screened operating point, FilterPicker
  about 2.4. The search chose the shortest hold allowed (5 samples) because
  screened noise has no bursts.

## Proposed front end

```
x
 |  high-pass 2.1 Hz, two stages          a   (shift 3, twice)
 |  low-pass 11 Hz, two stages            m = 2.1–11 Hz   (shift 1, twice)
 |  high-pass 4.6 Hz, two stages on m     hi = 4.6–11 Hz  (shift 2, twice)
 |                                        lo = m − hi     (2.1–4.6 Hz)
 |                                        top = a − m     (what the low-pass removed)
 v
three bands: lo, hi, top;  envelopes and ratios as in version 2
```

A high-pass stage is `v − smoother(v)`. Measured as plain STA/LTA bands
(2 s / 5 s): `m` 0.744, `hi` 0.742, `lo` 0.738, `top` 0.627.

- **Three bands, not four.** `lo` and `hi` are each as good alone as the
  tuned STA/LTA's band. `top` is weak alone and is kept as evidence against
  bursts, to be given a negative or zero weight by the search.
- **Long envelope slowed during an event.** The hold mode is dropped.
- **Rectification stays.** It cost nothing.
- **Level steps: open.** 1/8 or 1/16 octave; the prototype decides.

**Rough budget, not measured.** Six smoother states instead of four, three
bands of envelopes instead of four: about 44 to 48 bytes against version 2's
47, and about the same number of 32-bit shifts per sample. The real figures
come from `make check` once the C exists.

## Proposed decision

- **Terms.** `c_lo`, `c_hi`, `c_top` and one pair term `min(c_lo, c_hi)`:
  four weights instead of seven.
- **Duration.** Open between the present rule (`z ≥ T_on` for `H` samples,
  with `H` searched up to about 1 s) and an accumulated excess as in
  FilterPicker (the sum of `z − T_on`, floored at zero, reaching a level).
  The second needs one 16-bit accumulator in place of the run counter.
- **Onset time.** A second, lower threshold `T_pre`. While idle, the age
  counter restarts whenever `z < T_pre`; at the trigger it holds the time
  since the score last rose through `T_pre`. No extra RAM, one constant.
- **Strong gate, clipping, release, refractory:** unchanged.

## Proposed objective for the search

- **Thresholds set on whole unscreened days**, at a fixed rate of triggers
  that match no expected onset and do not follow one within 120 s. The
  screened rate is still reported.
- **Recall averaged over stations**, so one station's swarm does not decide
  the constants. The pooled figure is still reported.
- **Pick error as a condition**: a setting is admissible only when its median
  absolute pick error, after its own median offset, is within 0.1 s of
  FilterPicker's on the search part.
- **Leave-one-station-out check** on the search part before validation is
  read: the constants are searched on seven stations and scored on the
  eighth, eight times. A large drop says the design does not transfer, and
  costs no look at validation.
- **A larger whole-day sample.** Three days per station is 576 h on the
  search part; ten would make the thresholds steadier. Build time is about
  20 s per station-day.

## Order of work

1. Floating-point prototype of the front end and decision above, scored on
   the search part under the new objective, against both baselines tuned the
   same way.
2. Leave-one-station-out check.
3. Only if the prototype is ahead: exact definition (arithmetic version 3) in
   `01-front-end.md` and `02-decision.md`, then the Python reference, the
   expected checksums and the C, as `04-bit-exactness.md` requires.
4. `make check`, search with the compiled trigger, then validation, attempt 2.

If the prototype is not ahead of the better baseline on the search part at
the whole-day operating point, the honest outcome is to stop without using
attempt 2.

## Decided

Accepted as proposed by the user on 2027-01-01; recorded in
`05-evaluation.md`, *Second attempt*.

1. **The bar.** FilterPicker as written, or the better of the two baselines.
   Proposed: the better of the two.
2. **The operating point for the verdict.** Screened noise as written, or
   whole unscreened days. Proposed: whole days. It needs a whole-day sample
   of the validation stations for the thresholds (three days per station
   exist and were scored once, with thresholds from the search part).
3. **The rate.** Proposed: 2 unmatched triggers per hour, pooled over the
   part's whole days, with 0.5 per hour as the alarm setting. These include
   earthquakes missing from the catalogue, so they are not pure false alarms.
4. **The headline.** Pooled recall as written, or the station average.
   Proposed: keep pooled for the verdict, report both.
5. **The margin and the pick-time allowance.** Proposed: unchanged (3 points,
   interval above zero, 0.1 s).

## What happened (2027-01-01 and 02)

All figures are on the search part at gain 2, 38,236 scored onsets, 80 whole
days (1,920 h). None touches validation.

**Prototype, pooled threshold.** With one threshold for all stations at 2
unmatched triggers per hour, the floating-point prototype matched the tuned
floating-point STA/LTA (difference −0.0 points, 90% interval −1.2 to +1.2).
The leave-one-station-out check then showed that the pooled threshold does
not hold the operating point on any station: PURS set it, ran at about 16
per hour itself, and left the others at 0.03 to 0.4. The rule was changed to
one threshold per station (`05-evaluation.md`, *Second attempt*).

**Prototype, per-station thresholds.**

| | station average | pooled | pick error | delay |
|---|---:|---:|---:|---:|
| prototype, all stations in the fit | 0.613 | 0.618 | 0.08 s | 0.46 s |
| prototype, each station held out in turn | 0.596 | | | |
| STA/LTA, best of 70 settings (Butterworth 2–10 Hz, 3 s / 5 s) | 0.579 | 0.575 | 0.11 s | 0.20 s |

- Six of eight folds chose the same constants. All eight gave the top band
  weight zero and chose the hold rule.
- Any weight on the top band cost about 3 points. The band was dropped.
- Accumulated excess: no setting within the pick and delay limits got above
  0.583. It was left out.
- The STA/LTA's best setting is on the edge of its grid at the longest STA;
  the gain from 2 s to 3 s was 0.4 points.

**Integer version 3, compiled.** The C trigger at the prototype's constants
scored 0.607 station average and 0.613 pooled: half a point under the
floating-point prototype. A coordinate descent over eleven constants (two
passes, 77 settings) changed only the release (margin 16, one frame) and
ended at:

| unmatched per hour, per station | tinypicker pooled | station average | STA/LTA pooled | station average |
|---:|---:|---:|---:|---:|
| 0.5 | 0.392 | 0.426 | 0.373 | 0.412 |
| 1 | 0.512 | 0.527 | 0.478 | 0.498 |
| 2 | 0.613 | 0.609 | 0.575 | 0.579 |
| 4 | 0.691 | 0.670 | 0.651 | 0.639 |
| 8 | 0.737 | 0.691 | 0.722 | 0.693 |

At 2 per hour the paired difference is +3.8 points, 90% interval +3.2 to
+4.4, on 2,125 station-days. tinypicker's pick error is 0.08 s against
0.11 s; it declares a median 0.48 s after P against 0.20 s.

Constants: `s = 7`, `l = 10`, `floor = -64`, `clip = 48`, `w_lo = w_hi = 1`,
`w_pair = 0`, `H = 5`, `P = 16`, `D = 16`, `R = 1`; per-station `T_on` 24 to
72. Budget: 1,346 bytes of code, 94 of 128 bytes of RAM, 2,540 cycles per
sample.

**What this does not show.** Both detectors were tuned and compared on the
same stations, and tinypicker had more settings to choose from; the
held-out prototype figure (0.596) is the fairer one to set against 0.579.
The STA/LTA here is a floating-point stand-in for ayzek's, which agreed with
it to half a point at the screened operating point. FilterPicker has not
been run at this operating point. Validation is untouched.
