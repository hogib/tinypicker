"""Trigger rules of the floating-point prototype on hand-made score traces."""

import numpy as np

from tinypicker import prototype as pr

F = pr.FS / pr.FRAME  # frames per second


def t(frame):
    return (frame * pr.FRAME + pr.FRAME - 1) / pr.FS


def test_hold_needs_the_run_and_backdates_the_onset():
    z = np.zeros(1000, np.int16)
    z[100:102] = 50  # too short for hold 3
    z[296:300] = 20  # the rise through t_on - pre
    z[300:320] = 50
    got = pr.trig_hold(z, 40, 3, 25)
    assert len(got) == 1
    assert got[0].declared == t(302) and got[0].onset == t(296)
    assert pr.trig_hold(z, 40, 3, 0)[0].onset == t(300)
    assert [round(g.declared, 2) for g in pr.trig_hold(z, 40, 1, 0)] == [t(100), t(300)]


def test_hold_retrigger_interval():
    z = np.zeros(1000, np.int16)
    z[100:110] = 50
    z[150:160] = 50  # 2 s later: inside the 5 s interval
    z[400:410] = 50
    assert [g.declared for g in pr.trig_hold(z, 40, 1, 0)] == [t(100), t(400)]


def test_accum_reaches_the_level_and_dates_the_start_of_the_excursion():
    z = np.zeros(1000, np.int16)
    z[200:210] = 45  # excess 5 per frame over t_on 40
    got = pr.trig_accum(z, 40, 20)
    assert len(got) == 1
    assert got[0].declared == t(203) and got[0].onset == t(200)
    assert pr.trig_accum(z, 40, 60) == []  # ten frames of excess 5 never reach 60


def test_levels_shape_and_ratio_of_a_step():
    rng = np.random.default_rng(0)
    x = rng.normal(0, 20, 40000)
    x[30000:] *= 8
    lev = pr.levels(x.astype(np.int16), (6, 9))
    assert lev[6].shape == (3, 10000) and lev[6].dtype == np.uint8
    p = dict(pr.STARTS["sum"])
    z = pr.z_of(lev[6], lev[9], p)
    assert z[7000:7400].max() <= 16 and z[7500:7560].max() >= 45  # quiet before; both bands up by more than an octave just after the step


def test_paired_difference_and_intervals():
    a = [("S", d, f"e{d}-{k}", k < 8) for d in range(40) for k in range(10)]
    b = [("S", d, f"e{d}-{k}", k < 7) for d in range(40) for k in range(10)]
    r = pr.paired(a, b)
    assert abs(r["difference"] - 0.1) < 1e-9 and r["only_a"] == 40 and r["only_b"] == 0
    assert r["interval90"][0] <= 0.1 <= r["interval90"][1] and r["station_days"] == 40


def test_thresholds_are_set_per_station_and_a_latched_one_is_refused():
    from types import SimpleNamespace as NS

    from tinypicker import store

    n = int(3600 * F) + int(store.LEAD_S * F)
    rng = np.random.default_rng(1)

    def day(station, bursts, height):
        z = np.zeros(n, np.int16)
        for i in rng.choice(np.arange(int(store.LEAD_S * F) + 100, n - 100, 400), bursts, replace=False):
            z[i : i + 5] = height
        return (station, NS(station=station, seconds=n / F, onsets=[]), None), z

    items = [day("QUIET", 1, 30), day("LOUD", 40, 60)]
    data = NS(days=[a for a, _ in items], events=[])
    c = pr.Candidate(data, traces=([], [z for _, z in items]), trig=lambda z, t: pr.trig_hold(z, t, 1, 0.0))
    thr, rate, _ = c.thresholds(0, 100, 2.0, integer=True)
    assert thr["QUIET"] <= 30 < thr["LOUD"] and c.station_rate("QUIET", 0) == float("inf")
