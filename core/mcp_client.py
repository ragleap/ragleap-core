"""
Minimal MCP (Model Context Protocol) client over Streamable HTTP, no SDK.

Owner-configured only, same trust model as WEBHOOK_TARGETS:
  MCP_SERVERS=name=https://host/mcp,name2=https://...   (server name -> URL)
  MCP_ALLOWED_TOOLS=name.tool,name.other_tool           (exact tools allowed)
  MCP_TOKEN_<NAME>=...                                  (optional bearer token)
The model only ever picks a target from the allowlist and supplies JSON
arguments; it never chooses a URL, command or token. HTTPS to public
addresses only, redirects off, response size capped. call_tool never raises.
v1 scope: remote HTTP servers, static bearer tokens, one-shot calls.

Every request goes through core/http_client.py (docs/http-client.md) as trust="owner" with enforce=True: the server URL comes ONLY from
MCP_SERVERS above (tests/test_mcp_http_client.py pins that), and enforce keeps the client as strict as the public-only check it replaced:
a private address is refused whatever HTTP_PRIVATE_POLICY says unless the owner lists it in HTTP_PRIVATE_ALLOW. A call is up to three
requests (initialize, the initialized notification, tools/call) and they share one time budget (CALL_BUDGET).
"""
import json
import logging
import os
import re
import time
from typing import Dict, List, Optional, Tuple

from core import egress_scope
from core import http_client

logger = logging.getLogger(__name__)

HTTP_TIMEOUT = 20
HTTP_TOTAL_TIMEOUT = 30    # one request, all of it: DNS, connect, TLS, send, read
CALL_BUDGET = 60           # the whole call: its three requests together
MIN_REQUEST_SECONDS = 1.0  # a request that would get less than this of the budget does not start: no socket on a zero or tiny timeout


class CallBudgetExhausted(TimeoutError):
    """The call's shared time budget is used up (less than MIN_REQUEST_SECONDS left) before the next request would start. Its own class and
    its own result text, so it is not mistaken for a server that timed out. numbers (seconds, built here) is for the log line only."""

    def __init__(self, msg: str = "", numbers: str = ""):
        super().__init__(msg)
        self.numbers = numbers
MAX_RESPONSE_BYTES = 256 * 1024
MAX_RESULT_CHARS = 2000
PROTOCOL_VERSION = "2025-06-18"


def servers() -> Dict[str, str]:
    out = {}
    for item in os.environ.get("MCP_SERVERS", "").split(","):
        if "=" not in item:
            continue
        name, url = item.split("=", 1)
        name, url = name.strip(), url.strip()
        if name and "." not in name and url:
            out[name] = url
    return out


def allowed_targets() -> List[str]:
    """'server.tool' entries from MCP_ALLOWED_TOOLS whose server is configured."""
    srv = servers()
    out = []
    for item in os.environ.get("MCP_ALLOWED_TOOLS", "").split(","):
        item = item.strip()
        if "." not in item:
            continue
        s, t = item.split(".", 1)
        if s in srv and t and item not in out:
            out.append(item)
    return sorted(out)


def _token(server: str) -> str:
    return os.environ.get("MCP_TOKEN_" + re.sub(r"[^A-Za-z0-9]", "_", server).upper(), "").strip()


def _rpc(url: str, headers: Dict, payload: Dict, expect_id: Optional[int] = None, purpose: str = "mcp",
         deadline: Optional[float] = None) -> Tuple[Optional[Dict], Dict]:
    left = None if deadline is None else deadline - time.monotonic()
    if left is not None and left < MIN_REQUEST_SECONDS:
        raise CallBudgetExhausted("the call used up its time budget", "spent %.2f s of %s s; %.2f s left, the next request needs %.1f s"
                                  % (CALL_BUDGET - left, CALL_BUDGET, max(0.0, left), MIN_REQUEST_SECONDS))
    total = HTTP_TOTAL_TIMEOUT if left is None else min(HTTP_TOTAL_TIMEOUT, left)
    try:
        resp = http_client.request("POST", url, json=payload, headers=headers, timeout=HTTP_TIMEOUT, total_timeout=total,
                                   max_bytes=MAX_RESPONSE_BYTES, allow_http=False, purpose=purpose, trust="owner", enforce=True,
                                   budget_deadline=deadline)
    except http_client.Failed as e:
        if e.code == "budget":     # the shared budget ran out DURING this request: say so, not "a slow server"
            spent = CALL_BUDGET - (deadline - time.monotonic()) if deadline is not None else 0.0
            raise CallBudgetExhausted("the call used up its time budget", "spent %.2f s of %s s; %s" % (spent, CALL_BUDGET, e.detail or "")) from None
        raise
    if not 200 <= resp.status < 300:
        raise ValueError(f"HTTP {resp.status}")
    rheaders = dict(resp.headers)          # names are lower case
    if expect_id is None:
        return None, rheaders
    text = resp.body.decode("utf-8", "replace")
    obj = None
    if "text/event-stream" in rheaders.get("content-type", ""):
        # SSE lines end only at CRLF, CR, or LF. str.splitlines() also treats
        # Unicode separators inside valid JSON strings as line boundaries.
        for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            if line.startswith("data:"):
                try:
                    cand = json.loads(line[5:].strip())
                except Exception:
                    continue
                if isinstance(cand, dict) and cand.get("id") == expect_id:
                    obj = cand
                    break
    else:
        cand = json.loads(text)
        obj = cand if isinstance(cand, dict) else None
    if not obj:
        raise ValueError("no JSON-RPC response")
    if obj.get("error"):
        raise ValueError(f"server error: {str(obj['error'])[:200]}")
    return obj, rheaders


# Refusals that are about WHERE the server is (its URL or what it resolves to); anything else the client refuses is about the request.
_URL_REFUSALS = {"url", "scheme", "creds", "host", "blocked_metadata", "blocked_link_local", "blocked_other", "private_refused"}


def call_tool(target: str, content: str) -> str:
    """Call one allowlisted MCP tool. Returns a result string; never raises."""
    target = (target or "").strip()
    try:
        if egress_scope.not_default_tenant():      # MCP_SERVERS is one global list (core/egress_scope.py)
            logger.error("MCP call %s refused: %s", target, egress_scope.NOT_FOR_THIS_TENANT)
            return f"MCP {target}: refused ({egress_scope.NOT_FOR_THIS_TENANT})"
        if target not in allowed_targets():
            logger.error("MCP target '%s' is not in MCP_ALLOWED_TOOLS - refused", target)
            return f"MCP {target}: refused (not allowlisted)"
        server, tool = target.split(".", 1)
        url = servers()[server]
        purpose = "mcp:" + (re.sub(r"[^A-Za-z0-9_-]", "", server)[:40] or "server")
        deadline = time.monotonic() + CALL_BUDGET
        args = json.loads(content) if (content or "").strip() else {}
        if not isinstance(args, dict):
            return f"MCP {target}: refused (arguments must be a JSON object)"

        headers = {"Accept": "application/json, text/event-stream"}      # the client sets Content-Type for the JSON body
        tok = _token(server)
        if tok:
            headers["Authorization"] = f"Bearer {tok}"

        init, h = _rpc(url, headers, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                       "clientInfo": {"name": "ragleap-core", "version": "0.1"}}}, 1, purpose, deadline)
        # Two lower-casings on purpose, each pinned by its own test: the client already returns lower-case names, and this lookup does not
        # depend on that (tests/test_mcp_http_client.py: the real client's header names, and a mixed-case answer).
        sid = {k.lower(): v for k, v in h.items()}.get("mcp-session-id")
        if sid:
            headers["Mcp-Session-Id"] = sid
        headers["MCP-Protocol-Version"] = ((init or {}).get("result") or {}).get("protocolVersion") or PROTOCOL_VERSION
        _rpc(url, headers, {"jsonrpc": "2.0", "method": "notifications/initialized"}, None, purpose, deadline)
        res, _h = _rpc(url, headers, {
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": tool, "arguments": args}}, 2, purpose, deadline)

        result = (res or {}).get("result") or {}
        parts = [c.get("text", "") for c in (result.get("content") or [])
                 if isinstance(c, dict) and c.get("type") == "text"]
        status = "error" if result.get("isError") else "ok"
        return f"MCP {target}: {status}\n{chr(10).join(parts)}"[:MAX_RESULT_CHARS]
    except CallBudgetExhausted as e:
        logger.error("MCP call %s: the call time budget (%ss) was used up (%s)", target, CALL_BUDGET, e.numbers)
        return f"MCP {target}: failed (call time budget used up)"
    except http_client.Refused as e:
        logger.error("MCP call %s refused by the HTTP client (%s)", target, e.code)
        if e.code in _URL_REFUSALS:
            return f"MCP {target}: refused (server URL not allowed)"
        return f"MCP {target}: refused (request not allowed)"
    except Exception as e:
        logger.error("MCP call %s failed: %s", target, e)
        return f"MCP {target}: failed; see server logs."
