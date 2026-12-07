"""Interop with the official MCP Python SDK client, 2.x API (Client with connection modes): the client lists the tools and sends a proposal in each mode,
and no command reaches the adapter. Skipped when the SDK is absent or older."""
import asyncio
import dataclasses
import json
import threading

import pytest

from ragleap_physical import PhysicalTools
from ragleap_physical.mcp_server import make_server

from helpers import make
from test_tools import args

NAMES = ["physical_list_sources", "physical_get_observation", "physical_get_envelope", "physical_propose_action"]


def client_class():
    pytest.importorskip("mcp")
    try:
        from mcp import Client
    except ImportError:
        pytest.skip("this SDK has no Client class")
    if not dataclasses.is_dataclass(Client) or "mode" not in {f.name for f in dataclasses.fields(Client)}:
        pytest.skip("this SDK client has no connection modes")
    return Client


def run_mode(mode):
    Client = client_class()
    b, adapter, _ = make()
    server = make_server(PhysicalTools(b))
    url = f"http://127.0.0.1:{server.server_address[1]}/mcp"
    threading.Thread(target=server.serve_forever, daemon=True).start()

    async def run():
        async with Client(server=url, mode=mode) as c:
            version = str(c.protocol_version)
            listed = await c.list_tools()
            res = await c.call_tool("physical_propose_action", args())
            return version, [t.name for t in listed.tools], res

    try:
        version, names, res = asyncio.run(asyncio.wait_for(run(), 30))
    finally:
        server.shutdown()
        server.server_close()
    is_error = getattr(res, "is_error", getattr(res, "isError", None))
    assert names == NAMES and is_error is False
    assert json.loads(res.content[0].text)["data"]["status"] == "validated"
    assert adapter.applied == [], "a command reached the adapter"
    return version


def test_official_sdk_client_in_legacy_mode():
    assert run_mode("legacy") == "2025-06-18"


def test_official_sdk_client_in_auto_mode_uses_the_stateless_protocol():
    assert run_mode("auto") == "2026-07-28"


def test_official_sdk_client_in_pinned_modern_mode():
    assert run_mode("2026-07-28") == "2026-07-28"
