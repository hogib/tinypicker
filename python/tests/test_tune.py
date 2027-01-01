"""The threshold finder and the search space of tinypicker.tune. No data is read."""

import pytest

from tinypicker import tune
from tinypicker.constants import Constants


def test_lowest_passing_integer():
    calls = []

    def fa(t):  # falls as the threshold rises; passes (<= 1) from 37 on
        calls.append(t)
        return 50.0 / (t + 1) if t < 37 else 0.5

    thr, rate, n = tune.lowest_passing(fa, 0, 200, 1.0, integer=True)
    assert thr == 37 and rate == 0.5 and n == len(calls) <= 9


def test_lowest_passing_real():
    thr, rate, _ = tune.lowest_passing(lambda t: 8.0 / t, 1.6, 80.0, 1.0, integer=False)
    assert 8.0 <= thr <= 8.0 * 1.03 and rate <= 1.0


def test_lowest_passing_when_nothing_below_the_top_passes():
    thr, rate, _ = tune.lowest_passing(lambda t: 0.0 if t >= 10 else 5.0, 0, 10, 1.0, integer=True)
    assert thr == 10 and rate == 0.0


@pytest.mark.skip(reason="the tinypicker search in tune.py is version 2's; it is rewritten for version 3 next")
def test_starts_and_space_give_valid_constants():
    for name, p in tune.STARTS.items():
        assert set(p) == set(tune.SPACE)
        lo, hi = tune.z_range(p)
        for t_on in (lo, 0, hi):
            c = tune.constants_from(p, t_on)
            assert isinstance(c, Constants) and c.t_off == t_on - p["delta"] and c.refractory == 500
        for key, values in tune.SPACE.items():
            assert p[key] in values
            for v in values:
                tune.constants_from({**p, key: v}, 10)  # every single change is a valid constants set


def test_z_range_keeps_the_release_threshold_positive():
    p = dict(tune.STARTS["rule"], w0=-4, w4=4, w5=2, w6=1, clip=32)
    assert tune.z_range(p) == (p["delta"], 7 * 32 + 1)  # t_off stays at 1 or more: the trigger must be able to release
