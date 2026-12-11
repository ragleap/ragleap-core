"""The 'Caps and switches' panel of the Tenants tab (operator only). The page is static; these tests read its source
(a jsdom run of the page was made by the author)."""
import pathlib
import re

from core import permissions, settings

JS = (pathlib.Path(__file__).resolve().parent.parent / "core" / "office_static" / "app.js").read_text()
BLOCK = JS[JS.index("// Caps and feature switches of one tenant"):JS.index("const buildTenantForm")]


def _names(var):
    return re.findall(r'\["([A-Z_]+)", "[^"]+"\]', re.search(r"const %s = \[(.*?)\];\n" % var, BLOCK, re.S).group(1))


def test_the_page_lists_exactly_the_caps_and_switches_the_server_has():
    assert _names("CAP_FIELDS") == list(settings.BUDGET_SETTINGS)
    assert _names("FLAG_FIELDS") == list(settings.FLAG_SETTINGS)


def test_only_the_four_operator_routes_are_used_and_they_need_the_owner_like_the_page():
    calls = re.findall(r'api\("(\w+)", "/tenants/" \+ tid \+ "/(\w+)"', BLOCK)
    assert sorted(set(calls)) == [("GET", "caps"), ("GET", "flags"), ("PUT", "caps"), ("PUT", "flags")]
    for method in ("GET", "PUT"):
        for name in ("caps", "flags"):
            assert permissions.required_role(method, "/tenants/{tenant_id}/" + name) == "owner"


def test_only_changed_caps_are_sent_and_a_switch_sends_default_on_or_off():
    assert "if (v !== f.was) values[f.name] = v;" in BLOCK and "Nothing changed." in BLOCK
    assert re.findall(r'set\("(true|false|)"\)', BLOCK) == ["", "true", "false"]
    assert '"Use default"' in BLOCK and '"On"' in BLOCK and '"Off"' in BLOCK


def test_every_tenant_card_has_the_button_including_the_operators_own():
    card = JS[JS.index("const tenantCard"):JS.index("const buildTenantForm")]
    assert card.count("policyButton") == 3                       # defined once, used in the default card and in the other cards
    assert 'tenantResult = { kind: "policy", tenant: t.id }' in card
    assert 'r.kind === "policy"' in JS and "buildPolicyPanel(r.tenant, close)" in JS


def test_the_panel_says_who_may_change_these_and_what_blank_means():
    assert "the tenant's own admins cannot" in BLOCK and "A blank cap uses the server's default." in BLOCK


def test_text_only_and_nothing_unsafe():
    for token in ("innerHTML", "insertAdjacentHTML", "localStorage", "sessionStorage", "http://", "https://", "url(", "style=", "ev" + "al(", "document." + "write"):
        assert token not in BLOCK, token
    for line in BLOCK.splitlines():
        if "replaceChildren(" in line:
            assert ", null)" not in line.split("replaceChildren(", 1)[1], line
