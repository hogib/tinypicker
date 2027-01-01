"""The ayzek baselines on synthetic segments: a burst is found where it is, and
each segment is treated on its own."""

import numpy as np
import pytest

from tinypicker import baselines
from tinypicker.baselines import FilterPicker, StaLta

pytestmark = pytest.mark.skipif(not baselines.AYZEK.exists(), reason="needs the ayzek v1.0.0 binary")


def quiet(n, seed):
    return np.random.default_rng(seed).normal(0, 20.0, n)


def with_burst(n, at, seed):
    x = quiet(n, seed)
    rng = np.random.default_rng(seed + 100)
    m = n - at
    x[at:] += rng.normal(0, 400.0, m) * np.exp(-np.arange(m) / 800.0)  # an onset that decays over seconds
    return x


def test_binary_is_the_pinned_release():
    assert baselines.check_binary() == baselines.AYZEK_SHA256


def test_layout_leaves_gaps():
    starts = baselines.layout([1000, 2000, 500])
    assert starts[0] == baselines.EPOCH
    assert starts[1] == baselines.EPOCH + 10.0 + baselines.GAP_S
    assert starts[2] == starts[1] + 20.0 + baselines.GAP_S


@pytest.mark.parametrize("detector", [StaLta(), FilterPicker()], ids=["stalta", "filterpicker"])
def test_burst_is_found_in_its_own_segment(detector, tmp_path):
    fs = 100
    segs = [
        with_burst(200 * fs, 150 * fs, 1),
        quiet(200 * fs, 2),
        with_burst(260 * fs, 130 * fs, 3),
    ]
    got = baselines.run(detector, "TEST", [np.rint(s).astype(np.int16) for s in segs], tmp_path)
    assert len(got) == 3
    assert got[1] == []  # nothing in the quiet segment
    for k, at in ((0, 150.0), (2, 130.0)):
        assert len(got[k]) >= 1
        first = got[k][0]
        assert abs(first.onset - at) < 1.0, (k, first)
        assert first.declared >= first.onset - 0.5 and first.declared - at < 3.0
