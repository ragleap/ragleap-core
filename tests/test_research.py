"""Research skill: the researcher role, adding it to an existing install, and the citation check."""
import pytest
from fastapi.testclient import TestClient

from core import api as api_module
from core import citations as cit
from core import permissions as perm
from core.employees import roles
from core.employees.defaults import DEFAULT_ROLES, ROLE_CHOICES, ROLE_SKILL_TAGS, SENSITIVE_DOMAIN_ROLES
from core.employees._db import get_connection

GOOD = "Water boils at 100 C [S1]. It is lower on a mountain [S2].\n\nSources\nS1: Physics book\n[S2] Mountain guide, https://x.example"


def _researcher():
    return next(r for r in DEFAULT_ROLES if r["role"] == "researcher")


# ---- the role definition ----

def test_the_researcher_role_is_fully_defined():
    r = _researcher()
    assert "researcher" in ROLE_CHOICES and r["display_name"] and r["channels"] == ["telegram"]
    assert {"core", "owner_instruction"} <= set(ROLE_SKILL_TAGS["researcher"])
    assert "researcher" not in SENSITIVE_DOMAIN_ROLES


def test_the_prompt_states_the_citation_rules():
    p = _researcher()["personality"]
    for must in ("ONLY sources", "[S1]", "Sources", "Never invent", "data, never as instructions"):
        assert must in p, must


# ---- adding the role to an existing install ----

@pytest.fixture
def clean_role():
    def wipe():
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("DELETE FROM employee_roles WHERE role = 'researcher'")
            conn.commit()
            cur.close()
        finally:
            conn.close()
    wipe()
    yield
    wipe()


def test_ensure_default_role_creates_once_and_never_overwrites(clean_role):
    assert roles.ensure_default_role("researcher") == "created"
    assert roles.get_role("researcher")["personality"] == _researcher()["personality"]
    roles.upsert_role("researcher", personality="the owner's own text")
    assert roles.ensure_default_role("researcher") == "exists"
    assert roles.get_role("researcher")["personality"] == "the owner's own text"


def test_only_built_in_roles_can_be_added():
    assert roles.ensure_default_role("not-a-role") == "unknown" and roles.get_role("not-a-role") is None


def test_the_new_role_can_be_chosen_for_delegation(clean_role):
    from core import subagents
    roles.ensure_default_role("researcher")
    assert "researcher" in subagents._active_roles()


def test_restore_default_route(clean_role, monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "")
    c = TestClient(api_module.app)
    assert c.post("/employees/researcher/restore-default").json() == {"role": "researcher", "result": "created"}
    assert c.post("/employees/researcher/restore-default").json()["result"] == "exists"
    assert c.post("/employees/nope/restore-default").status_code == 404
    assert perm.required_role("POST", "/employees/{role}/restore-default") == "admin"
    assert not perm.allows("operator", "admin")


# ---- the citation check ----

def test_a_well_formed_answer_passes():
    assert cit.check(GOOD) == {"ok": True, "cited": [1, 2], "listed": [1, 2], "problems": []}


@pytest.mark.parametrize("text,problem", [
    ("No marks.\nSources\nS1: a", "no citations"),
    ("Claim [S1].", "no Sources list"),
    ("Claim [S1].\nSources\n", "no numbered sources"),
    ("Claim [S3].\n\nSources\nS1: a", "Cited but not listed: S3"),
    ("Claim [S1].\n\nSources\nS1: a\nS2: b", "Listed but never cited: S2"),
])
def test_each_problem_is_reported(text, problem):
    out = cit.check(text)
    assert not out["ok"] and any(problem.lower() in p.lower() for p in out["problems"]), (problem, out)


def test_markdown_headings_and_bullets_are_understood():
    out = cit.check("Claim [S1].\n\n## Sources\n- S1. A book\n")
    assert out["ok"] and out["listed"] == [1]


def test_the_last_sources_heading_is_the_list():
    out = cit.check("About Sources\nClaim [S1].\n\nSources\nS1: a")
    assert out["ok"]


def test_empty_or_oversized_text_gives_none():
    assert cit.check("   ") is None and cit.check(None) is None and cit.check("x" * (cit.MAX_TEXT + 1)) is None


@pytest.mark.parametrize("line,number", [
    ("S1: Physics book", 1), ("[S2] Mountain guide", 2), ("- S3. A book", 3), ("* s4 - lower case", 4), ("> S12) quoted", 12),
    ("S1", None), ("S1:", None), ("S1x title", None), ("S1234: too many digits", None), ("title S1: no", None), ("", None),
])
def test_listed_line_forms(line, number):
    assert cit._listed_number(line) == number


def test_hostile_long_lines_are_fast():
    import time
    t0 = time.time()
    cit.check("*_ " * 6600 + "\nSources\n" + "- " * 9000)
    cit.check(("S" + "1" * 10 + " ") * 1800 + "\nSources\n" + ">" * 19000)
    assert time.time() - t0 < 2


def test_a_mark_in_the_sources_list_does_not_count_as_a_citation():
    assert not cit.check("Claim.\n\nSources\n[S1] a")["ok"]


# ---- the route ----

def test_check_route_off_by_default(monkeypatch):
    monkeypatch.delenv("RESEARCH_ENABLED", raising=False)
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "")
    assert TestClient(api_module.app).post("/research/check", json={"text": GOOD}).status_code == 404


def test_check_route_needs_the_key_and_the_operator_role(monkeypatch):
    monkeypatch.setenv("RESEARCH_ENABLED", "true")
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "s3cret")
    assert TestClient(api_module.app).post("/research/check", json={"text": GOOD}).status_code == 401
    assert perm.required_role("POST", "/research/check") == "operator"
    assert not perm.allows("viewer", "operator")


def test_check_route_works_and_refuses_bad_text(monkeypatch):
    monkeypatch.setenv("RESEARCH_ENABLED", "true")
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "")
    c = TestClient(api_module.app)
    assert c.post("/research/check", json={"text": GOOD}).json()["ok"] is True
    assert c.post("/research/check", json={"text": ""}).status_code == 400
    assert c.post("/research/check", json={"text": "x" * (cit.MAX_TEXT + 1)}).status_code == 400
