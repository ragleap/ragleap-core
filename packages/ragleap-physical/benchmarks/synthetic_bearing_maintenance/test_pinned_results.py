"""Pin the held-out results behind claim C65 (invented data, simulation only)."""
from pathlib import Path

import pytest

import evaluate as ev

DOC = Path(__file__).resolve().parent / "EXPERIMENT.md"

PINNED = {
    "fixed": {"threshold": 0.00825, "tp": 2490, "fp": 378, "tn": 14272, "fn": 110, "unknown": 750},
    "trend": {"threshold": 0.00875, "tp": 2413, "fp": 717, "tn": 13933, "fn": 187, "unknown": 750},
}
# scenario: (fixed false positives, trend false positives, fixed misses, trend misses)
BY_SCENARIO = {
    "healthy": (0, 8, 0, 0),
    "wear": (147, 226, 5, 2),
    "load_shift": (39, 173, 0, 0),
    "sensor_spike": (90, 144, 0, 0),
    "weak_wear": (102, 166, 105, 185),
}
LABELS = {"healthy": "Healthy", "wear": "Progressive wear", "load_shift": "Benign load shift",
          "sensor_spike": "Sensor spikes", "weak_wear": "Weak wear"}


@pytest.fixture(scope="module")
def report():
    return ev.experiment()


def test_held_out_counts_and_thresholds_are_pinned(report):
    for name, want in PINNED.items():
        got = report["aggregate"][name]
        assert report["tuning"][name]["selected_threshold_m_s"] == want["threshold"], name
        for key in ("tp", "fp", "tn", "fn", "unknown"):
            assert got[key] == want[key], (name, key)


def test_scenario_counts_are_pinned(report):
    assert set(report["by_scenario"]) == set(BY_SCENARIO)
    for scenario, want in BY_SCENARIO.items():
        g = report["by_scenario"][scenario]
        assert (g["fixed"]["fp"], g["trend"]["fp"], g["fixed"]["fn"], g["trend"]["fn"]) == want, scenario


def test_the_negative_result_sentence_is_true(report):
    fixed, trend = report["aggregate"]["fixed"], report["aggregate"]["trend"]
    for metric in ("precision", "recall", "f1"):
        assert trend[metric] < fixed[metric], metric
    assert trend["fp"] > fixed["fp"]
    wear = report["by_scenario"]["wear"]
    assert wear["fixed"]["fn"] - wear["trend"]["fn"] == 3


def test_the_tables_in_experiment_md_match_the_report(report):
    text = DOC.read_text(encoding="utf-8")
    for name, label in (("fixed", "Fixed"), ("trend", "Trend")):
        a = report["aggregate"][name]
        row = "| %s | %.5f | %d | %d | %d | %d | %.2f%% | %.2f%% | %.2f%% | %.2f%% |" % (
            label, report["tuning"][name]["selected_threshold_m_s"], a["tp"], a["fp"], a["tn"], a["fn"],
            100 * a["precision"], 100 * a["recall"], 100 * a["f1"], 100 * a["false_positive_rate"])
        assert row in text, row
    for scenario, label in LABELS.items():
        g = report["by_scenario"][scenario]
        row = "| %s | %d | %d | %d | %d |" % (label, g["fixed"]["fp"], g["trend"]["fp"], g["fixed"]["fn"], g["trend"]["fn"])
        assert row in text, row
