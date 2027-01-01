"""Scoring rules of docs/05 on hand-made cases, and the C trigger tool against the reference."""

import shutil

import numpy as np
import pytest

from tinypicker import detect, store
from tinypicker.constants import Constants
from tinypicker.decide import IDLE
from tinypicker.picker import Generator, Picker
from tinypicker.score import Tally, Trigger, eligible, match, score_event_segment
from tinypicker.segments import FS, NOISE_WHITE, Onset, Segment, requantise

T0 = 1_700_000_000.0


def onset(at, refined=True, mag=2.5, in_coda=False, name="e"):
    return Onset(name, mag, 40.0, T0 + at, T0 + at, refined, in_coda)


def segment(seconds=270.0, onsets=(), kind=store.EVENT, missing=None):
    n = int(seconds * FS)
    m = np.zeros(n, bool) if missing is None else missing
    return Segment("BKES", T0, kind, np.zeros(n, np.int32), m, tuple(onsets), "synthetic")


def trig(onset_at, declared=None):
    return Trigger(onset_at, onset_at + 0.3 if declared is None else declared)


def test_match_window_and_one_to_one():
    # refined: 1 s before to 3 s after
    assert match([(120.0, 1.0, 3.0)], [trig(119.0)]) == [0]
    assert match([(120.0, 1.0, 3.0)], [trig(123.0)]) == [0]
    assert match([(120.0, 1.0, 3.0)], [trig(118.9)]) == [None]
    assert match([(120.0, 1.0, 3.0)], [trig(123.1)]) == [None]
    # one trigger cannot serve two onsets; the earliest unused trigger is taken
    assert match([(120.0, 1.0, 3.0), (121.0, 1.0, 3.0)], [trig(121.5)]) == [0, None]
    assert match([(120.0, 1.0, 3.0), (121.0, 1.0, 3.0)], [trig(122.0), trig(120.5)]) == [1, 0]


def test_unrefined_onsets_get_the_wider_window():
    seg = segment(onsets=[onset(120.0, refined=False)])
    (m,), _ = score_event_segment(seg, [trig(124.5)])
    assert m.trigger is not None
    seg = segment(onsets=[onset(120.0, refined=True)])
    (m,), _ = score_event_segment(seg, [trig(124.5)])
    assert m.trigger is None


def test_pick_error_and_delay():
    seg = segment(onsets=[onset(120.0)])
    (m,), _ = score_event_segment(seg, [Trigger(onset=120.25, declared=120.6)])
    assert m.pick_error == pytest.approx(0.25) and m.delay == pytest.approx(0.6)


def test_eligibility():
    assert eligible(segment(), onset(120.0))
    assert not eligible(segment(), onset(60.0))  # lead-in too short
    assert not eligible(segment(), onset(265.0))  # too close to the end
    gap = np.zeros(int(270 * FS), bool)
    gap[100] = True
    assert not eligible(segment(missing=gap), onset(120.0))


def test_chance_correction_counts_shifted_matches():
    # a trigger 127 s after the onset matches when the catalogue is shifted by +127 s
    seg = segment(seconds=600.0, onsets=[onset(300.0)])
    _, chance = score_event_segment(seg, [trig(427.0)])
    assert chance[127.0] == (1, 1) and chance[-127.0] == (1, 0)
    assert chance[391.0] == (0, 0)  # shifted out of the scorable part of the segment


def test_noise_segment_counts_only_the_body():
    seg = segment(seconds=store.LEAD_S + store.NOISE_S, kind=store.NOISE)
    t = Tally()
    t.add(seg, [trig(50.0), trig(200.0), trig(500.0)])  # the first is in the lead-in
    assert t.false_alarms == 2 and t.noise_hours == pytest.approx(store.NOISE_S / 3600.0)
    assert t.false_alarm_rate() == pytest.approx(12.0)


def test_tally_summary():
    t = Tally()
    t.add(segment(onsets=[onset(120.0, mag=1.5), onset(130.0, mag=3.2, in_coda=True, name="f")]), [trig(120.1)])
    t.add(segment(onsets=[onset(120.0, refined=False, name="g")]), [])
    gap = np.zeros(int(270 * FS), bool)
    gap[5] = True
    t.add(segment(onsets=[onset(120.0, name="h")], missing=gap), [trig(120.0)])
    s = t.summary()
    assert (s["detected"], s["expected"]) == (1, 3)
    assert s["first"] == dict(recall=0.5, detected=1, expected=2)
    assert s["in_coda"]["expected"] == 1 and s["in_coda"]["detected"] == 0
    assert s["by_magnitude"]["0-2"]["detected"] == 1 and s["by_magnitude"]["3-4"]["expected"] == 1
    assert s["refined"]["expected"] == 2 and s["unrefined"]["expected"] == 1
    assert s["pick_error"]["n"] == 1 and s["pick_error"]["median"] == pytest.approx(0.1)
    assert s["skipped_segments"] == 1 and s["skipped_onsets"] == 1


def test_requantise():
    n = 5000
    data = (np.arange(n) % 2000 - 1000).astype(np.int32) * 64
    seg = Segment("BKES", T0, store.EVENT, data, np.zeros(n, bool), (), "synthetic")
    exact = requantise(seg, 4, noise=0.0)
    assert np.array_equal(exact, np.rint(data / 16).astype(np.int16))
    a, b = requantise(seg, 4), requantise(seg, 4)
    assert np.array_equal(a, b)  # seeded: the same samples every time
    assert 0.3 < float((a.astype(float) - data / 16).std()) < 0.6  # noise plus rounding, NOISE_WHITE = 0.43
    assert NOISE_WHITE == 0.43
    big = Segment("BKES", T0, store.EVENT, np.array([10_000_000, -10_000_000], np.int32), np.zeros(2, bool), (), "s")
    assert requantise(big, 2, noise=0.0).tolist() == [32767, -32768]
    with pytest.raises(ValueError):
        requantise(seg, 3)


@pytest.mark.skipif(shutil.which("cc") is None or shutil.which("make") is None, reason="needs cc and make")
def test_c_trigger_tool_matches_the_reference(tmp_path):
    c = Constants(s=5, l=8, t_on=40, delta=20, release=12, refractory=25, strong_window=25, strong_level=(None, 100))

    def noise(n, shift, seed):
        g = Generator(seed)
        return [g.next(shift) for _ in range(n)]

    segs = [
        noise(2000, 9, 1) + noise(400, 1, 5) + noise(1500, 9, 9) + noise(150, 2, 6) + noise(900, 9, 8),
        noise(3000, 9, 2),  # nothing happens
        noise(1500, 9, 3) + [32767] + noise(600, 9, 4),  # a clip from idle
        noise(2000, 9, 7) + noise(400, 1, 5),  # ends inside an event
    ]
    want = []
    for seq in segs:  # the same episodes from the Python reference
        p, last, eps = Picker(c), IDLE, []
        for i, x in enumerate(seq):
            o = p.step(x)
            if last == IDLE and o.state != IDLE:
                eps.append([i, i - 4 * (o.age - 1) if o.age else i, i if o.state == 2 else -1])  # the age is in frames; see host/tp_triggers.c
            elif last != IDLE and o.state == 2 and eps[-1][2] < 0:
                eps[-1][2] = i
            last = o.state
        want.append([Trigger(onset=e[1] / FS, declared=e[0] / FS, strong=None if e[2] < 0 else e[2] / FS) for e in eps])
    got = detect.run(detect.build(c, tmp_path), [np.array(s, np.int16) for s in segs])
    assert got == want
    assert [len(w) for w in want] == [2, 0, 1, 1] and any(t.strong is not None for w in want for t in w)
