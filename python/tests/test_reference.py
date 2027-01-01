"""Tests of the integer reference against docs/01, 02 and 04.

The constants used here are placeholders chosen to exercise the logic. They
are not tuned and say nothing about detection quality.
"""

import dataclasses
import random

import pytest

from tinypicker.arith import RangeError, abs16_sat, log2q, sat8, sat16, shr
from tinypicker.constants import WEIGHTS, Constants
from tinypicker.decide import EVENT, IDLE, STRONG
from tinypicker.picker import Checksum, Generator, Picker, run

FAST = Constants(l=8, hold=10, release=50, refractory=100, strong_window=100)


def noise(n, shift, seed=1):
    g = Generator(seed)
    return [g.next(shift) for _ in range(n)]


# --- arithmetic helpers -----------------------------------------------------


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


def test_log2q_exact_at_powers_of_two_and_monotone():
    assert log2q(0) == 0 and log2q(1) == 0
    for m in range(31):
        assert log2q(1 << m) == 8 * m
    assert log2q(3) == 8 + 4  # 1.5 = one octave up, half way to the next
    assert log2q(0b1111) == 8 * 3 + 7
    assert all(log2q(v + 1) >= log2q(v) for v in range(1, 70000))
    assert all(log2q(2**k - 1) <= log2q(2**k) <= log2q(2**k + 1) for k in range(4, 31))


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


# --- constants ----------------------------------------------------------------


def test_constants_round_trip_and_validation(tmp_path):
    c = Constants(strong_level=(None, 60, None, 70))
    assert Constants.from_json(c.to_json()) == c
    path = tmp_path / "c.json"
    c.save(path)
    assert Constants.load(path) == c
    assert len(c.sha256()) == 64
    assert dataclasses.replace(c, t_on=25).sha256() != c.sha256()
    with pytest.raises(ValueError):
        Constants(weights=(1, 1, 1))
    with pytest.raises(ValueError):
        Constants(weights=(0, 0, 0, 0, 3, 1, 1))
    with pytest.raises(ValueError):
        Constants(bands=5, weights=(0,) * 9, strong_level=(None,) * 5)  # does not fit in the chip's RAM
    with pytest.raises(ValueError):
        Constants(s=7, strong_level=(None, 80, None, None))  # above the range of a level for s = 7


# --- front end ----------------------------------------------------------------


@pytest.mark.parametrize("level", [0, 1, -1, 12345, 32766, -32767])
def test_constant_input_cancels_in_every_band(level):
    """Bands are differences of smoothers, so an offset leaves no envelope."""
    p = Picker(FAST)
    o = [p.step(level) for _ in range(4000)][-1]
    assert max(p.front.S) < (1 << FAST.s)  # under one count
    assert max(o.rat) <= 0
    assert o.state == IDLE


@pytest.mark.parametrize("bands", [4])
@pytest.mark.parametrize("hold_mode", ["hold", "slow"])
def test_extreme_inputs_stay_in_range(bands, hold_mode):
    """Full-scale steps, alternation and noise never leave a declared range."""
    c = Constants(
        bands=bands,
        hold_mode=hold_mode,
        s=7,
        l=12,
        weights=(4,) * (2 * bands - 1),
        strong_level=(None,) * bands,
        clip=127,
        hold=1,
        release=20,
        refractory=0,
    )
    p = Picker(c)
    seq = []
    seq += [32766, -32767] * 3000  # alternation at every sample, just inside the clip
    seq += [32766] * 3000 + [-32767] * 3000  # full-scale steps
    seq += [32767, -32768] * 500  # clipped alternation
    seq += noise(6000, 0)
    for x in seq:
        p.step(x)  # raises RangeError on any overflow


def test_ratio_rises_with_a_burst_and_ready_waits_for_the_long_envelope():
    p = Picker(FAST)
    outs = [p.step(x) for x in noise(1 << FAST.l, 8)]
    assert not outs[-2].ready and outs[-1].ready
    quiet = max(outs[-1].rat)
    o = [p.step(x) for x in noise(60, 2, seed=7)][-1]
    assert max(o.rat) >= quiet + 8 * 3  # at least three octaves up


# --- decision -----------------------------------------------------------------


def burst_run(c, burst_shift=1, burst_len=400):
    seq = noise(2000, 9) + noise(burst_len, burst_shift, seed=5) + noise(3000, 9, seed=9)
    return seq, run(c, seq)[0]


def test_burst_triggers_after_the_hold_then_releases():
    outs = burst_run(FAST)[1]
    states = [o.state for o in outs]
    assert set(states[:2000]) == {IDLE}
    first = states.index(EVENT)
    assert 2000 + FAST.hold - 1 <= first <= 2000 + FAST.hold + 30
    # the age counts from the first sample of the run that led to the trigger
    assert outs[first].age == FAST.hold - 1
    assert outs[first + 5].age == FAST.hold + 4
    assert states[-1] == IDLE
    last_event = len(states) - 1 - states[::-1].index(EVENT)
    assert last_event >= 2000 + 400 - 1


def test_no_trigger_before_ready():
    c = dataclasses.replace(FAST, l=12)
    seq = noise(1000, 9) + noise(400, 1, seed=5)
    outs, _ = run(c, seq)
    assert {o.state for o in outs} == {IDLE}
    assert not outs[-1].ready


def test_refractory_blocks_a_second_trigger():
    quick = dataclasses.replace(FAST, release=20, refractory=1500)
    seq = noise(2000, 9) + noise(100, 1, seed=5) + noise(600, 9, seed=9) + noise(100, 1, seed=6) + noise(600, 9, seed=8)
    outs, _ = run(quick, seq)
    triggers = [i for i in range(1, len(outs)) if outs[i].state == EVENT and outs[i - 1].state == IDLE]
    assert len(triggers) == 1
    free = dataclasses.replace(quick, refractory=100)
    outs, _ = run(free, seq)
    triggers = [i for i in range(1, len(outs)) if outs[i].state == EVENT and outs[i - 1].state == IDLE]
    assert len(triggers) == 2


def test_strong_gate_needs_a_level_and_the_window():
    weak = burst_run(FAST)[1]
    assert STRONG not in {o.state for o in weak}
    gated = dataclasses.replace(FAST, strong_level=(None, 60, None, None))
    outs = burst_run(gated)[1]
    assert STRONG in {o.state for o in outs}
    # the same level, but the window has closed before the level is reached
    late = dataclasses.replace(gated, strong_window=0, strong_level=(None, 87, None, None))
    assert STRONG not in {o.state for o in burst_run(late)[1]}


def test_clipped_sample_is_strong_at_once_even_before_ready():
    p = Picker(FAST)
    for x in noise(10, 9):
        p.step(x)
    o = p.step(32767)
    assert o.state == STRONG and o.clipped and not o.ready and o.age == 0
    o = p.step(-32768)
    assert o.state == STRONG and o.age == 1


def test_hold_freezes_the_long_envelope_and_slow_does_not():
    seq = noise(2000, 9) + noise(300, 1, seed=5)
    held, slow = Picker(FAST), Picker(dataclasses.replace(FAST, hold_mode="slow"))
    for x in seq[:2000]:
        held.step(x)
        slow.step(x)
    for x in seq[2000:]:
        held.step(x)
        slow.step(x)
    trig = 2000 + FAST.hold
    before = Picker(FAST)
    for x in seq[: trig + 5]:
        before.step(x)
    assert before.decision.state == EVENT
    assert held.front.L == before.front.L  # unchanged since the trigger
    assert all(a > b for a, b in zip(slow.front.L, held.front.L))


# --- whole trigger --------------------------------------------------------------


def test_checksum_is_reproducible_and_sensitive():
    seq, _ = burst_run(FAST)
    _, a = run(FAST, seq)
    _, b = run(FAST, seq)
    assert a == b
    seq2 = list(seq)
    seq2[2500] += 1
    assert run(FAST, seq2)[1] != a
    # a weight changes the score at every sample, so the checksum must move
    assert run(dataclasses.replace(FAST, weights=(1, 0, 0, 0, 1, 1, 1)), seq)[1] != a


def test_random_constants_never_overflow():
    rng = random.Random(20270101)
    seq = noise(1500, 6) + noise(300, 0, seed=3) + [32767] * 3 + noise(1500, 7, seed=4)
    for _ in range(40):
        bands = 4
        t_on = rng.randint(0, 200)
        c = Constants(
            bands=bands,
            s=rng.randint(4, 7),
            l=rng.randint(8, 10),
            hold_mode=rng.choice(("hold", "slow")),
            floor=rng.randint(-96, 119),
            clip=rng.randint(0, 127),
            weights=tuple(rng.choice(WEIGHTS) for _ in range(2 * bands - 1)),
            t_on=t_on,
            t_off=rng.randint(-50, t_on),
            hold=rng.randint(1, 60),
            release=rng.randint(1, 400),
            refractory=rng.randint(0, 600),
            strong_window=rng.randint(0, 400),
            strong_level=tuple(rng.choice((None, rng.randint(-32, 71))) for _ in range(bands)),
        )
        run(c, seq)
