"""Two points of the sub-agent design list that the other files prove only in part: a cancel reaches a child that is working (not
only one that waits for an approval), and what the child itself spends counts towards the token cap of the whole tree.
Real test database, scripted model."""
from core import agent_loop, subagents
from tests.test_subagents import DONE, FakeService, Q, TASK, parent_and_children, plan, sql, world  # noqa: F401  (world is a fixture)


def _two_step_child():
    """The child plans two different actions; the replies after them are only used when nothing stops the child or the parent."""
    return FakeService([plan("delegate", "support", TASK), plan("run_code", content="print(1)"), plan("run_code", content="print(2)"),
                        DONE, "Child summary.", DONE, "Parent summary."])


def _reserved(run_id):
    return sql("SELECT reserved_tokens FROM agent_runs WHERE id = %s", (run_id,), fetch=True)[0][0]


def test_cancelling_the_parent_stops_a_child_that_is_working(world, monkeypatch):
    import core.autonomy as au
    sent, answers = [], []

    def send(channel, target, content):
        sent.append(content)
        if len(sent) == 1:                                     # the owner cancels the parent while the child's first action runs
            answers.append(agent_loop.cancel_run(parent_and_children()[0]["id"]))
        return world["results"][channel]
    monkeypatch.setattr(au, "_send_via_channel", send)
    svc = _two_step_child()
    agent_loop.run(Q, "d", svc, None)
    parent, children = parent_and_children()
    assert len(children) == 1
    child = children[0]
    assert set(answers[0]["stopping"]) == {parent["id"], child["id"]}      # both were running, so both are flagged and not ended at once
    assert child["status"] == "cancelled" and len(child["steps"]) == 1 and sent == ["print(1)"]
    assert parent["status"] == "cancelled" and len(svc.prompts) == 2       # neither run asked the model for another step
    assert _reserved(child["id"]) == 0 and _reserved(parent["id"]) == child["tokens_used"]     # only what the child really used still counts


def test_the_childs_own_spending_counts_towards_the_tree_cap(world, monkeypatch):
    cap = {"tokens": 10 ** 9}                                  # out of reach until the child has made its first step
    monkeypatch.setattr(subagents, "tree_tokens", lambda: cap["tokens"])
    save = agent_loop._save

    def save_and_set_the_cap(run):
        save(run)
        if run.get("parent_id") and len(run["steps"]) == 1:    # the cap is now exactly what the parent and the child used together
            cap["tokens"] = agent_loop.get_run(run["parent_id"])["tokens_used"] + run["tokens_used"]
    monkeypatch.setattr(agent_loop, "_save", save_and_set_the_cap)
    agent_loop.run(Q, "d", _two_step_child(), None)
    parent, children = parent_and_children()
    assert len(children) == 1
    child = children[0]
    assert child["status"] == "budget" and len(child["steps"]) == 1 and world["sent"] == [("code", "", "print(1)")]
    assert parent["status"] == "budget" and "token cap" in parent["summary"]
    assert parent["tokens_used"] < cap["tokens"]                           # the parent alone is under the cap
    assert 0 < child["tokens_used"] < subagents.child_tokens()             # and the child is under its own cap
