# 06 · Host and SeedLink

Status: draft, 2027-01-01. Nothing here is implemented. Items marked
**(verify)** have not been checked against the SEED or SeedLink documents,
which have not been read for this project yet.

The chip works alone: its two output pins are the alarm. This document covers
the optional part. When a host computer sits beside the chip, a small daemon
on it reads the chip's serial messages and publishes the alarm state as a
SeedLink stream, so that software elsewhere can follow it like any other
channel.

## What the chip sends

A message is two bytes at 9600 baud. The top bit says which byte it is, so a
receiver that joins mid-stream or loses a byte finds the boundary again at
the next message.

| byte | bits | meaning |
|---|---|---|
| first | `1 s s r c o x x` | `ss` state (0 idle, 1 event, 2 strong); `r` ready (long envelope settled); `c` input clipped since the last message; `o` a sample was missed since the last message; `xx` spare |
| second | `0 a a a a a a a` | in event or strong: the onset age in units of 4 samples, 0 to 127 (up to 5.2 s, then it stays at 127); in idle: a counter that goes up by one per message |

- **When.** At every state change, at once. Otherwise once a second.
- **Why the idle counter.** A receiver sees a gap in the counter when
  messages were lost, and sees it restart from zero when the chip has reset.
- **Cost on the chip.** Two bytes take 2.1 ms on the wire. The message is
  built from values the decision stage already holds.

## The daemon

One process on the host. It reads the serial port, keeps the chip's latest
state, and serves it to SeedLink clients.

```
chip --serial--> reader --> state + onset time --> record builder --> SeedLink server --> clients
                              |
                              +--> local log, one line per message
```

- **Own server, no dependency on the station's.** The daemon is itself a
  minimal SeedLink server on its own port. It does not need to inject data
  into whatever the station already runs, which may be a digitiser's built-in
  server that accepts no input. Any SeedLink client can connect to it.
- **Language.** C11, no library dependency, as the firmware is. It is built
  as one static binary for the Pi, so installing it means copying one file.
- **Written from the protocol, checked against ayzek's.** The server side of
  SeedLink 3 is written here in C: the handshake, station selection, sequence
  numbers, resuming, and several clients at once. ayzek has the other two
  pieces, and both are used as references and in the tests, not as code:
  `ayzek_code/tools/seedlink_mock.py`, a SeedLink 3 server in Python whose
  behaviour the daemon should match, and ayzek's own client
  (`ayzek_code/src/seedlink.cpp`), which the daemon must be able to serve.
- **miniSEED records.** The daemon writes its own 512-byte records. The
  format needed here is small: a fixed header, a few integer samples, and
  the optional event-detection field.
- **Local log.** Every message is also appended to a text file with its
  arrival time. If the network or a client fails, the record of what the chip
  said is still on the host.

## The channel

The alarm state is published as one integer channel at one sample per second.

| sample value | meaning |
|---:|---|
| 2 | strong event |
| 1 | event |
| 0 | idle |
| −1 | chip not ready (just started or reset) |
| −2 | no message from the chip for 3 s |

- **Each sample is the highest state seen during its second.** This gives a
  regular series that any miniSEED tool can read and plot, and it makes
  early sending possible (next point).
- **A rise is sent at once.** A low-rate channel normally waits until a
  512-byte record is full, which at one sample per second would take minutes.
  The daemon closes and sends a record every 10 s when nothing changes. When
  the state rises, it sends the record immediately, including the sample for
  the second in progress. That sample can only stay the same or rise further
  before the second ends, so sending it early is never wrong. A fall is
  reported when its second ends.
- **Values −1 and −2 make a dead chip visible.** A client that sees only zeros
  cannot tell "quiet" from "broken". With these values it can.
- **Naming (verify).** The stream must not use the host station's official
  network code, since this is not that network's data. Proposed: a network
  code set aside for testing, the host station's name, and a channel code
  from the SEED conventions for a one-sample-per-second status channel. The
  exact codes are chosen after reading the SEED naming rules.

## Onset time

The channel says that an alarm is on, to the second. The onset time is finer
than that, and the chip only knows it as an age.

- **Computation.** Onset = arrival time of the message on the host, minus the
  serial transmission time, minus the age converted to seconds, minus the
  fixed offset between the trigger's first sample and the reference P that
  was measured on the search split (`02-decision.md`).
- **Accuracy.** The age is in steps of 4 samples, about 41 ms. The chip's
  clock adds at most 2.5% of the age. The host's own clock error adds
  directly, so the host must be synchronised; the daemon records whether it
  is.
- **Where it goes.** In the local log always. In the stream, SEED defines an
  event-detection record field (blockette 200) that carries an onset time and
  a detector name, which fits this exactly. Whether clients read it, and its
  exact layout, **(verify)**. If it turns out to be poorly supported, the
  onset time goes into a second channel instead.

## Latency

From the chip's trigger to a packet leaving the host:

| step | time |
|---|---|
| trigger hold on the chip (`02-decision.md`) | by design, about 0.3 s |
| two bytes on the wire | 2.1 ms |
| daemon: read, build record, send | to be measured; target under 50 ms |

The hold dominates. The daemon's share is measured in a test that feeds it a
recorded byte stream through a pseudo-terminal and timestamps the packet at a
local client.

## Failures

| what happens | what the stream shows | what the daemon does |
|---|---|---|
| serial cable unplugged, chip dead | −2 after 3 s | keeps serving; logs it |
| chip resets (watchdog, power) | −1 until ready, counter restarts | logs the reset |
| a byte is lost | nothing, or one message missing | resynchronises on the top bit; logs the counter gap |
| client disconnects | — | keeps recent records and lets the client resume by sequence number |
| daemon restarts | a gap | continues its sequence numbers from a saved counter |
| host clock not synchronised | a flag in the record header **(verify which)** | still serves, with the flag |

The alarm pins on the chip are unaffected by all of these.

## Wiring to the host

Chip transmit to the Pi's serial receive, and a common ground. 3.3 V logic on
both sides. Whether the chip may also take its 1 mA supply from the Pi is an
analog question, since the Pi's supply is noisy: `07-analog.md`.

## Not in this document

- **Receiving the alarm in ayzek.** ayzek v1.0.0 is frozen and its client
  selects seismic channels only. Reading this stream in ayzek is later work
  and changes nothing here.
- **Pushing into an existing server.** Some station software accepts records
  from outside. That could be added as a second output. The daemon's own
  server makes it unnecessary for a first installation.

## Tests

- A fake chip: a script that writes message bytes to a pseudo-terminal,
  including lost bytes, resets and silence.
- The daemon's records are read back with an independent miniSEED reader
  (ObsPy, from the Python side of the repository) and compared with what was
  sent.
- Two independent SeedLink clients connect, disconnect mid-record and resume:
  ayzek's client and a standard command-line client. The same sequence is run
  against ayzek's Python test server, and the daemon's replies are compared
  with it.
- The daemon is run under the address and undefined-behaviour sanitizers in
  these tests, since it parses input from the network.
- The latency measurement above.

## Risks

- **Event-detection fields may be little used.** If common clients ignore
  them, the onset time needs the second channel, which is more to maintain.
- **A stream under a test network code is unofficial.** That is intended, but
  it means the stream cannot be handed to a data centre as it is.
- **A network server in C.** It reads commands from whoever connects. Input
  lengths are bounded, every command is parsed from a fixed buffer, and the
  sanitizer runs above are part of the test suite, not an extra.
- **One sample per second hides short events.** An event shorter than a
  second still appears, because each sample is the highest state in its
  second, but two events inside one second appear as one. The local log keeps
  both.

## Decided

Fixed by the user on 2027-01-01:

1. The daemon is written in C.
2. Idle records every 10 s; "no message" after 3 s of silence.
3. The onset time goes in the event-detection field if the check of its
   layout and client support passes, and in a second channel otherwise.
