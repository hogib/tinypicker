# 07 · Analog

Status: draft, 2027-01-01. Nothing here is built or measured. No component is
chosen. Items marked **(verify)** have not been checked.

This document covers the path from the seismometer's output to the chip's
converter pins for the testbed: a tap on a broadband station, in parallel
with its digitiser. The geophone variant is outlined at the end.

## Sources

- Kandilli's station metadata for every HHZ channel of network KO, queried
  from its station service on 2027-01-01.
- Güralp's operator's guides for the CMG-6T, CMG-3T, CMG-3ESP and the DM24
  Mk3 digitiser, read by a search agent on 2027-01-01. I have not read them
  myself; the figures below are as it reported them.
- The chip's datasheet (SLAS491I).

## What the testbed stations are

All 154 KO stations with an open HHZ channel use Güralp sensors.

| sensor | stations | sensitivity in the metadata, V per m/s |
|---|---:|---|
| CMG-6T | 51 | 2400 |
| CMG-3T | 63 | 6000 (45), 2000 (8), 1500 (8), 3000 (2) |
| CMG-3ESP, 3ESPC | 39 | 6000 (25), 3000 (9), 2000 (5) |
| CMG-40T | 1 | 1600 |

| digitiser | stations | microvolts per count, from the metadata |
|---|---:|---:|
| CMG-DM24 Mk3 | 89 | 3.2 |
| CMG-CD24 | 51 | 0.96 |
| CMG-DM24 Mk2 | 12 | 1.27 |
| Minimus | 2 | 2.5 |

The microvolt figures are the channel's overall scale divided by the sensor
sensitivity. They are consistent within each digitiser model to a few
percent, which supports reading the number in the sensor description as
volts per m/s.

## What the sensor puts out

From Güralp's guides:

| | CMG-3T | CMG-3ESP | CMG-6T |
|---|---|---|---|
| velocity output | differential | balanced differential | two legs, + and − |
| full scale | ±20 V differential | not found | ±10 V, per leg presumably |
| standard sensitivity | 1500 V per m/s differential (2 × 750) | 2 × 750 | 2 × 1200 |
| clip at standard sensitivity | 13 mm/s | not found | not found |
| vertical output pins | A (+), B (−), N (ground) | A, B, N | A, B, N |
| supply | 10–36 V | 10–36 V | 10–36 V |
| output impedance | not found | not found | not found |

- **Where to tap.** The 3T and 3ESP guides say the breakout box's connectors
  carry the same pins as the sensor connector. The tap goes there, on pins A,
  B and N, without cutting the cable to the digitiser. For the 6T the guide
  lists a breakout box as an option and does not say this.
- **What the digitiser presents.** The DM24 Mk3's inputs are 1 MΩ with 10 nF.
- **Most KO sensors are higher-gain than standard.** At 6000 V per m/s a
  ±20 V output clips at 3.3 mm/s.

## What the chip accepts

From the datasheet:

- ±500 mV differential at gain 1, and the input should stay within 80% of
  that: ±400 mV.
- Each input pin must stay between ground and the supply. The chip runs from
  a single supply of about 3 V, so **the pins cannot go negative**.
- Input impedance about 200 kΩ, and it is a switched input, not a steady
  resistance.

The sensor's legs swing ±10 V about ground. So the front end has three jobs:
divide the signal down, shift it to sit in the middle of the chip's supply,
and drive the converter from a low impedance.

## Circuit, in blocks

```
sensor A ──[ R series ]──┬── divider to mid-supply ── buffer ── low-pass ── A2+
sensor B ──[ R series ]──┬── divider to mid-supply ── buffer ── low-pass ── A2−
sensor N ───────────────────── tinypicker analog ground
```

1. **Series resistors at the tap, first.** A large resistor in each leg,
   placed at the tap point, before any other part. Whatever fails in the
   tinypicker box, the station's signal line then sees at worst that
   resistance to ground. Proposed: 1 MΩ per leg, the same as the digitiser's
   own input, so the added load is of the order the sensor already drives.
   Whether that is small enough depends on the sensor's output impedance,
   which the guides do not give **(verify, by measurement if need be)**.
2. **Divider to mid-supply.** The series resistor and a second resistor to a
   mid-supply reference set the attenuation and move the signal into the
   chip's range in one step.
3. **Buffer.** One amplifier per leg, so the converter's switched input is
   driven from a low impedance. With megohm sources it needs very low input
   current and low noise between 1 and 50 Hz. The part is chosen later, from
   datasheets read at that point.
4. **Low-pass before the converter.** See *Aliasing* below.

### Attenuation

After the firmware's scaling, the 16-bit word spans ±400 mV at the pins, so
one step of the word is 12.2 µV there.

| attenuation | full scale at the sensor | one step at the sensor | clip, 6000 V per m/s sensor | clip, 2400 (CMG-6T) |
|---:|---|---:|---:|---:|
| 1 | ±0.4 V | 12 µV | 0.07 mm/s | 0.17 mm/s |
| 4 | ±1.6 V | 49 µV | 0.27 mm/s | 0.67 mm/s |
| 16 | ±6.4 V | 195 µV | 1.1 mm/s | 2.7 mm/s |
| 50 | ±20 V | 610 µV | 3.3 mm/s | 8.3 mm/s |

- **Relation to the evaluation's gain settings.** `05-evaluation.md` divides
  the digitiser's counts by 4, 16 or 64. On a DM24 Mk3 station (3.2 µV per
  count) those are 13, 52 and 206 µV per step: attenuations of 1, 4 and 16
  almost exactly.
- **It differs by digitiser.** On a CD24 station (0.96 µV per count) the same
  three settings are 3.8, 15 and 61 µV per step, a different hardware gain.
  The evaluation's setting is therefore not one hardware gain across
  stations. For KO stations it can be converted exactly. For the AFAD
  development data the instrument gains are not public, so the conversion is
  unknown there. This is a limitation of the desktop evaluation and is stated
  with its results.
- **Resistor noise.** Two 1 MΩ resistors contribute about 1.3 µV rms over
  50 Hz, well under one step at any attenuation here.

## Aliasing

The firmware forms each sample by summing ten conversions. That sum is a
weak filter: its first null is at the sample rate, 97.66 Hz, and at 50 Hz it
attenuates by only about 4 dB. Anything between 49 and 98 Hz folds back into
the band the front end uses.

- **Mains.** 50 Hz pickup on a long cable folds to 47.7 Hz, inside the top
  band (above 11 Hz). A station's digitiser removes this with a sharp digital
  filter. The chip has no room for one.
- **Remedy.** A two-pole analog low-pass at about 35 Hz in the buffer stage.
  It costs two resistors and two capacitors per leg and no flash.
- **Consequence for the evaluation.** The archive data was filtered by the
  digitiser, not by this low-pass and this sum. For the desktop score to
  describe the device, the evaluation should apply the same low-pass to the
  archive data before requantising. `05-evaluation.md` does so.

## Ground and supply

This is where a tap most easily harms the station.

- **One ground only.** The tinypicker analog ground connects to the sensor's
  signal ground (pin N) and to nothing else. If the host computer's ground
  also reached it through the serial cable, the two grounds would form a loop
  through the station's signal reference, and the host's digital noise would
  appear on the seismometer channel.
- **Isolate the serial line.** The chip's serial output crosses to the host
  through an isolator, so no copper joins the two grounds.
- **Isolate the alarm outputs.** The two alarm pins drive a relay or an
  isolated switch, never a load that shares the host's or the mains' ground.
- **Supply.** The chip and buffers draw about 1 mA plus the amplifiers. The
  proposed supply is a small battery. Two AA cells last on the order of
  months at this current, and a battery cannot form a ground loop. An
  isolated converter from the station's 12 V is the alternative for a
  permanent installation.

## Protection

The series resistors limit the current from a ±20 V signal into the buffer's
input clamps to tens of microamps, which is harmless. The same resistors,
with a small capacitor, absorb static discharge at the connector.

## Bench tests before any station

1. **Converter noise with the input shorted.** A spectrum, at the firmware's
   settings. This is the measured counterpart of the datasheet's figure, and
   it sets the noise the evaluation adds.
2. **Attenuation and balance.** Apply a known differential signal; check the
   ratio. Apply the same signal to both legs; check how much leaks through.
3. **Mains rejection.** Inject 50 Hz and measure what reaches the samples.
4. **Clipping.** Drive past full scale; confirm the clip flag and that the
   input recovers.
5. **Loading.** On a sensor and digitiser on the bench, record the station
   channel with and without the tap attached, and compare the noise and a
   calibration pulse. If the tap changes either, the series resistors go up
   or the design changes. This test decides whether the tap may be connected
   to an operating station at all.

## Permission

Tapping an operating KOERI or AFAD station needs the operator's consent, and
nothing in this project assumes it has been given. The first testbed can be a
sensor and digitiser on a bench, which is also where test 5 has to happen.

## Geophone variant

The product case is a geophone, not a broadband sensor.

- A geophone is passive: no supply, a single coil, a few tens of volts per
  m/s **(verify for the part chosen)**. Its signal is a hundred times smaller
  than a broadband's, so this front end needs gain where the testbed needs
  attenuation. The chip's own programmable gain can supply some of it, at a
  cost in noise that the datasheet tabulates.
- Its response falls off below its natural frequency, typically 4.5 Hz. The
  two lowest bands (1 to 4.6 Hz) would see much less signal than on a
  broadband. The decision constants found on broadband data would not
  transfer; they would be searched again on data shaped like a geophone's.
- No station is tapped, so the loading and ground-loop questions largely
  disappear.

This variant gets its own document if the testbed result justifies it.

## Risks

- **Loading the station's signal.** The sensor's output impedance is unknown.
  Test 5 is the gate.
- **Ground loops.** A single missed connection (a grounded enclosure, a
  programming cable left attached) defeats the isolation. The programming
  stick must be unplugged in operation.
- **Mains pickup** on megohm-impedance leads between the tap and the buffer.
  The buffers go at the tap, not at the end of a cable.
- **The desktop evaluation and the hardware differ** in the anti-alias filter
  and, for AFAD data, in the unknown gain.

## Decided

Fixed by the user on 2027-01-01:

1. Attenuation for the testbed: 4.
2. Supply from a battery, with an isolator on the serial line.
3. A two-pole analog low-pass at about 35 Hz, and the same filter applied to
   the archive data in the evaluation.
4. The first testbed is a bench sensor and digitiser, not an operating
   station.
