"""Exercise RagLeap's own HTTPS MCP client against the physical package server."""

import importlib.util
import pathlib
import shutil
import ssl
import subprocess
import sys
import threading

import pytest

from core import http_client, mcp_client


ROOT = pathlib.Path(__file__).resolve().parents[1]
PHYSICAL = ROOT / "packages" / "ragleap-physical"
for path in (PHYSICAL / "src",):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from ragleap_physical import Capability, PhysicalTools  # noqa: E402
from ragleap_physical.mcp_server import make_server  # noqa: E402

_helper_spec = importlib.util.spec_from_file_location(
    "_ragleap_physical_test_helpers", PHYSICAL / "tests" / "helpers.py"
)
assert _helper_spec and _helper_spec.loader
_helpers = importlib.util.module_from_spec(_helper_spec)
_helper_spec.loader.exec_module(_helpers)


def _certificate(tmp_path):
    openssl = shutil.which("openssl")
    if openssl is None:
        pytest.skip("OpenSSL is required to create a temporary TLS certificate")
    cert_path, key_path = tmp_path / "server.pem", tmp_path / "server-key.pem"
    subprocess.run(
        [
            openssl,
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key_path),
            "-out",
            str(cert_path),
            "-days",
            "1",
            "-subj",
            "/CN=127.0.0.1",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(cert_path), str(key_path))
    return cert_path, server_context


def _configure_client(monkeypatch, url):
    monkeypatch.setenv("MCP_SERVERS", f"physical={url}")
    monkeypatch.setenv("MCP_ALLOWED_TOOLS", "physical.physical_get_observation")
    monkeypatch.setattr(http_client, "_count", lambda *args: None)


def test_ragleap_client_calls_physical_server_over_verified_tls(monkeypatch, tmp_path):
    cert_path, server_context = _certificate(tmp_path)
    monkeypatch.setattr(
        http_client,
        "_tls_context",
        lambda: ssl.create_default_context(cafile=str(cert_path)),
    )
    monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "127.0.0.1")

    bridge, _, _ = _helpers.make(level=Capability.OBSERVE)
    server = make_server(PhysicalTools(bridge), ssl_context=server_context)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"https://127.0.0.1:{server.server_address[1]}/mcp"
    _configure_client(monkeypatch, url)
    try:
        result = mcp_client.call_tool("physical.physical_get_observation", "{}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    assert not thread.is_alive()
    assert result.startswith("MCP physical.physical_get_observation: ok\n")
    assert '"simulated": true' in result


def test_ragleap_client_refuses_private_server_without_explicit_allowlist(monkeypatch):
    monkeypatch.delenv("HTTP_PRIVATE_ALLOW", raising=False)
    _configure_client(monkeypatch, "https://127.0.0.1:1/mcp")

    result = mcp_client.call_tool("physical.physical_get_observation", "{}")

    assert result == "MCP physical.physical_get_observation: refused (server URL not allowed)"
