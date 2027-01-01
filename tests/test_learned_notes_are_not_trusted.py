"""What was learned from conversations and approvals is set apart from trusted context, and a run given it is tainted."""
from unittest.mock import patch

from core import chat
from core.employees import learning, memory, skills
from core.employees._db import get_connection
from tests.test_chat import _action_gen

SAID = "zz-customer-words-8812"
FACT = {"id": "1", "text_content": "We open at nine", "summary": None, "tags": ["business"]}
NOTE = {"id": "2", "text_content": "Customer said: " + SAID, "summary": None, "tags": ["learned_pattern", "interaction"]}


def context(*entries):
    return memory.format_context("", list(entries))


def ask(role_context):
    with patch.object(chat, "_prepare", return_value=([], "en", False)), \
         patch.object(chat, "GenerationService", _action_gen()), \
         patch.object(skills, "get_role_skills_with_ids", return_value=(role_context, [])), \
         patch.object(skills, "get_role_personality", return_value=""), \
         patch.object(chat, "maybe_act", return_value=None) as act, patch.object(chat, "record_trace"):
        chat.ask("q?", role="support", allow_actions=True, trusted=True)
    return act.call_args.kwargs["tainted"]


def prompt(role_context):
    with patch.object(skills, "get_role_skills_with_ids", return_value=(role_context, [])), \
         patch.object(skills, "get_role_personality", return_value=""):
        return chat._build_system_prompt("support", "q?", None)[0]


def test_notes_are_outside_the_authoritative_block():
    text = prompt(context(NOTE, FACT))
    trusted = text.split("treat as authoritative, alongside retrieved documents):")[1].split(memory.NOTES_HEADER)[0]
    assert "We open at nine" in trusted and SAID not in trusted
    assert SAID in text.split(memory.NOTES_HEADER)[1]


def test_notes_alone_make_no_authoritative_block():
    text = prompt(context(NOTE))
    assert "treat as authoritative" not in text and SAID in text


def test_a_run_given_notes_is_tainted_and_one_without_is_not():
    assert ask(context(FACT, NOTE)) is True
    assert ask(context(FACT)) is False


def test_auto_learning_does_not_copy_conversations_into_trusted_context(monkeypatch):
    monkeypatch.setattr(memory, "EmbeddingService", lambda: type("NoEmbeddings", (), {"embed_text": lambda self, text: None})())

    def run(sql, *args):
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(sql, args)
            rows = cur.fetchall() if cur.description else []
            conn.commit()
            return rows
        finally:
            conn.close()
    try:
        learning.learn_from_conversation("web", "please remember " + SAID, "noted", score=0.9)
        run("INSERT INTO business_profile (description) SELECT '' WHERE NOT EXISTS (SELECT 1 FROM business_profile)")
        run("UPDATE business_profile SET description = %s", "A test shop.")
        learning.auto_learn_from_all()
        like = "%" + SAID + "%"
        assert run("SELECT count(*) FROM business_profile WHERE auto_learned_profile LIKE %s", like)[0][0] == 0
        assert run("SELECT count(*) FROM employee_memory WHERE source = 'auto_learn' AND text_content LIKE %s", like)[0][0] == 0
    finally:
        run("DELETE FROM employee_memory WHERE source IN ('auto_learn', 'conversation')")
        run("UPDATE business_profile SET description = '', auto_learned_profile = ''")
