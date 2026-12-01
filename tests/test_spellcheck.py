"""Spell check: proposes only, applies only what a person accepted, caps, tampering, routes, permissions."""
import json

import pytest
from fastapi.testclient import TestClient

from core import api as api_module
from core import permissions as perm
from core import spellcheck as sc

TEXT = "I recieve teh mail. Teh end."


class Fake:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def generate_answer(self, **kw):
        self.calls.append(kw)
        return {"answer": self.answer}


def _answer(*items):
    return json.dumps(list(items))


R = {"find": "recieve", "replace": "receive", "reason": "spelling"}
T = {"find": "teh", "replace": "the", "reason": "spelling"}


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv("SPELLCHECK_ENABLED", "true")


def test_propose_returns_ordered_changes_with_ids_and_starts():
    out = sc.propose(TEXT, Fake(_answer(T, R)))
    assert out["ok"] and [c["find"] for c in out["changes"]] == ["recieve", "teh"]
    assert [c["id"] for c in out["changes"]] == [1, 2]
    assert out["changes"][0]["start"] == TEXT.find("recieve")


def test_propose_never_edits_the_text():
    f = Fake(_answer(R))
    sc.propose(TEXT, f)
    assert "TEXT TO CHECK" in f.calls[0]["query"] and f.calls[0]["temperature"] == 0.0 and f.calls[0]["chunks"] == []
    assert "DATA" in f.calls[0]["system_prompt"]


@pytest.mark.parametrize("bad", [
    {"find": "nothere", "replace": "x"},                       # not in the text
    {"find": "Teh", "replace": "Teh"},                          # not a change
    {"find": "e", "replace": "E"},                              # occurs many times
    {"find": "", "replace": "x"},
    {"find": "recieve", "replace": 5},
    {"find": "x" * (sc.MAX_FIND + 1), "replace": "y"},
    {"find": "recieve", "replace": "y" * (sc.MAX_REPLACE + 1)},
    "junk", 7, None,
])
def test_bad_items_are_dropped(bad):
    assert sc.propose(TEXT, Fake(_answer(bad)))["changes"] == []


def test_overlapping_changes_keep_the_first():
    out = sc.propose("abcdef", Fake(_answer({"find": "abc", "replace": "x"}, {"find": "cde", "replace": "y"})))
    assert [c["find"] for c in out["changes"]] == ["abc"]


def test_change_count_is_capped():
    text = " ".join(f"w{i:03d}" for i in range(100))
    items = [{"find": f"w{i:03d}", "replace": f"v{i:03d}"} for i in range(100)]
    assert len(sc.propose(text, Fake(_answer(*items)))["changes"]) == sc.MAX_CHANGES


def test_reply_with_fences_or_chatter_still_parses_and_garbage_gives_nothing():
    assert len(sc.propose(TEXT, Fake("Here you go:\n```json\n" + _answer(R) + "\n```"))["changes"]) == 1
    for junk in ("not json", "{}", "[", "", "[1,2"):
        assert sc.propose(TEXT, Fake(junk))["changes"] == []


def test_empty_and_long_text_are_refused_without_a_model_call():
    f = Fake(_answer(R))
    assert sc.propose("  ", f)["status"] == 400 and sc.propose("x" * (sc.MAX_TEXT + 1), f)["status"] == 400
    assert f.calls == []


def test_a_model_failure_gives_a_fixed_text():
    class Boom:
        def generate_answer(self, **kw):
            raise RuntimeError("secret detail")
    out = sc.propose(TEXT, Boom())
    assert out == {"ok": False, "status": 502, "message": "The check could not be done now. Try again later."}


def test_apply_applies_only_accepted_ids():
    ch = sc.propose(TEXT, Fake(_answer(R, T)))["changes"]
    out = sc.apply(TEXT, ch, [2])
    assert out["text"] == "I recieve the mail. Teh end." and out["applied"] == 1
    assert sc.apply(TEXT, ch, [])["text"] == TEXT                      # nothing accepted, nothing changed
    assert sc.apply(TEXT, ch, [1, 2])["text"] == "I receive the mail. Teh end."


def test_a_stale_change_is_skipped():
    ch = sc.propose(TEXT, Fake(_answer(R)))["changes"]
    out = sc.apply("something else entirely", ch, [1])
    assert out["text"] == "something else entirely" and out["applied"] == 0 and out["skipped"] == 1


def test_overlapping_accepted_changes_apply_once():
    ch = [{"id": 1, "start": 0, "find": "abc", "replace": "x"}, {"id": 2, "start": 2, "find": "cde", "replace": "y"}]
    out = sc.apply("abcdef", ch, [1, 2])
    assert out["text"] == "xdef" and out["applied"] == 1 and out["skipped"] == 1


@pytest.mark.parametrize("bad", [
    {"id": True, "start": 0, "find": "a", "replace": "b"},
    {"id": 1, "start": -1, "find": "a", "replace": "b"},
    {"id": 1, "start": "0", "find": "a", "replace": "b"},
    {"id": 1, "start": 0, "find": "a", "replace": 5},
    {"id": 1, "start": 0, "find": "a", "replace": "a"},
])
def test_tampered_changes_are_not_applied(bad):
    assert sc.apply("abc", [bad], [1, True])["text"] == "abc"


def test_apply_refuses_bad_shapes():
    assert not sc.apply("abc", "x", [1])["ok"] and not sc.apply("abc", [], "x")["ok"]
    assert not sc.apply("x" * (sc.MAX_TEXT + 1), [], [])["ok"]
    assert not sc.apply("abc", [{}] * (sc.MAX_CHANGES + 1), [])["ok"]


def test_control_characters_are_removed_from_a_replacement():
    out = sc.apply("abc", [{"id": 1, "start": 0, "find": "a", "replace": "x\x00y"}], [1])
    assert out["text"] == "xybc"


# ---- routes and permissions ----

def test_routes_are_for_operators_and_up():
    for path in ("/spellcheck", "/spellcheck/apply"):
        assert perm.required_role("POST", path) == "operator"
        assert not perm.allows("viewer", perm.required_role("POST", path))
        assert perm.allows("operator", perm.required_role("POST", path))


def test_routes_are_off_by_default(monkeypatch):
    monkeypatch.delenv("SPELLCHECK_ENABLED")
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "")
    c = TestClient(api_module.app)
    assert c.post("/spellcheck", json={"text": TEXT}).status_code == 404
    assert c.post("/spellcheck/apply", json={"text": TEXT, "changes": [], "accept": []}).status_code == 404


def test_the_routes_need_the_api_key_when_one_is_set(monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "s3cret")
    c = TestClient(api_module.app)
    assert c.post("/spellcheck", json={"text": TEXT}).status_code == 401
    assert c.post("/spellcheck/apply", json={"text": TEXT, "changes": [], "accept": []}).status_code == 401


def test_propose_then_apply_through_the_routes(monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "")
    monkeypatch.setattr(sc, "_service", lambda: Fake(_answer(R, T)))
    c = TestClient(api_module.app)
    r = c.post("/spellcheck", json={"text": TEXT})
    assert r.status_code == 200
    changes = r.json()["changes"]
    r2 = c.post("/spellcheck/apply", json={"text": TEXT, "changes": changes, "accept": [1]})
    assert r2.json() == {"text": "I receive teh mail. Teh end.", "applied": 1, "skipped": 0}


def test_route_errors_are_fixed_texts(monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "")

    class Boom:
        def generate_answer(self, **kw):
            raise RuntimeError("secret detail")
    monkeypatch.setattr(sc, "_service", lambda: Boom())
    r = TestClient(api_module.app).post("/spellcheck", json={"text": TEXT})
    assert r.status_code == 502 and "secret" not in r.text
    assert TestClient(api_module.app).post("/spellcheck", json={"text": ""}).status_code == 400
