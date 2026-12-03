"""The Skills and Memory tabs of the AI Office page (#734, #735). The page is static; these tests read its source."""
import pathlib
import re

from core import permissions

JS = (pathlib.Path(__file__).resolve().parent.parent / "core" / "office_static" / "app.js").read_text()


def _block(name):
    start = JS.index("const " + name + " = ")
    return JS[start:start + 4000]


def test_both_tabs_exist_and_need_admin_like_the_server():
    tabs = re.search(r"const TABS = \[(.*?)\];", JS, re.S).group(1)
    assert '["skills", "Skills"]' in tabs and '["memory", "Memory"]' in tabs
    table = dict(re.findall(r"(\w+): \"(\w+)\"", re.search(r"const TAB_ROLE = \{(.*?)\};", JS, re.S).group(1)))
    assert table["skills"] == "admin" and table["memory"] == "admin"
    assert permissions.required_role("GET", "/memory") == "admin" and permissions.required_role("GET", "/memory/review-due") == "admin"


def test_the_tabs_are_wired_into_the_refresh():
    assert 'tab === "skills" || tab === "memory"' in JS and "refreshMem(tab)" in JS


def test_skills_show_only_the_learned_sources_and_memory_shows_everything():
    assert 'const SKILL_SOURCES = "interaction,auto_learn,owner_approval,owner,import";' in JS
    assert 'kind === "skills" ? "&source="' in JS


def test_the_page_uses_the_memory_routes():
    for path in ('"/memory/review-due?"', '"/memory?"', '"/memory/export"', '"/memory/prune"', '"/versions"', '"/restore"', '"/review"'):
        assert path in JS, path
    assert '"DELETE", path' in JS and '"PATCH", path' in JS


def test_forget_prune_and_export_are_only_offered_to_the_owner_and_need_two_clicks():
    assert 'const memOwner = () => !!me && RANK[me.role] >= RANK.owner;' in JS
    assert 'memOwner() ? memConfirm("Forget"' in JS
    assert 'memOwner() ? h("button", { type: "button", class: "ghost", on: { click: () => memExport(kind) } }, "Export")' in JS
    assert 'const prune = memOwner() && memSel.size ? memConfirm(' in JS
    body = _block("memConfirm")
    assert "Click again to confirm" in body and "armed = true" in body and "await action()" in body
    assert "if (!b.dataset.armed) {" in body and body.index("return;") < body.index("await action()")   # the first click only arms


def test_prune_sends_only_selected_ids_and_nothing_is_selected_for_the_owner():
    assert "memSel.clear()" in JS and "{ ids }" in JS
    assert 'it.review_due && !it.permanent ? h("button"' in JS     # only due, not permanent entries can be selected


def test_a_page_with_the_feature_off_explains_how_to_switch_it_on():
    assert "MEMORY_ADMIN_ENABLED=true" in JS and '"Not enabled."' in JS


def test_entries_go_in_as_text_and_the_page_refresh_waits_while_editing():
    mem = JS[JS.index("// ---- Skills and Memory tabs"):JS.index("// ---- Connectors tab")]
    for token in ("innerHTML", "insertAdjacentHTML", "localStorage", "http://", "https://", "url(", "style="):
        assert token not in mem, token
    assert "armed = true;\n    return h(\"div\", { class: \"card\" }, text" in mem      # the edit panel pauses the refresh
    assert "armed = true;" in _block("memHistory")


def test_no_null_or_array_is_passed_to_replace_children():
    """DOM replaceChildren turns null and arrays into the text "null" or "[object ...]"; the page's own add() skips them."""
    mem = JS[JS.index("// ---- Skills and Memory tabs"):JS.index("// ---- Connectors tab")]
    for line in mem.splitlines():
        if "replaceChildren(" not in line:
            continue
        arg = line.split("replaceChildren(", 1)[1]
        assert ", null" not in arg and ": null)" not in arg.replace("? h(", "?h(") or "? h(" in arg, line
        assert ".map(" not in arg or 'h("div", { class: "list" }' in arg, line
    assert "add(els.bar, [" in mem


def test_import_is_owner_only_goes_to_the_import_route_and_everything_arrives_off():
    mem = JS[JS.index("// ---- Skills and Memory tabs"):JS.index("// ---- Connectors tab")]
    assert 'memOwner() ? memImport(kind) : null' in mem
    assert 'api("POST", "/memory/import", { bundle })' in mem
    assert "The file is not valid JSON." in mem and "f.size > 1000000" in mem
    assert "Every imported entry is switched off" in mem and 'memState[kind].mode = "disabled"' in mem
    assert 'it.source === "import" && it.disabled' in mem
    assert "e.message" not in mem[mem.index("let bundle = null"):mem.index("const r = await api")]      # a parse error text is never shown
