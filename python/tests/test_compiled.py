"""The search space of tinypicker.compiled, and one candidate on made-up data."""

import shutil
from types import SimpleNamespace as NS

import numpy as np
import pytest

from tinypicker import compiled, store
from tinypicker.constants import Constants
from tinypicker.picker import Generator


def test_start_and_space_give_valid_constants():
    assert set(compiled.START) == set(compiled.SPACE)
    for key, values in compiled.SPACE.items():
        assert compiled.START[key] in values
        for v in values:
            c = compiled.constants_from({**compiled.START, key: v})  # every single change is a valid constants set
            assert isinstance(c, Constants)
    assert compiled.z_max(compiled.START) == 96


@pytest.mark.skipif(shutil.which("cc") is None or shutil.which("make") is None, reason="needs cc and make")
def test_thresholds_per_station_from_the_compiled_trigger(tmp_path, monkeypatch):
    monkeypatch.setenv("TINYPICKER_DATA", str(tmp_path))
    if store.data_root() != tmp_path:
        pytest.skip("the data root cannot be redirected in this environment")

    def day(station, bursts, seed):
        g = Generator(seed)
        n = 100 * 1800 + int(store.LEAD_S * 100)
        x = np.array([g.next(8) for _ in range(n)], np.int16)
        for k in range(bursts):
            at = int(store.LEAD_S * 100) + 3000 + k * (150000 // max(bursts, 1))
            x[at : at + 300] *= 24
        return station, NS(station=station, seconds=n / 100, onsets=[]), x

    data = NS(gain=2, days=[day("QUIET", 0, 1), day("LOUD", 30, 2)], events=[])
    c = compiled.Candidate(compiled.Files(data), dict(compiled.START, s=5, l=9))
    thr, rate, _ = c.thresholds(2.0)
    assert rate["QUIET"] <= 2.0 and rate["LOUD"] <= 2.0
    assert thr["LOUD"] > thr["QUIET"]  # 60 bursts an hour need a threshold above them; quiet noise does not
    assert c.station_rate("LOUD", thr["QUIET"]) > 2.0
