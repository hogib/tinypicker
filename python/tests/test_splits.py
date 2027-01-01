"""The split of docs/05 and its gate. No waveform is read by these tests."""

import datetime as dt

import pytest

from tinypicker import splits, waveforms
from tinypicker.catalog import VISIBILITY, Catalog, coda_seconds, haversine_km


def t(s: str) -> float:
    return dt.datetime.fromisoformat(s).replace(tzinfo=dt.timezone.utc).timestamp()


DAY = 86400.0


def test_parts_match_the_document():
    assert splits.SEARCH.stations == set("BKES DURS PURS DEMI MANT BAND KAND SEMS".split())
    assert splits.VALIDATION.stations == set("STEP CMH ELBA KIRK".split())
    assert splits.TEST.stations == set("AKHS VIZE KURT".split())
    assert splits.TEST_VAN.stations == set("DYDN GEVA TVAN VMUR".split())
    # the periods of search, validation and test do not overlap
    assert splits.SEARCH.t1 <= splits.VALIDATION.t0 and splits.VALIDATION.t1 <= splits.TEST.t0
    assert [p.test for p in splits.PARTS] == [False, False, True, True]


def test_part_of():
    assert splits.part_of("BKES", t("2025-03-01"), t("2025-03-02")) == "search"
    assert splits.part_of("STEP", t("2025-11-01"), t("2025-11-02")) == "validation"
    assert splits.part_of("AKHS", t("2026-03-01"), t("2026-03-02")) == "test"
    assert splits.part_of("TVAN", t("2026-02-01"), t("2026-02-02")) == "test_van"
    # a search station outside the search period belongs to no part
    assert splits.part_of("BKES", t("2025-11-01"), t("2025-11-02")) is None
    # an interval that straddles the end of its part
    assert splits.part_of("BKES", t("2025-09-30T23:00"), t("2025-10-01T01:00")) is None
    # the excluded fortnight, at a search station inside the search period
    assert splits.part_of("BAND", t("2025-04-20"), t("2025-04-21")) is None
    assert splits.part_of("BAND", t("2025-04-15T23:00"), t("2025-04-16T00:30")) is None
    assert splits.part_of("BAND", t("2025-05-01"), t("2025-05-02")) == "search"
    # a station of no part
    assert splits.part_of("ELZG", t("2025-03-01"), t("2025-03-02")) is None


def test_gate_refuses_test_stations_until_the_freeze():
    for station in ("AKHS", "VIZE", "KURT", "DYDN", "GEVA", "TVAN", "VMUR"):
        for day in ("2024-06-01", "2026-03-01"):  # any period, not only the test period
            with pytest.raises(splits.Closed):
                splits.require_open(station, t(day), t(day) + DAY, level=0)
            splits.require_open(station, t(day), t(day) + DAY, level=1)


def test_gate_refuses_the_excluded_fortnight_even_after_the_freeze():
    for level in (0, 1, 5):
        with pytest.raises(splits.Closed):
            splits.require_open("BAND", t("2025-04-23"), t("2025-04-24"), level=level)
        with pytest.raises(splits.Closed):
            splits.require_open("AKHS", t("2025-04-30T23:00"), t("2025-05-01T01:00"), level=level)


def test_gate_refuses_stations_of_no_part():
    for station in ("ELZG", "CTKS", "NOPE"):
        with pytest.raises(splits.Closed):
            splits.require_open(station, t("2025-03-01"), t("2025-03-02"), level=5)


def test_gate_opens_search_and_validation():
    splits.require_open("PURS", t("2025-08-10"), t("2025-08-11"), level=0)
    splits.require_open("STEP", t("2025-10-27"), t("2025-10-28"), level=0)


def test_repository_is_not_frozen_yet():
    """No freeze tag exists, so the test parts are closed in this checkout."""
    splits.freeze_level.cache_clear()
    assert splits.freeze_level() == 0
    with pytest.raises(splits.Closed):
        splits.require_open("AKHS", t("2026-03-01"), t("2026-03-02"))


def test_even_the_file_index_of_a_test_station_is_closed():
    waveforms.index.cache_clear()
    with pytest.raises(splits.Closed):
        waveforms.index("AKHS")
    with pytest.raises(splits.Closed):
        waveforms.index("ELZG")


def test_visibility_and_arrivals(tmp_path):
    lat, lon = splits.STATIONS["BKES"]
    rows = [  # id, time, lat offset in degrees (about 111 km each), magnitude
        ("near-small", "2025-03-01T00:10:00Z", 0.2, 0.5),   # 22 km, any magnitude: visible
        ("mid-small", "2025-03-01T00:20:00Z", 1.0, 1.5),    # 111 km, below M2: not visible
        ("mid-m2", "2025-03-01T00:30:00Z", 1.0, 2.1),       # 111 km, M2.1: visible
        ("far-m3", "2025-03-01T00:40:00Z", 3.0, 3.2),       # 333 km, M3.2: visible
        ("far-m2", "2025-03-01T00:50:00Z", 3.0, 2.9),       # 333 km, below M3: not visible
    ]
    path = tmp_path / "cat.csv"
    path.write_text(
        "event_id,time,latitude,longitude,depth_km,author,catalog,contributor,contributor_id,mag_type,magnitude,mag_author,region\n"
        + "".join(f"{i},{when},{lat + dlat},{lon},10,x,x,x,1,ML,{mag},x,x\n" for i, when, dlat, mag in rows)
    )
    cat = Catalog(path)
    assert VISIBILITY == ((50.0, 0.0), (150.0, 2.0), (400.0, 3.0), (1500.0, 4.5))

    class FixedSpeed:  # stands in for TauP: 6 km/s P, 3.5 km/s S
        def ps(self, dist_km, depth_km):
            return dist_km / 6.0, dist_km / 3.5

        def first(self, dist_km, depth_km, phases=None):
            return dist_km / 6.0

    got = cat.arrivals(lat, lon, t("2025-03-01"), t("2025-03-01T02:00"), FixedSpeed())
    assert [a.event_id for a in got] == ["near-small", "mid-m2", "far-m3"]
    near = got[0]
    assert abs(near.dist_km - float(haversine_km(lat, lon, lat + 0.2, lon))) < 1e-6
    assert abs(near.p - (t("2025-03-01T00:10:00") + near.dist_km / 6.0)) < 1e-6
    # the noise screen's catalogue half sees every event within 300 km, whatever its size
    seen = cat.any_event(lat, lon, t("2025-03-01"), t("2025-03-01T02:00"), FixedSpeed())
    assert {e[0] for e in seen} == {"near-small", "mid-small", "mid-m2"}
    assert 20 < coda_seconds(2.0) < 30 and coda_seconds(9.0) == 3600.0
