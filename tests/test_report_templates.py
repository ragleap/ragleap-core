"""Report templates: fields, caps, validity of every outline, a real file from every template, routes, permissions."""
import pytest
from fastapi.testclient import TestClient

from core import api as api_module
from core import office_files as of
from core import permissions as perm
from core import report_templates as rt

FULL = {
    "sales-report": {"title": "Sales", "summary": ["Net sales: 12.00 USD"], "periods": ["2026-01 | 12.00"], "notes": ["Latest period may be incomplete."]},
    "meeting-notes": {"title": "Kickoff", "date": "1 Dec", "attendees": "Ann\nBob", "decisions": ["Go"], "actions": "Ann: plan"},
    "weekly-status": {"week": "1 to 5 Dec", "done": "A\nB", "next": "C", "risks": ""},
    "project-summary": {"project": "Apollo", "goal": "Ship", "status": "On track", "next_steps": "One\nTwo"},
    "table-starter": {"sheet": "Leads", "columns": "Name, Email , Phone"},
}


@pytest.fixture(autouse=True)
def _on(monkeypatch, tmp_path):
    monkeypatch.setenv("REPORT_TEMPLATES_ENABLED", "true")
    monkeypatch.setenv("OFFICE_FILES_ENABLED", "true")
    monkeypatch.setenv("OFFICE_FILES_DIR", str(tmp_path / "out"))


def test_there_is_a_full_example_for_every_template():
    assert set(FULL) == set(rt.TEMPLATES)


@pytest.mark.parametrize("tid", sorted(FULL))
def test_every_template_gives_an_outline_the_file_tool_accepts(tid):
    out = rt.render(tid, FULL[tid])
    assert out["ok"] and out["kind"] == rt.TEMPLATES[tid]["kind"] == out["spec"]["kind"]
    assert len(out["content"]) <= of.MAX_SPEC_CHARS
    assert of.parse_spec(out["content"])["kind"] == out["kind"]


@pytest.mark.parametrize("tid", sorted(FULL))
def test_every_template_builds_a_real_file(tid):
    result = of.create_office_file(rt.render(tid, FULL[tid])["content"])
    assert result.startswith("Office file created"), result


def test_empty_sections_are_left_out():
    spec = rt.render("meeting-notes", {"title": "T"})["spec"]
    assert [b.get("text") for b in spec["blocks"] if b["type"] == "heading"] == []
    spec = rt.render("meeting-notes", {"title": "T", "decisions": "Yes"})["spec"]
    assert [b["text"] for b in spec["blocks"] if b["type"] == "heading"] == ["Decisions"]


def test_lines_become_bullets_and_blank_lines_are_dropped():
    spec = rt.render("weekly-status", {"week": "w", "done": "A\n\n  \nB"})["spec"]
    assert [b for b in spec["blocks"] if b["type"] == "bullets"][0]["items"] == ["A", "B"]


def test_columns_are_split_and_trimmed():
    assert rt.render("table-starter", {"columns": "a, b ,,c"})["spec"]["sheets"][0]["rows"] == [["a", "b", "c"]]
    assert rt.render("table-starter", {"columns": "a"})["spec"]["sheets"][0]["name"] == "Sheet1"


@pytest.mark.parametrize("tid,values,why", [
    ("weekly-status", {}, "required missing"),
    ("meeting-notes", {"title": "  "}, "required blank"),
    ("meeting-notes", {"title": "x", "evil": "y"}, "unknown field"),
    ("meeting-notes", {"title": "x" * (rt.MAX_TEXT + 1)}, "text too long"),
    ("meeting-notes", {"title": "x", "attendees": ["a"] * (rt.MAX_LINES + 1)}, "too many lines"),
    ("meeting-notes", {"title": "x", "attendees": ["a" * (rt.MAX_LINE + 1)]}, "line too long"),
    ("meeting-notes", {"title": 5}, "wrong type"),
    ("meeting-notes", {"title": "x", "attendees": [1]}, "wrong line type"),
    ("meeting-notes", {"title": "x", "attendees": ["y" * 200] * 12, "decisions": ["y" * 200] * 12, "actions": ["y" * 200] * 12}, "too long overall"),
])
def test_bad_values_are_refused_with_a_fixed_text(tid, values, why):
    out = rt.render(tid, values)
    assert not out["ok"] and out["status"] == 400 and out["message"], why


def test_values_must_be_an_object_and_the_template_must_exist():
    assert rt.render("meeting-notes", "x")["status"] == 400 and rt.render("meeting-notes", None)["status"] == 400
    for tid in ("nope", None, 5, ""):
        assert rt.render(tid, {})["status"] == 404


def test_control_characters_are_removed():
    assert rt.render("meeting-notes", {"title": "a\x00b"})["spec"]["title"] == "ab"


def test_a_formula_like_value_is_left_as_text_and_the_file_tool_escapes_it():
    out = rt.render("table-starter", {"columns": "=1+1, b"})
    assert out["spec"]["sheets"][0]["rows"] == [["=1+1", "b"]]
    name = of.create_office_file(out["content"]).split("created: ")[1].split(" ")[0]
    import openpyxl
    assert openpyxl.load_workbook(of.resolve(name)).active["A1"].data_type != "f"


def test_listing_has_no_code_and_describes_the_fields():
    for t in rt.listing():
        assert set(t) == {"id", "title", "kind", "fields"}
        assert all(set(f) == {"name", "label", "kind", "required"} for f in t["fields"])


def test_render_builds_no_file_by_itself(tmp_path):
    rt.render("meeting-notes", {"title": "T"})
    assert not (tmp_path / "out").exists()


# ---- routes and permissions ----

def test_rules():
    assert perm.required_role("GET", "/report-templates") == "viewer"
    assert perm.required_role("POST", "/report-templates/{template_id}/render") == "operator"
    assert not perm.allows("viewer", perm.required_role("POST", "/report-templates/{template_id}/render"))


def test_routes_are_off_by_default(monkeypatch):
    monkeypatch.delenv("REPORT_TEMPLATES_ENABLED")
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "")
    c = TestClient(api_module.app)
    assert c.get("/report-templates").status_code == 404
    assert c.post("/report-templates/meeting-notes/render", json={"values": {"title": "T"}}).status_code == 404


def test_routes_need_the_api_key_when_one_is_set(monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "s3cret")
    c = TestClient(api_module.app)
    assert c.get("/report-templates").status_code == 401
    assert c.post("/report-templates/meeting-notes/render", json={"values": {"title": "T"}}).status_code == 401


def test_list_and_render_through_the_routes(monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "")
    c = TestClient(api_module.app)
    ids = [t["id"] for t in c.get("/report-templates").json()["templates"]]
    assert ids == list(rt.TEMPLATES)
    r = c.post("/report-templates/meeting-notes/render", json={"values": {"title": "T", "decisions": "Go"}})
    assert r.status_code == 200 and r.json()["kind"] == "docx" and of.parse_spec(r.json()["content"])
    assert c.post("/report-templates/nope/render", json={"values": {}}).status_code == 404
    bad = c.post("/report-templates/meeting-notes/render", json={"values": {}})
    assert bad.status_code == 400 and "required" in bad.json()["detail"]
