"""The Review panel card on the Employees tab of the AI Office page. The page is static; these tests read its source."""
import pathlib
import re

from core import panel, permissions

JS = (pathlib.Path(__file__).resolve().parent.parent / "core" / "office_static" / "app.js").read_text()
BLOCK = JS[JS.index("// ---- Review panel"):JS.index("const renderOrg")]


def test_the_page_lists_exactly_the_roles_the_server_installs():
    listed = re.search(r"const PANEL_ROLES = \[(.*?)\];", BLOCK).group(1)
    assert re.findall(r'"(\w+)"', listed) == list(panel.PANEL_ROLES)


def test_only_one_route_is_used_and_an_admin_is_needed_as_on_the_server():
    assert re.findall(r'api\("(\w+)", "([^"]+)"', BLOCK) == [("POST", "/review-panel/install")]
    assert permissions.required_role("POST", "/review-panel/install") == "admin"
    assert "RANK[me.role] >= RANK.admin" in BLOCK


def test_the_install_needs_a_second_click_and_only_shows_when_a_role_is_missing():
    assert 'confirmButton("Install the missing roles"' in BLOCK
    assert "missing.length" in BLOCK and "have.has(r)" in BLOCK
    assert "Never changes a role that exists." in BLOCK and "!missing.length ?" in BLOCK and "All four roles are installed." in BLOCK


def test_the_card_says_when_it_works_and_is_wired_into_the_employees_page():
    assert "SUBAGENTS_ENABLED" in BLOCK and "approval gate" in BLOCK
    org = JS[JS.index("const renderOrg"):JS.index("const TASK_COLS")]
    assert "panelCard(org)" in org


def test_text_only_and_nothing_unsafe():
    for token in ("innerHTML", "insertAdjacentHTML", "localStorage", "sessionStorage", "http://", "https://", "url(", "style=", "ev" + "al(", "document." + "write"):
        assert token not in BLOCK, token
    for line in BLOCK.splitlines():
        if "replaceChildren(" in line:
            assert ", null)" not in line.split("replaceChildren(", 1)[1], line
