"""Strategy ladder (#2157): strategies as registry data, stuck signals from the proof log, and the next strategy. No database, no model."""
import copy

import pytest

from core.court import strategies as S

HAVE = {"templates": ["tpl-a", "tpl-b"], "checkers": ["chk-1"], "model_profiles": ["deep"], "evidence_types": ["text"]}


def strat(sid, cost="cheap", fits=("no_gain",), **kw):
    base = {"id": sid, "name": sid.replace("-", " "), "changes": ["question"], "cost": cost, "fits": list(fits)}
    base.update(kw)
    return base


def registry(*records):
    return {"version": 1, "strategies": list(records)}


# ---------------------------------------------------------------- one strategy record

def test_a_good_record_comes_back_in_a_normal_form():
    out = S.validate_strategy(strat("reframe", fits=["failed_checks", "no_gain"], changes=["team", "question"],
                                    needs={"templates": ["tpl-b", "tpl-a"]}, text="ask the question another way"))
    assert out["ok"] is True
    s = out["strategy"]
    assert s["changes"] == ["question", "team"] and s["fits"] == ["no_gain", "failed_checks"]
    assert s["needs"] == {"templates": ["tpl-a", "tpl-b"], "checkers": [], "packs": [], "model_profiles": [], "evidence_types": []}
    assert s["max_uses"] == 1 and s["text"] == "ask the question another way"


@pytest.mark.parametrize("field", ["limits", "max_tokens", "budget", "permissions", "tools", "Name"])
def test_unknown_fields_are_refused_so_a_strategy_cannot_carry_a_limit_or_a_grant(field):
    assert S.validate_strategy(dict(strat("reframe"), **{field: 1}))["error"] == "unknown_field"


def test_a_key_that_is_not_text_is_refused_without_sorting():
    assert S.validate_strategy({1: "x", "id": "reframe"})["error"] == "unknown_field"
    assert S.validate_strategy({None: 1, (1, 2): 2})["error"] == "unknown_field"


@pytest.mark.parametrize("field", S.REQUIRED)
def test_each_required_field_is_needed(field):
    rec = strat("reframe")
    del rec[field]
    assert S.validate_strategy(rec) == {"ok": False, "error": "missing_field", "field": field}


@pytest.mark.parametrize("cost", ["Cheap", "free", "", None, 0, ["cheap"], "cheap "])
def test_a_bad_cost_class_is_refused(cost):
    assert S.validate_strategy(strat("reframe", cost=cost))["error"] == "bad_cost"


@pytest.mark.parametrize("field,value,code", [
    ("id", "Reframe", "bad_id"), ("id", "1x", "bad_id"), ("id", "a" * 41, "bad_id"), ("id", 7, "bad_id"),
    ("name", "", "bad_name"), ("name", " ", "bad_name"), ("name", "x" * 81, "bad_name"), ("name", "a\nb", "bad_name"),
    ("text", "", "bad_text"), ("text", "x" * 401, "bad_text"),
    ("changes", [], "bad_changes"), ("changes", ["question", "question"], "bad_changes"), ("changes", ["rules"], "bad_changes"),
    ("changes", "question", "bad_changes"),
    ("fits", [], "bad_fits"), ("fits", ["stuck"], "bad_fits"), ("fits", ["no_gain", "no_gain"], "bad_fits"),
    ("needs", [], "bad_needs"), ("needs", {"tools": ["x"]}, "bad_needs"), ("needs", {"templates": ["Bad Id"]}, "bad_needs"),
    ("needs", {"templates": ["a", "a"]}, "bad_needs"), ("needs", {"templates": [f"t{i}" for i in range(21)]}, "bad_needs"),
    ("needs", {1: ["x"]}, "bad_needs"),
    ("max_uses", 0, "bad_max_uses"), ("max_uses", 4, "bad_max_uses"), ("max_uses", True, "bad_max_uses"), ("max_uses", 2.0, "bad_max_uses"),
    ("max_uses", 10 ** 400, "bad_max_uses"),
])
def test_bad_fields_get_their_own_code(field, value, code):
    assert S.validate_strategy(dict(strat("reframe"), **{field: value}))["error"] == code


def test_the_edges_of_the_record_are_allowed():
    rec = strat("a" * 40, name="x" * 80, text="y" * 400, max_uses=3, changes=list(S.CHANGES), fits=list(S.SIGNALS),
                needs={"templates": [f"t{i}" for i in range(20)]})
    assert S.validate_strategy(rec)["ok"] is True


def test_with_the_registered_list_a_need_that_is_not_registered_is_refused():
    rec = strat("reframe", needs={"templates": ["tpl-a"], "model_profiles": ["deep", "lite"]})
    assert S.validate_strategy(rec, HAVE) == {"ok": False, "error": "unregistered_need", "strategy": "reframe", "need": "model_profiles:lite"}
    assert S.validate_strategy(rec)["ok"] is True
    assert S.validate_strategy(strat("reframe", needs={"templates": ["tpl-a"]}), HAVE)["ok"] is True
    for bad in ([], {"tools": []}, {"templates": "tpl-a"}, {"templates": [1]}, {1: []}):
        assert S.validate_strategy(rec, bad)["error"] == "bad_registered"


# ---------------------------------------------------------------- the registry

def test_a_registry_is_sorted_by_id_and_refuses_duplicates():
    out = S.validate_registry(registry(strat("split-other-way"), strat("disprove-leader"), strat("reframe")))
    assert [s["id"] for s in out["registry"]["strategies"]] == ["disprove-leader", "reframe", "split-other-way"]
    assert S.validate_registry(registry(strat("reframe"), strat("reframe", cost="medium"))) == {"ok": False, "error": "duplicate_strategy",
                                                                                                  "strategy": "reframe"}


def test_bad_registries():
    good = registry(strat("reframe"))
    assert S.validate_registry(good)["ok"] is True
    for bad in (None, [], {}, dict(good, version=2), dict(good, version=True), dict(good, version="1"), dict(good, limits={}),
                {"version": 1}, {"version": 1, "strategies": []}, {"version": 1, "strategies": {"reframe": strat("reframe")}}, {1: 1}):
        assert S.validate_registry(bad)["error"] == "bad_registry", bad
    out = S.validate_registry(registry(strat("reframe"), strat("x", cost="dear")))
    assert out["error"] == "bad_registry" and out["where"] == "strategies.1" and out["reason"]["error"] == "bad_cost"
    big = registry(*[strat(f"s{i}") for i in range(S.MAX_STRATEGIES + 1)])
    assert S.validate_registry(big) == {"ok": False, "error": "too_big", "what": "strategies", "limit": S.MAX_STRATEGIES}
    assert S.validate_registry(registry(*[strat(f"s{i}") for i in range(S.MAX_STRATEGIES)]))["ok"] is True


def test_validation_does_not_change_the_caller_data():
    reg = registry(strat("reframe", needs={"templates": ["tpl-b", "tpl-a"]}, fits=["failed_checks", "no_gain"]))
    before = copy.deepcopy(reg)
    S.validate_registry(reg)
    S.validate_strategy(reg["strategies"][0], HAVE)
    assert reg == before
