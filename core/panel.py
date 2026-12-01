"""
Review panel (#729, fifth part): a researcher answers, a critic attacks the answer, a judge decides what survives.

It is a set of roles run by the existing sub-agent runner (the delegate tool), one step after another, with the same approval
gate for every action. A panel chair (the parent run) delegates to the researcher, then the critic, then the judge, and gives the
owner the judge's answer with its confidence and open issues. It works for any high-stakes output: research, a numbers analysis,
a draft. It is useful only when sub-agents are on (SUBAGENTS_ENABLED, off by default).

Limits that shape it: a delegated task is at most 600 characters, so the steps pass a digest, not whole answers; three children
per run is the default cap, which fits the three steps exactly (a rebuttal round needs SUBAGENT_MAX_CHILDREN of 4 or more); the
critic and the judge are the same model as the researcher, so they can share its blind spots.
"""
PANEL_ROLES = ("researcher", "critic", "judge", "panel_chair")


def install() -> dict:
    """Add each missing panel role. {"roles": {role: "created" | "exists"}}. Never changes a role that exists."""
    from core.employees import roles
    return {"roles": {r: roles.ensure_default_role(r) for r in PANEL_ROLES}}
