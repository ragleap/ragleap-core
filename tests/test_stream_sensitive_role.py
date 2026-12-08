"""
F-CORE-011 (Aleksei Musienko): /chat/stream skipped what /chat does for a sensitive-domain role (the longer reasoning mode, the
grounding check with its "verify independently" note, and the trace). A stream cannot add a note after it has started, so a
sensitive role's streamed answer now comes from ask() as ONE piece. Every other role still streams.
"""
import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import chat


def _service(stream_pieces=("a ", "b")):
    inst = MagicMock()
    inst.generate_answer.return_value = {"answer": "You have a strong case.", "sources": [], "provider_used": "gemini",
                                         "usage": None, "chunks_sent": 1, "fallback_used": False}
    inst.generate_answer_stream.return_value = iter(stream_pieces)
    inst.check_grounding.return_value = "legal conclusion not present in source docs"
    return MagicMock(return_value=inst), inst


def _run(role, query="do I have a case?"):
    cls, inst = _service()
    with patch.object(chat, "_prepare", return_value=([{"document_name": "d"}], "en", False)), \
         patch.object(chat, "_build_system_prompt", return_value=(None, [])), \
         patch.object(chat, "_augment_query_with_reminder", return_value=query), \
         patch.object(chat, "GenerationService", cls), patch.object(chat, "record_trace") as trace:
        pieces = list(chat.ask_stream(query, role=role))
    return pieces, inst, trace


def test_a_sensitive_role_streams_one_piece_with_the_grounding_note():
    pieces, inst, trace = _run("legal_intake")
    assert len(pieces) == 1 and pieces[0].startswith("You have a strong case.")
    assert "may not be fully supported" in pieces[0]
    inst.check_grounding.assert_called_once()
    inst.generate_answer_stream.assert_not_called()
    assert inst.generate_answer.call_args.kwargs["reasoning_mode"] is True
    assert trace.call_args.kwargs["reflection_concern"] == "legal conclusion not present in source docs"


def test_a_normal_role_still_streams_piece_by_piece_without_the_check():
    pieces, inst, trace = _run("support")
    assert pieces == ["a ", "b"]
    inst.check_grounding.assert_not_called()
    inst.generate_answer.assert_not_called()


def test_no_role_and_the_auto_and_team_roles_stream_as_before():
    for role in (None, "auto", "team"):
        pieces, inst, _ = _run(role)
        assert pieces == ["a ", "b"], role
        inst.check_grounding.assert_not_called()


def test_a_runtime_role_that_counts_as_sensitive_gets_the_same_treatment():
    with patch.object(chat, "is_sensitive_role", return_value=True):
        pieces, inst, _ = _run("my_custom_role")
    assert len(pieces) == 1 and "may not be fully supported" in pieces[0]
    inst.generate_answer_stream.assert_not_called()


def test_a_budget_block_on_a_sensitive_role_ends_with_the_budget_message_and_no_model_call():
    cls, inst = _service()
    with patch.object(chat, "GenerationService", cls), patch.object(chat.budget, "check_budget", return_value={"scope": "role", "role": "legal_intake", "period": "day", "limit": 1, "used": 1}), \
         patch.object(chat, "record_trace"):
        pieces = list(chat.ask_stream("do I have a case?", role="legal_intake"))
    assert pieces == [chat.budget.BUDGET_MESSAGE]
    inst.generate_answer.assert_not_called()
    inst.generate_answer_stream.assert_not_called()
