"""Model router (#2080 part 1): pure selection, fallback order and key bookkeeping."""
import copy
import json
from pathlib import Path

import pytest

from core import model_router as router

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "core" / "model_router_example.json").read_text(encoding="utf-8"))
TENANT = {"models": ["large", "small", "home"], "keys": {"host-a": ["a1", "a2"], "host-b": ["b1", "b2"]}}


def cfg(**changes):
    return {**copy.deepcopy(CONFIG), **changes}


def get(task, health=None, now=100, tenant=TENANT, config=CONFIG, **kw):
    return router.candidates(config, task, tenant, health or {}, now, **kw)


def pairs(result):
    return [(c["model_id"], c["key_ref"]) for c in result["candidates"]]


def test_the_example_is_valid_and_a_task_uses_its_profile_then_the_fallback():
    assert router.validate_config(CONFIG) == {"ok": True}
    assert pairs(get("read")) == [("small", "b1"), ("small", "b2"), ("large", "a1"), ("large", "a2")]
    assert [c["profile"] for c in get("read")["candidates"]] == ["lite", "lite", "default", "default"]


def test_a_calculation_uses_no_model():
    assert get("calculate")["no_model"] is True and get("calculate")["candidates"] == []


def test_automatic_choice_takes_the_cheapest_then_fastest():
    result = get("translate")
    assert [p[0] for p in pairs(result)] == ["small", "small", "home", "large", "large"]
    assert result["reason"].startswith("automatic")


def test_capability_needs_filter_and_a_named_profile_overrides_them():
    assert all(c["model_id"] != "small" for c in get("judge")["candidates"])
    assert pairs(get("judge", profile="lite"))[0] == ("small", "b1")


def test_tool_use_is_required_when_the_task_asks_for_it():
    config = cfg(tasks={"act": {"tool_use": True}})
    assert "home" not in [p[0] for p in pairs(get("act", config=config))]


def test_only_enabled_models_and_the_tenants_own_keys():
    tenant = {"models": ["small"], "keys": {"host-b": ["mine"], "host-a": ["a1"]}}
    assert pairs(get("read", tenant=tenant)) == [("small", "mine")]
    assert get("judge", tenant=tenant)["error"] == "no_usable_model"
    assert get("read", tenant={"models": ["small"], "keys": {}})["error"] == "no_usable_model"


def test_local_only_never_leaves_the_local_model():
    assert pairs(get("translate", local_only=True)) == [("home", None)]
    assert get("read", local_only=True)["error"] == "no_usable_model"


def test_a_profile_entry_can_limit_the_keys():
    config = cfg(profiles={"lite": [{"model": "small", "keys": ["b2", "other"]}]}, fallback_profiles=[])
    assert pairs(get("read", config=config)) == [("small", "b2")]


def test_another_family_is_preferred_but_not_required():
    assert get("read")["candidates"][0]["family"] == "beta"
    assert get("read", avoid_family="beta")["candidates"][0]["family"] == "alpha"
    assert get("translate", avoid_family="beta")["candidates"][0]["model_id"] == "home"
    only = {"models": ["large"], "keys": {"host-a": ["a1"]}}
    assert pairs(get("critique", tenant=only, avoid_family="alpha")) == [("large", "a1")]


def test_a_rate_limit_cools_the_key_down_and_it_returns_later():
    health = router.record({}, "host-b", "b1", "rate_limit", 100, 60)
    assert pairs(get("read", health, now=159))[:1] == [("small", "b2")]
    assert ("small", "b1") not in pairs(get("read", health, now=159))
    assert pairs(get("read", health, now=160))[:2] == [("small", "b2"), ("small", "b1")]


def test_an_auth_error_marks_the_key_bad_for_good_and_reports_it():
    health = router.record({}, "host-b", "b1", "auth", 100, 60)
    later = router.record(health, "host-b", "b1", "ok", 200, 60)
    assert ("small", "b1") not in pairs(get("read", later, now=10**9))
    assert router.bad_keys(later) == ["host-b/b1"]


def test_the_key_that_failed_longest_ago_goes_first():
    health = router.record({}, "host-b", "b1", "timeout", 50, 60)
    health = router.record(health, "host-b", "b2", "timeout", 40, 60)
    assert pairs(get("read", health))[:2] == [("small", "b2"), ("small", "b1")]


def test_record_does_not_change_its_input_and_blames_no_key_for_bad_output():
    before = router.record({}, "host-b", "b1", "timeout", 1, 60)
    snapshot = copy.deepcopy(before)
    router.record(before, "host-b", "b1", "auth", 2, 60)
    assert before == snapshot
    assert router.record({}, "host-b", "b1", "bad_output", 1, 60) == {}
    assert router.record({}, "host-b", "b1", "refusal", 1, 60) == {}
    assert router.record({}, "local-server", None, "timeout", 1, 60) == {}
    with pytest.raises(ValueError):
        router.record({}, "host-b", "b1", "surprise", 1, 60)


def test_a_success_ends_a_cool_down():
    health = router.record({}, "host-b", "b1", "rate_limit", 100, 60)
    health = router.record(health, "host-b", "b1", "ok", 101, 60)
    assert ("small", "b1") in pairs(get("read", health, now=102))


def step(error, task="read", index=0, tried=(), config=CONFIG):
    choices = get(task, config=config)["candidates"]
    return router.next_choice(config, choices, choices[index], error, list(tried))


def test_the_rule_table_decides_the_next_step():
    assert step("rate_limit")["choice"]["key_ref"] == "b2" and step("rate_limit")["action"] == "other_key"
    assert step("timeout")["action"] == "other_profile"
    assert step("timeout")["choice"]["model_id"] == "large"
    assert step("refusal")["error"] == "no_fallback"
    assert step("bad_output")["error"] == "no_fallback"
    assert step("nonsense")["error"] == "unknown_error"


def test_another_model_in_the_same_profile_and_tried_choices_are_skipped():
    assert step("bad_output", "translate")["choice"]["model_id"] == "home"
    assert step("bad_output", "translate", tried=[("home", None)])["choice"]["model_id"] == "large"
    assert step("rate_limit", tried=[("small", "b2")])["choice"]["model_id"] == "large"


@pytest.mark.parametrize("error", ["rate_limit", "auth"])
def test_a_key_that_failed_is_not_used_again_with_another_model(error):
    models = copy.deepcopy(CONFIG["models"])
    models["large"]["provider"] = "host-b"
    config = cfg(models=models)
    result = step(error, config=config, tried=[("small", "b2"), ("large", "b2")])
    assert result["error"] == "no_fallback"


@pytest.mark.parametrize("change, where", [
    ({"version": 2}, "top"), ({"extra": 1}, "top"), ({"models": {}}, "models"),
    ({"profiles": {"p": [{"model": "missing"}]}}, "profiles.p"), ({"profiles": {"p": []}}, "profiles.p"),
    ({"tasks": {}}, "tasks"), ({"tasks": {"t": {"min_reasoning": 4}}}, "tasks.t"),
    ({"rules": {"auth": ["retry_forever"]}}, "rules"), ({"rules": {"nope": []}}, "rules"),
    ({"fallback_profiles": ["missing"]}, "fallback_profiles"), ({"cooldown_seconds": 0}, "cooldown_seconds"),
])
def test_bad_configuration_is_refused_by_place(change, where):
    assert router.validate_config(cfg(**change)) == {"ok": False, "error": "bad_config", "where": where}
    assert get("read", config=cfg(**change))["error"] == "bad_config"


@pytest.mark.parametrize("field, value", [("reasoning", 0), ("cost", True), ("local", "no"), ("entered", "today"),
                                          ("provider", "A B"), ("context_window", 0), ("model", "")])
def test_a_bad_model_row_is_refused(field, value):
    models = copy.deepcopy(CONFIG["models"])
    models["small"][field] = value
    assert router.validate_config(cfg(models=models))["where"] == "models.small"


def test_bad_requests_are_refused():
    assert get("nope")["error"] == "unknown_task"
    assert get("read", profile="nope")["error"] == "unknown_profile"
    assert get("read", local_only="yes")["error"] == "bad_request"
    assert get("read", tenant={"models": "small"})["error"] == "bad_request"


def test_the_source_names_no_model_or_provider():
    source = (ROOT / "core" / "model_router.py").read_text(encoding="utf-8").lower()
    named = [m[k] for m in CONFIG["models"].values() for k in ("model", "provider")]
    named += ["gemini", "claude", "gpt", "llama", "ollama", "openai", "anthropic", "mistral"]
    assert [n for n in named if n in source] == []


def test_a_model_row_with_a_missing_or_extra_field_is_refused():
    for change in (lambda row: row.pop("family"), lambda row: row.update(extra=1)):
        models = copy.deepcopy(CONFIG["models"])
        change(models["small"])
        assert router.validate_config(cfg(models=models))["where"] == "models.small"


def test_keys_on_a_profile_entry_must_be_a_list_of_names():
    config = cfg(profiles={"lite": [{"model": "small", "keys": "b1"}]}, fallback_profiles=[])
    assert router.validate_config(config)["where"] == "profiles.lite"


def test_the_failed_choice_is_never_offered_again():
    config = cfg(rules={"timeout": ["other_key"]})
    assert step("timeout", config=config)["choice"]["key_ref"] == "b2"


def test_other_key_never_switches_the_model():
    config = cfg(rules={"timeout": ["other_key"]})
    assert step("timeout", config=config, tried=[["small", "b2"]])["error"] == "no_fallback"
