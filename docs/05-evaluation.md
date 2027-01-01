# 05 · Evaluation

Status: draft, 2027-01-01. No scored run has been made. The choices listed under *Decisions* were
fixed by the user on 2027-01-01, before any scored run.

This document comes before the others because it holds the stopping rule: the
desktop comparison decides whether the firmware is built at all.

## The question

At the same false-alarm rate, on the same 16-bit input, does tinypicker detect
more catalogued onsets at a single station than STA/LTA and FilterPicker, and
does it date them at least as well?

## Unit of scoring: one station

ayzek's benchmarks score network alarms: several stations, association, then a
match to the catalogue. tinypicker is one station with no network, so the unit
here is a **station onset**: one catalogued event as seen at one station.

- **Expected onsets.** A catalogued event counts at a station when its
  predicted P time falls inside that station's data and the event passes a
  visibility rule in magnitude and distance: within 50 km at any magnitude,
  within 150 km from M2, within 400 km from M3, within 1500 km from M4.5.
  These are the values of bandsnet's rule (`bandsnet/src/bandsnet/catalog.py`,
  `VISIBILITY`), copied here as numbers; no bandsnet code or data is used.
- **Reference P time.** The predicted P refined on the original 24-bit
  vertical, by the method onset uses for its labels (AIC within a window
  around the travel-time prediction). Onsets whose refinement fails are scored
  for detection against the prediction with a wider tolerance, and are left
  out of the pick-time statistics.
- **Match.** A trigger matches an expected onset when the time it dates the
  onset at falls between 1 s before and 3 s after the reference P. For an
  onset whose P could not be refined the window is 2 s before to 5 s after
  the predicted P (set on 2027-01-01, when the scoring was written; the
  predictions run a median 0.75 s early on the first file built).
- **Which onsets are scored.** Those in a segment with no missing sample, at
  least 115 s after the segment's start and 10 s before its end
  (`python/src/tinypicker/score.py`). One trigger matches at most one onset
  and one onset at most one trigger.
- **Chance matches.** Detections are also reported corrected for chance, with
  the catalogue shifted by ±127, ±263 and ±391 s, as in ayzek's STA/LTA
  benchmark.
- **Later onsets.** Onsets inside the coda of an earlier event are reported
  separately from first onsets, as bandsnet does. This is where a band-wise
  decision is most likely to differ from a broadband ratio.

## False alarms

False alarms are counted per hour on noise windows.

- **Screen.** bandsnet found that unscreened "noise" held real earthquakes,
  which pushed its threshold into a useless range. A noise window is kept only
  when no catalogued event of any magnitude lies within 300 km and no 1 s rise
  of 10 dB or more in 2–16 Hz occurs over the window median. This is
  bandsnet's screen.
- **The screen's bias.** The energy criterion removes exactly the impulsive
  noise that separates a good trigger from a poor one. The unscreened
  unmatched-trigger rate is therefore reported beside the screened rate for
  every detector. The screened rate sets the operating point.
- **Changed for the second attempt (2027-01-01).** The first evaluation
  (`08-results.md`) showed how large the bias is: at the screened operating
  point the trigger and STA/LTA fired 8 to 9 unmatched triggers per hour on
  whole days, FilterPicker about 2.4. For the second attempt the operating
  point is set on whole unscreened days: each detector's threshold is the
  most sensitive one whose rate of unmatched triggers is at or below 2 per
  hour (0.5 per hour for the alarm setting), pooled over the part's whole-day
  sample. A trigger is unmatched when it is given to no expected onset and
  does not follow one within 120 s. The rate includes earthquakes missing
  from the catalogue, so it is an upper bound on false alarms. The screened
  rate is still reported.

## Metrics

1. **Recall at a fixed false-alarm rate.** Headline at 1 per hour, with the full curve from 0.1 to 10 per hour. Split into first
   onsets and later onsets, and by magnitude bin.
2. **Pick-time error** against the reference P: median, robust spread, and the
   fraction within 0.5 s, over the onsets all compared detectors found.
3. **Delay.** Time from the reference P to the sample at which the trigger is
   declared. A trigger that is accurate but late is worth less on site.
4. **Alarm state.** The "strong event" state is scored apart from detection:
   false strong alarms per station-year, and strong onsets missed. Strong
   events are few, so these are reported as counts, without a rate claim.

## Input: what the chip would see

The archive is 24-bit at 100 Hz. The chip has a 16-bit converter behind an
analog low-pass. All detectors are scored on data put through the same steps,
in this order: low-pass, divide, add noise, round and clip.

- **Low-pass.** The hardware has a two-pole analog low-pass at about 35 Hz
  before the converter (`07-analog.md`, *Aliasing*). The archive data is
  passed through a digital two-pole low-pass at the same corner first, so the
  top band sees what it would see on the device. The filter's exact response
  is taken from the circuit once its parts are chosen; until then a two-pole
  Butterworth at 35 Hz stands in, and the document is updated when that
  changes.
- **Requantisation.** `x16 = clip(round(x24 / 2^g))` to the 16-bit range, plus
  converter noise. `g` is the gain setting.
- **Converter noise.** The datasheet (SLAS491I, SD16_A SINAD table) gives
  typically 85 dB at an oversampling ratio of 1024, gain 1 and a 1 MHz
  modulator clock, which is about 13.8 effective bits per conversion. The
  noise added here is set from that figure and from how many conversions the
  firmware sums per output sample (`01-front-end.md`, *Sample rate*). The
  16-bit word is therefore an upper bound on resolution, not the resolution.
  In numbers: a conversion carries about 1.09 of its own counts of noise and
  distortion; a sample is ten conversions summed and shifted right by 3, so
  the noise is 0.43 of a sample's unit if it is white and 1.36 if it does not
  average at all. The evaluation uses 0.43 and repeats the headline at 1.36
  (`python/src/tinypicker/segments.py`). The bench measurement replaces both.
- **Gain in counts, not volts.** AFAD's instrument gains are not public, so
  the gain is defined relative to the digitiser's counts.
- **What that hides.** A count is not the same voltage everywhere. On Kandilli
  stations it is 3.2 µV with one digitiser model and 0.96 µV with another
  (`07-analog.md`). On a 3.2 µV station the settings `g` = 2, 4, 6 are
  hardware attenuations of 1, 4 and 16. On AFAD stations the conversion is
  unknown. So one `g` is not one hardware gain across the development data,
  and a constant set found at a given `g` is tied to an unknown mix of real
  gains. Results state this. The amplitude-dependent parts, the strong gate
  above all, do not carry over to a device without being set again for its
  actual gain.
- **Gain choice.** `g` is chosen on development data from 2, 4 and 6
  (dividing the 24-bit counts by 4, 16 and 64), as the trade between resolving small
  onsets and clipping on strong ones. The fraction of expected onsets below
  one count, and the fraction of samples clipped, are reported for each.
- **Sample rate.** The archive's 100 Hz samples are fed one for one. The chip
  samples at 97.66 Hz from an oscillator that is itself only good to ±2.5%
  (`03-firmware.md`), so the difference is inside the device's own tolerance
  and the archive is not resampled. For the baselines the data stays at
  100 Hz.
- **Secondary result.** The baselines are also run on the original 24-bit
  data, without the low-pass. That shows what the device's input chain costs
  by itself, and is reported beside the headline, not in place of it.
- **What the desktop cannot reproduce.** The archive holds nothing above
  50 Hz, so mains pickup and other energy that would fold down from 49 to
  98 Hz on the device is absent here. That is covered on the bench
  (`07-analog.md`, test 3), not by this evaluation.

## Baselines

STA/LTA and FilterPicker are run with the **ayzek binary**, not reimplemented
and not vendored.

- **Version.** The v1.0.0 release binary, SHA-256
  `a40e7d23a1dfca7a4a2baf38b4b93c11056241d34d61aa046d703279a1da6899`. Checked
  on 2027-01-01: this release has both `--detector stalta` and
  `--detector filterpicker`, with their parameter options.
- **Input.** The requantised data is written back as miniSEED so the binary
  reads it as it reads any replay. Found by trying it (2027-01-01,
  `python/src/tinypicker/baselines.py`):
  - the binary does not advance on a vertical alone, so the two horizontals
    are written as zeros. Both baselines use the vertical only;
  - it needs its models folder even for detectors that use no model;
  - the segments of a station are laid one after another on an artificial
    time line with 300 s between them. A gap restarts the binary's filters
    and averages, as a reset restarts the trigger, so each segment is
    detected on its own by all three detectors.
- **Per-station triggers.** The `--record FILE` output. Its `D` lines are the
  station processors' own detections, written before the network stage
  combines stations: station, window start, declaration time, the detector's
  value at the trigger, and the onset time. Checked on 2027-01-01 by running
  both detectors on ayzek's half-hour demo replay (7 stations): 51 detections
  for FilterPicker and 35 for STA/LTA at their defaults, each with an onset
  and a declaration time. The network stage's alarms are ignored.
- **Options that must be set the same for every detector.**
  - `--retrigger`: ayzek allows one trigger per station per 15 s by default.
    Onsets inside codas are scored separately here, so this interval decides
    what the baselines can find. It is set to 5 s for all three detectors,
    which is also tinypicker's refractory time. ayzek uses 5 s for its
    transformer for the same reason: an aftershock 5 to 15 s into a coda can
    still trigger.
  - `--no-pick`: detector only. The picker and magnitude stages are not
    needed and only cost time.
- **A threshold sweep is a rerun.** The retrigger rule makes the triggers
  depend on the threshold, so the triggers at one setting cannot be derived
  from a run at another. Each setting of each baseline is its own run. They
  are cheap: ayzek measures microseconds per station per step for both.
- **Tuning.** Each baseline is tuned on the same development split, to the
  same operating false-alarm rate, as tinypicker's search. For STA/LTA the
  grid of `09-sta-lta.md` (band, STA, LTA, on level, vertical only). For
  FilterPicker its windows and two thresholds, starting from the published
  defaults and Earthworm's doubled windows. A baseline left at defaults while
  tinypicker is tuned would not be a fair comparison.
- **Arithmetic.** The baselines stay in floating point. tinypicker is scored
  from the integer reference that the C reproduces bit for bit, so its desktop
  score is the device's score.

## Data

All development data is AFAD (network TU) continuous data already on disk,
with the EMSC catalogue at
`/mnt/port/catalogs/turkey_emsc_m1_19980101_20261228.csv`.

- **Not used.** ayzek's held-out pools (Greece and New Zealand from
  2023-01-01, KO from 2026-08-30) are not read for any purpose.
- **Catalogue completeness.** Events below M2 appear in bulk only from 2024.
  Development and test periods are taken from 2024 onward, so that "noise" is
  not full of uncatalogued small events.
- **Splits.** Three parts, separated by station and by time:
  - *search*: tinypicker's weights are found here, and the baselines' grids
    are run here;
  - *validation*: operating points are selected here, and the stopping rule is
    applied here;
  - *test*: stations and a period that appear in neither of the others,
    chosen from metadata and availability only, and not read before the
    freeze.
- **tinypicker's own split.** bandsnet's store and held-out definition are
  not reused, so tinypicker's test does not depend on data another project
  scores first.

### The split

Fixed by the user on 2027-01-01, before any waveform was opened for
tinypicker.

| part | stations | period | station-days | expected onsets |
|---|---|---|---:|---:|
| search | BKES DURS PURS DEMI MANT BAND KAND SEMS | 2024-05-01 .. 2025-09-30 | 2,522 | 39,266 |
| validation | STEP CMH ELBA KIRK | 2025-10-01 .. 2026-01-31 | 327 | 10,302 |
| test | AKHS VIZE KURT | 2026-02-01 .. 2026-08-19 | 389 | 2,406 |
| test, other region | DYDN GEVA TVAN VMUR (Van) | 2026-01-04 .. 2026-04-19 | 420 | 563 |

- **Separation.** No station is in two parts. The search, validation and test
  periods do not overlap. The Van stations are a different region and are
  reported apart from the main test.
- **Excluded from every part:** 2025-04-16 .. 2025-04-30 at every station.
  That is bandsnet's Marmara test week and the noise week before it, which
  bandsnet had not scored when this split was made.
- **How the numbers were obtained.** From file names on the data drive
  (`/mnt/port/data/stations/<STA>/`, each file taken as 21 days from the date
  in its name), station coordinates (`ayzek_code/models/stations.csv`) and the
  catalogue, with the visibility rule above. No waveform was read. Some files
  hold fewer than 21 days and files have gaps, so the true figures are lower.
  They are recounted from the data when each part is built; the test parts
  are recounted only after the freeze.
- **The test parts are closed.** No tinypicker code reads the test stations'
  files, in any period, before the freeze tag. The loader enforces this from
  its first version.

Known weaknesses of this split, accepted with it:

- **Validation is mostly one station.** STEP, inside the Sındırgı aftershock
  zone, supplies 8,462 of the 10,302 expected onsets. The stopping rule is
  applied on the whole validation part as stated below; the same numbers are
  also reported without STEP, and a result that holds only with STEP is said
  to do so.
- **The test is mostly one station.** AKHS supplies 1,935 of 2,406. VIZE and
  KURT have 215 and 256, too few for a tight interval on a 3-point margin.
  The test is reported per station as well as pooled.
- **The search leans on one sequence.** PURS, DEMI and DURS, near Sındırgı,
  supply about two thirds of the search onsets.
- **Van's sample rate is unknown.** The 2011 Van data was recorded at 50 Hz.
  The rate of the 2026 files cannot be checked before the freeze. If it is not
  100 Hz, the Van part is dropped and that is reported as a deviation.
- **Overlap with bandsnet's development data.** The search and validation
  parts use stations and periods that bandsnet trained and validated on. The
  two projects' results are therefore not independent samples.

## The store

Agreed on 2027-01-01. The data is not held as whole days (about 49 GB per
gain for the search part) but as windows, built once from the archive by
`python -m tinypicker.store`:

- **Event segments:** 120 s before to 150 s after each expected P, merged
  where they overlap. The 120 s lead-in is longer than the longest settling
  time of the long envelope (41 s).
- **Noise segments:** 10-minute windows with a 120 s lead-in, taken from a
  10-minute grid in a fixed pseudo-random order: one per station-day in the
  search part, two in validation. A window is kept when it has no missing
  sample, no catalogued event of any magnitude within 300 km whose signal
  reaches it, and no 2-16 Hz burst of 10 dB or more.
- **The burst test is tinypicker's own, after bandsnet's.** The level is the
  RMS of the 2-16 Hz band in 1 s windows every 0.1 s, and the test is its
  maximum over the window's median. bandsnet sums three sub-bands; this uses
  one.
- **What is stored:** the vertical component in digitiser counts, with the
  day's median removed and the 35 Hz low-pass applied, rounded to integers,
  and a mask of missing samples. Requantising to a gain is done when the
  store is read, so one store serves all gains.
- **Offset.** The day's median is removed because a digitiser's offset can be
  a large share of the 16-bit range after division, and the device would not
  see it: its input is the sensor's output, not the digitiser's.
- **Reference P:** the predicted P refined by an AIC pick on the 1-45 Hz
  band-passed vertical, within 2 s before and 3 s after the prediction,
  accepted when the second after is at least twice the RMS of the second
  before (copied from bandsnet).
- **In a coda:** an onset is marked so when an earlier visible event's
  predicted coda reaches its P.
- **Whole days** for the unscreened false-alarm rate are not in this store
  yet; they are a later, separate build of a few days per station.
- **Resumable:** one output file per archive file, written under a temporary
  name and renamed when complete. A restart skips finished files. Each run
  appends a provenance record (arguments, parameters, commit, versions, the
  catalogue's hash, each input's hash).
- **Not used near file edges:** an onset within 120 s of the start of an
  archive file has a short lead-in, since the samples before it are in the
  previous file. Its segment is kept, and the scoring leaves out onsets whose
  lead-in is incomplete.

## Uncertainty

The search is deterministic, so there are no seeds to average. Uncertainty
comes from the data:

- Recall differences between detectors are paired (the same onsets), with a
  bootstrap over station-days for the interval.
- False-alarm rates carry a Poisson interval from the noise hours scored.

## Stopping rule

Applied once, on the validation split, after tuning all three detectors.

- **Continue** to firmware when tinypicker's recall at the headline
  false-alarm rate exceeds FilterPicker's by at least `X` points, with the 95%
  interval of the paired difference above zero, and its median pick-time error
  is no worse than FilterPicker's by more than 0.1 s. `X` is 3 points.
- **Stop** otherwise. The result is written up as it stands.
- **One revision allowed.** If the first attempt fails, one redesign of the
  decision stage is permitted, described in writing before it is run. After
  that the rule is final. This limits how often the validation split is used
  to choose.

### Second attempt

The first attempt ended in "stop" (`08-results.md`). The redesign is
described in `09-redesign.md`. For it, by the user's decision of 2027-01-01:

- **The bar is the better baseline.** tinypicker's recall must exceed that of
  whichever of STA/LTA and FilterPicker has the higher recall on the
  validation part, by at least 3 points, with the 95% interval of the paired
  difference above zero.
- **Operating point:** 2 unmatched triggers per hour on the validation
  stations' whole days (see *False alarms*), thresholds re-derived there for
  all three detectors, structural settings from the search part.
- **Pick time:** median absolute pick error no worse than FilterPicker's by
  more than 0.1 s, unchanged.
- **Declaration delay:** during the search, a setting is admissible only when
  its median delay from the reference P to the declaration is at most 0.5 s.
  Added by the user's decision of 2027-01-01, after the prototype's first
  search chose a setting that declared a median 1.3 s after P
  (`09-redesign.md`). The delay is reported for every detector.
- **Headline:** pooled recall on all expected onsets decides; the average
  over stations is reported beside it.
- The rule is final after this attempt.

**Changed on 2027-01-01, before validation was read again: equivalence, not
superiority.** The first evaluation and the ayzek manuscript both say that a
trigger of a dozen constants on amplitude ratios should not be expected to
beat a tuned STA/LTA; the claim worth testing is that it matches one on a
2 KB chip. The criterion that replaces the 3-point margin:

- **Equivalent** when the 90% interval of the paired difference in recall
  (tinypicker minus the better baseline, bootstrap over station-days) lies
  inside plus or minus 10% of the scored onsets, that is within 10 recall
  points. This is two one-sided tests at 5% with the ayzek manuscript's
  margin (its equivalence endpoint: "a margin of 10% of the scorable
  events").
- **Ahead** when that interval lies above zero. **Behind** when it lies below
  zero and not inside the margin.
- **Continue** to the product firmware when tinypicker is equivalent or
  ahead and the pick-time condition holds. **Stop** otherwise.
- Recall against the rate of unmatched triggers is reported as a curve for
  every detector (0.5, 1, 2, 4 and 8 per hour), so that no single operating
  point carries the result. The rate of 2 per hour decides.

The margin is wide: 10 points. A result inside it says the two are not far
apart, and the difference and its interval are reported with it.

**Changed on 2027-01-01, before validation was read again: one threshold per
station.** The leave-one-station-out check on the search part
(`09-redesign.md`) showed that a single threshold set on the pooled rate does
not hold the operating point on any one station: one noisy station (PURS)
set the threshold for all eight, ran at about 16 unmatched triggers per hour
itself, and left the others at 0.03 to 0.4. The same holds for the
baselines. By the user's decision:

- Every detector gets **one threshold per station**, the most sensitive one
  whose rate of unmatched triggers on that station's own whole days is at or
  below 2 per hour. On the validation part the thresholds come from the
  validation stations' own whole days.
- Every other constant is shared by all stations and comes from the search
  part, as before.
- A threshold that the detector's score exceeds for more than a quarter of
  the time is refused: there a trigger latches and fires rarely, which would
  pass for a low rate.
- This matches deployment: a chip sits at one site and carries its own
  threshold, set from a stretch of that site's record.
- Pooled recall on all expected onsets still decides, now with per-station
  thresholds; the station average is still reported.

**How the second attempt is scored** (written 2027-01-02, before validation
was read again):

- `tinypicker.compiled` searched the trigger's constants on the search part
  with the compiled trigger. `tinypicker.tune2` tunes the structural settings
  of ayzek's STA/LTA and FilterPicker there under the same rule (one
  threshold per station at 2 unmatched triggers per hour, settings compared
  by recall averaged over stations), through the ayzek release binary.
- `tinypicker.verdict --part validation --allow-validation` is the look. It
  takes those settings, sets every detector's thresholds on the validation
  stations' whole days at each rate of the curve, scores the validation event
  segments, picks the better baseline at 2 per hour by pooled recall, and
  applies the rule above. It runs once; it refuses when its result exists.
  `--part search` runs the same code on the search part as a rehearsal.
- **STA/LTA reset.** ayzek's STA/LTA resets a trigger below a second ratio,
  1.5 in the first attempt. A per-station threshold can be wanted below
  that, so the threshold is searched down to 1.05 and the reset is the lower
  of 1.5 and halfway between 1 and the threshold.
- **Latched thresholds and the baselines.** The refusal of a threshold that
  is exceeded for more than a quarter of the time is applied to tinypicker,
  whose tool reports the time spent in an event. The ayzek binary does not
  report it, so for the baselines every rate tried during the search for a
  threshold is recorded instead, and a rate that fails to fall as the
  threshold rises would show there.
- **Validation whole days.** Ten per station (`tinypicker.wholedays --part
  validation --days 10`), as on the search part; a station with fewer
  complete days uses what it has.

## Freeze and test

1. The method, the gain, the operating points of all three detectors and the
   scoring code are frozen with a tag.
2. The test split is fetched or opened after the tag, scored once, and
   reported whatever it shows.
3. A bug found after the test is reported as a deviation with both results.

## Running it

- No run starts without a go. Heavy runs go to `server`.
- Every stage writes its results in pieces and skips finished pieces on
  restart, so an interrupted run resumes without losing work. Each stage's
  document says how to resume it.
- Every generated dataset writes a provenance record (arguments, parameters,
  commit, versions, input hashes) and exits nonzero when it produces nothing.
- Downloads and generated data live outside the repository, under
  `~/data/tinypicker`, overridable with `TINYPICKER_DATA`.

## Decisions

Fixed by the user on 2027-01-01:

| | |
|---|---|
| visibility rule | bandsnet's values, copied as numbers |
| match tolerance | 1 s before to 3 s after the reference P |
| headline false-alarm rate | 1 per hour |
| gain settings | g = 2, 4, 6 |
| split | tinypicker's own; stations and periods under *The split* |
| stopping margin | 3 recall points |
| data root | `~/data/tinypicker` |
| retrigger interval, all detectors | 5 s |

For the second attempt, fixed by the user on 2027-01-01:

| | |
|---|---|
| bar | the better of STA/LTA and FilterPicker |
| operating point | 2 unmatched triggers per hour on whole unscreened days; 0.5 for the alarm setting |
| headline | pooled recall decides; station average reported |
| criterion | equivalence with the better baseline: 90% interval of the paired difference within ±10 recall points (changed from a 3-point lead, same day) |
| pick-time allowance | unchanged: 0.1 s |
