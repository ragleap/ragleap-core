"""The Tenants tab of the AI Office page (operator only: create, suspend, first owner, export, erase) and the /me fields that decide
whether the page shows it. The page is static; these tests read its source (a jsdom run of the page was made by the author)."""
import pathlib
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from core import api as api_module
from core import document_store, permissions, tenant, users

JS = (pathlib.Path(__file__).resolve().parent.parent / "core" / "office_static" / "app.js").read_text()
BLOCK = JS[JS.index("// ---- Tenants (operator)"):JS.index("const refresh = async")]
SHARED = "shared-key-" + uuid.uuid4().hex


def _roles():
    return dict(re.findall(r"(\w+): \"(\w+)\"", re.search(r"const TAB_ROLE = \{(.*?)\};", JS, re.S).group(1)))


def test_the_tab_exists_and_needs_the_owner_role_like_the_server():
    assert '["tenants", "Tenants"]' in re.search(r"const TABS = \[(.*?)\];", JS, re.S).group(1)
    assert _roles()["tenants"] == permissions.required_role("GET", "/tenants") == "owner"


def test_only_the_operator_of_a_multi_tenant_server_sees_it():
    assert 'id !== "tenants" || (me.multi_tenant === true && me.tenant === "default")' in JS
    assert 'id !== "audit" && id !== "users" && id !== "tenants"' in JS               # an older server without /me: no tab


def test_the_tab_is_wired_into_the_refresh():
    assert 'tab === "tenants"' in JS and "refreshTenants()" in JS


def test_every_call_of_the_tab_is_a_real_owner_only_route():
    calls = re.findall(r'api\("(GET|POST|PUT)", ("[^"]*"(?: \+ [\w.]+ \+ "[^"]*")?)', BLOCK)
    found = set()
    for method, path in calls:
        parts = re.findall(r'"([^"]*)"|\+ ([\w.]+)', path)
        template = "".join(a if a else "{tenant_id}" for a, b in parts)
        found.add((method, template))
    assert found == {("GET", "/tenants"), ("POST", "/tenants"), ("GET", "/tenant/rls"), ("POST", "/tenants/{tenant_id}/owner"),
                     ("GET", "/tenants/{tenant_id}/export"), ("POST", "/tenants/{tenant_id}/suspend"),
                     ("POST", "/tenants/{tenant_id}/resume"), ("POST", "/tenants/{tenant_id}/erase"),
                     ("GET", "/tenants/{tenant_id}/caps"), ("PUT", "/tenants/{tenant_id}/caps"),
                     ("GET", "/tenants/{tenant_id}/flags"), ("PUT", "/tenants/{tenant_id}/flags")}, found
    routes = {(m, r.path) for r in api_module.app.routes if hasattr(r, "methods") for m in r.methods}
    for method, template in found:
        assert (method, template) in routes, (method, template)
        assert permissions.required_role(method, template) == "owner", (method, template)


def test_destructive_actions_need_a_second_click_and_erase_needs_a_suspended_tenant_and_the_typed_phrase():
    assert 'confirmButton("Suspend", "ghost"' in BLOCK and 'confirmButton("Erase for good", "ghost"' in BLOCK
    assert 't.status === "suspended" ? h("div", { class: "row" }, confirmText' in BLOCK
    assert '{ confirm: confirmText.value.trim() }' in BLOCK and '"Type: erase " + t.id' in BLOCK
    assert 'isDefault' in BLOCK and "cannot be suspended or erased here" in BLOCK                 # the default tenant has no buttons


def test_the_owner_key_is_shown_once_and_kept_nowhere():
    assert "shown only once and cannot be shown again" in BLOCK
    assert "tenantResult = null; renderTenantResult();" in BLOCK
    assert "localStorage" not in BLOCK and "sessionStorage" not in BLOCK


def test_names_and_texts_go_in_as_text():
    for bad in ("innerHTML", "url(", "style=", "outerHTML", "insertAdjacentHTML", "document.write", "ev" + "al("):
        assert bad not in BLOCK, bad
    assert "http://" not in BLOCK and "https://" not in BLOCK


# ---- /me ----

@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", SHARED)
    monkeypatch.setattr(api_module, "SHARED_KEY_DISABLED", False, raising=False)
    users._clear_cache()
    yield TestClient(api_module.app)
    users._clear_cache()
    conn = document_store._connect()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM user_keys WHERE user_id IN (SELECT id FROM users WHERE name LIKE 'pytest-ttab-%')")
        cur.execute("DELETE FROM users WHERE name LIKE 'pytest-ttab-%'")
        conn.commit()
    finally:
        conn.close()


def test_me_is_unchanged_when_the_flag_is_off(client):
    assert set(client.get("/me", headers={"x-api-key": SHARED}).json()) == {"kind", "name", "role", "user_id"}


def test_me_says_who_the_operator_and_a_tenant_owner_are(client, monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    op = client.get("/me", headers={"x-api-key": SHARED}).json()
    assert op["multi_tenant"] is True and op["tenant"] == "default" and op["role"] == "owner"
    with tenant.use_tenant("ttab-acme"):
        u = users.create_user("pytest-ttab-ada", "owner")
        key = users.create_key(u["id"])["key"]
    mine = client.get("/me", headers={"x-api-key": key}).json()
    assert mine["multi_tenant"] is True and mine["tenant"] == "ttab-acme" and mine["name"] == "pytest-ttab-ada"
