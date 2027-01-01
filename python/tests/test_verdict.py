"""The paired comparison and the second attempt's rule (tinypicker.verdict), on made-up rows."""

import numpy as np

from tinypicker import verdict


def rows(detected, stations=None, days=None, pick=0.1):
    n = len(detected)
    return [dict(station=(stations or ["A"] * n)[k], day=(days or list(range(n)))[k], event_id=f"e{k}", detected=bool(detected[k]),
                 refined=True, in_coda=False, pick_error=pick, delay=0.4) for k in range(n)]  # fmt: skip


def test_paired_difference_and_intervals():
    rng = np.random.default_rng(0)
    n = 4000
    a = rng.random(n) < 0.60
    b = rng.random(n) < 0.50
    days = [k // 20 for k in range(n)]
    p = verdict.paired(rows(a, days=days), rows(b, days=days))
    assert p["n"] == n and p["station_days"] == 200
    assert abs(p["difference"] - (a.mean() - b.mean())) < 1e-12
    assert p["interval95"][0] <= p["interval90"][0] < p["difference"] < p["interval90"][1] <= p["interval95"][1]
    assert 0.05 < p["interval90"][0] and p["interval90"][1] < 0.15
    assert p["only_a"] == int((a & ~b).sum()) and p["only_b"] == int((~a & b).sum())


def test_paired_keeps_only_selected_rows():
    a, b = [1, 1, 0, 0], [0, 1, 0, 1]
    st = ["A", "A", "STEP", "STEP"]
    p = verdict.paired(rows(a, st), rows(b, st), lambda r: r["station"] != "STEP")
    assert p["n"] == 2 and p["recall_a"] == 1.0 and p["recall_b"] == 0.5
    c = verdict.compare(rows(a, st), rows(b, st))
    assert c["without_STEP"]["n"] == 2 and set(c["per_station"]) == {"A", "STEP"} and c["in_coda"] == dict(n=0)


def test_identical_detectors_have_no_difference():
    a = [1, 0, 1, 1, 0, 1] * 50
    p = verdict.paired(rows(a), rows(a))
    assert p["difference"] == 0.0 and p["interval90"] == [0.0, 0.0]


def test_where_the_interval_lies():
    assert verdict.MARGIN == 0.10 and verdict.PICK_ALLOWANCE_S == 0.1
    assert verdict.classify(0.01, 0.05) == "ahead"
    assert verdict.classify(0.01, 0.30) == "ahead"  # above zero, however wide
    assert verdict.classify(-0.04, 0.03) == "equivalent"
    assert verdict.classify(-0.09, -0.02) == "equivalent"  # below zero but inside the margin
    assert verdict.classify(-0.15, -0.02) == "behind"
    assert verdict.classify(-0.15, 0.02) == "undecided"
    assert verdict.classify(-0.04, 0.12) == "undecided"


def result(lo, hi, bar="stalta", pick_tp=0.1, pick_fp=0.05):
    p = dict(difference=(lo + hi) / 2, interval90=[lo, hi], interval95=[lo - 0.01, hi + 0.01])
    other = dict(difference=0.5, interval90=[0.4, 0.6], interval95=[0.4, 0.6])  # not the bar: must not decide
    det = lambda pick: dict(abs_pick_error=pick, holds_target=True)  # noqa: E731
    return dict(bar=bar, vs_stalta=dict(all=p if bar == "stalta" else other), vs_filterpicker=dict(all=p if bar == "filterpicker" else other),
                detectors=dict(tinypicker=det(pick_tp), stalta=det(0.1), filterpicker=det(pick_fp)))  # fmt: skip


def test_the_rule():
    assert verdict.decide(result(0.01, 0.05))["verdict"] == "continue"  # ahead
    assert verdict.decide(result(-0.04, 0.03))["verdict"] == "continue"  # equivalent
    assert verdict.decide(result(-0.04, 0.03, bar="filterpicker"))["verdict"] == "continue"
    assert verdict.decide(result(-0.15, -0.02))["verdict"] == "stop"  # behind
    assert verdict.decide(result(-0.15, 0.02))["verdict"] == "stop"  # undecided
    d = verdict.decide(result(0.01, 0.05, pick_tp=0.16, pick_fp=0.05))  # picks worse than FilterPicker's by more than 0.1 s
    assert d["verdict"] == "stop" and d["where"] == "ahead" and not d["checks"]["pick_time"]
    assert verdict.decide(result(0.01, 0.05, pick_tp=0.15, pick_fp=0.05))["verdict"] == "continue"


def test_pick_error_removes_the_search_offset():
    r = rows([1, 1, 0, 1], pick=0.5)
    r[0]["pick_error"], r[3]["refined"] = 0.3, False  # the unrefined onset and the missed one are left out
    assert abs(verdict.abs_pick_error(r, 0.4) - 0.1) < 1e-12
    assert abs(verdict.abs_pick_error(r, None) - 0.4) < 1e-12


def test_pieces_are_named_by_the_settings():
    a, b = dict(params=dict(s=7, l=10)), dict(params=dict(s=7, l=11))
    assert verdict.ident(a) != verdict.ident(b) and verdict.ident(a) == verdict.ident(dict(params=dict(l=10, s=7)))
    assert verdict.ident(dict(spec=dict(kind="stalta", sta=1.0))) != verdict.ident(dict(spec=dict(kind="stalta", sta=2.0)))


def test_validation_needs_the_go(capsys):
    assert verdict.main(["--part", "validation"]) == 2
    assert "--allow-validation" in capsys.readouterr().err
