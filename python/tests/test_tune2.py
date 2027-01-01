"""The baseline settings of tinypicker.tune2, and the per-station threshold rule on a made-up detector."""

from types import SimpleNamespace as NS

from tinypicker import compiled, store, tune2
from tinypicker.baselines import FilterPicker, StaLta
from tinypicker.score import Trigger
from tinypicker.segments import Onset


def test_settings_are_distinct_and_rebuild_their_detectors():
    specs = tune2.specs()
    assert len({tune2.name_of(s) for s in specs}) == len(specs) == 80 + 21
    make, (lo, hi) = tune2.maker(dict(kind="stalta", band=[2.0, 10.0], sta=2.0, lta=5.0))
    assert make(8.0) == StaLta((2.0, 10.0), 2.0, 5.0, 8.0, 1.5) and (lo, hi) == tune2.STALTA_RANGE
    low = make(1.2)
    assert 1.0 < low.off < low.on and abs(low.off - 1.1) < 1e-12  # the reset follows a low threshold
    make, _ = tune2.maker(dict(kind="filterpicker", windows=[6.0, 10.0, 0.8], second="tied"))
    assert make(7.0) == FilterPicker(6.0, 10.0, 0.8, 7.0, 7.0)
    make, _ = tune2.maker(dict(kind="filterpicker", windows=[6.0, 10.0, 0.8], second=5.0))
    assert make(7.0) == FilterPicker(6.0, 10.0, 0.8, 7.0, 5.0)


class Fake(compiled.PerStation):
    """Triggers every `period[station] * threshold` seconds on a whole day;
    finds an event when the threshold is at or below the event's size."""

    integer, lo, hi = True, 0, 64

    def __init__(self, data, noise):
        super().__init__(data)
        self.noise = noise

    def station_rate(self, station, threshold):
        return self.noise[station] / threshold

    def station_events(self, station, threshold):
        return [[Trigger(onset=m.onsets[0].p_ref - m.t0 + 0.2, declared=m.onsets[0].p_ref - m.t0 + 0.6)] if size >= threshold else []
                for st, m, size in self.data.events if st == station]  # fmt: skip


def test_each_station_gets_its_own_threshold_and_rows_pair_up():
    lead = store.LEAD_S

    def event(station, k, size):
        t0 = 86400.0 * (20000 + k)
        o = Onset(event_id=f"{station}{k}", magnitude=2.0, dist_km=30.0, p_pred=t0 + lead, p_ref=t0 + lead, refined=True, in_coda=False)
        return station, NS(station=station, t0=t0, kind=store.EVENT, seconds=lead + 60.0, onsets=(o,), complete=True), size

    days = [(st, NS(seconds=lead + 86400.0), None) for st in ("LOUD", "QUIET")]
    events = [event("QUIET", k, size) for k, size in enumerate((2, 6, 12, 40))] + [event("LOUD", k, size) for k, size in enumerate((2, 6, 12, 40))]
    c = Fake(NS(days=days, events=events), dict(QUIET=8.0, LOUD=64.0))
    r = c.at_rate(2.0)
    assert r["thresholds"] == dict(LOUD=32, QUIET=4) and all(v <= 2.0 for v in r["station_rate"].values())
    assert r["station_recall"] == dict(LOUD=0.25, QUIET=0.75) and r["macro"] == 0.5 and r["pooled"] == 0.5
    assert abs(r["delay_median"] - 0.6) < 1e-9 and abs(r["pick_median"] - 0.2) < 1e-9
    assert all(rate > 2.0 for v, rate in c.tried["QUIET"] if v < 4)  # every lower threshold tried was over the rate
    rows = c.rows(r["thresholds"])
    assert [(x["station"], x["detected"]) for x in rows] == [("QUIET", False), ("QUIET", True), ("QUIET", True), ("QUIET", True),
                                                             ("LOUD", False), ("LOUD", False), ("LOUD", False), ("LOUD", True)]  # fmt: skip
    assert c.outcomes(r["thresholds"])[1] == ("QUIET", 20001, "QUIET1", True)
