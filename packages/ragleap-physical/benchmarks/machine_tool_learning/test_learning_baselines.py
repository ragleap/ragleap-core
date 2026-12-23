"""Pin the published baseline results of the machine-tool wrapper. Simulation only. AI-assisted, MIT."""
import json
import math
import re
from pathlib import Path

import learning_baselines as lb
import pytest

HERE = Path(__file__).resolve().parent
REPORT = HERE / "BASELINES.md"
APPROVER = "person:alice"  # a placeholder person for the tests

# policy: (refused, applied, scrap, refusal codes)
PINNED = {
    "random": (495, 305, 3421, {"step": 495}),
    "hold": (0, 0, 3491, {}),
    "proportional": (281, 303, 1449, {"range": 281}),
}


@pytest.fixture(scope="module")
def fresh():
    return lb.experiment(APPROVER)


@pytest.fixture(scope="module")
def stored():
    return json.loads(lb.RESULTS.read_text(encoding="utf-8"))


def _same(a, b, path="$"):
    if isinstance(a, float) or isinstance(b, float):
        assert math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9), path
    elif isinstance(a, dict):
        assert set(a) == set(b), path
        for k in a:
            _same(a[k], b[k], path + "." + k)
    elif isinstance(a, list):
        assert len(a) == len(b), path
        for i, (x, y) in enumerate(zip(a, b)):
            _same(x, y, f"{path}[{i}]")
    else:
        assert a == b, path


def _by_name(report):
    return {p["policy"]: p for p in report["policies"]}


def test_a_fresh_run_reproduces_the_committed_results(fresh, stored):
    _same(fresh, {k: v for k, v in stored.items() if k != "environment"})
    assert set(stored["environment"]) == {"python", "implementation", "platform", "machine", "ragleap_physical"}


def test_the_counts_are_pinned(fresh):
    for name, (refused, applied, scrap, codes) in PINNED.items():
        p = _by_name(fresh)[name]
        assert (p["refused_total"], p["applied_total"], p["scrap_total"], p["refusal_codes"]) == (
            refused, applied, scrap, codes), name
        assert p["episodes"] == 20 and p["terminated_episodes"] == 0


def test_the_negative_results_are_true(fresh):
    p = _by_name(fresh)
    steps = len(lb.SEEDS) * lb.DEFAULT_HORIZON
    assert p["random"]["refused_total"] > steps / 2
    assert p["random"]["return_mean"] < p["hold"]["return_mean"]
    assert all(e["codes"].get("range") for e in p["proportional"]["per_episode"])
    assert p["proportional"]["return_mean"] > p["hold"]["return_mean"]
    text = re.sub(r"\s+", " ", REPORT.read_text(encoding="utf-8"))
    assert "Negative result: the random policy was refused in 495 of its 800 steps" in text
    assert "Negative result: the proportional policy was refused with code range 281 times" in text


def test_the_table_in_the_report_matches_the_results(fresh):
    rows = {}
    for line in REPORT.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and cells[0] in PINNED:
            rows[cells[0]] = cells
    assert set(rows) == set(PINNED)
    for name, p in _by_name(fresh).items():
        expected = [str(p["episodes"])] + [f"{p[k]:.1f}" for k in ("return_mean", "return_stdev", "return_min",
                                                                     "return_max")]
        expected += [str(p[k]) for k in ("refused_total", "applied_total", "scrap_total")]
        assert rows[name][1:] == expected, name


def test_the_check_passes_on_the_committed_results():
    assert lb.main(["--approver", APPROVER, "--check"]) == 0


def test_the_check_fails_when_a_stored_number_differs(tmp_path, monkeypatch, stored):
    changed = json.loads(json.dumps(stored))
    changed["policies"][2]["scrap_total"] += 1
    path = tmp_path / "baselines.json"
    path.write_text(json.dumps(changed), encoding="utf-8")
    monkeypatch.setattr(lb, "RESULTS", path)
    assert lb.main(["--approver", APPROVER, "--check"]) == 1
    changed["policies"][2]["scrap_total"] -= 1
    changed["policies"][0]["return_mean"] *= 1.001
    path.write_text(json.dumps(changed), encoding="utf-8")
    assert lb.main(["--approver", APPROVER, "--check"]) == 1


def test_the_results_do_not_depend_on_which_person_approved(fresh):
    assert lb.same(lb.experiment("person:bob"), fresh)
    assert "approver" not in fresh["setup"]


@pytest.mark.parametrize("argv", [["--check"], ["--approver", "experiment:auto", "--check"],
                                  ["--approver", "person:", "--check"], ["--approver", "agent:x"]])
def test_the_cli_refuses_a_missing_or_non_person_approver(argv, capsys):
    with pytest.raises(SystemExit) as exc:
        lb.main(argv)
    assert exc.value.code == 2 and "approver" in capsys.readouterr().err
