"""Tests of the version 3 integer reference against docs/01, 02 and 04. Constants here exercise the logic; they say nothing about
detection quality."""

import dataclasses
import math
import random

import pytest

from tinypicker.arith import RangeError, abs16_sat, log2q16, sat8, sat16, shr
from tinypicker.constants import AGE_IDLE_MAX, FRAC, FRAME, Constants
from tinypicker.decide import EVENT, IDLE, STRONG
from tinypicker.picker import Checksum, Generator, Picker, run

FAST = Constants(s=5, l=8, t_on=40)  # a short envelope of 0.32 s against a long one of 2.56 s, so that short tests see large ratios
READY = 1 << FAST.l


def noise(n, shift, seed=1):
    g = Generator(seed)
    return [g.next(shift) for _ in range(n)]


def burst(quiet=3000, loud=400, after=3000, shift=8, gain=16, seed=1):
    """Noise whose amplitude steps up by `gain` for `loud` samples."""
    x = noise(quiet + loud + after, shift, seed)
    return [v * gain if quiet <= k < quiet + loud else v for k, v in enumerate(x)]


def triggers(outs):
    return [k for k in range(1, len(outs)) if outs[k - 1].state == IDLE and outs[k].state != IDLE]


# --- arithmetic ---------------------------------------------------------------


def test_shr_rounds_toward_minus_infinity():
    assert shr(-1, 1) == -1
    assert shr(-3, 1) == -2
    assert shr(3, 1) == 1
    with pytest.raises(RangeError):
        shr(1, 32)


def test_saturation_and_abs():
    assert sat16(40000) == 32767 and sat16(-40000) == -32768
    assert sat8(200) == 127 and sat8(-200) == -128
    assert abs16_sat(-32768) == 32767
    assert abs16_sat(-5) == 5
    with pytest.raises(RangeError):
        abs16_sat(32768)


# --- generator and checksum ---------------------------------------------------


def test_generator_has_full_period_and_never_hits_zero():
    g = Generator(1)
    seen = set()
    for _ in range(65535):
        g.next()
        assert g.g != 0
        seen.add(g.g)
    assert len(seen) == 65535
    assert g.g == 1


def test_checksum_depends_on_order():
    a, b = Checksum(), Checksum()
    for v in (1, 2, 3):
        a.add(v)
    for v in (3, 2, 1):
        b.add(v)
    assert a.value() != b.value()
    c = Checksum()
    c.add(-1)
    assert c.value() == 0xFFFF * 65536 + 0xFFFF


# --- logarithm and constants --------------------------------------------------


def test_log2q16_exact_at_powers_of_two_and_monotone():
    assert log2q16(0) == 0 and log2q16(1) == 0
    for m in range(31):
        assert log2q16(1 << m) == 16 * m
    assert log2q16(3) == 16 + 8
    assert log2q16(0b11111) == 16 * 4 + 15
    assert all(log2q16(v + 1) >= log2q16(v) for v in range(1, 70000))
    with pytest.raises(RangeError):
        log2q16(2**31)


def test_constants_round_trip_and_validation(tmp_path):
    c = Constants(strong_level=(None, 60))
    assert Constants.from_json(c.to_json()) == c
    c.save(tmp_path / "c.json")
    assert Constants.load(tmp_path / "c.json") == c
    assert dataclasses.replace(c, t_on=41).sha256() != c.sha256()
    for bad in (dict(w_lo=4), dict(w_pair=3), dict(t_on=0), dict(t_on=256), dict(t_on=10, delta=10), dict(s=9), dict(strong_level=(None,)), dict(strong_level=(None, 400))):
        with pytest.raises(ValueError):
            Constants(**bad)


# --- front end ----------------------------------------------------------------


@pytest.mark.parametrize("level", [0, 1, -1, 12345, 32766, -32767])
def test_constant_input_leaves_no_envelope(level):
    p = Picker(FAST)
    for _ in range(6000):
        o = p.step(level)
    assert max(p.front.S) < (1 << FAST.s)  # under one unit, 1/64 of a count
    assert o.state == IDLE and o.z == 0


def sine_levels(f, amp=2000, n=6000):
    p = Picker(FAST)
    for k in range(n):
        o = p.step(int(amp * math.sin(2 * math.pi * f * k / 100)))
    return o.lev


def test_bands_pass_2_to_11_hz_and_reject_the_rest():
    inside = {f: sine_levels(f) for f in (3, 4.6, 6, 8)}
    for f, (lo, hi) in inside.items():
        assert max(lo, hi) >= 16 * 9  # within about an octave and a half of the input's 2000 counts
    assert inside[3][0] - inside[3][1] >= 24  # 3 Hz sits in the low band
    assert inside[8][1] - inside[3][1] >= 16  # the high band rises with frequency
    assert max(sine_levels(0.3)) <= 16 * 5  # the microseism is gone
    assert sine_levels(0.3)[1] < 0
    assert max(sine_levels(40)) <= max(inside[6]) - 24


def test_a_level_step_is_a_sixteenth_of_an_octave():
    lo1, hi1 = sine_levels(6, amp=1000)
    lo2, hi2 = sine_levels(6, amp=2000)
    assert abs((lo2 - lo1) - 16) <= 1 and abs((hi2 - hi1) - 16) <= 1


def test_ratios_refresh_on_phases_0_and_1_and_ready_after_2_to_the_l():
    p = Picker(FAST)
    x = noise(READY + 8, 6)
    seen = []
    for k, v in enumerate(x):
        before = tuple(p.front.rat)
        o = p.step(v)
        assert p.front.phase == k % FRAME
        if k % FRAME >= 2:
            assert tuple(p.front.rat) == before
        seen.append(o.ready)
    assert seen.index(True) == READY - 1 and all(seen[READY - 1 :])


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_full_scale_input_stays_in_range(seed):
    rng = random.Random(seed)
    x = [rng.choice((-32768, 32767)) for _ in range(3000)]
    x += [32767 if (k // rng.randint(1, 40)) % 2 else -32768 for k in range(3000)]
    x += [rng.randint(-32768, 32767) for _ in range(3000)]
    run(Constants(s=8, l=12), x)  # raises RangeError if any stored value leaves its range
    run(Constants(s=4, l=8), x)


@pytest.mark.parametrize("gen", [lambda k: 0, lambda k: 1, lambda k: k & 1, lambda k: int(k % 997 == 0), lambda k: -int(k % 7 == 0)])
def test_silent_and_one_count_inputs_never_trigger(gen):
    outs, _ = run(FAST, [gen(k) for k in range(20000)])
    assert all(o.state == IDLE for o in outs) and max(o.z for o in outs[10000:]) == 0  # the first samples are a step, which is a signal


def test_steady_noise_does_not_trigger_at_any_amplitude():
    for shift in (0, 4, 8, 12, 14):
        outs, _ = run(FAST, noise(20000, shift))
        assert not triggers(outs[READY:]), shift


# --- decision -----------------------------------------------------------------


def test_nothing_triggers_before_ready():
    outs, _ = run(FAST, burst(quiet=100, loud=100, after=0))
    assert all(o.state == IDLE for o in outs)


def test_a_burst_triggers_once_on_a_frame_after_the_hold():
    outs, _ = run(FAST, burst())
    (k,) = triggers(outs)
    assert k % FRAME == FRAME - 1
    assert 3000 < k < 3000 + 100  # within a second of the step
    run_frames = [outs[j].z >= FAST.t_on for j in range(k, k - FRAME * FAST.hold, -FRAME)]
    assert all(run_frames) and outs[k - FRAME * FAST.hold].z < FAST.t_on


def test_age_at_the_trigger_dates_the_rise_through_t_on_minus_pre():
    outs, _ = run(FAST, burst())
    (k,) = triggers(outs)
    below = max(j for j in range(FRAME - 1, k, FRAME) if outs[j].z < FAST.t_on - FAST.pre)
    assert outs[k].age == (k - below) // FRAME
    assert outs[k].age >= FAST.hold
    assert outs[k + 40].age == outs[k].age + 10  # it keeps counting during the event


def test_age_is_capped_while_idle():
    c = dataclasses.replace(FAST, pre=0, t_on=250, clip=127, w_lo=2, w_hi=2)  # never triggers
    x = burst(gain=4, loud=4000, after=0)
    outs, _ = run(dataclasses.replace(c, pre=255), x)  # z is never below t_on - pre, so age only counts
    assert max(o.age for o in outs) == AGE_IDLE_MAX and not triggers(outs)


def test_release_and_refractory():
    x = burst(quiet=3000, loud=60, after=140) + burst(quiet=0, loud=60, after=3000, seed=5)  # second burst 2 s after the first
    outs, _ = run(FAST, x)
    t = triggers(outs)
    assert len(t) == 1  # the second falls inside the 5 s interval
    assert outs[t[0] + FRAME * FAST.refractory].state == IDLE  # released well before
    x = burst(quiet=3000, loud=60, after=740) + burst(quiet=0, loud=60, after=3000, seed=5)  # 8 s apart
    assert len(triggers(run(FAST, x)[0])) == 2


def test_event_ends_at_the_first_frame_below_the_release_threshold():
    outs, _ = run(FAST, burst())
    (k,) = triggers(outs)
    end = next(j for j in range(k, len(outs)) if outs[j].state == IDLE)
    assert end % FRAME == FRAME - 1 and outs[end].z < FAST.t_on and all(outs[j].z >= FAST.t_on for j in range(k, end, FRAME))
    longer = dataclasses.replace(FAST, delta=20, release=25)
    outs2, _ = run(longer, burst())
    end2 = next(j for j in range(k, len(outs2)) if outs2[j].state == IDLE)
    assert end2 > end


def test_strong_gate_and_its_window():
    plain, _ = run(FAST, burst())
    (k,) = triggers(plain)
    peak = max(max(o.lev) for o in plain[k : k + FRAME * FAST.strong_window])
    strong, _ = run(dataclasses.replace(FAST, strong_level=(peak - 8, peak - 8)), burst())
    assert STRONG in {o.state for o in strong} and EVENT in {o.state for o in strong}
    never, _ = run(dataclasses.replace(FAST, strong_level=(peak + 1, peak + 1)), burst())
    assert STRONG not in {o.state for o in never}
    late, _ = run(dataclasses.replace(FAST, strong_level=(peak - 8, peak - 8), strong_window=0), burst())
    assert STRONG not in {o.state for o in late}


def test_a_clipped_sample_is_strong_at_once_on_any_phase():
    for at in (2000, 2001, 2002, 2003):
        x = noise(4000, 8)
        x[at] = 32767
        outs, _ = run(FAST, x)
        assert outs[at].state == STRONG and outs[at].clipped and outs[at - 1].state == IDLE
        assert outs[at].age == (1 if at % FRAME == FRAME - 1 else 0)


def test_checksum_is_stable_and_sensitive():
    x = burst()
    a, b = run(FAST, x)[1], run(FAST, x)[1]
    assert a == b
    assert run(dataclasses.replace(FAST, t_on=41), x)[1] != a
    assert run(FAST, x[:1000] + [x[1000] + 500] + x[1001:])[1] != a


def test_a_signal_of_a_fifth_of_a_count_is_still_measured():
    """Band levels at gain 2 sit near or below one count on most stations
    (0.15 counts in the high band at KAND), so the chain keeps FRAC bits."""
    assert FRAC == 6
    rng = random.Random(7)
    lev = []
    for scale in (1, 4):  # white noise of about 0.6 and 2.3 counts rms; the bands keep a fraction of it
        p = Picker(FAST)
        for _ in range(8000):
            o = p.step(rng.choice((-1, 0, 0, 1)) * scale if scale == 1 else rng.randint(-4, 4))
        lev.append(o.lev)
    assert all(v < 0 for v in lev[0])  # under one count in both bands
    assert all(20 <= b - a <= 44 for a, b in zip(*lev))  # and the 4x step between them reads as about 2 octaves
