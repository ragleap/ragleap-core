"""MCP 2026-07-28 next to the handshake versions: stateless requests, server/discover, resultType, cache hints, the version and Mcp-* header checks, and the
old-style requests answered as before. Public functions only; standard library and pytest."""
import hashlib
import json
import urllib.error
import urllib.request

import ragleap_physical
from ragleap_physical.mcp_server import dispatch_message, handle_message

from test_mcp_server import Running, post, rpc, setup
from test_tools import args

V = "2026-07-28"
META = "io.modelcontextprotocol/protocolVersion"
NAMES = ["physical_list_sources", "physical_get_observation", "physical_get_envelope", "physical_propose_action"]
GOLDEN_INIT = "041f04b9fc00214b34500b4e8f39ce73a4ef5c83f16b73ca820725eb0a0f41d7"
GOLDEN_LIST = "4385df5c4da6025e4344793d1c01928b1258231483784b18c1599ee3cd6741a5"


def legacy_bodies():
    """The exact bytes of two answers to old-style requests (the version string is replaced, so that a version bump does not change them)."""
    t, _, _ = setup()
    with Running(t) as s:
        _, init = post(s.url, rpc("initialize", {"protocolVersion": "2025-06-18"}))
        _, lst = post(s.url, rpc("tools/list", id=2))
    init = init.replace(ragleap_physical.__version__.encode(), b"VERSION")
    return hashlib.sha256(init).hexdigest(), hashlib.sha256(lst).hexdigest()


def test_legacy_requests_are_answered_exactly_as_before():
    init, lst = legacy_bodies()
    assert init == GOLDEN_INIT and lst == GOLDEN_LIST, "an old-style answer changed: clients of the handshake versions depend on these bytes"
    t, _, _ = setup()
    with Running(t) as s:
        st, body = post(s.url, rpc("resources/list"))
        assert st == 200 and json.loads(body)["error"]["code"] == -32601
        assert post(s.url, rpc("ping"))[0] == 200


def modern(method, params=None, id=1, version=V):
    p = dict(params or {})
    p["_meta"] = {META: version, "io.modelcontextprotocol/clientInfo": {"name": "probe", "version": "1"}, "io.modelcontextprotocol/clientCapabilities": {}}
    return {"jsonrpc": "2.0", "id": id, "method": method, "params": p}


def hdr(method, name=None, version=V):
    h = {"MCP-Protocol-Version": version, "Mcp-Method": method}
    if name is not None:
        h["Mcp-Name"] = name
    return h


def post_full(url, body, headers=None):
    h = {"Content-Type": "application/json"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def test_modern_tools_list_has_the_same_four_tools_and_cache_hints():
    t, _, _ = setup()
    status, reply = dispatch_message(t, modern("tools/list"))
    r = reply["result"]
    assert status == 200 and r["resultType"] == "complete" and r["ttlMs"] == 0 and r["cacheScope"] == "private"
    assert [x["name"] for x in r["tools"]] == NAMES
    assert r["tools"] == handle_message(t, rpc("tools/list"))["result"]["tools"], "the two eras must show the same tools"


def test_modern_discover_describes_the_server():
    t, _, _ = setup()
    status, reply = dispatch_message(t, modern("server/discover"))
    r = reply["result"]
    assert status == 200 and r["resultType"] == "complete" and r["supportedVersions"] == [V] and r["capabilities"] == {"tools": {}}
    assert r["_meta"]["io.modelcontextprotocol/serverInfo"] == {"name": "ragleap-physical", "version": ragleap_physical.__version__}
    assert r["ttlMs"] == 0 and r["cacheScope"] == "private"


def test_modern_tools_call_matches_the_legacy_result_and_applies_nothing():
    t, _, adapter = setup()
    status, reply = dispatch_message(t, modern("tools/call", {"name": "physical_propose_action", "arguments": args()}))
    r = reply["result"]
    body = json.loads(r["content"][0]["text"])
    assert status == 200 and r["resultType"] == "complete" and r["isError"] is False and body["data"]["status"] == "validated"
    assert adapter.applied == []
    status, reply = dispatch_message(t, modern("tools/call", {"name": "physical_apply", "arguments": {}}))
    assert status == 200 and reply["result"]["isError"] is True and reply["result"]["resultType"] == "complete"
    assert adapter.applied == []


def test_modern_removed_and_unknown_methods_answer_404():
    t, _, _ = setup()
    for method in ("initialize", "ping", "resources/list", "subscriptions/listen"):
        status, reply = dispatch_message(t, modern(method))
        assert status == 404 and reply["error"]["code"] == -32601, method


def test_modern_unsupported_versions_answer_400_with_the_supported_list():
    t, _, _ = setup()
    status, reply = dispatch_message(t, modern("tools/list", version="2027-01-01"))
    assert status == 400 and reply["error"]["code"] == -32022
    data = reply["error"]["data"]
    assert data["requested"] == "2027-01-01" and V in data["supported"] and "2025-06-18" in data["supported"]
    for bad in (5, None, [], {}, True):
        status, reply = dispatch_message(t, modern("tools/list", version=bad))
        assert status == 400 and reply["error"]["code"] == -32022 and reply["error"]["data"]["requested"] == ""


def test_modern_http_header_rules():
    t, _, _ = setup()
    with Running(t) as s:
        st, headers, body = post_full(s.url, modern("tools/list"), hdr("tools/list"))
        assert st == 200 and json.loads(body)["result"]["resultType"] == "complete"

        def code(body, headers):
            st, _, raw = post_full(s.url, body, headers)
            return st, json.loads(raw)["error"]["code"]

        call = modern("tools/call", {"name": "physical_get_envelope", "arguments": {}})
        assert code(modern("tools/list"), {}) == (400, -32020)
        assert code(modern("tools/list"), {"Mcp-Method": "tools/list"}) == (400, -32020)
        assert code(modern("tools/list"), hdr("tools/list", version="2025-06-18")) == (400, -32020)
        assert code(modern("tools/list"), hdr("tools/call")) == (400, -32020)
        assert code(call, hdr("tools/call")) == (400, -32020)
        assert code(call, hdr("tools/call", "physical_apply")) == (400, -32020)
        assert post_full(s.url, call, hdr("tools/call", "physical_get_envelope"))[0] == 200
        assert code(modern("tools/list", version="2027-01-01"), hdr("tools/list", version="2027-01-01")) == (400, -32022)
        assert code(modern("initialize"), hdr("initialize")) == (404, -32601)


def test_modern_requests_need_no_handshake_and_no_session():
    t, _, _ = setup()
    with Running(t) as s:
        st, headers, body = post_full(s.url, modern("tools/list"), hdr("tools/list"))
        assert st == 200 and "Mcp-Session-Id" not in headers


def test_modern_requests_pass_the_same_door_checks():
    t, _, _ = setup()
    tok = "t" * 20
    with Running(t, auth_token=tok) as s:
        assert post_full(s.url, modern("tools/list"), hdr("tools/list"))[0] == 401
        good = dict(hdr("tools/list"), Authorization="Bearer " + tok)
        assert post_full(s.url, modern("tools/list"), good)[0] == 200
        assert post_full(s.url, modern("tools/list"), dict(good, Origin="https://evil.example"))[0] == 403
        assert post_full(s.url, modern("tools/list"), dict(good, Host="evil.example"))[0] == 403


def test_the_server_info_version_is_the_package_version():
    t, _, _ = setup()
    r = handle_message(t, rpc("initialize", {"protocolVersion": "2025-06-18"}))["result"]
    assert r["serverInfo"]["version"] == ragleap_physical.__version__
