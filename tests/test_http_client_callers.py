"""
Caller inventory (Boardy, after #1787): every file that sends through the shared HTTP client declares, in its call, the trust level and
whether it enforces. This table is that declaration. The default-off warn behaviour can therefore only ever apply to a caller that is
listed here on purpose, and a new call site cannot inherit it by saying nothing: a call without an explicit trust= and purpose= keyword,
or a file that is not in the table, fails this test. Adding a caller means adding its row, with its reason, in its own PR.
"""
import ast
import os

# file -> (number of request/check_url calls, trust values: a literal or "<variable>", enforce: True or None (warn by choice), why)
CALLERS = {
    "channels/whatsapp/documents.py": (2, {"user_influenced", "untrusted"}, True,
                                       "Meta signed owner document: fixed Graph host with inbound media ID, then a media URL returned by Graph and checked against the exact HTTPS host allowlist; strict capped reads, redirects off"),
    "core/action_senders.py": (5, {"owner"}, True, "webhook, slack, the HubSpot CRM update and the two Google calendar calls (token exchange, events.insert): public-only before, so enforce keeps them no looser"),
    "core/court_sender.py": (1, {"owner"}, "<variable>", "court model calls: the address is in a file only the operator writes; public-only unless it is localhost or a written-out private address"),
    "core/smtp_transport.py": (1, {"owner"}, None, "check of SMTP_HOST before the mail connection (no request is sent through the client); warn default of the LAN policy because internal mail relays are common"),
    "core/page_fetch.py": (1, {"untrusted"}, True, "page fetch: the URL is named by the model, so untrusted; the hostname allow list runs before every hop"),
    "core/mcp_client.py": (1, {"owner"}, True, "MCP client: the server URL is owner-configured (MCP_SERVERS); public-only before, so enforce keeps it no looser"),
    "core/http_adapter.py": (1, {"owner"}, True, "requests adapter for vendor SDK sessions (mounted by the Salesforce, Google Sheets and HubSpot connectors; trust and enforce are written literally in its one call)"),
    "core/integrations/woocommerce_connector.py": (1, {"owner"}, None, "WooCommerce store: the store URL is written by the operator; warn default of the LAN policy like the REST connector (many shops run on a private network); https only because the Basic credentials must not travel in plain text"),
    "core/workflows.py": (1, {"owner"}, None, "n8n webhook of an operator-written URL, fired after a channel reply; follows the warn default of the LAN policy on purpose (n8n often runs on the same network), so it is the second caller that relies on it"),
    "core/integrations/rest_api.py": (2, {"owner", "<variable>"}, None,
                                     "REST connector: warn by choice for the owner-configured endpoint (private APIs are common for Indian SMBs); "
                                     "the variable is computed from where a user value lands (owner / user_influenced / untrusted)"),
}
CLIENT_NAMES = {"http_client", "core_http_client", "hc"}


def _calls():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    found = {}
    for base in ("core", "channels", "scripts", "packages"):
        for d, _dirs, files in os.walk(os.path.join(root, base)):
            if "/tests" in d or "node_modules" in d:
                continue
            for f in files:
                if not f.endswith(".py"):
                    continue
                path = os.path.join(d, f)
                rel = os.path.relpath(path, root)
                if rel == "core/http_client.py":
                    continue
                try:
                    tree = ast.parse(open(path, encoding="utf-8").read())
                except (SyntaxError, UnicodeDecodeError):
                    continue
                for node in ast.walk(tree):
                    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("request", "check_url")
                            and isinstance(node.func.value, ast.Name) and node.func.value.id in CLIENT_NAMES):
                        found.setdefault(rel, []).append(node)
    return found


def test_every_caller_is_listed_and_declares_trust_purpose_and_enforce_in_the_call():
    found = _calls()
    assert sorted(found) == sorted(CALLERS), "a file sends through the client without being in the inventory: %s" % sorted(found)
    for rel, nodes in found.items():
        count, trusts, enforce, _why = CALLERS[rel]
        assert len(nodes) == count, (rel, len(nodes))
        seen_trust, seen_enforce = set(), set()
        for n in nodes:
            kws = {k.arg: k.value for k in n.keywords}
            assert "trust" in kws and "purpose" in kws, "%s:%d does not say its trust level and purpose" % (rel, n.lineno)
            t = kws["trust"]
            seen_trust.add(t.value if isinstance(t, ast.Constant) else "<variable>")
            e = kws.get("enforce")
            seen_enforce.add(e.value if isinstance(e, ast.Constant) else (None if e is None else "<variable>"))
        assert seen_trust == trusts, (rel, seen_trust)
        assert seen_enforce == {enforce}, (rel, seen_enforce)


def test_only_the_rest_connector_and_the_n8n_workflow_call_rely_on_the_warn_default():
    """Both URLs are written by the operator and may be on a private network (LAN decision of 2026-12-06: warn first, then HTTP_PRIVATE_ALLOW)."""
    assert sorted(f for f, v in CALLERS.items() if v[2] is None) == ["core/integrations/rest_api.py", "core/integrations/woocommerce_connector.py", "core/smtp_transport.py", "core/workflows.py"]


def test_the_table_and_the_allowed_user_list_agree():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_http_client.py")
    allowed = None
    for node in ast.parse(open(path, encoding="utf-8").read()).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "ALLOWED_USERS" for t in node.targets):
            allowed = ast.literal_eval(node.value)
    assert allowed is not None and sorted(CALLERS) == sorted(x for x in allowed if x not in ("core/api.py", "core/diagnostics.py"))   # these two only read counters


def test_nobody_imports_the_client_functions_under_another_name():
    """Closes the alias gap structurally: the call-site scan above looks for http_client / core_http_client / hc, so any other way of
    reaching request or check_url (from core.http_client import request, import core.http_client as x) is refused here, and the
    caller goes through one of the three names that the scan sees."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bad = []
    for base in ("core", "channels", "scripts", "packages"):
        for d, _dirs, files in os.walk(os.path.join(root, base)):
            if "/tests" in d or "node_modules" in d:
                continue
            for f in files:
                if not f.endswith(".py"):
                    continue
                path = os.path.join(d, f)
                rel = os.path.relpath(path, root)
                if rel == "core/http_client.py":
                    continue
                try:
                    tree = ast.parse(open(path, encoding="utf-8").read())
                except (SyntaxError, UnicodeDecodeError):
                    continue
                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom):
                        if node.module == "core.http_client" and any(a.name in ("request", "check_url", "_send", "_open") for a in node.names):
                            bad.append("%s:%d from core.http_client import ..." % (rel, node.lineno))
                        if node.module == "core":
                            for a in node.names:
                                if a.name == "http_client" and (a.asname or a.name) not in CLIENT_NAMES:
                                    bad.append("%s:%d imported as %s" % (rel, node.lineno, a.asname))
                    elif isinstance(node, ast.Import):
                        for a in node.names:
                            if a.name == "core.http_client" and (a.asname or "") not in CLIENT_NAMES:
                                bad.append("%s:%d import core.http_client as %s" % (rel, node.lineno, a.asname))
    assert not bad, bad


def test_the_client_functions_are_only_ever_called_never_passed_around_or_fetched_by_name():
    """Boardy (after #1790): the scan above is name based, so `f = http_client.request`, `getattr(http_client, "request")` or an
    importlib lookup would walk past it and leave the table quietly incomplete. Inside the repository's own code (core, channels,
    scripts, packages; tests excluded) a reference to request, check_url, _send or _open through one of the three client names must be
    the function of a call, and the module must never be an argument of getattr, setattr, vars or importlib. Limit: a module object
    handed through a variable under another name is not followed."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bad = []
    for base in ("core", "channels", "scripts", "packages"):
        for d, _dirs, files in os.walk(os.path.join(root, base)):
            if "/tests" in d or "node_modules" in d:
                continue
            for f in files:
                if not f.endswith(".py"):
                    continue
                path = os.path.join(d, f)
                rel = os.path.relpath(path, root)
                if rel == "core/http_client.py":
                    continue
                try:
                    tree = ast.parse(open(path, encoding="utf-8").read())
                except (SyntaxError, UnicodeDecodeError):
                    continue
                called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
                for n in ast.walk(tree):
                    if (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in CLIENT_NAMES
                            and n.attr in ("request", "check_url", "_send", "_open") and id(n) not in called):
                        bad.append("%s:%d %s.%s used as a value" % (rel, n.lineno, n.value.id, n.attr))
                    if isinstance(n, ast.Call):
                        fn = getattr(n.func, "id", getattr(n.func, "attr", ""))
                        names = {a.id for a in n.args if isinstance(a, ast.Name)}
                        if fn in ("getattr", "setattr", "vars", "import_module", "__import__") and (names & CLIENT_NAMES):
                            bad.append("%s:%d %s(...) on the client module" % (rel, n.lineno, fn))
                        if fn in ("import_module", "__import__") and any(
                                isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.startswith("core.http_client") for a in n.args):
                            bad.append("%s:%d dynamic import of the client" % (rel, n.lineno))
    assert not bad, bad
