"""Verified lessons, stage 0 (#2197): the lesson record, the private screen, the adoption gate, quarantine and the hash chain.
Every lesson, instance and person here is invented. No database, no model, no network."""
import ast
import copy
import hashlib
import inspect
import json
import random

import pytest

from core.court import lessons as L
from core.court import prooflog


def at(day, hour=10):
    return f"2026-12-{day:02d}T{hour:02d}:00:00+00:00"


STRATEGY = {"id": "reframe", "name": "reframe the question", "changes": ["question"], "cost": "cheap", "fits": ["no_gain"]}
TEMPLATE = {"name": "tidy reader", "fields": ["records"], "tags": ["dates"], "expected": "a list of dated entries"}


def raw(**kw):
    base = {"id": "reframe-first", "kind": "strategy_entry", "target": "strategies", "version": 1,
            "change": {"entry_id": "reframe", "entry": dict(STRATEGY)},
            "provenance": {"origin": "inst-far", "evidence": ["kac-101", "kac-102"], "summary": "Helped on 12 of 14 known-answer cases.",
                           "works": "stuck cases with no gain", "fails": "cases with one agent", "at": at(1)}}
    base.update(kw)
    return base


def template_raw(**kw):
    base = raw(id="tidy-reader", kind="registry_entry", target="registry.templates",
               change={"entry_id": "reader", "entry": dict(TEMPLATE)})
    base.update(kw)
    return base


def sealed(**kw):
    made = L.seal(raw(**kw))
    assert made["ok"], made
    return made["lesson"]


def checked(lesson, **kw):
    base = {"lesson_id": lesson["id"], "lesson_hash": lesson["hash"], "instance": "inst-home", "by": "person:tester-1", "at": at(2),
            "checks": [{"name": "kac-suite", "cases": 20, "failed": 0}, {"name": "kac-edge", "cases": 5, "failed": 0}],
            "before": 0.6, "after": 0.7}
    base.update(kw)
    return base


def approved(lesson, **kw):
    base = {"lesson_id": lesson["id"], "lesson_hash": lesson["hash"], "by": "person:approver-1", "at": at(3), "decision": "adopt"}
    base.update(kw)
    return base


def adopted(lesson=None, state=None, day=3):
    lesson = lesson or sealed()
    out = L.adopt(state or L.empty_state()["state"], lesson, checked(lesson, at=at(day - 1)), approved(lesson, at=at(day)))
    assert out["ok"], out
    return out["state"]


def two_versions():
    one, two = sealed(), sealed(version=2, change={"entry_id": "reframe", "entry": dict(STRATEGY, cost="medium")})
    state = adopted(one)
    return L.adopt(state, two, checked(two, at=at(4)), approved(two, at=at(5)))["state"], one, two


def frozen(*values):
    return json.dumps(values, sort_keys=True, default=repr)


# ---------------------------------------------------------------- the lesson record

def test_a_sealed_lesson_is_in_a_normal_form_with_the_hash_of_every_other_field():
    lesson = sealed()
    body = {k: v for k, v in lesson.items() if k != "hash"}
    assert lesson["hash"] == hashlib.sha256(prooflog.canonical(body).encode("ascii")).hexdigest()
    assert lesson["change"]["entry"]["needs"] == {"templates": [], "checkers": [], "packs": [], "model_profiles": [], "evidence_types": []}
    assert L.validate_lesson(lesson) == {"ok": True, "lesson": lesson}
    assert L.seal(dict(raw(), hash="0" * 64))["lesson"] == lesson


def test_a_registry_template_lesson_may_change_only_descriptive_fields():
    made = L.seal(template_raw())
    assert made["ok"] and made["lesson"]["change"]["entry"] == {"name": "tidy reader", "fields": ["records"], "tags": ["dates"],
                                                               "expected": "a list of dated entries"}
    assert L.seal(template_raw(change={"entry_id": "reader", "entry": {"tags": []}}))["ok"]
    assert L.seal(template_raw(change={"entry_id": "reader", "entry": {}}))["error"] == "bad_change"
    assert L.seal(template_raw(change={"entry_id": "reader", "entry": {"colour": "red"}}))["error"] == "bad_change"
    assert L.seal(template_raw(change={"entry_id": "Reader", "entry": dict(TEMPLATE)}))["error"] == "bad_change"


def test_a_lesson_changed_after_sealing_fails_its_hash():
    lesson = sealed()
    changed = copy.deepcopy(lesson)
    changed["change"]["entry"]["cost"] = "medium"
    assert L.validate_lesson(changed)["error"] == "bad_hash"
    assert L.validate_lesson(dict(lesson, version=2))["error"] == "bad_hash"


@pytest.mark.parametrize("target", L.PROTECTED)
@pytest.mark.parametrize("kind", L.KINDS)
def test_a_lesson_can_never_target_a_protected_area(target, kind):
    out = L.seal(raw(kind=kind, target=target))
    assert out == {"ok": False, "error": "protected_target", "target": target}
    assert L.validate_lesson(dict(raw(kind=kind, target=target), hash="0" * 64))["error"] == "protected_target"


@pytest.mark.parametrize("field", L.PROTECTED_FIELDS)
def test_a_change_that_names_a_protected_field_is_refused(field):
    entry = dict(STRATEGY, **{field: 1})
    assert L.seal(raw(change={"entry_id": "reframe", "entry": entry}))["error"] == "protected_target"
    entry = dict(TEMPLATE, **{field: 1})
    assert L.seal(template_raw(change={"entry_id": "reader", "entry": entry}))["error"] == "protected_target"


def test_the_protected_list_covers_the_areas_the_issue_names():
    for area in ("safety_rules", "permissions", "approval_gate", "rods_limits", "proof_gates", "execution_logic"):
        assert area in L.PROTECTED
    for limit in ("max_tokens", "max_live", "max_depth", "token_cap", "level", "limits"):
        assert limit in L.PROTECTED_FIELDS


@pytest.mark.parametrize("target", ["Permissions", " permissions", "registry.templates", "anything", "", 1, None, ["strategies"]])
def test_a_target_outside_the_allowed_list_is_refused(target):
    assert L.seal(raw(target=target))["error"] == "bad_target"


@pytest.mark.parametrize("change,reason", [
    ({"entry_id": "other", "entry": STRATEGY}, "entry_id"),
    ({"entry_id": "reframe", "entry": dict(STRATEGY, cost="free")}, "bad_cost"),
    ({"entry_id": "reframe", "entry": dict(STRATEGY, grant="all")}, "unknown_field"),
])
def test_a_strategy_change_must_be_a_valid_strategy_record(change, reason):
    assert L.seal(raw(change=change)) == {"ok": False, "error": "bad_change", "reason": reason}


@pytest.mark.parametrize("field,value,code", [
    ("id", "Reframe", "bad_id"), ("id", "", "bad_id"), ("id", "a" * 41, "bad_id"), ("kind", "code", "bad_kind"), ("kind", "rule", "bad_kind"),
    ("version", 0, "bad_version"), ("version", True, "bad_version"), ("version", 10 ** 7, "bad_version"), ("version", 1.0, "bad_version"),
    ("change", {"entry": STRATEGY}, "bad_change"), ("change", [], "bad_change"),
    ("provenance", {"origin": "inst-far"}, "bad_provenance"), ("provenance", {"origin": "", "evidence": ["k"]}, "bad_provenance"),
    ("provenance", {"origin": "inst-far", "evidence": ["k"], "trusted": True}, "bad_provenance"),
    ("provenance", {"origin": "inst-far", "evidence": ["k"], "reputation": 9}, "bad_provenance"),
    ("provenance", {"origin": "inst-far", "evidence": ["k"], "at": "2026-12-01T10:00:00"}, "bad_provenance"),
    ("provenance", {"origin": "inst-far", "evidence": ["k", "k"]}, "bad_provenance"),
    ("provenance", {"origin": "inst-far", "evidence": ["k"] * 0}, "bad_provenance"),
])
def test_bad_fields_get_their_own_code(field, value, code):
    assert L.seal(raw(**{field: value}))["error"] == code


def test_unknown_and_missing_fields():
    assert L.seal(dict(raw(), trusted=True)) == {"ok": False, "error": "unknown_field", "field": "trusted"}
    assert L.seal(dict(raw(), **{"someone@example.com": 1}))["field"] == "?"        # a key is never repeated when it could be private
    assert L.seal({**raw(), 1: 2}) == {"ok": False, "error": "unknown_field", "field": "?"}
    for key in L.FIELDS[:-1]:
        assert L.seal({k: v for k, v in raw().items() if k != key}) == {"ok": False, "error": "missing_field", "field": key}
    assert L.validate_lesson(raw()) == {"ok": False, "error": "missing_field", "field": "hash"}


def test_a_lesson_too_big_or_not_plain_is_refused():
    assert L.seal(raw(change={"entry_id": "reframe", "entry": dict(STRATEGY, text="x" * L.MAX_LESSON)}))["error"] == "too_big"
    assert L.seal(raw(version=10 ** 5000))["error"] == "bad_lesson"
    assert L.seal(raw(version=float("nan")))["error"] == "bad_lesson"
    assert L.seal(raw(change={"entry_id": "reframe", "entry": {1: 2, "a": 3}}))["error"] == "bad_lesson"


def test_validation_does_not_change_the_caller_data():
    data = raw()
    before = frozen(data)
    L.seal(data)
    L.validate_lesson(dict(data, hash="0" * 64))
    L.screen_private(data)
    assert frozen(data) == before


# ---------------------------------------------------------------- the private screen

PRIVATE = [
    ("write to someone@example.com", "email"), ("SOMEONE.ELSE+tag@mail.example.org", "email"),
    ("api_key = abcd1234efgh5678", "api_key"), ("password: correcthorse99", "api_key"), ("Bearer abcdefghijklmnop1234", "api_key"),
    ("ghp_" + "a1" * 15, "api_key"), ("sk-" + "x9" * 12, "api_key"), ("AKIA" + "ABCDEFGHIJ123456", "api_key"), ("Ab1" * 12, "api_key"),
    ("-----BEGIN RSA " + "PRIVATE KEY-----", "api_key"),
    ("pay GB82 WEST 1234 5698 7654 32 today", "iban"), ("DE89370400440532013000", "iban"),
    ("card 4111 1111 1111 1111", "card"), ("5500-0000-0000-0004", "card"),
    ("host 192.0.2.10", "ip"), ("v6 2001:db8::1 here", "ip"), ("fe80::1", "ip"),
    ("call +1 555 010 0199", "phone"), ("(555) 010-0199 x", "phone"), ("0201234567", "phone"),
    ("see /Users/someone/notes.txt", "path"), ("/home/someone/x", "path"), ("C:\\Users\\someone\\file", "path"),
]
CLEAN = ["Helped on 12 of 14 known-answer cases.", at(1), "version 1.2.3", "0" * 64, hashlib.sha256(b"x").hexdigest(), "kac-101",
         "at 10:00:00 UTC", "the users of the court", "a/b/c", "card games", "1234 5678", "2026-12-20", "max 4000 tokens", "e-mail at the desk",
         "DE00 is not a number", "4111-1111", "300.1.2.3", "GB82 west"]


@pytest.mark.parametrize("text,kind", PRIVATE)
def test_private_looking_text_is_refused_with_its_kind_and_never_repeated(text, kind):
    for where, lesson in (("provenance.summary", raw(provenance=dict(raw()["provenance"], summary=text))),
                          ("change.entry.text", raw(change={"entry_id": "reframe", "entry": dict(STRATEGY, text=text)}))):
        out = L.screen_private(lesson)
        assert out == {"ok": False, "error": "private_" + kind, "pattern": kind, "where": where}
        assert text not in json.dumps(out)


@pytest.mark.parametrize("text", CLEAN)
def test_ordinary_text_passes_the_screen(text):
    out = L.screen_private(raw(provenance=dict(raw()["provenance"], summary=text)))
    assert out["ok"] and out["clean"], (text, out)


def test_a_clean_invented_lesson_passes_the_screen_with_its_own_hash_and_times():
    out = L.screen_private(sealed())
    assert out == {"ok": True, "clean": True, "checked": list(L.PATTERNS), "note": L.SCREEN_NOTE}
    assert "a screen, not a guarantee" in out["note"]
    assert L.screen_private(L.seal(template_raw())["lesson"])["ok"]


def test_a_lesson_whose_own_hash_holds_a_card_like_run_is_still_adopted():
    lesson = next(les for les in (sealed(version=v) for v in range(1, 2000)) if not L.screen_private(les)["ok"])
    assert L.screen_private(lesson)["where"] == "hash"
    out = L.adopt(L.empty_state(), lesson, checked(lesson), approved(lesson))
    assert out["ok"], out


def test_keys_lists_and_long_numbers_are_screened_too():
    assert L.screen_private({"a": {"someone@example.com": 1}}) == {"ok": False, "error": "private_email", "pattern": "email", "where": "a"}
    assert L.screen_private({"a": [1, "x", "192.0.2.7"]})["where"] == "a.2"
    assert L.screen_private({"n": 5550100199})["error"] == "private_phone"
    assert L.screen_private({"n": 4111111111111111})["error"] == "private_card"
    assert L.screen_private({"n": 12345678})["ok"]


def test_every_private_code_is_a_pattern_kind():
    assert L.PRIVATE_CODES == tuple("private_" + p for p in L.PATTERNS)


def test_the_screen_refuses_what_it_cannot_read():
    assert L.screen_private("text")["error"] == "bad_lesson"
    assert L.screen_private({"a": float("inf")})["error"] == "bad_lesson"
    assert L.screen_private({"a": "x" * (L.MAX_LESSON + 1)})["error"] == "too_big"


# ---------------------------------------------------------------- the adoption gate

def test_a_valid_lesson_with_validation_and_approval_is_adopted_at_its_version():
    lesson = sealed()
    out = L.adopt(L.empty_state(), lesson, checked(lesson), approved(lesson))
    assert out["ok"] and out["adopted"] == {"lesson_id": "reframe-first", "version": 1, "hash": lesson["hash"]}
    rec = out["record"]
    assert (rec["seq"], rec["action"], rec["prev"], rec["replaces"], rec["at"]) == (1, "adopt", L.GENESIS, None, at(3))
    assert rec["validation"]["by"] == "person:tester-1" and rec["approval"]["by"] == "person:approver-1"
    assert L.history(out["state"])["active"] == [{"lesson_id": "reframe-first", "version": 1, "hash": lesson["hash"], "kind": "strategy_entry",
                                                  "target": "strategies", "entry_id": "reframe", "seq": 1}]


def test_a_lesson_cannot_be_adopted_without_validation():
    lesson = sealed()
    out = L.adopt(L.empty_state(), lesson, None, approved(lesson))
    assert out["error"] == "no_validation"
    assert L.history(out["state"])["active"] == []


def test_a_lesson_cannot_be_adopted_without_approval():
    lesson = sealed()
    out = L.adopt(L.empty_state(), lesson, checked(lesson), None)
    assert out["error"] == "no_approval"
    assert L.history(out["state"])["active"] == []


@pytest.mark.parametrize("by,code", [("employee:ops", "not_a_person"), ("service:ci", "not_a_person"), ("Person:someone", "not_a_person"),
                                     ("someone", "not_a_person"), ("person:", "not_a_person"), ("person:a b", "bad_approval"), (None, "bad_approval"),
                                     ("person:" + "a" * 58, "bad_approval")])
def test_only_a_named_person_can_approve(by, code):
    lesson = sealed()
    assert L.adopt(L.empty_state(), lesson, checked(lesson), approved(lesson, by=by))["error"] == code


@pytest.mark.parametrize("change,code", [
    ({"lesson_hash": "0" * 64}, "approval_mismatch"), ({"lesson_id": "other"}, "approval_mismatch"), ({"decision": "rollback"}, "wrong_decision"),
    ({"decision": "yes"}, "bad_approval"), ({"at": "2026-12-03"}, "bad_approval"), ({"note": "ok"}, "bad_approval"), ({"reason": ""}, "bad_approval"),
    ({"at": at(1)}, "approval_before_validation"),
])
def test_an_approval_must_name_this_lesson_and_this_hash(change, code):
    lesson = sealed()
    assert L.adopt(L.empty_state(), lesson, checked(lesson), approved(lesson, **change))["error"] == code


def test_an_approval_for_one_lesson_cannot_adopt_another():
    first, second = sealed(), sealed(id="split-other", change={"entry_id": "split", "entry": dict(STRATEGY, id="split", name="split")})
    assert L.adopt(L.empty_state(), second, checked(second), approved(first))["error"] == "approval_mismatch"
    assert L.adopt(L.empty_state(), second, checked(first), approved(second))["error"] == "validation_mismatch"


@pytest.mark.parametrize("change,code", [
    ({"lesson_hash": "0" * 64}, "validation_mismatch"), ({"instance": "inst-far"}, "not_local"),
    ({"checks": [{"name": "kac-suite", "cases": 20, "failed": 1}]}, "validation_failed"), ({"after": 0.6}, "no_improvement"),
    ({"after": 0.5}, "no_improvement"), ({"checks": []}, "bad_validation"), ({"checks": [{"name": "k", "cases": 1, "failed": 2}]}, "bad_validation"),
    ({"before": True}, "bad_validation"), ({"after": float("nan")}, "bad_validation"), ({"by": "a b"}, "bad_validation"),
    ({"at": "soon"}, "bad_validation"), ({"extra": 1}, "bad_validation"),
])
def test_validation_must_be_local_and_passing_and_measure_a_gain(change, code):
    lesson = sealed()
    assert L.adopt(L.empty_state(), lesson, checked(lesson, **change), approved(lesson))["error"] == code


def test_failed_cases_are_named_in_the_refusal():
    lesson = sealed()
    out = L.adopt(L.empty_state(), lesson, checked(lesson, checks=[{"name": "kac-edge", "cases": 5, "failed": 2}]), approved(lesson))
    assert out["failed"] == ["kac-edge"]


def test_the_origin_is_never_trusted():
    for origin in ("inst-far", "inst-trusted", "court-main"):
        lesson = sealed(provenance={"origin": origin, "evidence": ["kac-1"]})
        assert L.adopt(L.empty_state(), lesson, None, approved(lesson))["error"] == "no_validation"
        assert L.adopt(L.empty_state(), lesson, checked(lesson), None)["error"] == "no_approval"
        assert L.adopt(L.empty_state(), lesson, checked(lesson, instance=origin), approved(lesson))["error"] == "not_local"
    assert L.seal(raw(provenance={"origin": "inst-far", "evidence": ["k"], "signature": "x"}))["error"] == "bad_provenance"


@pytest.mark.parametrize("target", L.PROTECTED)
def test_a_lesson_for_a_protected_area_is_refused_by_adopt_even_with_validation_and_approval(target):
    lesson = dict(raw(target=target), hash="0" * 64)
    out = L.adopt(L.empty_state(), lesson, checked(lesson), approved(lesson))
    assert out["error"] == "protected_target"
    assert L.history(out["state"])["quarantined"] == [{"seq": 1, "lesson_id": "reframe-first", "reason": "protected_target"}]


def test_a_private_lesson_is_refused_and_quarantined_without_its_content_or_hash():
    lesson = sealed(provenance={"origin": "inst-far", "evidence": ["kac-1"], "summary": "ask someone@example.com"})
    out = L.adopt(L.empty_state(), lesson, checked(lesson), approved(lesson))
    assert out["error"] == "private_email"
    rec = out["state"]["chain"][0]
    assert (rec["action"], rec["lesson_id"], rec["lesson_hash"], rec["reason"]) == ("quarantine", "reframe-first", None, "private_email")
    assert "example.com" not in json.dumps(out)


@pytest.mark.parametrize("lid", ["c-4111-1111-1111-1111", "a-5550100199"])
def test_an_id_that_looks_private_is_never_stored_or_repeated(lid):
    lesson = dict(raw(id=lid), hash="0" * 64)
    out = L.adopt(L.empty_state(), lesson, None, None)
    assert out["error"] == "bad_hash" and L.screen_private(lesson)["error"] in ("private_card", "private_phone")
    assert out["state"]["chain"][0]["lesson_id"] is None and lid not in json.dumps(out)
    held = L.quarantine(L.empty_state(), lesson, "received")
    assert held["record"]["lesson_id"] is None and lid not in json.dumps(L.history(held["state"]))
    forged = copy.deepcopy(held["state"])
    forged["chain"][0]["lesson_id"] = lid
    assert L.history({"version": 1, "chain": relink(forged["chain"])})["problems"] == [{"code": "bad_record", "seq": 1}]


def test_a_key_that_looks_private_is_never_repeated():
    for key in ("5550100199", "4111111111111111"):
        out = L.seal({**raw(), key: 1})
        assert out == {"ok": False, "error": "unknown_field", "field": "?"}


def test_every_refused_lesson_is_quarantined_with_its_reason_and_no_content():
    lesson = sealed()
    out = L.adopt(L.empty_state(), lesson, checked(lesson, after=0.1), approved(lesson))
    rec = out["state"]["chain"][0]
    assert rec["reason"] == "no_improvement" and rec["lesson_hash"] == hashlib.sha256(prooflog.canonical(lesson).encode()).hexdigest()
    assert "reframe the question" not in json.dumps(out["state"]) and rec["at"] is None
    junk = L.adopt(L.empty_state(), "not a lesson", None, None)
    assert junk["error"] == "bad_lesson" and junk["state"]["chain"][0]["lesson_id"] is None


def test_a_refused_approval_far_ahead_cannot_block_later_records():
    lesson = sealed()
    held = L.adopt(L.empty_state(), lesson, checked(lesson), approved(lesson, by="employee:ops", at="2999-01-01T00:00:00+00:00"))
    assert held["error"] == "not_a_person" and held["state"]["chain"][0]["at"] is None
    assert L.adopt(held["state"], lesson, checked(lesson), approved(lesson))["ok"]


def test_versions_go_up_and_one_entry_has_one_lesson():
    state = adopted()
    lesson = sealed()
    assert L.adopt(state, lesson, checked(lesson, at=at(4)), approved(lesson, at=at(5)))["error"] == "stale_version"
    two = sealed(version=2, change={"entry_id": "reframe", "entry": dict(STRATEGY, cost="medium")})
    out = L.adopt(state, two, checked(two, at=at(4)), approved(two, at=at(5)))
    assert out["ok"] and out["record"]["replaces"] == 1
    other = sealed(id="reframe-again")
    assert L.adopt(state, other, checked(other, at=at(4)), approved(other, at=at(5))) == {
        "ok": False, "error": "entry_taken", "by": "reframe-first", "state": L.adopt(state, other, checked(other, at=at(4)), approved(other, at=at(5)))["state"]}


def test_a_new_version_keeps_its_entry_so_rollback_cannot_leave_two_lessons_on_one_entry():
    state = adopted()
    moved = sealed(version=2, change={"entry_id": "split", "entry": dict(STRATEGY, id="split", name="split")})
    assert L.adopt(state, moved, checked(moved, at=at(4)), approved(moved, at=at(5)))["error"] == "entry_moved"
    other = template_raw(id="reframe-first", version=2)
    other = L.seal(other)["lesson"]
    assert L.adopt(state, other, checked(other, at=at(4)), approved(other, at=at(5)))["error"] == "entry_moved"
    rival = sealed(id="reframe-again")
    assert L.adopt(state, rival, checked(rival, at=at(4)), approved(rival, at=at(5)))["error"] == "entry_taken"
    seen = L.history(state)["active"]
    assert [(a["lesson_id"], a["entry_id"]) for a in seen] == [("reframe-first", "reframe")]


def test_times_come_from_the_records_and_never_go_back():
    state = adopted(day=10)
    two = sealed(version=2)
    assert L.adopt(state, two, checked(two, at=at(4)), approved(two, at=at(5)))["error"] == "out_of_order"
    source = inspect.getsource(L)
    assert "now(" not in source and "time.time" not in source and "today(" not in source


def test_the_module_is_pure_and_has_no_sharing_code():
    tree = ast.parse(inspect.getsource(L))
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert imported == {"hashlib", "ipaddress", "json", "math", "re", "datetime", "core"}
    froms = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "core.court" for a in n.names}
    assert froms == {"ciphers", "prooflog", "registry", "rods", "strategies"}
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    for word in ("append_log", "read", "connect", "urlopen", "socket", "send", "export", "publish", "share", "_connect", "random", "open"):
        assert word not in names, word


def test_adopt_never_changes_its_inputs_and_shares_nothing_with_them():
    state = adopted()
    two = sealed(version=2)
    val, app = checked(two, at="2026-12-04T11:00:00+01:00"), approved(two, at="2026-12-05T11:00:00+01:00")
    before = frozen(state, two, val, app)
    for out in (L.adopt(state, two, val, app), L.adopt(state, two, None, app), L.quarantine(state, two, "received")):
        assert frozen(state, two, val, app) == before
        assert out["state"]["chain"] is not state["chain"]
        assert all(a is not b for a, b in zip(out["state"]["chain"], state["chain"]))
        assert out["state"]["chain"][:1] == state["chain"]


def test_the_state_may_be_the_answer_of_empty_state_or_adopt():
    lesson = sealed()
    out = L.adopt(L.empty_state(), lesson, checked(lesson), approved(lesson))
    two = sealed(version=2)
    assert L.adopt(out, two, checked(two, at=at(4)), approved(two, at=at(5)))["ok"]


# ---------------------------------------------------------------- quarantine

def test_a_caller_can_quarantine_a_lesson_on_receipt():
    out = L.quarantine(L.empty_state(), sealed(), "received", at(1))
    assert out["ok"] and out["record"]["reason"] == "received" and out["record"]["at"] == at(1)
    assert L.history(out["state"])["quarantined"] == [{"seq": 1, "lesson_id": "reframe-first", "reason": "received"}]
    assert L.quarantine(L.empty_state(), sealed(), "because")["error"] == "bad_reason"
    assert L.quarantine(L.empty_state(), sealed(), "received", "yesterday")["error"] == "bad_time"
    assert L.quarantine(adopted(day=9), sealed(), "received", at(1))["error"] == "out_of_order"
    assert set(L.REASONS) >= set(L.PRIVATE_CODES) | set(L.CALLER_REASONS)


def test_quarantine_does_not_block_a_later_adoption_after_validation_and_approval():
    held = L.quarantine(L.empty_state(), sealed(), "received", at(1))["state"]
    lesson = sealed()
    out = L.adopt(held, lesson, checked(lesson), approved(lesson))
    assert out["ok"] and out["record"]["seq"] == 2


# ---------------------------------------------------------------- the hash chain

def three():
    state = L.quarantine(L.empty_state(), sealed(), "received", at(1))["state"]
    state = adopted(state=state)
    two = sealed(version=2)
    return L.adopt(state, two, checked(two, at=at(4)), approved(two, at=at(5)))["state"]


def test_an_intact_chain_says_so_and_gives_its_head():
    state = three()
    out = L.history(state)
    assert out["intact"] and out["problems"] == [] and out["length"] == 3 and out["head"] == state["chain"][-1]["digest"]
    assert [r["action"] for r in out["records"]] == ["quarantine", "adopt", "adopt"]
    assert L.history(state, out["head"])["intact"]
    assert L.history(L.empty_state())["head"] == L.GENESIS and L.CHAIN_NOTE in out["says"]


@pytest.mark.parametrize("tamper,code,seq", [
    (lambda c: c[1]["lesson"]["change"]["entry"].update(cost="expensive"), "digest_mismatch", 2),
    (lambda c: c[1].update(at=at(2)), "digest_mismatch", 2),
    (lambda c: c[0].update(reason="reported"), "digest_mismatch", 1),
    (lambda c: c.pop(1), "bad_seq", 2),
    (lambda c: c.reverse(), "bad_seq", 1),
    (lambda c: c[2].update(prev="0" * 64), "bad_prev", 3),
])
def test_a_changed_removed_or_moved_record_breaks_the_chain(tamper, code, seq):
    state = copy.deepcopy(three())
    tamper(state["chain"])
    out = L.history(state)
    assert not out["intact"] and out["problems"] == [{"code": code, "seq": seq}] and out["active"] == []
    assert out["says"][0].startswith(f"The chain is broken at record {seq}")
    lesson = sealed(version=3)
    assert L.adopt(state, lesson, checked(lesson, at=at(6)), approved(lesson, at=at(7)))["error"] == "broken_chain"
    assert L.quarantine(state, lesson, "received")["error"] == "broken_chain"


def test_a_record_removed_from_the_end_shows_only_against_a_kept_head():
    state = three()
    head = L.history(state)["head"]
    cut = {"version": 1, "chain": state["chain"][:-1]}
    assert L.history(cut)["intact"]
    assert L.history(cut, head)["problems"] == [{"code": "head_mismatch", "seq": 2}]
    assert L.history(cut, "x")["error"] == "bad_head"


def relink(chain):
    prev = L.GENESIS
    for i, rec in enumerate(chain):
        rec.update(seq=i + 1, prev=prev)
        rec["digest"] = hashlib.sha256(prooflog.canonical({k: v for k, v in rec.items() if k != "digest"}).encode()).hexdigest()
        prev = rec["digest"]
    return chain


def test_a_forged_but_relinked_record_is_still_read_with_every_rule():
    state = copy.deepcopy(three())
    state["chain"][1]["lesson"]["target"] = "permissions"
    relink(state["chain"])
    assert L.history(state)["problems"] == [{"code": "bad_record", "seq": 2}]
    state = copy.deepcopy(three())
    state["chain"][2]["at"] = at(1)
    relink(state["chain"])
    assert L.history(state)["problems"] == [{"code": "out_of_order", "seq": 3}]
    for index, field, value in ((1, "approval", {"by": "employee:ops"}), (1, "validation", {"instance": "inst-far"}),
                                (1, "validation", {"after": 0.1}), (0, "lesson_hash", "x"), (0, "reason", "because"), (1, "version", 7)):
        state = copy.deepcopy(three())
        rec = state["chain"][index]
        rec[field] = {**rec[field], **value} if type(value) is dict else value
        assert L.history({"version": 1, "chain": relink(state["chain"])})["problems"] == [{"code": "bad_record", "seq": index + 1}], field
    state = copy.deepcopy(three())
    state["chain"].append({"action": "rollback", "lesson_id": "nobody", "at": at(9)})
    assert L.history({"version": 1, "chain": relink(state["chain"])})["problems"] == [{"code": "bad_record", "seq": 4}]


@pytest.mark.parametrize("state", [None, [], {}, {"version": 2, "chain": []}, {"version": 1}, {"version": 1, "chain": {}},
                                   {"version": 1, "chain": [1]}, {"version": 1, "chain": [], "x": 1}, {"version": True, "chain": []}])
def test_a_state_that_is_not_a_state_is_refused(state):
    assert L.history(state)["error"] == "bad_state"
    assert L.adopt(state, sealed(), None, None)["error"] == "bad_state"


def test_the_chain_has_a_ceiling_and_keeps_room_for_rollbacks():
    lesson = sealed()
    state = adopted(lesson)
    limit = L.MAX_CHAIN - L.ROLLBACK_ROOM
    while len(state["chain"]) < limit:
        state = L.quarantine(state, None, "received")["state"]
    assert L.quarantine(state, None, "received") == {"ok": False, "error": "too_big", "what": "chain", "limit": limit}
    two = sealed(version=2)
    assert L.adopt(state, two, checked(two, at=at(4)), approved(two, at=at(5))) == {"ok": False, "error": "too_big", "what": "chain", "limit": limit}
    refused = L.adopt(state, two, None, None)
    assert refused == {"ok": False, "error": "no_validation"}                # refused, and no room left to quarantine it
    back = L.rollback(state, lesson["id"], {"lesson_id": lesson["id"], "lesson_hash": lesson["hash"], "by": "person:approver-2",
                                            "at": at(8), "decision": "rollback", "reason": "the measured result went down"})
    assert back["ok"] and back["record"]["seq"] == limit + 1 and L.history(back["state"])["active"] == []
    big = {"version": 1, "chain": state["chain"] + state["chain"][:L.ROLLBACK_ROOM + 1]}
    assert L.history(big)["error"] == "too_big"


# ---------------------------------------------------------------- rollback

def roll(lesson, **kw):
    base = {"lesson_id": lesson["id"], "lesson_hash": lesson["hash"], "by": "person:approver-2", "at": at(8), "decision": "rollback",
            "reason": "the measured result went down"}
    base.update(kw)
    return base


def test_adoption_is_reversible_and_traced():
    state, one, two = two_versions()
    out = L.rollback(state, "reframe-first", roll(two))
    assert out["ok"] and out["restored"] == {"lesson_id": "reframe-first", "version": 1, "hash": one["hash"]}
    rec = out["record"]
    assert (rec["action"], rec["from_version"], rec["from_hash"], rec["restored_version"], rec["seq"]) == ("rollback", 2, two["hash"], 1, 3)
    assert rec["approval"]["reason"] == "the measured result went down" and rec["prev"] == state["chain"][-1]["digest"]
    seen = L.history(out["state"])
    assert seen["intact"] and [r["action"] for r in seen["records"]] == ["adopt", "adopt", "rollback"]
    assert seen["active"][0]["version"] == 1 and seen["active"][0]["hash"] == one["hash"]
    last = L.rollback(out["state"], "reframe-first", roll(one, at=at(9)))
    assert last["ok"] and last["restored"] is None and last["record"]["restored_version"] is None
    seen = L.history(last["state"])
    assert seen["active"] == [] and seen["length"] == 4 and seen["records"][0]["version"] == 1
    assert L.rollback(last["state"], "reframe-first", roll(one, at=at(10)))["error"] == "not_adopted"


def test_a_rolled_back_version_can_be_adopted_again_only_through_the_gate():
    state, _one, two = two_versions()
    back = L.rollback(state, "reframe-first", roll(two))["state"]
    assert L.adopt(back, two, None, approved(two, at=at(9)))["error"] == "no_validation"
    again = L.adopt(back, two, checked(two, at=at(9)), approved(two, at=at(10)))
    assert again["ok"] and again["record"]["replaces"] == 1


@pytest.mark.parametrize("change,code", [
    ({"lesson_hash": "0" * 64}, "approval_mismatch"), ({"by": "employee:ops"}, "not_a_person"), ({"decision": "adopt"}, "wrong_decision"),
    ({"reason": " "}, "bad_approval"), ({"at": at(1)}, "out_of_order"),
])
def test_a_rollback_needs_a_person_a_reason_and_the_current_hash(change, code):
    state, one, two = two_versions()
    assert L.rollback(state, "reframe-first", roll(two, **change))["error"] == code
    assert L.rollback(state, "reframe-first", roll(one))["error"] == "approval_mismatch"
    assert L.rollback(state, "reframe-first", None)["error"] == "no_approval"
    without = roll(two)
    del without["reason"]
    assert L.rollback(state, "reframe-first", without)["error"] == "bad_approval"


def test_a_rollback_of_something_not_adopted_or_on_a_broken_chain_is_refused():
    state, _one, two = two_versions()
    assert L.rollback(state, "never-adopted", roll(two))["error"] == "not_adopted"
    assert L.rollback(state, "Bad Id", roll(two))["error"] == "bad_id"
    broken = copy.deepcopy(state)
    broken["chain"][0]["validation"]["after"] = 0.99
    assert L.rollback(broken, "reframe-first", roll(two))["error"] == "broken_chain"
    relinked = copy.deepcopy(state)
    relinked["chain"][1]["lesson"]["change"]["entry"]["cost"] = "expensive"
    relink(relinked["chain"])
    assert L.rollback(relinked, "reframe-first", roll(two)) == {"ok": False, "error": "broken_chain", "problems": [{"code": "bad_record", "seq": 2}]}
    back = copy.deepcopy(L.rollback(state, "reframe-first", roll(two))["state"])
    back["chain"][2]["approval"]["by"] = "employee:ops"
    assert L.history({"version": 1, "chain": relink(back["chain"])})["problems"] == [{"code": "bad_record", "seq": 3}]


def test_rollback_never_changes_its_inputs():
    state, _one, two = two_versions()
    app = roll(two, at="2026-12-08T11:00:00+01:00")
    before = frozen(state, app)
    out = L.rollback(state, "reframe-first", app)
    assert frozen(state, app) == before and out["state"]["chain"][:2] == state["chain"] and out["state"]["chain"] is not state["chain"]
    assert all(a is not b for a, b in zip(out["state"]["chain"], state["chain"]))
    L.rollback(state, "reframe-first", dict(app, by="employee:ops"))
    assert frozen(state, app) == before


# ---------------------------------------------------------------- nothing raises

class Odd:
    """A value whose comparisons and hash raise: no check may lean on them."""

    def __eq__(self, other):
        raise RuntimeError("eq")

    def __lt__(self, other):
        raise RuntimeError("lt")

    __hash__ = None


JUNK = [None, "", " ", "x", "reframe", "\ud800", "a\x00b", "x" * 100_000, 0, 1, -1, True, 2.5, float("nan"), float("inf"), 10 ** 5000,
        -(10 ** 400), b"x", [], [1], {}, {1: 2}, {"a": 1, 2: "b", None: [], (1,): {}}, [{}], [[[[[[[[[[[]]]]]]]]]]],
        {"x": {"y": {"z": [1, {"w": float("nan")}]}}}, (1,), set(), frozenset({"x"}), Odd(), object(), "person:someone", "employee:ops",
        "0" * 64, at(5), "0001-01-01T00:00:00+05:00", "someone@example.com", "permissions", "strategies", ["kac-1"], {"entry_id": "reframe"}]


def public():
    return sorted(n for n, f in inspect.getmembers(L, inspect.isfunction) if not n.startswith("_") and f.__module__ == L.__name__)


def answer_ok(out):
    assert type(out) is dict and out["ok"] in (True, False)
    if not out["ok"]:
        assert type(out["error"]) is str


def base_args():
    state, _one, two = two_versions()
    three_ = sealed(version=3)
    return {"adopt": [state, three_, checked(three_, at=at(6)), approved(three_, at=at(7))], "empty_state": [], "history": [state, None],
            "quarantine": [state, three_, "received", at(9)], "rollback": [state, "reframe-first", roll(two)], "screen_private": [three_],
            "seal": [raw()], "validate_lesson": [three_]}


def test_the_fuzz_covers_every_public_function():
    assert public() == sorted(base_args())


def test_every_argument_position_takes_every_junk_value():
    for name, args in base_args().items():
        answer_ok(getattr(L, name)(*args))
        for pos in range(len(args)):
            for value in JUNK:
                answer_ok(getattr(L, name)(*[value if i == pos else a for i, a in enumerate(args)]))


def test_every_record_field_takes_every_junk_value():
    state, _one, _two = two_versions()
    three_ = sealed(version=3)
    for field in L.FIELDS + ("extra", 1):
        for value in JUNK:
            les = {**three_, field: value}
            for out in (L.validate_lesson(les), L.seal(les), L.screen_private(les), L.adopt(state, les, checked(three_), approved(three_)),
                        L.quarantine(state, les, "received")):
                answer_ok(out)
    for name, make in (("provenance", lambda v: raw(provenance=v)), ("entry", lambda v: raw(change={"entry_id": "reframe", "entry": v}))):
        keys = L.PROVENANCE_FIELDS if name == "provenance" else ("id", "name", "changes", "cost", "fits", "needs", "max_uses", "text")
        good = raw()["provenance"] if name == "provenance" else STRATEGY
        for field in keys:
            for value in JUNK:
                answer_ok(L.seal(make({**good, field: value})))
    for field in L.TEMPLATE_FIELDS:
        for value in JUNK:
            answer_ok(L.seal(template_raw(change={"entry_id": "reader", "entry": {**TEMPLATE, field: value}})))


def test_every_validation_and_approval_field_takes_every_junk_value():
    state, _one, two = two_versions()
    three_ = sealed(version=3)
    val, app = checked(three_, at=at(6)), approved(three_, at=at(7))
    for field in L.VALIDATION_FIELDS + ("extra",):
        for value in JUNK + [[{"name": "k", "cases": value, "failed": 0}] for value in JUNK[:16]]:
            answer_ok(L.adopt(state, three_, {**val, field: value}, app))
    for field in L.APPROVAL_FIELDS + ("extra",):
        for value in JUNK:
            answer_ok(L.adopt(state, three_, val, {**app, field: value}))
            answer_ok(L.rollback(state, "reframe-first", {**roll(two), field: value}))


def maybe_relink(chain):
    try:
        return relink([dict(r) for r in chain])
    except (TypeError, ValueError):            # a value the canonical form cannot hold: the chain stays broken as it is
        return chain


def test_every_chain_record_field_takes_every_junk_value_relinked_or_not():
    state, _one, two = two_versions()
    state = L.quarantine(state, None, "received")["state"]
    fields = sorted({k for rec in state["chain"] for k in rec})
    for index in range(len(state["chain"])):
        for field in fields:
            for value in JUNK:
                broken = copy.copy(state["chain"])
                broken[index] = {**broken[index], field: value}
                for chain in (broken, maybe_relink(broken) if field not in ("seq", "prev", "digest") else broken):
                    for out in (L.history({"version": 1, "chain": chain}), L.rollback({"version": 1, "chain": chain}, "reframe-first", roll(two)),
                                L.quarantine({"version": 1, "chain": chain}, None, "received")):
                        answer_ok(out)


def test_random_junk_never_raises():
    rnd = random.Random(2197)
    state, one, _two = two_versions()
    for _ in range(1500):
        les = {**raw(), **{rnd.choice(list(L.FIELDS) + ["x"]): rnd.choice(JUNK) for _ in range(rnd.randint(0, 3))}}
        if rnd.random() < 0.5:
            les["provenance"] = {rnd.choice(list(L.PROVENANCE_FIELDS)): rnd.choice(JUNK)}
        val = {**checked(one), rnd.choice(list(L.VALIDATION_FIELDS)): rnd.choice(JUNK)}
        app = {**approved(one), rnd.choice(list(L.APPROVAL_FIELDS)): rnd.choice(JUNK)}
        st = rnd.choice([state, L.empty_state(), {"version": 1, "chain": [rnd.choice(JUNK)]}, rnd.choice(JUNK)])
        for out in (L.seal(les), L.validate_lesson(les), L.screen_private(les), L.adopt(st, les, val, app), L.adopt(st, rnd.choice(JUNK), val, app),
                    L.rollback(st, rnd.choice(["reframe-first"] + JUNK[:8]), app), L.quarantine(st, les, rnd.choice(L.REASONS + ("x",))),
                    L.history(st, rnd.choice([None, "0" * 64, rnd.choice(JUNK)]))):
            answer_ok(out)
