"""Stateless request envelope (MCP 2026-07-28): header values with spaces or tabs around them, a request that is stateless by its header or its
method but has no stateless _meta, and the required clientCapabilities. Public functions only; standard library and pytest."""
import json

from ragleap_physical.mcp_server import dispatch_message

from test_mcp_modern import META, V, hdr, modern, post_full
from test_mcp_server import Running, rpc, setup

CAPS = "io.modelcontextprotocol/clientCapabilities"
MISSING = object()


def padded(headers):
    return {k: "  %s \t" % v for k, v in headers.items()}


def test_header_values_may_have_spaces_and_tabs_around_them():
    t, _, _ = setup()
    call = modern("tools/call", {"name": "physical_get_envelope", "arguments": {}})
    status, reply = dispatch_message(t, call, padded(hdr("tools/call", "physical_get_envelope")))
    assert status == 200 and reply["result"]["resultType"] == "complete", reply
    status, reply = dispatch_message(t, modern("tools/list"), padded(hdr("tools/list")))
    assert status == 200 and reply["result"]["resultType"] == "complete", reply


def test_a_padded_wrong_value_is_still_refused():
    t, _, _ = setup()
    call = modern("tools/call", {"name": "physical_get_envelope", "arguments": {}})
    for headers in (padded(hdr("tools/call", "physical_apply")), padded(hdr("tools/list", "physical_get_envelope")),
                    padded(hdr("tools/call", "physical_get_envelope", version="2025-06-18"))):
        status, reply = dispatch_message(t, call, headers)
        assert status == 400 and reply["error"]["code"] == -32020, headers


def test_discover_without_the_stateless_meta_is_invalid_params():
    t, _, _ = setup()
    bare = {"jsonrpc": "2.0", "id": 7, "method": "server/discover"}
    for msg in (bare, dict(bare, params={}), dict(bare, params={"_meta": {}}), dict(bare, params={"_meta": {CAPS: {}}}), dict(bare, params="x")):
        status, reply = dispatch_message(t, msg)
        assert status == 400 and reply["id"] == 7 and reply["error"]["code"] == -32602, msg
        assert META in reply["error"]["message"], msg
    status, reply = dispatch_message(t, dict(bare, params={"_meta": {CAPS: {}}}))
    assert CAPS not in reply["error"]["message"], "only the missing key is named"


def test_a_request_marked_stateless_by_its_header_alone_is_invalid_params():
    t, _, _ = setup()
    status, reply = dispatch_message(t, rpc("tools/list", id=3), {"MCP-Protocol-Version": V, "Mcp-Method": "tools/list"})
    assert status == 400 and reply["id"] == 3 and reply["error"]["code"] == -32602
    status, reply = dispatch_message(t, rpc("tools/list", {"_meta": {"x": 1}}, id=4), {"MCP-Protocol-Version": " " + V + " "})
    assert status == 400 and reply["error"]["code"] == -32602


def test_a_handshake_era_request_stays_as_it_was():
    t, _, _ = setup()
    for headers in (None, {}, {"MCP-Protocol-Version": "2025-06-18"}, {"MCP-Protocol-Version": "2025-03-26", "Mcp-Method": "tools/list"}):
        status, reply = dispatch_message(t, rpc("tools/list"), headers)
        assert status == 200 and "tools" in reply["result"] and "resultType" not in reply["result"], headers
    status, reply = dispatch_message(t, rpc("ping"), {"MCP-Protocol-Version": "2025-06-18"})
    assert status == 200 and reply["result"] == {}


def test_client_capabilities_are_required_and_must_be_an_object():
    t, _, _ = setup()

    def with_caps(value):
        msg = modern("tools/list")
        if value is MISSING:
            del msg["params"]["_meta"][CAPS]
        else:
            msg["params"]["_meta"][CAPS] = value
        return msg

    for bad in (MISSING, None, "x", [], 5, True):
        status, reply = dispatch_message(t, with_caps(bad))
        assert status == 400 and reply["error"]["code"] == -32602 and CAPS in reply["error"]["message"], bad
    for good in ({}, {"sampling": {}}):
        status, reply = dispatch_message(t, with_caps(good))
        assert status == 200 and reply["result"]["resultType"] == "complete", good
    msg = modern("tools/list")
    del msg["params"]["_meta"]["io.modelcontextprotocol/clientInfo"]
    assert dispatch_message(t, msg)[0] == 200, "clientInfo is optional"


def test_the_order_of_the_refusals_is_unchanged():
    t, _, _ = setup()
    bad_version = modern("tools/list", version="2027-01-01")
    del bad_version["params"]["_meta"][CAPS]
    assert dispatch_message(t, bad_version)[1]["error"]["code"] == -32022
    mismatch = modern("tools/list")
    del mismatch["params"]["_meta"][CAPS]
    assert dispatch_message(t, mismatch, hdr("tools/call"))[1]["error"]["code"] == -32020
    status, reply = dispatch_message(t, modern("resources/list"), hdr("resources/list"))
    assert status == 404 and reply["error"]["code"] == -32601


def test_over_http_a_stateless_request_without_meta_gets_400():
    t, _, _ = setup()
    with Running(t) as s:
        body = {"jsonrpc": "2.0", "id": 11, "method": "server/discover"}
        st, _, raw = post_full(s.url, body, {"MCP-Protocol-Version": V, "Mcp-Method": "server/discover"})
        assert st == 400 and json.loads(raw)["error"]["code"] == -32602
        st, _, raw = post_full(s.url, modern("tools/list"), padded(hdr("tools/list")))
        assert st == 200 and json.loads(raw)["result"]["resultType"] == "complete"
