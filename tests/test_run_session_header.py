"""Opt-in run headers and stable loop-history prefixes for custom endpoints."""
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from core import agent_loop, generation
from core.generation import GenerationService

RUN_ID = "12345678-1234-5678-1234-567812345678"
SESSION_ID = f"ragleap-{RUN_ID}"
BASE_URL = "http://example.invalid/v1"


def _response(content="ok"):
    choice = SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")
    usage = SimpleNamespace(prompt_tokens=1, completion_tokens=1, total_tokens=2)
    return SimpleNamespace(choices=[choice], usage=usage)


def _call_custom(*, provider="custom", session_id=SESSION_ID):
    client = MagicMock()
    client.chat.completions.create.return_value = _response()
    with patch("openai.OpenAI", return_value=client) as make_client, generation.run_session(session_id):
        result = GenerationService._call_openai_compatible(
            None, "prompt", 0.0, 10, "key", "model", BASE_URL, provider=provider,
        )
    return result, make_client


def test_custom_provider_sends_configured_header_for_a_run(monkeypatch):
    monkeypatch.setenv("CUSTOM_SESSION_HEADER", "x-session-id")

    (text, _usage), make_client = _call_custom()

    assert text == "ok"
    make_client.assert_called_once_with(
        api_key="key", base_url=BASE_URL, default_headers={"x-session-id": SESSION_ID},
    )


def test_header_is_off_without_configuration_or_run_context(monkeypatch):
    monkeypatch.delenv("CUSTOM_SESSION_HEADER", raising=False)
    client = MagicMock()
    client.chat.completions.create.return_value = _response()
    with patch("openai.OpenAI", return_value=client) as make_client:
        GenerationService._call_openai_compatible(
            None, "prompt", 0.0, 10, "key", "model", BASE_URL, provider="custom",
        )
    make_client.assert_called_once_with(api_key="key", base_url=BASE_URL)

    monkeypatch.setenv("CUSTOM_SESSION_HEADER", "x-session-id")
    (_text, _usage), make_client = _call_custom(session_id=None)
    make_client.assert_called_once_with(api_key="key", base_url=BASE_URL)


def test_header_is_never_sent_to_a_hosted_fallback_provider(monkeypatch):
    monkeypatch.setenv("CUSTOM_SESSION_HEADER", "x-session-id")

    (_text, _usage), make_client = _call_custom(provider="groq")

    make_client.assert_called_once_with(api_key="key", base_url=BASE_URL)


def test_invalid_custom_header_name_fails_clearly(monkeypatch):
    monkeypatch.setenv("CUSTOM_SESSION_HEADER", "x-session-id\r\nx-other: value")
    with generation.run_session(SESSION_ID), pytest.raises(ValueError, match="valid HTTP header name"):
        GenerationService._call_openai_compatible(
            None, "prompt", 0.0, 10, "key", "model", BASE_URL, provider="custom",
        )


def test_streaming_custom_calls_receive_the_same_session_header(monkeypatch):
    monkeypatch.setenv("CUSTOM_SESSION_HEADER", "x-session-id")
    chunk = SimpleNamespace(
        choices=[SimpleNamespace(delta=SimpleNamespace(content="hello"), finish_reason="stop")]
    )
    client = MagicMock()
    client.chat.completions.create.return_value = [chunk]
    result_holder = {}

    with patch("openai.OpenAI", return_value=client) as make_client, generation.run_session(SESSION_ID):
        text = list(GenerationService._stream_openai_compatible(
            None, "prompt", 0.0, 10, "key", "model", BASE_URL,
            result_holder, provider="custom",
        ))

    assert text == ["hello"]
    assert result_holder["finish_reason"] == "stop"
    make_client.assert_called_once_with(
        api_key="key", base_url=BASE_URL, default_headers={"x-session-id": SESSION_ID},
    )


def test_loop_prompt_keeps_prior_step_results_as_a_prefix():
    tools = {"read_file": "Read an allowed file"}
    base = {"query": "Summarize this file", "context_answer": "Existing context"}
    first = {"tool": "read_file", "target": "notes.txt", "observation": "first result",
             "status": "executed"}
    second = {"tool": "read_file", "target": "more.txt", "observation": "second result",
              "status": "pending_approval"}
    one_step_prompt = agent_loop._build_prompt({**base, "steps": [first]}, tools, 3)
    two_step_prompt = agent_loop._build_prompt({**base, "steps": [first, second]}, tools, 2)

    one_step_prefix = one_step_prompt.split("You may take up to", 1)[0]
    two_step_prefix = two_step_prompt.split("You may take up to", 1)[0]
    assert two_step_prefix.startswith(one_step_prefix)
    assert (
        "STEP 1\nACTION: read_file -> notes.txt\nSTATUS: executed\nRESULT:\n"
        "<observation>\nfirst result\n</observation>" in two_step_prompt
    )
    assert two_step_prompt.index("STEP 2") < two_step_prompt.index("You may take up to")
    assert "STATUS: executed" in two_step_prompt
    assert "STATUS: pending_approval" in two_step_prompt
    assert two_step_prompt.endswith(
        'Reply with ONLY one JSON object: {"tool": "<action name or done>", "target": "<per the action>", '
        '"content": "<the message, code, command or reason>", "subject": "<email subject, optional>"}'
    )


def test_loop_prompt_limits_each_step_target_to_120_characters():
    target = "x" * 121

    result = agent_loop._step_results_block([{
        "tool": "read_file",
        "target": target,
        "status": "executed",
        "observation": "result",
    }])

    assert "ACTION: read_file -> " + ("x" * 120) in result
    assert "x" * 121 not in result


@pytest.mark.parametrize(
    "status", ["executed", "pending_approval", "skipped", "error", "refused"]
)
def test_loop_prompt_keeps_step_status(status):
    result = agent_loop._step_results_block([{
        "tool": "send_message",
        "status": status,
        "observation": "result",
    }])

    assert f"STATUS: {status}" in result


def test_run_allocates_its_id_before_the_first_planning_call(monkeypatch):
    captured = {}
    monkeypatch.setattr(agent_loop, "enabled", lambda: True)
    monkeypatch.setattr(agent_loop.actions, "available_tools", lambda: {"read_file": "Read"})

    def drive(run, _service, _role):
        captured.update(run)

    monkeypatch.setattr(agent_loop, "_drive", drive)
    agent_loop.run("query", "answer", object())

    assert str(uuid.UUID(captured["id"])) == captured["id"]
    assert captured["_persisted"] is False
    assert agent_loop._run_session_id(captured) == f"ragleap-{captured['id']}"


def test_llm_restores_the_previous_session_context(monkeypatch):
    monkeypatch.setattr(agent_loop.budget, "check_budget", lambda _role: False)
    seen = []
    monkeypatch.setattr(
        agent_loop.actions, "call_with_fallback",
        lambda _service, _prompt, _limit: seen.append(generation._RUN_SESSION_ID.get()) or "ok",
    )

    assert agent_loop._llm(object(), "prompt", None, session_id=SESSION_ID) == "ok"
    assert seen == [SESSION_ID]
    assert generation._RUN_SESSION_ID.get() is None


def test_first_save_uses_the_preallocated_run_id(monkeypatch):
    class Cursor:
        def __init__(self):
            self.sql = None
            self.params = None

        def execute(self, sql, params):
            self.sql, self.params = sql, params

        def fetchone(self):
            return (self.params[0],)

        def close(self):
            pass

    class Connection:
        def __init__(self):
            self._cursor = Cursor()

        def cursor(self):
            return self._cursor

        def commit(self):
            pass

        def close(self):
            pass

    connection = Connection()
    monkeypatch.setattr(agent_loop, "get_connection", lambda: connection)
    state = {
        "id": RUN_ID, "_persisted": False, "role": None, "query": "query",
        "context_answer": "answer", "status": "running", "steps": [],
        "tainted": False, "pending_action_id": None, "summary": "",
    }

    agent_loop._save(state)

    assert connection._cursor.sql.startswith("INSERT INTO agent_runs (id,")
    assert connection._cursor.params[0] == RUN_ID
    assert state["id"] == RUN_ID
    assert state["_persisted"] is True
