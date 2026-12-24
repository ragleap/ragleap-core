"""Offline request replay and source planning for NTH; no real model or search."""
import copy

import pytest

from core.court import crossexam, evidence_stop

CASE = "3f2b8c1a-5d4e-4f6a-8b7c-9d0e1f2a3b4c"
CLAIMS = [{"ref": "C1"}, {"ref": "C2"}, {"ref": "C3"}]
WATER = "Water meter reading from April 14"
TEMPERATURE = "Signed calibration certificate for meter T2"


def add(records, result):
    assert result["ok"], result
    return [*records, *copy.deepcopy(result["entries"])]


def admission(records, seq, claim, text, provider, kind="not_in_file"):
    asked = crossexam.ask(records, CLAIMS, {}, case=CASE, seq=seq, critic="critic1", role="critic",
                          to="advocate1", claim=claim, ask="why", text=text)
    records = add(records, asked)
    details = {"type": kind, "text": text}
    if kind == "not_in_file":
        details["provider"] = provider
    answer = crossexam.answer(records, {}, question=asked["question"], agent="advocate1", role="advocate",
                              admission=details)
    return add(records, answer), answer


def scenario():
    records = add([], crossexam.next_round([], 2))
    records, first = admission(records, 1, "C1", WATER, "archive")
    records, second = admission(records, 2, "C2", TEMPERATURE, "archive")
    records, _ = admission(records, 3, "C3", "The thermometer may have drifted.", "", kind="assumption")
    return records, first["request"], second["request"]


def approved(request, *, channel="connector", source="readings-archive"):
    return {**request, "channel": channel, "source": source}


def test_complete_replay_keeps_exact_request_and_excludes_assumptions():
    records, first, second = scenario()
    assert crossexam.state(records)["missing"] == [WATER, TEMPERATURE]
    got = crossexam.missing_requests(records)
    assert got == {"ok": True, "requests": [first, second], "skipped": 0, "ignored": 0}
    got["requests"][0]["provider"] = "changed"
    assert crossexam.missing_requests(records)["requests"] == [first, second]
    assert crossexam.missing_requests(crossexam.state(records)) == {"ok": False, "error": "bad_records"}


@pytest.mark.parametrize("field,replacement", [("key", "tampered"), ("description", "changed")])
def test_tampered_admission_cannot_supply_a_source_proposal(field, replacement):
    records, first, second = scenario()
    changed = copy.deepcopy(records)
    changed[2]["payload"]["request"][field] = replacement
    got = crossexam.missing_requests(changed)
    assert got["requests"] == [second]
    assert got["skipped"] == 1
    assert evidence_stop.plan_missing_evidence(got["requests"], approved_sources=[approved(first)]) == {
        "ok": True, "search_proposals": [],
        "human_requests": [{**second, "channel": "manual", "requires_approval": True}],
    }


def test_duplicate_and_late_admissions_do_not_add_requests():
    records, first, second = scenario()
    original = copy.deepcopy(records[2])
    duplicate = crossexam.missing_requests(records + [original])
    assert duplicate["ignored"] == 1 and duplicate["requests"] == [first, second]
    closed = add(records, crossexam.expire(records))
    late = crossexam.missing_requests(closed + [original])
    assert late["ignored"] == 1 and late["requests"] == [first, second]


def test_allowed_source_for_one_requirement_never_grants_access_to_the_same_provider():
    records, first, second = scenario()
    replayed = crossexam.missing_requests(records)["requests"]
    allow = [approved(first)]
    before = copy.deepcopy((replayed, allow))
    assert evidence_stop.plan_missing_evidence(replayed, approved_sources=allow) == {
        "ok": True, "search_proposals": [{**allow[0], "requires_approval": True}],
        "human_requests": [{**second, "channel": "manual", "requires_approval": True}],
    }
    assert (replayed, allow) == before
    assert evidence_stop.plan_missing_evidence(replayed)["search_proposals"] == []


@pytest.mark.parametrize("change", [{"description": "Wrong reading"}, {"provider": "new-provider"},
                                    {"key": "unknown-key"}])
def test_source_candidate_is_bound_to_exact_requirement(change):
    _, first, _ = scenario()
    plan = evidence_stop.plan_missing_evidence([first],
                                                approved_sources=[approved({**first, **change})])
    assert plan == {"ok": True, "search_proposals": [],
                    "human_requests": [{**first, "channel": "manual", "requires_approval": True}]}


@pytest.mark.parametrize("change", [{"channel": "manual"}, {"source": "https://unapproved.example"},
                                    {"source": True}, {"source": ""},
                                    {"extra": "inject"}])
def test_malformed_approved_sources_fail_closed(change):
    _, first, _ = scenario()
    assert evidence_stop.plan_missing_evidence([first],
                                               approved_sources=[{**approved(first), **change}]) == {
        "ok": False, "error": "bad_approved_sources",
    }


@pytest.mark.parametrize("rows", [None, [None], [{}], [{"key": "x"}]])
def test_bad_requirements_are_refused(rows):
    assert evidence_stop.plan_missing_evidence(rows) == {"ok": False, "error": "bad_requirements"}


def test_duplicate_keys_refused_in_requirements_and_source_configuration():
    _, first, _ = scenario()
    assert evidence_stop.plan_missing_evidence([first, first]) == {"ok": False, "error": "bad_requirements"}
    assert evidence_stop.plan_missing_evidence([first], approved_sources=[approved(first), approved(first)]) == {
        "ok": False, "error": "bad_approved_sources",
    }


def test_synthetic_removed_item_is_named_after_other_item_is_admitted():
    records, first, second = scenario()
    needs = crossexam.missing_requests(records)["requests"]
    plan = evidence_stop.plan_missing_evidence(needs, approved_sources=[approved(first)])
    guard = evidence_stop.EvidenceStop(
        [evidence_stop.MissingEvidence(**request) for request in needs],
        max_requests=1, max_rounds=1, extra_tokens=2,
    )
    assert guard.begin_round()["ok"]
    # Simulate a separate authorized caller settling a successful archive lookup.
    search = plan["search_proposals"][0]
    assert guard.request(search["key"], search["channel"], reserve_tokens=2)["ok"]
    assert guard.answer(search["key"], actual_tokens=1, admitted_ref="E1")["admitted"]
    # The missing calibration certificate is unavailable. No synthetic verdict is claimed.
    stopped = guard.finish()
    assert stopped["verdict"] == "cannot decide"
    assert stopped["missing"] == [second]
    assert stopped["admitted"] == {first["key"]: "E1"}
    assert plan["human_requests"][0]["description"] == TEMPERATURE
