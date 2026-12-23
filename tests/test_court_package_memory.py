"""Memory and skills for one package (#2084 part 1)."""
import copy

import pytest

from core.court import package_memory as pm


def entry(id="e1", tags=("lease",), tokens=100, **kw):
    base = {"id": id, "tenant": "t1", "layer": "organisation", "version": 1, "tokens": tokens, "tags": list(tags),
            "state": "active", "source": "human", "approved_by": "ana", "approved_version": 1, "personal": False}
    return {**base, **kw}


def pick(entries, tags=("lease",), budget=1000, tenant="t1", **kw):
    return pm.select(entries, tenant, list(tags), budget, **kw)


def test_an_approved_matching_entry_is_chosen_and_nothing_else():
    entries = [entry("a"), entry("b", tags=["flight"]), entry("c", tenant="t2")]
    assert pick(entries) == {"ok": True, "memory": "on", "chosen": ["a"], "used_tokens": 100,
                             "skipped": {"no_match": 1, "other_tenant": 1}}


@pytest.mark.parametrize("change, reason", [
    ({"state": "pending"}, "pending"), ({"state": "disabled"}, "disabled"), ({"approved_by": None}, "not_approved"),
    ({"approved_version": None}, "not_approved"), ({"version": 2}, "not_approved"), ({"personal": True}, "personal"),
    ({"tenant": "t2"}, "other_tenant")])
def test_entries_that_may_not_be_used_are_counted_by_reason(change, reason):
    result = pick([entry(**change)])
    assert result["chosen"] == [] and result["skipped"] == {reason: 1}


def test_a_changed_entry_needs_a_new_approval():
    old = entry()
    edited = pm.edit(old, tokens=50)["entry"]
    assert edited["version"] == 2 and pick([edited])["skipped"] == {"not_approved": 1}
    again = pm.approve(edited, "ben")["entry"]
    assert pick([again])["chosen"] == ["e1"] and again["approved_by"] == "ben" and again["approved_version"] == 2
    assert old["version"] == 1


def test_proposals_from_any_source_are_only_ever_pending():
    for source in pm.SOURCES:
        made = pm.admit({"id": "n", "tenant": "t1", "layer": "skill", "tokens": 10, "tags": ["x"], "source": source,
                         "personal": False})["entry"]
        assert (made["state"], made["version"], made["approved_by"], made["approved_version"]) == ("pending", 1, None, None)
        assert pick([made], tags=["x"])["skipped"] == {"pending": 1}


@pytest.mark.parametrize("change", [{"state": "active"}, {"approved_by": "ana"}, {"version": 5}, {"extra": 1},
                                    {"layer": "working"}, {"source": "me"}, {"tokens": 0}, {"tags": []}, {"id": "a b"}])
def test_a_proposal_cannot_bring_its_own_approval_or_bad_data(change):
    proposal = {"id": "n", "tenant": "t1", "layer": "skill", "tokens": 10, "tags": ["x"], "source": "model", "personal": False}
    assert pm.admit({**proposal, **change}) == {"ok": False, "error": "bad_proposal"}


def test_personal_data_is_refused_for_shared_memory():
    assert pm.admit({"id": "n", "tenant": "t1", "layer": "organisation", "tokens": 5, "tags": ["x"], "source": "human",
                     "personal": True})["error"] == "personal_data"


def test_the_budget_keeps_the_best_that_fit_and_skips_the_rest():
    entries = [entry("a", tokens=600), entry("b", tokens=300), entry("c", tokens=500),
               entry("d", tags=["lease", "tenant"], tokens=450)]
    result = pick(entries, tags=["lease", "tenant"], budget=1000)
    assert result["chosen"] == ["d", "b"] and result["used_tokens"] == 750 and result["skipped"] == {"over_budget": 2}
    assert pick(entries, budget=0)["chosen"] == []
    assert pick(entries, budget=300)["chosen"] == ["b"]


def test_ties_are_broken_the_same_way_every_time():
    entries = [entry("z", tokens=10), entry("a", tokens=10), entry("m", tokens=5)]
    assert pick(entries)["chosen"] == ["m", "a", "z"] and pick(list(reversed(entries)))["chosen"] == ["m", "a", "z"]


def test_layers_can_be_limited():
    entries = [entry("a"), entry("s", layer="skill")]
    assert pick(entries, layers=("skill",))["chosen"] == ["s"]
    assert pick(entries, layers=("skill",))["skipped"] == {"other_layer": 1}
    assert pick(entries)["chosen"] == ["a", "s"]


def test_memory_off_chooses_nothing():
    assert pick([entry()], enabled=False) == {"ok": True, "memory": "off", "chosen": [], "used_tokens": 0, "skipped": {}}


@pytest.mark.parametrize("kw", [{"tenant": ""}, {"tags": []}, {"tags": "lease"}, {"budget": -1}, {"budget": True},
                                {"enabled": "no"}, {"layers": ("working",)}, {"layers": ()}])
def test_bad_requests_are_refused(kw):
    assert pick([entry()], **kw) == {"ok": False, "error": "bad_request"}


@pytest.mark.parametrize("change", [{"version": 0}, {"tokens": True}, {"tags": ["a", "a"]}, {"state": "on"}, {"personal": 1},
                                    {"approved_by": "a b"}, {"layer": "x"}])
def test_a_bad_entry_refuses_the_whole_call_and_names_its_place(change):
    assert pick([entry("ok"), entry(**change)]) == {"ok": False, "error": "bad_entry", "index": 1}
    extra = {**entry(), "text": "hidden"}
    assert pick([extra])["error"] == "bad_entry"


def test_duplicate_ids_and_too_many_entries_are_refused():
    assert pick([entry(), entry()])["error"] == "duplicate_id"
    assert pick([entry("e%d" % i) for i in range(pm.MAX_ENTRIES + 1)])["error"] == "bad_request"
    assert pick([entry(), entry(tenant="t2")])["ok"]


def test_the_report_lists_versions_used():
    entries = [entry("b", version=3, approved_version=3), entry("s", layer="skill"), entry("x", tenant="t2")]
    assert pm.report(entries, "t1", ["s", "b", "b"]) == {"ok": True, "used": [{"id": "b", "layer": "organisation", "version": 3},
                                                                              {"id": "s", "layer": "skill", "version": 1}]}
    assert pm.report(entries, "t1", ["x"])["error"] == "unknown_entry"
    assert pm.report(entries, "t1", "b")["error"] == "unknown_entry"


def test_functions_do_not_change_what_they_are_given():
    entries = [entry("a"), entry("b", state="pending")]
    before = copy.deepcopy(entries)
    pick(entries)
    pm.report(entries, "t1", ["a"])
    pm.edit(entries[0], tokens=5)
    pm.approve(entries[1], "ana")
    assert entries == before


def test_a_disabled_entry_cannot_be_approved():
    assert pm.approve(entry(state="disabled"), "ana")["error"] == "bad_request"
    assert pm.approve(entry(), "a b")["error"] == "bad_request"
    assert pm.edit(entry(), tokens=0)["error"] == "bad_request" and pm.edit({"id": 1})["error"] == "bad_request"


def test_working_notes_are_bounded_separate_and_dropped_on_close():
    notes = pm.WorkingNotes(max_notes=2, max_chars=10)
    assert notes.add("t", "c", "p", "one")["count"] == 1 and notes.add("t", "c", "p", "two")["count"] == 2
    assert notes.add("t", "c", "p", "three") == {"ok": False, "error": "full"}
    assert notes.add("t", "c", "p", "x" * 11)["error"] == "bad_request" and notes.add("t", "c", "p", "")["error"] == "bad_request"
    assert notes.add("t", "c", "p q", "x")["error"] == "bad_request"
    assert notes.get("t", "c", "q") == [] and notes.get("u", "c", "p") == []
    assert notes.close("t", "c", "p") == {"ok": True, "dropped": 2} and notes.get("t", "c", "p") == []
    assert notes.close("t", "c", "p")["dropped"] == 0


def test_the_report_sorts_by_layer_before_id():
    entries = [entry("z"), entry("a", layer="skill")]
    assert [r["id"] for r in pm.report(entries, "t1", ["a", "z"])["used"]] == ["z", "a"]


def test_an_edit_can_change_tags_and_tokens():
    edited = pm.edit(entry(), tokens=7, tags=["new"])["entry"]
    assert (edited["tokens"], edited["tags"]) == (7, ["new"])
    assert pm.edit(entry(), tags=["a b"])["error"] == "bad_request"
