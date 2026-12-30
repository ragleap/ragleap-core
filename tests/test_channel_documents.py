"""Documents through a chat channel (#737): add, list and delete by message. Owner only, off by default, deletes always need approval.
Needs the test database (db/schema.sql applied). Test documents are named ctest_* and removed after each test."""
import json
import logging
import uuid

import pytest

from core import autonomy, channel_documents as cd
from core.action_result import ActionResult
from core.employees import actions
from core.employees._db import get_connection
from channels.telegram import documents as tgdocs
from channels.telegram import router as tg

OWNER = 424242
STRANGER = 999999


def _sql(query, params=None):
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


def _doc(name, chunks=1, doc_id=None):
    doc_id = doc_id or str(uuid.uuid4())
    _sql("INSERT INTO documents (id, filename) VALUES (%s, %s)", (doc_id, name))
    for i in range(chunks):
        _sql("INSERT INTO chunks (document_id, document_name, chunk_index, text) VALUES (%s, %s, %s, %s)", (doc_id, name, i, "text %d" % i))
    return doc_id


def _exists(doc_id):
    return _sql("SELECT COUNT(*) FROM documents WHERE id = %s", (doc_id,))[0][0] == 1


def _chunks(doc_id):
    return _sql("SELECT COUNT(*) FROM chunks WHERE document_id = %s", (doc_id,))[0][0]


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("CHANNEL_DOCUMENTS_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:SECRETTOKEN")
    monkeypatch.setattr(autonomy, "get_autonomy_settings", lambda: {
        "mode": "semi", "actions": [], "channels": [], "approval_channel": "telegram", "approval_target": str(OWNER)})
    sent = []
    monkeypatch.setattr(tg, "send_telegram_message", lambda chat, text: sent.append((chat, text)) or True)
    monkeypatch.setattr(tg, "send_typing_action", lambda chat: None)
    monkeypatch.setattr(tg, "ask", lambda q, role=None: {"answer": "NORMAL ANSWER", "role_memory_ids": []})
    monkeypatch.setattr(tg, "call_n8n_workflows", lambda **k: None)
    monkeypatch.setattr(tg, "process_approval_from", lambda *a, **k: None)
    asked = []
    monkeypatch.setattr(autonomy, "request_approval", lambda *a, **k: asked.append(a) or True)
    monkeypatch.setattr(cd, "_ingest", lambda name, text: _fake_ingest(name, text))
    yield {"sent": sent, "asked": asked}
    _sql("DELETE FROM autonomy_pending WHERE action_type = 'delete_document'")
    _sql("DELETE FROM documents WHERE filename LIKE 'ctest_%'")


def _fake_ingest(name, text):
    doc_id = _doc(name, chunks=2)
    return {"document_id": doc_id, "chunks_stored": 2}


def _update(chat=OWNER, text=None, document=None, chat_type="private", from_id=None):
    msg = {"chat": {"id": chat, "type": chat_type}, "from": {"id": chat if from_id is None else from_id}}
    if text is not None:
        msg["text"] = text
    if document is not None:
        msg["document"] = document
    return {"message": msg}


def _file(name="ctest_notes.txt", size=20, file_id="FID"):
    return {"file_name": name, "file_size": size, "file_id": file_id}


def _no_download(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("nothing may be downloaded")
    monkeypatch.setattr(tgdocs, "download", boom)


def _pending():
    return _sql("SELECT action_type, channel, target, content FROM autonomy_pending WHERE action_type = 'delete_document'")


# ---- add ----

def test_the_owner_can_add_a_file_by_sending_it(env, monkeypatch):
    monkeypatch.setattr(tgdocs, "download", lambda file_id, limit=cd.MAX_BYTES: b"some plain text for the store")
    assert tg.handle_update(_update(document=_file())) is True
    chat, text = env["sent"][-1]
    assert chat == OWNER and text.startswith("Added ctest_notes.txt (2 parts stored)")
    assert _sql("SELECT COUNT(*) FROM documents WHERE filename = 'ctest_notes.txt'")[0][0] == 1


def test_it_is_off_by_default_and_nothing_changes_for_the_owner(env, monkeypatch):
    monkeypatch.delenv("CHANNEL_DOCUMENTS_ENABLED")
    _no_download(monkeypatch)
    tg.handle_update(_update(document=_file()))
    assert env["sent"][-1][1].startswith("Please send a question")
    tg.handle_update(_update(text="/documents"))
    assert env["sent"][-1][1] == "NORMAL ANSWER"
    assert _sql("SELECT COUNT(*) FROM documents WHERE filename LIKE 'ctest_%'")[0][0] == 0


@pytest.mark.parametrize("kwargs", [
    {"chat": STRANGER},                                           # not the owner
    {"chat": OWNER, "chat_type": "group"},                        # the owner's id, but in a group
    {"chat": OWNER, "from_id": STRANGER},                         # the owner's chat, written by someone else
    {"chat": -100123, "chat_type": "supergroup", "from_id": OWNER},
])
def test_nobody_but_the_owner_in_a_private_chat_can_add_a_file(env, monkeypatch, kwargs):
    _no_download(monkeypatch)
    tg.handle_update(_update(document=_file(), **kwargs))
    assert env["sent"][-1][1].startswith("Please send a question")     # exactly what they got before this feature
    assert _sql("SELECT COUNT(*) FROM documents WHERE filename LIKE 'ctest_%'")[0][0] == 0


def test_a_stranger_cannot_make_the_bot_download_anything_even_with_a_forged_owner_name(env, monkeypatch):
    _no_download(monkeypatch)
    msg = _update(chat=STRANGER, document=_file())
    msg["message"]["from"] = {"id": OWNER}
    tg.handle_update(msg)
    assert _sql("SELECT COUNT(*) FROM documents WHERE filename LIKE 'ctest_%'")[0][0] == 0


@pytest.mark.parametrize("doc,part", [
    (_file("ctest_bad.exe"), "only add these file types"), (_file("ctest_x"), "only add these file types"), (_file(None), "only add these file types"),
    (_file(size=cd.MAX_BYTES + 1), "too big"), (_file(size=None), "could not tell how big"), (_file(size=0), "could not tell how big"),
    (_file(size=True), "could not tell how big"),
])
def test_wrong_type_or_size_is_refused_before_any_download(env, monkeypatch, doc, part):
    _no_download(monkeypatch)
    tg.handle_update(_update(document=doc))
    assert part in env["sent"][-1][1]


def test_a_failed_download_and_an_unreadable_file_get_fixed_texts(env, monkeypatch):
    monkeypatch.setattr(tgdocs, "download", lambda *a, **k: None)
    tg.handle_update(_update(document=_file()))
    assert env["sent"][-1][1] == "I could not get that file from Telegram, so I did not add it."
    monkeypatch.setattr(tgdocs, "download", lambda *a, **k: b"   ")
    tg.handle_update(_update(document=_file()))
    assert "could not read any text" in env["sent"][-1][1]
    monkeypatch.setattr(tgdocs, "download", lambda *a, **k: b"fine text")
    monkeypatch.setattr(cd, "_ingest", lambda *a: (_ for _ in ()).throw(RuntimeError("password=hunter2")))
    tg.handle_update(_update(document=_file()))
    assert "hunter2" not in env["sent"][-1][1] and env["sent"][-1][1] == "I could not add that file. See the server logs."


def test_safe_name_keeps_only_a_plain_file_name():
    assert cd.safe_name("../../etc/passwd.txt") == "passwd.txt"
    assert cd.safe_name("C:\\dir\\file one.pdf") == "file one.pdf"
    assert cd.safe_name("a\x00b\u202etxt.pdf") == "a_b_txt.pdf"
    assert cd.safe_name("x" * 500 + ".pdf") == "x" * cd.MAX_NAME
    assert cd.safe_name(None) == "" and cd.safe_name("...") == ""


class _Resp:
    def __init__(self, status=200, body=None, chunks=()):
        self.status_code, self._body, self._chunks = status, body or {}, chunks
    def json(self): return self._body
    def iter_content(self, n): return iter(self._chunks)
    def __enter__(self): return self
    def __exit__(self, *a): return False


def test_download_reads_at_most_the_limit_and_checks_the_path(monkeypatch, caplog):
    seen = []
    def fake_get(url, **k):
        seen.append(url)
        if url.endswith("/getFile"):
            return _Resp(body={"result": {"file_path": fake_get.path}})
        return _Resp(chunks=[b"a" * 10, b"b" * 10])
    monkeypatch.setattr(tgdocs.requests, "get", fake_get)
    fake_get.path = "documents/file_1.txt"
    assert tgdocs.download("FID", limit=100) == b"a" * 10 + b"b" * 10
    assert tgdocs.download("FID", limit=15) is None                      # over the limit: dropped
    for bad in ("../secret", "documents/../x", "a b", "", None, "x" * 300):
        fake_get.path = bad
        assert tgdocs.download("FID") is None
    assert tgdocs.download(None) is None and tgdocs.download("x" * 301) is None
    monkeypatch.setattr(tgdocs.requests, "get", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("SECRETTOKEN in url")))
    with caplog.at_level(logging.DEBUG):
        assert tgdocs.download("FID") is None
    assert "SECRETTOKEN" not in caplog.text
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    assert tgdocs.download("FID") is None


# ---- list ----

def test_the_owner_can_list_documents_and_a_stranger_cannot(env):
    d = _doc("ctest_list_me.pdf", chunks=3)
    tg.handle_update(_update(text="/documents"))
    text = env["sent"][-1][1]
    assert "ctest_list_me.pdf (3 parts)" in text and d[:8] in text
    tg.handle_update(_update(chat=STRANGER, text="/documents"))
    assert env["sent"][-1][1] == "NORMAL ANSWER"                          # handled like any question
    tg.handle_update(_update(text="/documents@MyBot"))
    assert "ctest_list_me.pdf" in env["sent"][-1][1]
    tg.handle_update(_update(text="/documents please"))
    assert env["sent"][-1][1] == "NORMAL ANSWER"


def test_listing_errors_are_fixed_texts(env, monkeypatch):
    monkeypatch.setattr(cd, "_rows", lambda limit=200: (_ for _ in ()).throw(RuntimeError("password=hunter2")))
    tg.handle_update(_update(text="/documents"))
    assert env["sent"][-1][1] == "I could not list the documents. See the server logs."


# ---- delete ----

def test_a_delete_is_only_proposed_and_waits_for_approval(env):
    d = _doc("ctest_to_delete.pdf", chunks=2)
    tg.handle_update(_update(text="/delete_document " + d[:8]))
    assert "asked for your approval to delete ctest_to_delete.pdf" in env["sent"][-1][1]
    assert _exists(d) and _chunks(d) == 2
    rows = _pending()
    assert len(rows) == 1 and rows[0][1] == "document_delete" and rows[0][2] == d and json.loads(rows[0][3]) == {"id": d, "filename": "ctest_to_delete.pdf", "chunks": 2}
    assert len(env["asked"]) == 1


def test_a_delete_asks_even_when_autonomy_is_full(env, monkeypatch):
    monkeypatch.setattr(autonomy, "get_autonomy_settings", lambda: {
        "mode": "full", "actions": [], "channels": [], "approval_channel": "telegram", "approval_target": str(OWNER)})
    d = _doc("ctest_full_mode.pdf")
    tg.handle_update(_update(text="/delete_document " + d[:8]))
    assert _exists(d) and len(_pending()) == 1 and "Nothing is deleted until you approve" in env["sent"][-1][1]


def test_nothing_happens_when_autonomy_is_off_or_does_not_allow_it(env, monkeypatch):
    d = _doc("ctest_off.pdf")
    for settings in ({"mode": "off", "actions": [], "channels": []}, {"mode": "semi", "actions": ["send_slack"], "channels": []}):
        settings.update(approval_channel="telegram", approval_target=str(OWNER))
        monkeypatch.setattr(autonomy, "get_autonomy_settings", lambda s=settings: dict(s))
        tg.handle_update(_update(text="/delete_document " + d[:8]))
        assert "nothing was done" in env["sent"][-1][1] and _exists(d) and _pending() == []


def test_a_stranger_cannot_propose_a_delete(env):
    d = _doc("ctest_stranger.pdf")
    tg.handle_update(_update(chat=STRANGER, text="/delete_document " + d[:8]))
    assert env["sent"][-1][1] == "NORMAL ANSWER" and _exists(d) and _pending() == []
    tg.handle_update(_update(chat=OWNER, chat_type="group", text="/delete_document " + d[:8]))
    assert _exists(d) and _pending() == []


def test_delete_needs_one_clear_id(env):
    a = _doc("ctest_a.pdf", doc_id="abcdef01-0000-4000-8000-000000000001")
    b = _doc("ctest_b.pdf", doc_id="abcdef02-0000-4000-8000-000000000002")
    for text, part in (("/delete_document", "Send the id"), ("/delete_document zzzzzz", "Send the id"), ("/delete_document ab", "Send the id"),
                       ("/delete_document ' OR 1=1 --", "Send the id"), ("/delete_document 99999999", "found no document"),
                       ("/delete_document abcdef", "More than one")):
        tg.handle_update(_update(text=text))
        assert part in env["sent"][-1][1], text
    assert _exists(a) and _exists(b) and _pending() == []


def test_the_approved_delete_removes_the_document_and_its_parts():
    d = _doc("ctest_gone.pdf", chunks=3)
    bound = json.dumps({"id": d, "filename": "ctest_gone.pdf", "chunks": 3})
    out = autonomy._send_via_channel("document_delete", d, bound)
    assert isinstance(out, ActionResult) and (out.effect, out.failure) == ("done", None)
    assert out == "Deleted document ctest_gone.pdf (3 parts)." and not _exists(d) and _chunks(d) == 0
    already_gone = autonomy._send_via_channel("document_delete", d, bound)
    assert isinstance(already_gone, ActionResult) and (already_gone.effect, already_gone.failure) == ("done", None)
    assert "already gone" in already_gone


def test_the_approved_delete_refuses_when_the_document_is_no_longer_the_one_shown():
    d = _doc("ctest_changed.pdf", chunks=2)
    other = _doc("ctest_other.pdf", chunks=1)
    shown = {"id": d, "filename": "ctest_changed.pdf", "chunks": 2}
    _sql("UPDATE documents SET filename = 'ctest_renamed.pdf' WHERE id = %s", (d,))
    filename_changed = autonomy._send_via_channel("document_delete", d, json.dumps(shown))
    assert isinstance(filename_changed, ActionResult) and (filename_changed.effect, filename_changed.failure) == ("not_run", "refused_input")
    assert "changed after it was shown" in filename_changed
    _sql("UPDATE documents SET filename = 'ctest_changed.pdf' WHERE id = %s", (d,))
    _sql("INSERT INTO chunks (document_id, document_name, chunk_index, text) VALUES (%s, 'x', 9, 'more')", (d,))
    chunks_changed = autonomy._send_via_channel("document_delete", d, json.dumps(shown))
    assert isinstance(chunks_changed, ActionResult) and (chunks_changed.effect, chunks_changed.failure) == ("not_run", "refused_input")
    assert "changed after it was shown" in chunks_changed
    mismatch = autonomy._send_via_channel("document_delete", other, json.dumps(shown))
    assert isinstance(mismatch, ActionResult) and (mismatch.effect, mismatch.failure) == ("not_run", "refused_target")
    assert "does not match" in mismatch                                  # approved for one id, asked for another
    for junk in ("not json", "[]", json.dumps({"id": "nope"}), json.dumps({}), ""):
        out = autonomy._send_via_channel("document_delete", d, junk)
        assert isinstance(out, ActionResult) and (out.effect, out.failure) == ("not_run", "refused_input")
        assert out == "delete_document refused: the approved action does not match."
    assert _exists(d) and _exists(other)


def test_document_delete_preflight_failure_is_audited_as_not_run(env, monkeypatch, caplog):
    d = _doc("ctest_lookup_failure.pdf")
    bound = json.dumps({"id": d, "filename": "ctest_lookup_failure.pdf", "chunks": 1})
    monkeypatch.setattr(cd, "_rows", lambda limit=200: (_ for _ in ()).throw(RuntimeError("private database detail")))

    result = autonomy._send_via_channel("document_delete", d, bound)

    assert isinstance(result, ActionResult) and (result.effect, result.failure) == ("not_run", "action_error")
    assert autonomy.result_failed(result) == "action_error"
    assert result == "delete_document failed; see server logs." and "private database detail" not in result
    assert _exists(d)
    with caplog.at_level(logging.INFO, logger="ragleap.audit"):
        autonomy.log_autonomous_action("delete_document", "document_delete", d, bound, result)
    line = next(json.loads(record.getMessage()[6:]) for record in caplog.records
                if record.name == "ragleap.audit" and record.getMessage().startswith("AUDIT "))
    assert (line["audit"], line["outcome"], line["effect"], line["reason"]) == (
        "action_error", "error", "not_run", "action_error")


def test_document_delete_graph_failure_is_audited_as_unknown(env, monkeypatch, caplog):
    from core import document_store

    d = _doc("ctest_graph_failure.pdf", chunks=2)
    bound = json.dumps({"id": d, "filename": "ctest_graph_failure.pdf", "chunks": 2})
    monkeypatch.setattr(document_store, "delete_document_graph",
                        lambda doc_id: (_ for _ in ()).throw(RuntimeError("private graph detail")))

    result = autonomy._send_via_channel("document_delete", d, bound)

    assert isinstance(result, ActionResult) and (result.effect, result.failure) == ("unknown", "outcome_unknown")
    assert autonomy.result_failed(result) == "outcome_unknown"
    assert result == "delete_document failed; see server logs." and "private graph detail" not in result
    assert not _exists(d)
    with caplog.at_level(logging.INFO, logger="ragleap.audit"):
        autonomy.log_autonomous_action("delete_document", "document_delete", d, bound, result)
    line = next(json.loads(record.getMessage()[6:]) for record in caplog.records
                if record.name == "ragleap.audit" and record.getMessage().startswith("AUDIT "))
    assert (line["audit"], line["outcome"], line["effect"], line["reason"]) == (
        "action_error", "error", "unknown", "outcome_unknown")


def test_the_approval_message_shows_what_will_be_deleted():
    text = autonomy._approval_preview("document_delete", json.dumps({"id": "x", "filename": "ctest_report.pdf", "chunks": 4}))
    assert "ctest_report.pdf" in text and "4 parts" in text and "cannot be undone" in text
    assert autonomy._approval_preview("document_delete", "not json") == "not json"


def test_a_delete_is_an_owner_command_and_never_an_agent_tool():
    assert "delete_document" not in actions.ACTION_TOOLS and "delete_document" not in autonomy.TOOL_HANDLERS
    assert autonomy.file_pair_error("delete_document", "slack") is not None
    assert autonomy.file_pair_error("create_task", "document_delete") is not None
    assert autonomy.file_pair_error("delete_document", "document_delete") is None
    assert "document_delete" in autonomy._ALWAYS_ASK_CHANNELS and "delete_document" in autonomy._ALWAYS_ASK_ACTIONS
    assert "delete_document" not in autonomy._FORCED_ACTION_TYPES          # the file-tool tables the policy tests compare are unchanged


def test_a_label_cannot_carry_the_document_delete_channel_past_the_gate(env, monkeypatch):
    d = _doc("ctest_label.pdf")
    monkeypatch.setattr(autonomy, "get_autonomy_settings", lambda: {
        "mode": "full", "actions": [], "channels": [], "approval_channel": "telegram", "approval_target": str(OWNER)})
    ran = []
    monkeypatch.setattr(autonomy, "_send_via_channel", lambda *a: ran.append(a) or "ran")
    res = autonomy.execute_or_request("create_task", "document_delete", d, json.dumps({"id": d, "filename": "ctest_label.pdf", "chunks": 1}))
    assert res["status"] == "error" and ran == [] and _exists(d)


def test_the_adapter_checks_the_sender_itself_not_only_the_flag_it_is_given(monkeypatch):
    """handle() is called with a private flag by the router; it must still refuse a message whose writer is not the chat."""
    _no_download(monkeypatch)
    msg = _update(chat=OWNER, document=_file(), from_id=STRANGER)["message"]
    assert tgdocs.handle(msg, OWNER, True) is None
    msg = _update(chat=OWNER, document=_file())["message"]
    assert tgdocs.handle(msg, OWNER, False) is None
    assert tgdocs.handle(msg, None, True) is None
