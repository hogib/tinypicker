# 00 · Overview

Status: draft, 2027-01-01. Nothing here is implemented. Items marked
**(verify)** are from memory and must be checked against the datasheet or the
tool before they are relied on.

## What tinypicker is

An earthquake trigger that runs on a TI eZ430-F2013 (MSP430F2013). It reads the
vertical component of a seismometer, decides sample by sample whether an event
has started, and raises an alarm pin. It needs no host. When a host is present
at the station, the same state is forwarded to SeedLink.

## The claim to test

A trigger with a learned decision, small enough for this chip, detects more
events at the same false-alarm rate than STA/LTA and FilterPicker, and dates
their onsets at least as well.

Everything else in the project depends on this. It is tested on the desktop
before any hardware is built (`05-evaluation.md`). If the margin over
FilterPicker is absent, the project stops there: what would remain is a
classical trigger on a microcontroller, which is not worth a paper.

## What it is not

- Not a locator and not a magnitude estimator. Those stay with ayzek.
- Not a replacement for ayzek at a station that can run it. A Raspberry Pi
  runs ayzek's transformer, which will outperform anything that fits here.
- Not a forecasting or precursor tool.

## Why it might be worth having

1. The research result, if the claim holds: detection quality at about three
   orders of magnitude less memory than ayzek's Raspberry Pi deployment.
2. Independence: the alarm pin works with no operating system, storage or
   network, and the chip starts in milliseconds.
3. Cost and power. This counts only with a cheap sensor (a geophone). On a
   broadband seismometer the chip's price is irrelevant.

## System

```
sensor (vertical) -> buffer + attenuator -> F2013 ADC
                                             |  band filters, envelopes   (01)
                                             |  decision, amplitude gate  (02)
                                             v
                               alarm pin  +  status message (serial)
                                                  |
                                   optional host daemon -> SeedLink        (06)
```

- **Sensor.** The first installation taps a broadband seismometer in parallel
  with the station's digitiser. That is a testbed: the station's own 24-bit
  recording of the same motion is the reference. The tap needs a
  high-impedance buffer, so the main recording is not disturbed, and an
  attenuator, because the sensor's output range is far above the converter's.
  The product case is a geophone.
- **Alarm, not only detection.** A trigger on every small event is useless on
  site. The status carries at least two states, "event" and "strong event",
  the second from an amplitude gate on the first seconds.
- **Host.** Optional. A daemon on the station's Raspberry Pi turns the status
  byte into a miniSEED channel on the station's SeedLink server. It must send
  a record at each state change without waiting for the record to fill;
  otherwise a low-rate channel delivers the alarm late.

## Constraints

| | value | consequence |
|---|---|---|
| flash | 2 KB | no weight loader, no operator dispatch: generated constants and one fixed function |
| RAM | 128 B | a few bands of filter state and envelopes, plus the stack |
| multiplier | none listed | filter coefficients and model weights are powers of two, applied as shifts |
| converter | one 16-bit sigma-delta, about 13.8 effective bits per conversion | vertical component only; the gain decides which events are resolved |
| serial | no hardware UART | status message is bit-banged |
| `int` | 16 bits on the target, 32 on the desktop | explicit `stdint` types everywhere; golden vectors also run on the target or a simulator |

The chip figures were checked against TI's datasheet (SLAS491I) and product
page on 2027-01-01; the details are in `01-front-end.md`.

Flash is expected to be the binding limit. The build fails when code size or
RAM use exceeds its budget, from the first commit that compiles for the chip.

## Method in one paragraph

The front end is integer from the start: a small bank of recursive band
filters with a short and a long envelope per band. The decision is a
combination of those band features with power-of-two weights. The weights are
found on features computed by the integer front end over the archive, so the
model never sees a feature the chip would not produce. With about ten weights
from a small set, a direct search on the scoring metric is feasible and is
compared with fitting a logistic loss and rounding.

## Stack

- `firmware/`: C, no library, static memory. Front end, decision, MSP430 main
  with the converter interrupt and the serial output.
- `host/`: a replay harness that feeds files of raw 16-bit samples through the
  same C source.
- `python/`: a uv project. Requantises the archive's vertical channel to 16
  bits at the chosen gain, holds the integer reference that the C must
  reproduce bit for bit, runs the search, writes the C header of constants,
  and scores.
- Compiler `msp430-gcc`; flashing and simulation with `mspdebug` **(verify
  both for the eZ430-F2013 stick)**.

The pattern is that of sonar_edge (Python integer reference, C reproducing it
bit for bit, no dependencies, static memory), with code generation in place of
a runtime and constraint-aware fitting in place of post-training quantisation.

## Evaluation in brief

- Metric: recall at a fixed false-alarm rate per hour, and pick-time error.
- Baselines: ayzek's STA/LTA (`ayzek_code/docs/impl/09-sta-lta.md`) and
  FilterPicker (`18-filterpicker.md`), in floating point as they are, on the
  same replays. Shrinking them to fit the chip would make the comparison
  easier and less honest.
- Data: development data only. ayzek's held-out pools are not touched. A
  held-out set for tinypicker is chosen and frozen before any test scoring.

## Risks

- **No margin over FilterPicker.** It is already good and already cheap, and
  bandsnet's band inputs alone did not beat broadband. This is the stopping
  rule above.
- **Flash.** The front end, decision, converter handling and serial output may
  not fit in 2 KB. Checked early by compiling a skeleton.
- **Dynamic range.** At 16 bits the smallest events fall below one count at
  any gain that leaves room for strong motion. The offline evaluation must use
  the requantised data, not the 24-bit archive.
- **Noise screen.** bandsnet found real earthquakes inside its "noise"
  windows, which distorted the false-alarm threshold. The same screen is
  needed here.

## Open decisions

1. Sensor model for the testbed tap. It sets the voltage levels and the gain.
2. Number of bands, sample rate and the false-alarm rate at which recall is
   reported.

Decided 2027-01-01: the licence is GPL-3.0-or-later (`LICENSE`); the baselines are run
with the ayzek binary, not vendored (`05-evaluation.md`).

## Related work, not yet read

A name check on 2027-01-01 surfaced work in the same niche under other names:
SeismicSense, LightEQ, "Earthquake detection with tinyML" (Clements, SRL 2023)
and EL-Picker. These come from search snippets only. None is cited and no
novelty claim is made until they have been read in full.

## Documents

| | |
|---|---|
| `00-overview.md` | this file |
| `01-front-end.md` | band filters, envelopes, fixed-point formats, RAM budget |
| `02-decision.md` | features, weight constraints, the search, the amplitude gate, states |
| `03-firmware.md` | converter setup, interrupt timing, serial output, flash budget, build |
| `04-bit-exactness.md` | Python reference, golden vectors, the 16-bit `int` trap, simulator runs |
| `05-evaluation.md` | data, requantisation, noise screen, metric, baselines, freeze, stopping rule |
| `06-host-seedlink.md` | status message format, daemon, miniSEED channel, flushing |
| `07-analog.md` | buffer, attenuator, gain choice, the geophone variant |
