"""Checks for the synthetic measurement grid, without the full tuning run."""

import ast
import json
from pathlib import Path

import pytest


def test_measurement_grid_pairs_conditions_and_preserves_rule_wins():
    np = pytest.importorskip("numpy")
    notebook = Path(__file__).resolve().parents[1] / "examples" / "wear_study.ipynb"
    cells = json.loads(notebook.read_text(encoding="utf-8"))["cells"]
    source = next(
        "".join(cell["source"])
        for cell in cells
        if "".join(cell["source"]).startswith("# Keep the tuned settings fixed")
    )
    tree = ast.parse(source, feature_version=(3, 10))
    tree.body = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "measurement_stress_grid"
    ]
    seeds = (101, 102, 103, 104)
    policies = {"operator rule": object(), "kalman predictive": object()}
    calls = []

    def evaluate(policy, selected, **settings):
        calls.append((policy, selected, settings))
        losses = (
            (100, 100, 100, 100)
            if policy is policies["operator rule"]
            else (110, 99, 100, 106)
        )
        return {}, [{"lost_parts": value} for value in losses]

    scope = {"np": np, "evaluate": evaluate}
    exec(compile(tree, str(notebook), "exec"), scope)
    rows = list(scope["measurement_stress_grid"](policies, iter(seeds)))
    assert [row[:2] for row in rows] == [
        (1.0, 5), (1.0, 25), (3.0, 5), (3.0, 25), (6.0, 5), (6.0, 25)
    ]
    assert len(calls) == 12
    for i, row in enumerate(rows):
        noise, cadence, operator, predictor, delta, lo, hi, *counts = row
        settings = {"meas_sigma": noise, "measure_every": cadence}
        assert calls[2 * i] == (policies["operator rule"], seeds, settings)
        assert calls[2 * i + 1] == (policies["kalman predictive"], seeds, settings)
        assert (operator, predictor, delta) == (100, 103.75, 3.75)
        assert lo < delta < hi
        assert counts == [2, 1, 1]
