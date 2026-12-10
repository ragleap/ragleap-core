"""The Writing and Sales tabs of the AI Office page (spell check, report templates, ad drafts, sales analysis). The page is static; these
tests read its source."""
import pathlib
import re

from core import permissions

JS = (pathlib.Path(__file__).resolve().parent.parent / "core" / "office_static" / "app.js").read_text()
BLOCK = JS[JS.index("// ---- Writing and Sales tabs"):JS.index("// ---- Skills and Memory tabs")]


def _roles():
    return dict(re.findall(r"(\w+): \"(\w+)\"", re.search(r"const TAB_ROLE = \{(.*?)\};", JS, re.S).group(1)))


def test_both_tabs_exist_and_need_the_role_the_server_needs():
    tabs = re.search(r"const TABS = \[(.*?)\];", JS, re.S).group(1)
    assert '["writing", "Writing"]' in tabs and '["sales", "Sales"]' in tabs
    roles = _roles()
    rank = {"viewer": 0, "operator": 1, "admin": 2, "owner": 3}
    writing = max(rank[permissions.required_role(m, p)] for m, p in (
        ("POST", "/spellcheck"), ("POST", "/spellcheck/apply"), ("POST", "/report-templates/{template_id}/render"), ("POST", "/ad-drafts")))
    assert rank[roles["writing"]] == writing == 1
    assert roles["sales"] == permissions.required_role("POST", "/integrations/{data_source_id}/sales-analysis") == "admin"


def test_the_tabs_are_wired_into_the_refresh():
    assert 'tab === "writing"' in JS and "refreshWriting()" in JS and 'tab === "sales"' in JS and "refreshSales()" in JS


def test_the_page_uses_the_routes_and_each_off_note_names_its_setting():
    for path in ('"/spellcheck"', '"/spellcheck/apply"', '"/report-templates"', '"/render"', '"/ad-drafts"', '"/sales-analysis"', '"/integrations"'):
        assert path in BLOCK, path
    for flag in ("SPELLCHECK_ENABLED", "REPORT_TEMPLATES_ENABLED", "AD_DRAFTS_ENABLED", "SALES_ANALYSIS_ENABLED"):
        assert flag + '"' in BLOCK, flag
    assert 'String(e.message) === "Not enabled."' in BLOCK


def test_spell_check_changes_nothing_until_a_person_accepts_each_change():
    assert "accept: new Set()" in BLOCK                                 # nothing is accepted by default
    assert "accept: Array.from(state.accept)" in BLOCK and "text: state.text" in BLOCK     # the text that was checked, and only accepted ids
    assert "Nothing is stored." in BLOCK


def test_ad_drafts_are_only_shown_and_say_so():
    assert "Nothing was posted, stored or sent." in BLOCK and "no flags" in BLOCK and "x.flags" in BLOCK
    assert BLOCK.count('"/ad-drafts"') == 1 and BLOCK.count('"/ad-drafts/calendar"') == 1


def test_sales_masks_customers_by_default_and_is_read_only():
    assert "mask: true" in BLOCK and "mask_customers: salesState.mask" in BLOCK
    assert '"POST", "/integrations/"' in BLOCK and '"PUT"' not in BLOCK and '"DELETE"' not in BLOCK


def test_entries_go_in_as_text_and_nothing_unsafe_is_used():
    for token in ("innerHTML", "insertAdjacentHTML", "localStorage", "sessionStorage", "http://", "https://", "url(", "style=", "ev" + "al(", "document." + "write"):
        assert token not in BLOCK, token


def test_no_null_or_array_is_passed_to_replace_children():
    for line in BLOCK.splitlines():
        if "replaceChildren(" not in line:
            continue
        arg = line.split("replaceChildren(", 1)[1]
        assert ", null)" not in arg and "[" not in arg.split("h(", 1)[0], line


def test_the_content_calendar_page_matches_the_server_and_posts_nothing():
    from core import ad_drafts
    block = BLOCK[BLOCK.index("const adCalendarSection"):BLOCK.index("let writingWrap")]
    assert re.findall(r'\["(\w+)", "\w+"\]', re.search(r"const AD_DAYS = (\[.*?\]\]);", BLOCK).group(1)) == list(ad_drafts.WEEKDAYS)
    assert [p for p in re.findall(r'\["(\w+)", "[^"]+"\]', re.search(r"const AD_PLATFORMS = (\[.*?\]\]);", BLOCK).group(1))] == [
        "x", "linkedin", "instagram", "facebook", "google_search"] and set(ad_drafts.PLATFORMS) == {"x", "linkedin", "instagram", "facebook", "google_search"}
    for name in ("items:", "start_date:", "weekdays:", "time:"):
        assert name in block
    assert 'offText(e, "AD_DRAFTS_ENABLED")' in block and "Nothing is posted." in block
    assert '"POST", "/ad-drafts/calendar"' in block and '"PUT"' not in block and '"DELETE"' not in block
    assert "adCalendarSection()" in BLOCK[BLOCK.index("const refreshWriting"):]
