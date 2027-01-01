"""The threshold finder of tinypicker.tune. No data is read."""

from tinypicker import tune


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
