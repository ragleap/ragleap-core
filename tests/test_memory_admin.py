"""Memory and skills management (#734, #735): list, edit with history, disable, review, prune, forget for good, export, routes.
Needs the test database (db/schema.sql applied). All rows use a private source and are removed after each test."""
import hashlib
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from core import api as api_module
from core import memory_admin as ma
from core import permissions as perm
from core.employees import memory as mem
from core.employees._db import get_connection

SRC = "test_mem_admin"


def _sql(query, params=()):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(query, params)
        out = cur.fetchall() if cur.description else None
        conn.commit()
        cur.close()
        return out
    finally:
        conn.close()


def _add(text, tags=("t_mem_admin",), importance=0.7, permanent=False, days=180, age_days=0, source=SRC, embedding=False):
    emb = "[" + ",".join(["0.5"] * 3072) + "]" if embedding else None
    rows = _sql(
        "INSERT INTO employee_memory (text_content, summary, tags, importance, source, permanent, review_after_days, content_hash, embedding, created_at) "
        "VALUES (%s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s, now() - make_interval(days => %s)) RETURNING id",
        (text, text[:300], json.dumps(list(tags) + [f"source:{source}"]), importance, source, permanent, days,
         hashlib.md5(text[:200].encode()).hexdigest()[:8], emb, age_days))
    return str(rows[0][0])


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv("MEMORY_ADMIN_ENABLED", "true")
    monkeypatch.setattr(ma, "_embed", lambda text: [0.1] * 3072)
    yield
    _sql("DELETE FROM employee_memory WHERE source = %s", (SRC,))


def _ids(out):
    assert out["ok"], out
    return [i["id"] for i in out["items"]]


def _versions_count(eid):
    return _sql("SELECT COUNT(*) FROM employee_memory_versions WHERE memory_id = %s", (eid,))[0][0]


# ---- list and search ----

def test_search_text_is_literal_percent_and_underscore_do_not_match_everything():
    a = _add("discount is 50% off for members only")
    _add("discount is fifty off for members only")
    b = _add("file_name rule applies to the export step")
    _add("fileXname rule applies to the export step")
    assert _ids(ma.list_entries(q="50%", source=SRC)) == [a]
    assert _ids(ma.list_entries(q="file_name", source=SRC)) == [b]
    assert ma.list_entries(q="%", source=SRC)["total"] == 1
    assert ma.list_entries(q="\\", source=SRC)["total"] == 0


def test_filters_source_list_tag_disabled_and_due():
    a = _add("alpha entry text for filters", tags=("t1",))
    b = _add("bravo entry text for filters", tags=("t2",), source=SRC + "_b")
    c = _add("charlie entry text for filters", tags=("t1",), age_days=400)
    try:
        assert set(_ids(ma.list_entries(source=f"{SRC},{SRC}_b"))) == {a, b, c}
        assert set(_ids(ma.list_entries(source=SRC, tag="t1"))) == {a, c}
        assert _ids(ma.list_entries(source=SRC, due=True)) == [c]
        assert set(_ids(ma.list_entries(source=SRC, due=False))) == {a}
        ma.update_entry(a, {"disabled": True})
        assert _ids(ma.list_entries(source=SRC, disabled=True)) == [a]
        assert a in _ids(ma.list_entries(source=SRC))          # disabled stays listed
    finally:
        _sql("DELETE FROM employee_memory WHERE source = %s", (SRC + "_b",))


def test_paging_is_capped_and_bad_values_fall_back():
    for i in range(3):
        _add(f"paging entry number {i} for the cap test")
    out = ma.list_entries(source=SRC, limit=2, offset=1)
    assert out["total"] == 3 and len(out["items"]) == 2
    assert len(ma.list_entries(source=SRC, limit=10**6)["items"]) == 3
    assert len(ma.list_entries(source=SRC, limit=True)["items"]) == 3
    assert ma.list_entries(source=SRC, offset=-5)["ok"]


def test_list_has_no_embedding_and_no_full_text():
    _add("some text that is long enough", embedding=True)
    item = ma.list_entries(source=SRC)["items"][0]
    assert "embedding" not in item and "text" not in item


# ---- get ----

def test_get_bad_or_unknown_id_is_404():
    assert ma.get_entry("not-a-uuid")["status"] == 404
    assert ma.get_entry(str(uuid.uuid4()))["status"] == 404


def test_get_returns_full_text_and_version_count():
    e = _add("the full text of this entry")
    out = ma.get_entry(e)
    assert out["item"]["text"] == "the full text of this entry" and out["item"]["versions"] == 0


# ---- update validation ----

@pytest.mark.parametrize("changes", [
    {}, None, [], {"nope": 1}, {"text": "short"}, {"text": 5}, {"text": "x" * (ma.MAX_TEXT + 1)},
    {"tags": "a"}, {"tags": [1]}, {"tags": [""]}, {"tags": ["x" * (ma.MAX_TAG + 1)]}, {"tags": ["a"] * (ma.MAX_TAGS + 1)},
    {"importance": 2}, {"importance": -0.1}, {"importance": True}, {"importance": "1"},
    {"permanent": "yes"}, {"disabled": 1},
    {"review_after_days": 0}, {"review_after_days": 3651}, {"review_after_days": True}, {"review_after_days": 1.5},
])
def test_update_rejects_bad_changes_and_changes_nothing(changes):
    e = _add("original text of the entry")
    out = ma.update_entry(e, changes)
    assert out["ok"] is False and out["status"] == 400
    assert ma.get_entry(e)["item"]["text"] == "original text of the entry" and _versions_count(e) == 0


def test_update_unknown_entry_is_404():
    assert ma.update_entry(str(uuid.uuid4()), {"disabled": True})["status"] == 404
    assert ma.update_entry("x", {"disabled": True})["status"] == 404


# ---- versions ----

def test_text_change_saves_the_old_text_and_embeds_the_new_one(monkeypatch):
    calls = []
    monkeypatch.setattr(ma, "_embed", lambda t: calls.append(t) or [0.2] * 3072)
    e = _add("old wording of this rule")
    out = ma.update_entry(e, {"text": "new wording of this rule"}, "clearer")
    assert out["ok"] and out["item"]["text"] == "new wording of this rule" and out["item"]["versions"] == 1
    v = ma.list_versions(e)["versions"]
    assert v[0]["text"] == "old wording of this rule" and v[0]["reason"] == "clearer" and v[0]["version"] == 1
    assert calls == ["new wording of this rule"]
    assert _sql("SELECT embedding IS NOT NULL FROM employee_memory WHERE id = %s", (e,))[0][0] is True


def test_embedding_failure_changes_nothing(monkeypatch):
    def boom(t):
        raise RuntimeError("provider secret detail")
    monkeypatch.setattr(ma, "_embed", boom)
    e = _add("text that must stay as it is")
    out = ma.update_entry(e, {"text": "a different text that fails"})
    assert out["status"] == 502 and "secret" not in out["message"]
    assert ma.get_entry(e)["item"]["text"] == "text that must stay as it is" and _versions_count(e) == 0
    monkeypatch.setattr(ma, "_embed", lambda t: None)
    assert ma.update_entry(e, {"text": "another different text here"})["status"] == 502


def test_metadata_only_change_makes_no_version():
    e = _add("an entry with plain metadata")
    out = ma.update_entry(e, {"disabled": True, "review_after_days": 30})
    assert out["ok"] and out["item"]["disabled"] is True and out["item"]["review_after_days"] == 30 and _versions_count(e) == 0


def test_tags_change_versions_and_keeps_the_source_tag():
    e = _add("an entry whose tags change")
    out = ma.update_entry(e, {"tags": ["new_tag", "new_tag"]})
    assert out["ok"] and out["item"]["tags"] == ["new_tag", f"source:{SRC}"] and out["item"]["versions"] == 1


def test_duplicate_text_start_is_409_and_changes_nothing():
    _add("same beginning of the text for both")
    e = _add("different beginning of the text here")
    out = ma.update_entry(e, {"text": "same beginning of the text for both"})
    assert out["status"] == 409
    assert ma.get_entry(e)["item"]["text"] == "different beginning of the text here" and _versions_count(e) == 0


def test_restore_brings_back_old_state_and_versions_the_replaced_one():
    e = _add("first wording of this rule", importance=0.4)
    ma.update_entry(e, {"text": "second wording of this rule", "importance": 0.9})
    out = ma.restore_version(e, 1)
    assert out["ok"] and out["item"]["text"] == "first wording of this rule" and out["item"]["importance"] == pytest.approx(0.4)
    v = {x["version"]: x for x in ma.list_versions(e)["versions"]}
    assert set(v) == {1, 2} and v[2]["text"] == "second wording of this rule" and v[2]["reason"] == "restored version 1"
    assert ma.restore_version(e, 99)["status"] == 404
    assert ma.restore_version(e, 0)["status"] == 400 and ma.restore_version(e, True)["status"] == 400
    assert ma.restore_version("bad", 1)["status"] == 404


# ---- disabled entries are never used to answer ----

def test_disabled_entry_is_not_used_to_answer_but_is_listed():
    e = _add("always answer in formal english", tags=("owner_instruction", "t_dis"), source=SRC)
    assert any(r["text_content"].startswith("always answer") for r in mem.tag_search(["t_dis"]))
    ma.update_entry(e, {"disabled": True})
    assert not any(r["text_content"].startswith("always answer") for r in mem.tag_search(["t_dis"]))
    assert "always answer in formal english" not in mem.get_owner_instructions()
    assert e in _ids(ma.list_entries(source=SRC))
    ma.update_entry(e, {"disabled": False})
    assert any(r["text_content"].startswith("always answer") for r in mem.tag_search(["t_dis"]))


def test_disabled_entry_is_not_used_by_semantic_search(monkeypatch):
    monkeypatch.setattr(mem, "EmbeddingService", lambda: type("E", (), {"embed_text": lambda self, q: [0.5] * 3072})())
    if mem._dims() != "3072":
        pytest.skip("test needs 3072 dimensions")
    e = _add("semantic entry about onboarding steps", tags=("t_sem",), embedding=True)
    assert any(r["id"] == e or str(r["id"]) == e for r in mem.semantic_search("onboarding", tags=["t_sem"]))
    ma.update_entry(e, {"disabled": True})
    assert not any(str(r["id"]) == e for r in mem.semantic_search("onboarding", tags=["t_sem"]))
    assert not any(str(r["id"]) == e for r in mem.semantic_search("onboarding"))


def test_not_disabled_works_without_the_column(monkeypatch):
    """Deployed a moment before the schema: no column, so no filter, and the negative answer is re-checked after 60 s."""
    import time
    monkeypatch.setitem(mem._DISABLED_COLUMN, "seen", False)
    monkeypatch.setitem(mem._DISABLED_COLUMN, "checked_at", 0.0)

    class Cur:
        def execute(self, *a): pass
        def fetchone(self): return None
        def close(self): pass

    class Conn:
        closed = 0
        def cursor(self): return Cur()
        def rollback(self): pass
        def close(self): Conn.closed += 1
    monkeypatch.setattr(mem, "get_connection", lambda: Conn())
    assert mem._not_disabled() == "" and Conn.closed == 1
    assert mem._not_disabled() == ""                      # inside 60 s: no new check
    assert Conn.closed == 1
    monkeypatch.setitem(mem._DISABLED_COLUMN, "checked_at", time.time() - 61)
    assert mem._not_disabled() == "" and Conn.closed == 2


def test_not_disabled_keeps_a_positive_answer(monkeypatch):
    monkeypatch.setitem(mem._DISABLED_COLUMN, "seen", False)
    monkeypatch.setitem(mem._DISABLED_COLUMN, "checked_at", 0.0)
    assert mem._not_disabled() == " AND NOT disabled" and mem._DISABLED_COLUMN["seen"] is True
    monkeypatch.setattr(mem, "get_connection", lambda: (_ for _ in ()).throw(RuntimeError("no db")))
    assert mem._not_disabled() == " AND NOT disabled"


# ---- review and prune ----

def test_due_list_and_mark_reviewed():
    old = _add("an old entry that is due for review", age_days=400, days=180)
    new = _add("a fresh entry that is not due yet", age_days=1, days=180)
    due = _ids(ma.list_entries(source=SRC, due=True))
    assert old in due and new not in due
    assert ma.mark_reviewed(old)["ok"]
    assert old not in _ids(ma.list_entries(source=SRC, due=True))
    assert ma.mark_reviewed(str(uuid.uuid4()))["status"] == 404 and ma.mark_reviewed("x")["status"] == 404


def test_prune_deletes_only_given_due_non_permanent_entries():
    due = _add("due entry one to be pruned away", age_days=400)
    due_not_sent = _add("due entry two that was not sent", age_days=400)
    perm_due = _add("permanent entry that is due too", age_days=400, permanent=True)
    reviewed = _add("old entry reviewed just now ok", age_days=400)
    fresh = _add("fresh entry that is not due now", age_days=1)
    ma.mark_reviewed(reviewed)
    out = ma.prune([due, perm_due, reviewed, fresh, due])
    assert out["ok"] and out["deleted"] == [due] and out["skipped"] == 3
    left = set(_ids(ma.list_entries(source=SRC)))
    assert left == {due_not_sent, perm_due, reviewed, fresh}


def test_prune_validates_ids():
    assert ma.prune([])["status"] == 400 and ma.prune("x")["status"] == 400 and ma.prune(["bad"])["status"] == 400
    assert ma.prune([str(uuid.uuid4())] * (ma.MAX_IDS + 1))["status"] == 400


# ---- forget ----

def test_forget_removes_the_entry_its_versions_and_every_place_it_could_show_up():
    e = _add("secret plan to be forgotten for good", tags=("t_forget", "owner_instruction"), embedding=True)
    ma.update_entry(e, {"text": "secret plan to be forgotten for good v2"})
    ma.update_entry(e, {"importance": 0.2})
    assert _versions_count(e) == 2
    out = ma.forget(e)
    assert out == {"ok": True}
    assert _sql("SELECT COUNT(*) FROM employee_memory WHERE id = %s", (e,))[0][0] == 0
    assert _versions_count(e) == 0
    assert _sql("SELECT COUNT(*) FROM employee_memory_versions WHERE text_content LIKE %s", ("secret plan%",))[0][0] == 0
    assert e not in _ids(ma.list_entries(source=SRC)) and e not in _ids(ma.list_entries(source=SRC, due=True))
    assert ma.get_entry(e)["status"] == 404 and ma.list_versions(e)["versions"] == []
    assert not any("secret plan" in r["text_content"] for r in mem.tag_search(["t_forget"]))
    assert "secret plan" not in mem.get_owner_instructions()
    assert "secret plan" not in json.dumps(ma.export_entries()["items"])
    assert ma.forget(e)["status"] == 404 and ma.forget("x")["status"] == 404


# ---- export ----

def test_export_has_a_matching_digest_and_no_embeddings():
    _add("exported entry number one here", embedding=True)
    _add("exported entry number two here")
    out = ma.export_entries()
    assert out["ok"] and out["format"] == "ragleap-memory-export-1" and out["count"] == len(out["items"]) >= 2
    again = hashlib.sha256(json.dumps(out["items"], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    assert out["sha256"] == again
    assert "embedding" not in json.dumps(out)


# ---- errors ----

def test_database_errors_are_fixed_texts(monkeypatch):
    def boom():
        raise RuntimeError("password=hunter2 host=internal")
    monkeypatch.setattr(ma, "get_connection", boom)
    for call in (lambda: ma.list_entries(), lambda: ma.get_entry(str(uuid.uuid4())), lambda: ma.export_entries()):
        with pytest.raises(RuntimeError):      # connection failures are raised before any text is built; the route layer turns them into 500
            call()


def test_a_database_error_after_connecting_gives_a_fixed_text(monkeypatch):
    class Cur:
        def execute(self, *a, **k):
            e = RuntimeError("password=hunter2")
            raise e
        def close(self): pass

    class Conn:
        def cursor(self): return Cur()
        def rollback(self): pass
        def commit(self): pass
        def close(self): pass
    monkeypatch.setattr(ma, "get_connection", lambda: Conn())
    for out in (ma.list_entries(), ma.get_entry(str(uuid.uuid4())), ma.mark_reviewed(str(uuid.uuid4())), ma.forget(str(uuid.uuid4())),
                ma.prune([str(uuid.uuid4())]), ma.list_versions(str(uuid.uuid4()))):
        assert out["status"] == 500 and "hunter2" not in json.dumps(out)


def test_a_missing_schema_says_so(monkeypatch):
    class Missing(Exception):
        pgcode = "42703"

    class Cur:
        def execute(self, *a, **k): raise Missing("column disabled does not exist")
        def close(self): pass

    class Conn:
        def cursor(self): return Cur()
        def rollback(self): pass
        def close(self): pass
    monkeypatch.setattr(ma, "get_connection", lambda: Conn())
    out = ma.list_entries()
    assert out["status"] == 503 and "schema" in out["message"] and "column" not in out["message"]


# ---- routes and permissions ----

def _client(monkeypatch, key=""):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", key)
    return TestClient(api_module.app)


def test_rules_view_edit_admin_forget_prune_export_owner():
    for method, path in (("GET", "/memory"), ("GET", "/memory/review-due"), ("GET", "/memory/{memory_id}"), ("PATCH", "/memory/{memory_id}"),
                         ("GET", "/memory/{memory_id}/versions"), ("POST", "/memory/{memory_id}/restore"), ("POST", "/memory/{memory_id}/review")):
        assert perm.required_role(method, path) == "admin", (method, path)
    for method, path in (("DELETE", "/memory/{memory_id}"), ("POST", "/memory/prune"), ("GET", "/memory/export")):
        assert perm.required_role(method, path) == "owner", (method, path)
    # real paths resolve to the literal rule, not the {memory_id} one
    assert perm.required_role("GET", "/memory/export") == "owner" and perm.required_role("GET", "/memory/review-due") == "admin"
    assert perm.required_role("GET", f"/memory/{uuid.uuid4()}") == "admin" and perm.required_role("DELETE", f"/memory/{uuid.uuid4()}") == "owner"
    assert not perm.allows("operator", perm.required_role("GET", "/memory"))


def test_routes_are_off_by_default(monkeypatch):
    monkeypatch.delenv("MEMORY_ADMIN_ENABLED")
    c = _client(monkeypatch)
    i = str(uuid.uuid4())
    for r in (c.get("/memory"), c.get("/memory/export"), c.get("/memory/review-due"), c.post("/memory/prune", json={"ids": [i]}),
              c.get(f"/memory/{i}"), c.patch(f"/memory/{i}", json={"changes": {"disabled": True}}), c.get(f"/memory/{i}/versions"),
              c.post(f"/memory/{i}/restore", json={"version": 1}), c.post(f"/memory/{i}/review"), c.delete(f"/memory/{i}")):
        assert r.status_code == 404 and r.json()["detail"] == "Not enabled."


def test_routes_need_the_api_key(monkeypatch):
    c = _client(monkeypatch, "s3cret")
    i = str(uuid.uuid4())
    for r in (c.get("/memory"), c.get("/memory/export"), c.post("/memory/prune", json={"ids": [i]}), c.get(f"/memory/{i}"),
              c.patch(f"/memory/{i}", json={"changes": {"disabled": True}}), c.delete(f"/memory/{i}")):
        assert r.status_code == 401


def test_routes_end_to_end(monkeypatch):
    c = _client(monkeypatch)
    e = _add("route test entry before the edit", age_days=400)
    assert any(i["id"] == e for i in c.get("/memory", params={"source": SRC, "q": "route test"}).json()["items"])
    assert c.get(f"/memory/{e}").json()["item"]["text"] == "route test entry before the edit"
    r = c.patch(f"/memory/{e}", json={"changes": {"text": "route test entry after the edit"}, "reason": "fix"})
    assert r.status_code == 200 and r.json()["item"]["versions"] == 1
    assert c.get(f"/memory/{e}/versions").json()["versions"][0]["text"] == "route test entry before the edit"
    assert c.post(f"/memory/{e}/restore", json={"version": 1}).json()["item"]["text"] == "route test entry before the edit"
    assert any(i["id"] == e for i in c.get("/memory/review-due", params={"limit": 100}).json()["items"])
    assert c.post(f"/memory/{e}/review").status_code == 200
    assert c.get("/memory/export").json()["format"] == "ragleap-memory-export-1"
    assert c.post("/memory/prune", json={"ids": [e]}).json() == {"deleted": [], "skipped": 1}
    assert c.delete(f"/memory/{e}").status_code == 200
    assert c.get(f"/memory/{e}").status_code == 404 and c.delete(f"/memory/{e}").status_code == 404


def test_route_validation_and_status_codes(monkeypatch):
    c = _client(monkeypatch)
    e = _add("route validation entry text here")
    assert c.patch(f"/memory/{e}", json={"changes": {"importance": 5}}).status_code == 400
    assert c.patch(f"/memory/{e}", json={"changes": {}}).status_code == 400
    assert c.post("/memory/prune", json={"ids": []}).status_code == 400
    assert c.get("/memory/not-a-uuid").status_code == 404
    assert c.post(f"/memory/{e}/restore", json={"version": 7}).status_code == 404
    assert c.patch(f"/memory/{e}", json={"nope": 1}).status_code == 422


def test_route_errors_do_not_leak_text(monkeypatch):
    c = _client(monkeypatch)

    class Cur:
        def execute(self, *a, **k): raise RuntimeError("password=hunter2")
        def close(self): pass

    class Conn:
        def cursor(self): return Cur()
        def rollback(self): pass
        def close(self): pass
    monkeypatch.setattr(ma, "get_connection", lambda: Conn())
    r = c.get("/memory")
    assert r.status_code == 500 and "hunter2" not in r.text
