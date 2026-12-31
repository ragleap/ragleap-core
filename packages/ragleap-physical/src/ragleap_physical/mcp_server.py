"""A small MCP server (JSON-RPC over Streamable HTTP, JSON responses, stateless). Standard library only.

It exposes only what PhysicalTools allows: three read tools and one propose tool. Safe defaults:
loopback bind, Host and Origin checks (DNS rebinding), body size cap, optional bearer token, no logging of
request bodies. A non-loopback bind needs a token. It does not terminate TLS by default: RagLeap's MCP
client is HTTPS-only [verified: ragleap-core README], so use ``ssl_context`` or a TLS proxy in front.
The handshake versions (SUPPORTED_PROTOCOLS) are answered as before. A request whose ``params._meta`` carries
``io.modelcontextprotocol/protocolVersion`` is a stateless request of MODERN_PROTOCOLS (MCP 2026-07-28): no handshake and no session, the version
and ``Mcp-*`` headers are checked, results carry ``resultType``, and ``tools/list`` and ``server/discover`` carry cache hints. Written from the
specification's changelog, transport and discovery pages and checked with the official Python SDK client (tests/test_mcp_interop_modern.py). This is
not a conformance claim.
"""
from __future__ import annotations

import hmac
import json
import ssl
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Iterable, Mapping, Optional, Tuple

from .errors import ConfigError
from .tools import PhysicalTools
from ._linger import linger

SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26")
MODERN_PROTOCOLS = ("2026-07-28",)
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_SERVER_INFO = "io.modelcontextprotocol/serverInfo"
META_CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
HEADER_MISMATCH = -32020
UNSUPPORTED_VERSION = -32022
INVALID_PARAMS = -32602
MAX_BODY = 64 * 1024
SERVER_NAME = "ragleap-physical"
_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def _rpc_error(msg_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def handle_message(tools: PhysicalTools, msg: Any) -> Optional[dict]:
    """Handle one JSON-RPC message. Returns the response, or None for notifications and replies."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return _rpc_error(None, -32600, "invalid request")
    method, msg_id = msg.get("method"), msg.get("id")
    if method is None:
        return None  # a response from the client; nothing to answer
    if "id" not in msg:
        return None  # notification, for example notifications/initialized
    if isinstance(msg_id, bool) or not isinstance(msg_id, (int, str)) or not isinstance(method, str):
        return _rpc_error(None, -32600, "invalid request")
    params = msg.get("params")
    params = params if isinstance(params, dict) else {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        version = asked if asked in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0]
        return {"jsonrpc": "2.0", "id": msg_id, "result": {
            "protocolVersion": version, "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": "0.0.12"}}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": tools.list_tools()}}
    if method == "tools/call":
        result = tools.call(params.get("name"), params.get("arguments"))
        return {"jsonrpc": "2.0", "id": msg_id, "result": {
            "content": [{"type": "text", "text": json.dumps(result, sort_keys=True, allow_nan=False)}],
            "isError": not result["ok"]}}
    return _rpc_error(msg_id, -32601, "method not found")


def _version() -> str:
    from . import __version__  # imported late: the package imports this module

    return __version__


def _modern_error(msg_id: Any, code: int, message: str, status: int, data: Optional[dict] = None) -> Tuple[int, dict]:
    err: dict = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return status, {"jsonrpc": "2.0", "id": msg_id, "error": err}


def _hv(headers: Any, name: str) -> Any:
    """A header value without the spaces and tabs that HTTP allows around it (RFC 9110); None when the header is absent."""
    value = headers.get(name) if headers is not None else None
    return value.strip(" \t") if isinstance(value, str) else value


def _missing_meta_keys(params: Any) -> list:
    """The required keys of the stateless ``_meta`` that are absent or of the wrong type (clientInfo is optional)."""
    meta = params.get("_meta") if isinstance(params, dict) else None
    meta = meta if isinstance(meta, dict) else {}
    missing: list = []
    if not isinstance(meta.get(META_VERSION), str):
        missing.append(META_VERSION)
    if not isinstance(meta.get(META_CAPABILITIES), dict):
        missing.append(META_CAPABILITIES)
    return missing


def _handle_modern(tools: PhysicalTools, msg_id: Any, method: str, params: Any, version: Any, headers: Any) -> Tuple[int, dict]:
    """A stateless request of MODERN_PROTOCOLS. ``headers`` are the HTTP request headers; their checks run only when they are given."""
    if headers is not None and _hv(headers, "MCP-Protocol-Version") != version:
        return _modern_error(msg_id, HEADER_MISMATCH, "the MCP-Protocol-Version header is missing or differs from _meta", 400)
    if version not in MODERN_PROTOCOLS:
        return _modern_error(msg_id, UNSUPPORTED_VERSION, "unsupported protocol version", 400,
                             {"supported": list(MODERN_PROTOCOLS + SUPPORTED_PROTOCOLS), "requested": version if isinstance(version, str) else ""})
    if headers is not None:
        if _hv(headers, "Mcp-Method") != method:
            return _modern_error(msg_id, HEADER_MISMATCH, "the Mcp-Method header is missing or differs from the method", 400)
        if method == "tools/call" and not (isinstance(params.get("name"), str) and _hv(headers, "Mcp-Name") == params.get("name")):
            return _modern_error(msg_id, HEADER_MISMATCH, "the Mcp-Name header is missing or differs from the tool name", 400)
    missing = _missing_meta_keys(params)
    if missing:
        return _modern_error(msg_id, INVALID_PARAMS, "invalid params: missing or invalid " + ", ".join(missing) + " in _meta", 400)
    result: dict
    if method == "server/discover":
        result = {"resultType": "complete", "supportedVersions": list(MODERN_PROTOCOLS), "capabilities": {"tools": {}},
                  "_meta": {META_SERVER_INFO: {"name": SERVER_NAME, "version": _version()}}, "ttlMs": 0, "cacheScope": "private"}
    elif method == "tools/list":
        result = {"resultType": "complete", "ttlMs": 0, "cacheScope": "private", "tools": tools.list_tools()}
    elif method == "tools/call":
        called = tools.call(params.get("name"), params.get("arguments"))
        result = {"resultType": "complete", "content": [{"type": "text", "text": json.dumps(called, sort_keys=True, allow_nan=False)}],
                  "isError": not called["ok"]}
    else:
        return _modern_error(msg_id, -32601, "method not found", 404)
    return 200, {"jsonrpc": "2.0", "id": msg_id, "result": result}


def dispatch_message(tools: PhysicalTools, msg: Any, headers: Any = None) -> Tuple[int, Optional[dict]]:
    """Answer one JSON-RPC message with an HTTP status and the reply (None for a notification or a reply).

    A request whose ``params._meta`` carries the protocol-version key is a stateless request (MCP 2026-07-28); everything else goes to
    ``handle_message`` unchanged, with status 200. With ``headers`` the stateless request also needs matching MCP-Protocol-Version, Mcp-Method and (for
    tools/call) Mcp-Name headers: a mismatch is HTTP 400 with -32020, an unsupported version HTTP 400 with -32022, an unknown or removed method
    (initialize, ping) HTTP 404 with -32601.
    """
    if (isinstance(msg, dict) and msg.get("jsonrpc") == "2.0" and isinstance(msg.get("method"), str) and "id" in msg
            and not isinstance(msg["id"], bool) and isinstance(msg["id"], (int, str))):
        params = msg.get("params")
        meta = params.get("_meta") if isinstance(params, dict) else None
        if isinstance(meta, dict) and META_VERSION in meta:
            return _handle_modern(tools, msg["id"], msg["method"], params, meta[META_VERSION], headers)
        if msg["method"] == "server/discover" or _hv(headers, "MCP-Protocol-Version") in MODERN_PROTOCOLS:
            missing = _missing_meta_keys(params)
            return _modern_error(msg["id"], INVALID_PARAMS, "invalid params: missing or invalid " + ", ".join(missing) + " in _meta", 400)
    return 200, handle_message(tools, msg)


def make_server(tools: PhysicalTools, host: str = "127.0.0.1", port: int = 0, *, auth_token: Optional[str] = None,
                allowed_origins: Iterable[str] = (), ssl_context: Optional[ssl.SSLContext] = None) -> HTTPServer:
    """Build (not start) the HTTP server. Call ``serve_forever()`` and ``shutdown()`` on the result."""
    if host not in _LOOPBACK and not auth_token:
        raise ConfigError("a non-loopback bind needs an auth token")
    if auth_token is not None and len(auth_token) < 16:
        raise ConfigError("auth token is too short (use at least 16 characters)")
    origins = frozenset(allowed_origins)

    class Handler(BaseHTTPRequestHandler):
        server: Any  # for type checkers only: the HTTP server of this class also carries the counters; no effect at run time
        timeout = 10  # a slow client cannot hold the server for long
        server_version = "ragleap-physical"
        sys_version = ""

        def log_message(self, *args: Any) -> None:  # never log bodies or headers
            pass

        def _drain(self) -> None:
            """Read and discard a small unread request body before a refusal. A body larger than the cap is not read here: after the refusal is
            sent, the lingering close (see _linger.py) discards it, so the client gets the answer and not a connection reset."""
            if getattr(self, "_body_done", False):
                return
            self._body_done = True
            try:
                n = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return
            if 0 < n <= MAX_BODY:
                try:
                    self.rfile.read(n)
                    self.server.drained_bytes = getattr(self.server, "drained_bytes", 0) + n
                except Exception:
                    pass

        def _send(self, status: int, body: Optional[Mapping[str, Any]] = None, extra: Optional[dict] = None) -> None:
            if status >= 400:
                self._drain()
            data = b"" if body is None else json.dumps(body, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Connection", "close")
            if body is not None:
                self.send_header("Content-Type", "application/json")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            if status >= 400:
                # lingering close: the client can read the refusal even when it is still sending a body we did not read
                # (Windows clients report WinError 10053 when the socket is closed with unread data)
                self.server.lingered_bytes = getattr(self.server, "lingered_bytes", 0) + linger(self.connection)
                self.server.lingered_calls = getattr(self.server, "lingered_calls", 0) + 1

        def send_error(self, code: int, message: Optional[str] = None, explain: Optional[str] = None) -> None:
            """Route standard-library errors through the bounded JSON refusal and lingering close."""
            if getattr(self, "headers", None) is None:
                self._body_done = True
            body = None if getattr(self, "command", None) == "HEAD" else _rpc_error(None, -32600, "request rejected")
            self._send(code, body)

        def _host_ok(self) -> bool:
            hostname = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            port = self.server.server_address[1]
            if host in _LOOPBACK:
                return (self.headers.get("Host") or "") in {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
            return hostname == host

        def do_POST(self) -> None:
            if self.path != "/mcp":
                return self._send(404, _rpc_error(None, -32600, "not found"))
            if not self._host_ok():
                return self._send(403, _rpc_error(None, -32600, "host not allowed"))
            origin = self.headers.get("Origin")
            if origin is not None and origin not in origins:
                return self._send(403, _rpc_error(None, -32600, "origin not allowed"))
            if auth_token is not None:
                given = self.headers.get("Authorization", "")
                if not hmac.compare_digest(given.encode(), f"Bearer {auth_token}".encode()):
                    return self._send(401, _rpc_error(None, -32600, "unauthorized"), {"WWW-Authenticate": "Bearer"})
            try:
                length = int(self.headers.get("Content-Length", "-1"))
            except ValueError:
                length = -1
            if length < 0:
                return self._send(411, _rpc_error(None, -32600, "length required"))
            if length > MAX_BODY:
                return self._send(413, _rpc_error(None, -32600, "body too large"))
            if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
                return self._send(415, _rpc_error(None, -32600, "content type must be application/json"))
            try:
                self._body_done = True
                msg = json.loads(self.rfile.read(length))
            except (ValueError, UnicodeDecodeError, RecursionError):  # deeply nested JSON raises RecursionError
                return self._send(400, _rpc_error(None, -32700, "parse error"))
            if isinstance(msg, list):
                return self._send(400, _rpc_error(None, -32600, "batches are not supported"))
            try:
                status, reply = dispatch_message(tools, msg, self.headers)
            except Exception:  # never leak internals
                return self._send(500, _rpc_error(None, -32603, "internal error"))
            if reply is None:
                return self._send(202)
            self._send(status, reply)

        def _no(self) -> None:
            self._send(405, _rpc_error(None, -32600, "method not allowed"), {"Allow": "POST"})

        do_GET = do_PUT = do_DELETE = do_PATCH = _no

    server = HTTPServer((host, port), Handler)  # one request at a time: the bridge is not thread-safe
    if ssl_context is not None:
        server.socket = ssl_context.wrap_socket(server.socket, server_side=True)
    return server
