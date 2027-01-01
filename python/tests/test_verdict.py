"""The paired comparison and the stopping rule of tinypicker.verdict, on made-up rows."""

import numpy as np

from tinypicker import verdict


def rows(detected, stations=None, days=None):
    n = len(detected)
    return [dict(station=(stations or ["A"] * n)[k], day=(days or list(range(n)))[k], event_id=f"e{k}", detected=bool(detected[k]),
                 refined=True, in_coda=False, pick_error=0.1) for k in range(n)]  # fmt: skip


def test_paired_difference_and_interval():
    rng = np.random.default_rng(0)
    n = 4000
    a = rng.random(n) < 0.60
    b = rng.random(n) < 0.50
    days = [k // 20 for k in range(n)]
    p = verdict.paired(rows(a, days=days), rows(b, days=days))
    assert p["n"] == n and p["station_days"] == 200
    assert abs(p["difference"] - (a.mean() - b.mean())) < 1e-12
    assert p["interval"][0] < p["difference"] < p["interval"][1]
    assert 0.05 < p["interval"][0] and p["interval"][1] < 0.15
    assert p["only_a"] == int((a & ~b).sum()) and p["only_b"] == int((~a & b).sum())


def test_paired_keeps_only_selected_rows():
    a, b = [1, 1, 0, 0], [0, 1, 0, 1]
    st = ["A", "A", "STEP", "STEP"]
    p = verdict.paired(rows(a, st), rows(b, st), lambda r: r["station"] != "STEP")
    assert p["n"] == 2 and p["recall_a"] == 1.0 and p["recall_b"] == 0.5


def test_identical_detectors_have_no_difference():
    a = [1, 0, 1, 1, 0, 1] * 50
    p = verdict.paired(rows(a), rows(a))
    assert p["difference"] == 0.0 and p["interval"] == [0.0, 0.0]


def result(diff, lo, pick_tp=0.2, pick_fp=0.2):
    return dict(vs_filterpicker=dict(all=dict(difference=diff, interval=[lo, diff + 0.02])),
                detectors=dict(tinypicker=dict(abs_pick_error=pick_tp), filterpicker=dict(abs_pick_error=pick_fp)))  # fmt: skip


def test_stopping_rule():
    assert verdict.decide(result(0.05, 0.03))["verdict"] == "continue"
    assert verdict.decide(result(0.029, 0.01))["verdict"] == "stop"  # under the 3-point margin
    assert verdict.decide(result(0.05, -0.01))["verdict"] == "stop"  # interval reaches zero
    assert verdict.decide(result(0.05, 0.03, pick_tp=0.35, pick_fp=0.2))["verdict"] == "stop"  # picks worse by more than 0.1 s
    assert verdict.decide(result(0.05, 0.03, pick_tp=0.30, pick_fp=0.2))["verdict"] == "continue"
    assert verdict.MARGIN == 0.03 and verdict.PICK_ALLOWANCE_S == 0.1
