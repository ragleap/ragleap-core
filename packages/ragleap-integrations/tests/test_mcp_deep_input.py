"""Untrusted MCP payloads must fail closed at excessive nesting depth."""

from types import SimpleNamespace

import pytest

from ragleap_integrations.mcp import (
    _Failure,
    _jsonrpc_error,
    _load_reply,
    _rpc_from_response,
    _sse_find,
    _within_json_depth,
)


def _deep_json():
    return '{"id":1,"result":' + ("[" * 10000) + "0" + ("]" * 10000) + "}"


def test_deep_json_rpc_response_becomes_sanitized_bad_response():
    response = SimpleNamespace(
        content_type="application/json",
        body=_deep_json(),
    )

    with pytest.raises(_Failure) as exc:
        _rpc_from_response(response, rpc_id=1)

    assert exc.value.code == "bad_response"


def test_deep_sse_json_is_ignored_as_invalid():
    payload = f"data: {_deep_json()}\n\n".encode()
    assert _sse_find(payload, rpc_id=1, final=True) is None


def test_deep_error_body_is_not_recognized():
    assert _jsonrpc_error(SimpleNamespace(body=_deep_json())) is None


def test_reply_depth_limit_is_the_same_on_every_python():
    assert _load_reply("[" * 256 + "]" * 256)
    with pytest.raises(ValueError):
        _load_reply("[" * 258 + "]" * 258)


def test_schema_depth_guard_accepts_normal_and_rejects_deep_schemas():
    shallow = {"type": "object", "properties": {"name": {"type": "string"}}}
    deep = {"type": "object", "properties": {}}
    node = deep
    for _ in range(70):
        child = {"type": "object", "properties": {}}
        node["properties"]["nested"] = child
        node = child

    assert _within_json_depth(shallow)
    assert not _within_json_depth(deep)
