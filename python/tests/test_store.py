"""The store builder's pieces on synthetic data. No archive file is read."""

import datetime as dt

import numpy as np

from tinypicker import splits, store


def t(s: str) -> float:
    return dt.datetime.fromisoformat(s).replace(tzinfo=dt.timezone.utc).timestamp()


def test_runs():
    ok = np.array([0, 1, 1, 0, 0, 1, 0, 1, 1, 1], bool)
    assert store.runs(ok) == [(1, 3), (5, 6), (7, 10)]
    assert store.runs(np.zeros(4, bool)) == []
    assert store.runs(np.ones(4, bool)) == [(0, 4)]


def test_causal_filter_starts_at_rest_and_restarts_after_a_gap():
    x = np.full(2000, 1000.0)
    missing = np.zeros(2000, bool)
    missing[800:900] = True
    x[900:] = -500.0
    y = store.causal(store._LOW, x, missing)
    assert np.allclose(y[:800], 1000.0)  # a constant passes unchanged from the first sample
    assert np.all(y[800:900] == 0.0)
    assert np.allclose(y[900:], -500.0)  # no ringing from the value before the gap


def test_lowpass_is_two_poles_at_35_hz():
    from scipy.signal import sosfreqz

    f, h = sosfreqz(store._LOW, worN=[10.0, 35.0, 47.0], fs=store.FS)
    gain = 20 * np.log10(np.abs(h))
    assert abs(gain[0]) < 0.1 and abs(gain[1] + 3.0) < 0.1 and gain[2] < -12.0


def onset_trace(n=3000, at=1500, seed=0):
    rng = np.random.default_rng(seed)
    z = rng.normal(0, 1.0, n)
    z[at:] += rng.normal(0, 8.0, n - at)
    return z


def test_refine_p_moves_a_guess_onto_the_onset():
    z = onset_trace()
    missing = np.zeros(len(z), bool)
    pick, ok, snr = store.refine_p(z, missing, 1400.0, None)  # the guess is 1 s early
    assert ok and abs(pick - 1500) <= 5 and snr > 4
    pick, ok, snr = store.refine_p(z, missing, 1650.0, None)  # 1.5 s late
    assert ok and abs(pick - 1500) <= 5


def test_refine_p_rejects_noise_and_gaps():
    rng = np.random.default_rng(1)
    z = rng.normal(0, 1.0, 3000)
    missing = np.zeros(3000, bool)
    pick, ok, _ = store.refine_p(z, missing, 1500.0, None)
    assert not ok and pick == 1500.0
    missing[1450:1460] = True
    pick, ok, snr = store.refine_p(onset_trace(), missing, 1500.0, None)
    assert not ok and np.isnan(snr)


def test_burst_db():
    rng = np.random.default_rng(2)
    quiet = rng.normal(0, 1.0, 60000)
    assert store.burst_db(quiet) < 3.0
    loud = quiet.copy()
    loud[30000:30200] *= 10.0  # a 2 s burst, 20 dB
    assert store.burst_db(loud) > 15.0
    # a uniformly noisier window is not a burst
    assert store.burst_db(quiet * 50.0) < 3.0


def test_slot_order_is_fixed_and_differs_by_station_and_day():
    day = t("2025-03-01")
    a = store.slot_order("BKES", day)
    assert sorted(a.tolist()) == list(range(144))
    assert np.array_equal(a, store.slot_order("BKES", day))
    assert not np.array_equal(a, store.slot_order("PURS", day))
    assert not np.array_equal(a, store.slot_order("BKES", day + 86400))


def test_open_days_respects_the_period_and_the_excluded_fortnight():
    part = splits.SEARCH
    # a file that straddles the start of the search period
    days = store.open_days(part, t("2024-04-20"), t("2024-05-05"))
    assert days[0] == t("2024-05-01") and days[-1] == t("2024-05-04") and len(days) == 4
    # a file over the excluded fortnight: the days that touch it, margins included, are dropped
    days = store.open_days(part, t("2025-04-10"), t("2025-05-06"))
    kept = [dt.datetime.fromtimestamp(d, dt.timezone.utc).strftime("%m-%d") for d in days]
    assert kept == ["04-10", "04-11", "04-12", "04-13", "04-14", "05-02", "05-03", "05-04", "05-05"]
    # a file after the search period
    assert store.open_days(part, t("2025-10-05"), t("2025-10-26")) == []
