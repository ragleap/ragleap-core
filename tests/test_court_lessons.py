"""Verified lessons, stage 0 (#2197): the lesson record, the private screen, the adoption gate, quarantine and the hash chain.
Every lesson, instance and person here is invented. No database, no model, no network."""
import copy
import hashlib
import json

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
    ("-----BEGIN RSA PRIVATE KEY-----", "api_key"),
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


