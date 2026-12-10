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
    "core/action_senders.py": (1, {"owner"}, True, "webhook: public-only before, so enforce keeps it no looser"),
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


def test_only_the_rest_connector_relies_on_the_warn_default():
    assert sorted(f for f, v in CALLERS.items() if v[2] is None) == ["core/integrations/rest_api.py"]


def test_the_table_and_the_allowed_user_list_agree():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_http_client.py")
    allowed = None
    for node in ast.parse(open(path, encoding="utf-8").read()).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "ALLOWED_USERS" for t in node.targets):
            allowed = ast.literal_eval(node.value)
    assert allowed is not None and sorted(CALLERS) == sorted(x for x in allowed if x != "core/api.py")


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
