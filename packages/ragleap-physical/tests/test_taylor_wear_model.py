"""The opt-in machine-tool Taylor curve matches the study notebook."""
import ast
import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from ragleap_physical.adapters import FakeMachineToolAdapter


def _notebook_taylor_class():
    notebook = Path(__file__).resolve().parents[1] / "examples" / "wear_study.ipynb"
    cells = json.loads(notebook.read_text(encoding="utf-8"))["cells"]
    source = next(
        "".join(cell["source"])
        for cell in cells
        if cell["cell_type"] == "code"
        and "class TaylorWear" in "".join(cell["source"])
        and any(isinstance(node, ast.ClassDef) and node.name == "TaylorWear"
                for node in ast.parse("".join(cell["source"])).body)
    )
    tree = ast.parse(source)
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "TaylorWear")
    scope = {"math": math, "np": SimpleNamespace(exp=math.exp)}
    exec(compile(ast.Module(body=[cls], type_ignores=[]), str(notebook), "exec"), scope)
    return scope["TaylorWear"]


def _params(**changes):
    params = {"V": 250.0, "C": 500.0, "n": 0.25, "t_cut_min": 0.1,
              "sigma": 0.0, "burst_prob": 0.0}
    params.update(changes)
    return params


def test_adapter_wear_matches_notebook_curve_for_a_deterministic_run():
    notebook_model = _notebook_taylor_class()(**_params())
    adapter = FakeMachineToolAdapter(seed=17, taylor_wear=_params())

    actual = []
    for part in range(1, 201):
        assert adapter.advance(float(part), 1)
        actual.append(adapter.wear)
    expected = [
        notebook_model.limit_um * notebook_model.shape(part / notebook_model.life_parts)
        for part in range(1, 201)
    ]

    assert adapter.wear == pytest.approx(expected[-1], rel=0, abs=1e-12)
    assert actual == pytest.approx(expected, rel=0, abs=1e-12)
    assert adapter._taylor_wear.life_min == pytest.approx(notebook_model.life_min)
    assert adapter._taylor_wear.life_parts == pytest.approx(notebook_model.life_parts)


@pytest.mark.parametrize(
    "config",
    [
        None,
        {},
        {"V": 250, "C": 500, "n": 0.25},
        {**_params(), "unexpected": 1},
        _params(V=True),
        _params(C=0),
        _params(n=0),
        _params(t_cut_min=float("inf")),
        _params(vb_limit_mm=0),
        _params(clearance_deg=0),
        _params(sigma=1),
        _params(burst_prob=1.1),
        _params(C=10 ** 400),
    ],
)
def test_invalid_taylor_assumptions_are_refused(config):
    if config is None:
        # Missing the entire model selection is valid and keeps the legacy wear law.
        adapter = FakeMachineToolAdapter()
        assert adapter._taylor_wear is None
        return
    with pytest.raises(ValueError):
        FakeMachineToolAdapter(taylor_wear=config)
