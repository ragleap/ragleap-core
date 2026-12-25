"""
Boardy, after #1875: BROWSER_ALLOWED_DOMAINS, MCP_SERVERS, WEBHOOK_TARGETS and HTTP_PRIVATE_ALLOW are global lists. With tenants in use the app
refuses to start while any is populated (the real guard), and at call time the tools refuse for a RESOLVED non-default tenant whether or
not MULTI_TENANT_ENABLED is set. No network; the tenants table check uses the test database.
"""
import ast
import asyncio
import logging
import os
import threading
from unittest.mock import patch

import pytest

from core import action_senders as senders
from core import egress_scope as es
from core import http_client as hc
from core import mcp_client, page_fetch as pf, tenant

SETTINGS = list(es.GLOBAL_SETTINGS)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for name in SETTINGS + ["MULTI_TENANT_ENABLED", "HTTP_PRIVATE_POLICY"]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(hc, "_store_increment", lambda *a, **k: None)
    monkeypatch.setattr(hc.audit, "emit", lambda event, content=None, **f: None)
    hc._reset_warnings()


# ---- the startup condition ----

@pytest.mark.parametrize("name", SETTINGS)
def test_a_populated_global_setting_with_tenants_enabled_stops_the_app_and_names_the_setting_and_why(monkeypatch, caplog, name):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv(name, "something")
    with caplog.at_level(logging.CRITICAL, logger=es.logger.name), pytest.raises(es.EgressScopeError) as e:
        es.check_startup()
    text = str(e.value)
    assert name in text and "MULTI_TENANT_ENABLED is on" in text and es.GLOBAL_SETTINGS[name] in text
    assert "Per-tenant lists do not exist yet" in text and "one deployment per tenant" in text
    assert name in caplog.text                                  # also written to the log before the app stops


def test_every_populated_setting_is_named(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "yes")
    for n in SETTINGS:
        monkeypatch.setenv(n, "x")
    with pytest.raises(es.EgressScopeError) as e:
        es.check_startup()
    assert all(n in str(e.value) for n in SETTINGS)


@pytest.mark.parametrize("value", ["", "   ", "\t"])
def test_a_blank_value_is_not_populated(monkeypatch, value):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    for n in SETTINGS:
        monkeypatch.setenv(n, value)
    assert es.populated() == []
    es.check_startup()


def test_tenants_enabled_and_nothing_populated_starts(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    es.check_startup()


def test_a_single_tenant_deployment_is_not_affected(monkeypatch):
    for n in SETTINGS:
        monkeypatch.setenv(n, "x")
    with patch.object(es, "other_tenants_exist", return_value=False):
        es.check_startup()


def test_a_second_tenant_in_the_database_counts_even_with_the_flag_unset(monkeypatch):
    """A partly migrated deploy: the flag is unset but the database already has another tenant."""
    monkeypatch.setenv("MCP_SERVERS", "demo=https://x.example.com/")
    with patch.object(es, "other_tenants_exist", return_value=True), pytest.raises(es.EgressScopeError) as e:
        es.check_startup()
    assert "MCP_SERVERS" in str(e.value) and "a tenant other than the default one exists in the database" in str(e.value)


def test_a_tenants_table_that_cannot_be_read_does_not_stop_the_app_but_says_so(monkeypatch, caplog):
    monkeypatch.setenv("WEBHOOK_TARGETS", "n=https://x.example.com/")
    with patch.object(es, "other_tenants_exist", return_value=None), caplog.at_level(logging.WARNING, logger=es.logger.name):
        es.check_startup()
    assert "WEBHOOK_TARGETS" in caplog.text and "could not read the tenants table".lower() in caplog.text.lower()


def test_the_tenants_table_check_reads_the_real_table():
    import psycopg2
    dsn = os.environ["DATABASE_URL"]
    assert es.other_tenants_exist() is False
    conn = psycopg2.connect(dsn)
    try:
        with conn, conn.cursor() as cur:
            cur.execute("INSERT INTO tenants (id, name) VALUES ('egress-test', 'x') ON CONFLICT (id) DO NOTHING")
        assert es.other_tenants_exist() is True
    finally:
        with conn, conn.cursor() as cur:
            cur.execute("DELETE FROM tenants WHERE id = 'egress-test'")
        conn.close()
    assert es.other_tenants_exist() is False


def test_the_app_start_runs_the_check_before_anything_else_starts(monkeypatch):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(root, "core", "api.py"), encoding="utf-8").read()
    assert src.count("_egress_scope.check_startup()") == 1
    assert src.index("_egress_scope.check_startup()") < src.index("scheduler = AsyncIOScheduler()")
    # and it really stops the app
    from core import api
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("BROWSER_ALLOWED_DOMAINS", "docs.example.com")

    async def start():
        async with api.lifespan(api.app):
            pass
    with pytest.raises(es.EgressScopeError):
        asyncio.run(start())


# ---- the call-time check: the RESOLVED tenant, not the flag ----

def _boom(*a, **k):
    raise AssertionError("a request was made")


def test_the_page_fetch_refuses_a_resolved_non_default_tenant_without_any_request(monkeypatch):
    monkeypatch.setenv("BROWSER_FETCH_ENABLED", "true")
    monkeypatch.setenv("BROWSER_ALLOWED_DOMAINS", "docs.example.com")
    monkeypatch.setattr(pf.http_client, "request", _boom)
    with tenant.use_tenant("acme"):
        assert pf.fetch_page("https://docs.example.com/x") == "Page fetch: refused (not available for this tenant yet)"


def test_the_mcp_call_refuses_a_resolved_non_default_tenant_without_any_request(monkeypatch):
    monkeypatch.setenv("MCP_SERVERS", "demo=https://mcp.example.com/mcp")
    monkeypatch.setenv("MCP_ALLOWED_TOOLS", "demo.lookup")
    monkeypatch.setattr(mcp_client.http_client, "request", _boom)
    with tenant.use_tenant("acme"):
        assert mcp_client.call_tool("demo.lookup", "{}") == "MCP demo.lookup: refused (not available for this tenant yet)"


def test_the_webhook_send_refuses_a_resolved_non_default_tenant_without_any_request(monkeypatch):
    monkeypatch.setenv("WEBHOOK_TARGETS", "n8n=https://hooks.example.com/abc")
    from types import SimpleNamespace
    calls = []      # counted, not raised: send_webhook swallows exceptions, so an exception would hide a missing refusal
    monkeypatch.setattr(senders.http_client, "request", lambda *a, **k: (calls.append(1), SimpleNamespace(status=200))[1])
    with tenant.use_tenant("acme"):
        assert senders.send_webhook("n8n", "hi") is False
    assert calls == []


def test_the_flag_being_unset_does_not_let_a_resolved_non_default_tenant_through(monkeypatch):
    assert not tenant.enabled()
    assert not es.not_default_tenant()
    with tenant.use_tenant("acme"):
        assert not tenant.enabled() and es.not_default_tenant()


def test_the_default_tenant_is_unchanged(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setenv("WEBHOOK_TARGETS", "n8n=https://hooks.example.com/abc")
    monkeypatch.setattr(senders.http_client, "request", lambda *a, **k: SimpleNamespace(status=200))
    assert senders.send_webhook("n8n", "hi") is True
    with tenant.use_tenant("default"):
        assert senders.send_webhook("n8n", "hi") is True


def test_the_known_limit_an_unbound_thread_resolves_as_the_default_tenant():
    """The call-time check is as good as the binding: a thread that did not copy the context resolves as 'default' (core/tenant.py). This
    is why the startup condition does not look at the resolved tenant."""
    seen = []
    with tenant.use_tenant("acme"):
        t = threading.Thread(target=lambda: seen.append(es.not_default_tenant()))
        t.start()
        t.join()
    assert seen == [False]


# ---- the client: a resolved non-default tenant gets neither the warn policy nor the global allow list ----

def _addr(ip):
    return [(2, 1, 6, "", (ip, 443))]


def test_a_private_address_is_refused_for_a_non_default_tenant_even_in_warn_mode_and_even_when_listed(monkeypatch):
    with patch.object(hc.socket, "getaddrinfo", return_value=_addr("10.0.0.5")):
        hc.check_url("https://crm.internal/x", purpose="rest_api:fetch", trust="owner")             # default tenant: warn lets it through
        monkeypatch.setenv("HTTP_PRIVATE_ALLOW", "10.0.0.5")
        assert hc.check_url("https://crm.internal/x", purpose="rest_api:fetch", trust="owner").klass == "private"
        with tenant.use_tenant("acme"):
            with pytest.raises(hc.Refused) as e:
                hc.check_url("https://crm.internal/x", purpose="rest_api:fetch", trust="owner")
            assert e.value.code == "private_refused"


def test_a_public_address_is_unchanged_for_a_non_default_tenant():
    with patch.object(hc.socket, "getaddrinfo", return_value=_addr("93.184.216.34")):
        with tenant.use_tenant("acme"):
            assert hc.check_url("https://example.com/x", purpose="t", trust="owner").klass == "public"


# ---- nobody else reads the global lists ----

def test_only_the_known_modules_read_the_four_global_settings():
    expected = {"BROWSER_ALLOWED_DOMAINS": {"core/egress_scope.py", "core/page_fetch.py"},
                "HTTP_PRIVATE_ALLOW": {"core/egress_scope.py", "core/http_client.py"},
                # approval_context only hashes the value into an approval (deliberate, gate step 3); it sends nothing
                "MCP_SERVERS": {"core/approval_context.py", "core/egress_scope.py", "core/mcp_client.py", "core/setup_status.py"},
                "WEBHOOK_TARGETS": {"core/action_senders.py", "core/egress_scope.py"}}
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    found = {}
    for base in ("core", "channels", "scripts", "packages"):
        for d, _dirs, files in os.walk(os.path.join(root, base)):
            if "/tests" in d or "node_modules" in d:
                continue
            for f in files:
                if f.endswith(".py"):
                    path = os.path.join(d, f)
                    try:
                        tree = ast.parse(open(path, encoding="utf-8").read())
                    except (SyntaxError, UnicodeDecodeError):
                        continue
                    for n in ast.walk(tree):
                        if isinstance(n, ast.Constant) and n.value in expected:
                            found.setdefault(n.value, set()).add(os.path.relpath(path, root))
    assert found == expected, "a new reader of a global outbound list must be added here AND be covered by core/egress_scope.py: %s" % found


@pytest.mark.parametrize("name", ["send_slack", "send_email", "send_crm_update", "send_calendar_event"])
def test_a_sender_with_a_global_account_refuses_a_resolved_non_default_tenant(monkeypatch, caplog, name):
    from core import action_senders
    monkeypatch.setattr(es, "not_default_tenant", lambda: True)
    assert getattr(action_senders, name)("t", "c") is False
    # the refusal is the ONLY thing logged: the sender did not go on to its settings
    assert [r.getMessage().endswith(es.NOT_FOR_THIS_TENANT) for r in caplog.records] == [True]


def test_the_sender_accounts_are_on_the_guarded_list():
    assert {"SLACK_WEBHOOK_URL", "SMTP_HOST", "HUBSPOT_ACCESS_TOKEN",
            "GOOGLE_CALENDAR_REFRESH_TOKEN"} <= set(es.GLOBAL_SETTINGS)
