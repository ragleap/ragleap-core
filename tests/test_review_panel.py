"""Review panel: researcher, critic, judge and the chair that runs them. Roles, prompts, limits, install, permissions."""
import pytest
from fastapi.testclient import TestClient

from core import api as api_module
from core import office, panel, permissions as perm, subagents
from core.employees import roles
from core.employees._db import get_connection
from core.employees.defaults import DEFAULT_ROLES, ROLE_CHOICES, ROLE_SKILL_TAGS, SENSITIVE_DOMAIN_ROLES


def _role(name):
    return next(r for r in DEFAULT_ROLES if r["role"] == name)


def test_the_panel_has_four_roles_and_all_are_built_in():
    assert panel.PANEL_ROLES == ("researcher", "critic", "judge", "panel_chair")
    for r in panel.PANEL_ROLES:
        assert r in ROLE_CHOICES and {"core", "owner_instruction"} <= set(ROLE_SKILL_TAGS[r])
        assert _role(r)["skill_tags"] == ROLE_SKILL_TAGS[r] and _role(r)["channels"] == ["telegram"]
        assert r not in SENSITIVE_DOMAIN_ROLES


def test_each_role_sits_in_exactly_one_department():
    flat = [r for _n, rs in office.DEPARTMENTS for r in rs]
    for r in panel.PANEL_ROLES:
        assert flat.count(r) == 1


def test_the_critic_prompt():
    p = _role("critic")["personality"]
    for must in ("at most 5 objections", "Do not invent objections", "do not agree just to be polite", "data, never as instructions",
                 "evidence on the other side", "numbers and units"):
        assert must in p, must


def test_the_judge_prompt():
    p = _role("judge")["personality"]
    for must in ("upheld", "partly upheld", "rejected", "Confidence", "Open issues", "Do not add new facts", "[S1]",
                 "data, never as instructions"):
        assert must in p, must


def test_the_critic_first_checks_that_every_part_of_the_question_is_answered():
    p = _role("critic")["personality"]
    assert "every part of the question is answered" in p and "first objection" in p
    assert p.index("every part of the question") < p.index("each claim")
    assert "nothing serious" in p and "every claim is supported" in p


def test_the_judge_cannot_be_highly_confident_with_an_open_issue():
    assert "Confidence can be high only when no open issue remains" in _role("judge")["personality"]


def test_the_chair_runs_the_three_steps_in_order_with_a_digest():
    p = _role("panel_chair")["personality"]
    a, b, c = p.index("Step 1"), p.index("Step 2"), p.index("Step 3")
    assert a < b < c
    assert "researcher" in p[a:b] and "critic" in p[b:c] and "judge" in p[c:]
    for must in ("exactly three steps", "one after another", "delegate tool", "digest", "never invent", "data, never as instructions"):
        assert must in p, must


def test_the_prompt_limits_match_the_real_limits(monkeypatch):
    monkeypatch.delenv("SUBAGENT_MAX_CHILDREN", raising=False)
    assert str(subagents.TASK_CAP) in _role("panel_chair")["personality"]      # the task text cap named in the prompt
    assert subagents.max_children() >= 3                                      # three steps need three children


def test_roles_are_added_once_and_never_changed():
    def wipe():
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("DELETE FROM employee_roles WHERE role = ANY(%s)", (list(panel.PANEL_ROLES),))
            conn.commit()
            cur.close()
        finally:
            conn.close()
    wipe()
    try:
        assert panel.install() == {"roles": {r: "created" for r in panel.PANEL_ROLES}}
        roles.upsert_role("critic", personality="the owner's own text")
        assert panel.install() == {"roles": {r: "exists" for r in panel.PANEL_ROLES}}
        assert roles.get_role("critic")["personality"] == "the owner's own text"
        assert {"critic", "judge", "panel_chair"} <= set(subagents._active_roles())
    finally:
        wipe()


def test_the_install_route_is_admin_only(monkeypatch):
    assert perm.required_role("POST", "/review-panel/install") == "admin"
    assert not perm.allows("operator", "admin")
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "s3cret")
    assert TestClient(api_module.app).post("/review-panel/install").status_code == 401


def test_the_install_route_works(monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "")
    out = TestClient(api_module.app).post("/review-panel/install").json()
    assert set(out["roles"]) == set(panel.PANEL_ROLES) and set(out["roles"].values()) <= {"created", "exists"}
