# 08 — Results of the first evaluation (2027-01-01)

This records the first full pass of the procedure in `05-evaluation.md`:
baselines tuned, tinypicker's constants searched, and the validation part
scored once. The test stations were not read.

## Verdict

**Stop.** On the validation part at gain 2 and 1 false alarm per hour of
screened noise, tinypicker does not beat FilterPicker by the required margin,
and it is 10 points behind STA/LTA.

| Validation, gain 2, 9,995 onsets | Recall, all onsets | Refined onsets | In a coda | Median abs. pick error | Median delay |
|---|---:|---:|---:|---:|---:|
| tinypicker | 0.644 | 0.797 | 0.424 | 0.15 s | 0.36 s |
| FilterPicker | 0.632 | 0.785 | 0.364 | 0.03 s | 0.35 s |
| STA/LTA | 0.745 | 0.889 | 0.619 | 0.07 s | 0.21 s |

The three checks of the stopping rule:

| Check | Required | Got | Passed |
|---|---|---|---|
| tinypicker − FilterPicker recall | at least +3 points | +1.2 points | no |
| 95 % interval of that difference (bootstrap over 305 station-days) | above 0 | −0.7 to +2.8 points | no |
| Median absolute pick error, against FilterPicker's | no worse by more than 0.1 s | 0.15 s against 0.03 s | no |

Other views of the same look:

- **Against STA/LTA:** −10.1 points, interval −11.4 to −9.0. STA/LTA finds
  1,244 onsets tinypicker misses; tinypicker finds 233 that STA/LTA misses.
- **Per station, against FilterPicker:** CMH +6.6, STEP +1.7, ELBA −0.2,
  KIRK −22.0 points. Without STEP (82 % of the onsets): −1.2 points.
- **At the no-averaging converter noise (1.36):** the same verdict; recall
  0.649, 0.636 and 0.756.
- **By magnitude:** tinypicker and FilterPicker are level below M2 (0.52
  each); tinypicker is ahead for M2–3 (0.85 against 0.79) and behind for M3–4.

The rule allows one redesign. Whether to use it is a decision for the author;
nothing was redesigned here.

## What was compared

- **Gain:** 2, chosen because tinypicker's search-part recall was highest
  there (0.724 at gain 2, 0.712 at gain 4, 0.603 at gain 6 after one pass).
- **tinypicker:** `s=6, l=11`, slow long envelope, floor 0, clip 32, weights
  `[1, 4, 2, 0, 0, 2, −2]`, hold 5 samples, release 50, `t_off = t_on − 4`.
  Found by coordinate descent from the "sum" start (three passes, converged
  to one change in the last pass). The "rule" start reached 0.721.
- **STA/LTA:** band 3–10 Hz, STA 2 s, LTA 5 s.
- **FilterPicker:** windows 6 s, 10 s, 0.8 s; both thresholds equal.
- Each detector's threshold was re-derived on the validation noise windows.

## Search part

Recall at 1 false alarm per hour of screened noise, 38,236 onsets.

| Search part | Gain 2 | Gain 4 | Gain 6 |
|---|---:|---:|---:|
| tinypicker | 0.724 | 0.712 | 0.603 (one pass only) |
| STA/LTA | 0.748 | 0.754 | 0.744 (narrow grid) |
| FilterPicker | 0.597 | 0.625 | 0.649 (narrow grid) |

Two things stand out against the validation result:

- **tinypicker did not carry over.** It went from 0.724 to 0.644, while
  STA/LTA held (0.748 to 0.745) and FilterPicker rose (0.597 to 0.632). The
  13-point lead over FilterPicker on the search part shrank to 1 point. Either
  the seven weights fitted the eight search stations, or the validation
  stations differ in a way that hurts it (KIRK most).
- **STA/LTA was the stronger baseline throughout.** The stopping rule names
  FilterPicker only. Passing it would not have meant beating STA/LTA.

## The operating point favours detectors that fire on bursts

The screened noise windows exclude impulsive noise. A threshold set on them
does not equalise how often the detectors fire on real data. On the whole-day
sample, with each detector at its screened 1-per-hour threshold:

| Unmatched triggers per hour on whole days, gain 2 | Search (576 h) | Validation (288 h) |
|---|---:|---:|
| tinypicker | 8.4 | 8.7 |
| STA/LTA | 8.7 | 7.7 |
| FilterPicker | 2.5 | 2.3 |

"Unmatched" here excludes triggers within 120 s after an expected onset. The
rest still include earthquakes the catalogue or the visibility rule leaves
out. The whole-day runs used the thresholds from the search part.

When the thresholds are instead set to an equal rate of unmatched triggers on
the search part's whole days, the three are close:

| Search part, equal whole-day rate | Rate per hour | tinypicker | STA/LTA | FilterPicker |
|---|---:|---:|---:|---:|
| Gain 2 | about 2.4 | 0.601 | 0.589 | 0.590 |
| Gain 4 | about 3.0 | 0.653 | 0.651 | 0.618 |

This is a search-part figure with the structural settings still those tuned
at the screened operating point, so it is indicative only. It does say that
most of STA/LTA's lead, and most of tinypicker's search-part lead over
FilterPicker, comes from being allowed to fire three to four times as often
on unscreened data. The chance-match rates agree: 6–8 % for tinypicker and
STA/LTA on the search part against 2–3 % for FilterPicker.

## Pick times

FilterPicker dates onsets within a few hundredths of a second. tinypicker's
dated onset is late by 0.2–0.3 s with a spread of 0.2–0.3 s, and half of that
remains after removing its own median offset. The searched constants made
this worse than the placeholders (spread 0.01 s for FilterPicker, about 0.2 s
for tinypicker on the search part). The search optimised recall only.

## Corrections made on the way

- **Latched trigger.** With `t_off` at or below zero the trigger never
  releases in quiet, so its false-alarm rate falls again at low thresholds.
  The first search settled on such a setting with zero recall. `t_on` is now
  searched from `delta + 1` up, so `t_off` is at least 1. The first searches
  were stopped, their logs deleted and the search rerun. `02-decision.md`
  does not yet state this constraint.
- **Baseline grids.** Both baselines' best first settings lay on a grid edge.
  The grids were widened (STA/LTA: 60 settings; FilterPicker: 21) at gains 2
  and 4. The best settings are still on an edge (shortest LTA, longest rise
  time), but the gain from the widening was about 1 point for STA/LTA and
  3–4 points for FilterPicker, so a further widening would probably add
  little. Gain 6 has the narrow grid only.

## Not done

- The strong-event gate was not fitted; `strong_level` is unset in the
  constants scored.
- No constants set for 0.1 false alarm per hour.
- The gain-6 search was stopped after one pass, as gain 6 was clearly worst.
- The whole-day sample is three days per station.

## Where the numbers are

Under `~/data/tinypicker/results/`:

- `tuning/search-g{2,4,6}-n0.43/`: `baselines-fa1.jsonl`, `search-fa1.jsonl`,
  `best-*.json`, `constants-*.json`, `provenance.jsonl`
- `verdict/verdict-g2-fa1-attempt1.json`
- `unscreened/`: whole-day counts and the equal-rate comparison

To reproduce, from `python/`:

```
uv run python -m tinypicker.tune baselines --gain 2 --target 1
uv run python -m tinypicker.tune search --gain 2 --target 1 --start sum --passes 3
uv run python -m tinypicker.unscreened --part search --gain 2 --tinypicker … --stalta … --filterpicker … [--equalise 2.46]
```

`tinypicker.verdict` refuses to run again for gain 2, attempt 1: the
validation part has been looked at.
