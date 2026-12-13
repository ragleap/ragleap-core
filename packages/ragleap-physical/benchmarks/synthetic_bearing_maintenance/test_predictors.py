"""Causality, isolation and scoring contracts for invented samples."""
from dataclasses import replace

import pytest

import evaluate as ev
from bearing_log import Evaluation, Sample, generate
from predictors import scores


def rows(values):
    return tuple(Sample(i * 60, value, 0.5) for i, value in enumerate(values))


@pytest.mark.parametrize("trend", [False, True])
def test_only_telemetry(trend):
    data, truth = generate(7, "wear")
    with pytest.raises(ValueError, match="telemetry Sample only"):
        list(scores(truth, trend=trend))
    class LeakySample(Sample):
        positive = True
    with pytest.raises(ValueError, match="telemetry Sample only"):
        list(scores([LeakySample(0, 0.01, 0.5)], trend=trend))
    assert len(list(scores(data, trend=trend))) == 120


@pytest.mark.parametrize("trend", [False, True])
def test_prefix_and_streaming(trend):
    data = rows([0.004, 0.005, 0.006, 0.007, 0.03, 0.0])
    full = list(scores(data, trend=trend))
    for i in range(1, len(data) + 1):
        assert list(scores(data[:i], trend=trend)) == full[:i]
    changed = data[:4] + (replace(data[4], vibration_m_s=0.0), replace(data[5], vibration_m_s=0.09))
    assert list(scores(changed, trend=trend))[:4] == full[:4]
    def source():
        yield data[0]
        raise AssertionError("read future sample before returning score")
    assert next(scores(source(), trend=trend)) == full[0]


def test_fixed_and_trend_math():
    data = rows([0.004 + i * 0.001 for i in range(10)])
    fixed = list(scores(data, trend=False))
    trend = list(scores(data, trend=True))
    assert fixed == [(r.t_s, r.vibration_m_s) for r in data]
    assert trend[0] == fixed[0]
    assert [s for _, s in trend[1:]] == pytest.approx([r.vibration_m_s + 0.005 for r in data[1:]])
    falling = rows([0.015 - i * 0.001 for i in range(10)])
    assert list(scores(falling, trend=True)) == list(scores(falling, trend=False))
    # The old low value must be outside the eight-sample trailing window.
    assert list(scores(rows([0.0] + [0.005] * 8), trend=True))[-1][1] == pytest.approx(0.005)


def test_predictor_inputs_and_label_independence(monkeypatch):
    data, truth = generate(9, "wear")
    seen = []
    original = ev.scores
    def spy(samples, *, trend):
        assert type(samples) is tuple
        assert all(type(row) is Sample for row in samples)
        seen.append(trend)
        return original(samples, trend=trend)
    monkeypatch.setattr(ev, "scores", spy)
    monkeypatch.setattr(ev, "generate", lambda seed, scenario: (data, truth))
    first = list(ev.runs([9]))
    altered = tuple(replace(t, positive=not t.positive, wear=0.123, maintenance=not t.maintenance) for t in truth)
    monkeypatch.setattr(ev, "generate", lambda seed, scenario: (data, altered))
    second = list(ev.runs([9]))
    assert len(seen) == 20
    assert [r[2] for r in first] == [r[2] for r in second]
    assert first[0][3] != second[0][3]


def test_count_and_unknown_tail():
    truth = tuple(Evaluation(i, 0.0, False, label) for i, label in enumerate([True, False, False, True, None, None]))
    scored = list(enumerate([0.5, 0.6, 0.1, 0.2, 0.9, 0.0]))
    c = ev.count(scored, truth, 0.5)
    assert c == ev.Counts(1, 1, 1, 1, 2)
    assert all(c.metrics()[metric] == 0.5 for metric in ("f1", "precision", "recall", "false_positive_rate"))
    assert ev.Counts().metrics()["precision"] is None
    assert ev.Counts().metrics()["recall"] is None
    assert ev.Counts().metrics()["f1"] is None
    assert ev.Counts().metrics()["false_positive_rate"] is None


def test_alignment():
    truth = (Evaluation(0, 0.0, False, False),)
    with pytest.raises(ValueError, match="lengths differ"):
        ev.count([], truth, 0.5)
    with pytest.raises(ValueError, match="times differ"):
        ev.count([(1, 0.0)], truth, 0.5)


def test_seed_overlap(monkeypatch):
    monkeypatch.setattr(ev, "HELD_OUT", (0,))
    with pytest.raises(ValueError, match="seeds overlap"):
        ev.experiment()


def test_development_only_and_tie_break(monkeypatch):
    calls = []
    original = ev.runs
    original_fit = ev.fit
    def fit_spy(development):
        assert {r[0] for r in development} == {0}
        return original_fit(development)
    monkeypatch.setattr(ev, "fit", fit_spy)
    def spy(seeds):
        calls.append(tuple(seeds))
        return original(seeds)
    monkeypatch.setattr(ev, "runs", spy)
    monkeypatch.setattr(ev, "DEVELOPMENT", (0,))
    monkeypatch.setattr(ev, "HELD_OUT", (100,))
    report = ev.experiment()
    assert calls == [(0,), (100,)]
    assert report["development_runs"] == report["held_out_runs"] == 5
    for name in ev.MODELS:
        info = report["tuning"][name]
        assert info["selected_threshold_m_s"] == max(info["grid"], key=lambda c: (c["f1"] or 0, c["threshold_m_s"]))["threshold_m_s"]
    truth = (Evaluation(0, 0.0, False, False),)
    tied = original_fit([(0, "healthy", {name: [(0, 0.0)] for name in ev.MODELS}, truth)])
    assert all(v["selected_threshold_m_s"] == max(ev.THRESHOLDS) for v in tied.values())


def test_complete_report_reconciles():
    report = ev.experiment()
    assert report == ev.experiment()
    assert report["development_seeds"] == list(range(10))
    assert report["held_out_seeds"] == list(range(100, 130))
    assert report["held_out_runs"] == 150 and report["development_runs"] == 50
    assert len({(r["seed"], r["scenario"]) for r in report["runs"]}) == 150
    for name in ev.MODELS:
        agg = report["aggregate"][name]
        assert sum(agg[k] for k in ("tp", "fp", "tn", "fn")) == 17250
        assert agg["unknown"] == 750
        assert all(r["models"][name]["unknown"] == 5 for r in report["runs"])
        for key in ("tp", "fp", "tn", "fn", "unknown"):
            assert agg[key] == sum(r["models"][name][key] for r in report["runs"])
            assert agg[key] == sum(s[name][key] for s in report["by_scenario"].values())
        assert agg["tp"] + agg["fn"] > 0
    a, b = (report["aggregate"][n] for n in ev.MODELS)
    assert a["tp"] + a["fn"] == b["tp"] + b["fn"]
