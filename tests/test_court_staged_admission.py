"""Offline staged control-rod evidence for the fission roadmap (#2314).

These are scripted spawn requests and in-memory proof-log-shaped records, not
executed agents, hypotheses, parallel work, model outputs or measured accuracy.
Only fixture limits are set; production defaults and ceilings are not changed.
"""
import json
from datetime import datetime, timedelta, timezone

import pytest

from core.court import forensics, prooflog, registry, rods


T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
CHECKER = "arithmetic"
TEMPLATES = {
    name: {"name": name, "role": role, "fields": ["arithmetic"],
           "checkers": [CHECKER], "accept": CHECKER,
           "expected": "an independently checked number", "token_cap": cap,
           "level": "A"}
    for name, role, cap in (("leader", "leader", 10), ("worker", "worker", 10),
                            ("costly-worker", "worker", 20))
}


class ScriptedAdmission:
    def __init__(self, total):
        made = rods.limits(max_total=total, max_live=2, max_width=50,
                           max_tokens=10 * total, max_seconds=10_000)
        assert made["ok"], made
        self.limits = made["limits"]
        validated = registry.validate_registry({"version": 1, "templates": TEMPLATES,
                                                 "checkers": {CHECKER: {"level": "A"}}})
        assert validated["ok"], validated
        self.templates = validated["registry"]["templates"]
        self.roles = {name: spec["role"] for name, spec in self.templates.items()}
        self.records = []
        self.now = T0
        self.admitted = 0

    def request(self, agent, parent, template, package, **overrides):
        spec = self.templates[template]
        # The fixture supplies each question and its assigned template. This
        # is not a registry-generated plan or model-driven work allocation.
        fields = dict(agent=agent, parent=parent, template=template, package=package,
                      question="Check the arithmetic for " + agent, inputs=["E1", "E2"],
                      expected=spec["expected"], accept=spec["accept"], tokens=spec["token_cap"])
        fields.update(overrides)
        return registry.spawn_request(fields)

    def add(self, kind, agent, payload, tokens=0):
        previous = self.records[-1]["digest"] if self.records else prooflog.GENESIS
        seq = len(self.records) + 1
        stamp = self.now.isoformat()
        digest = prooflog.record_digest(previous, "scale-fixture", seq, kind, agent,
                                       prooflog.canonical(payload), tokens, stamp)
        self.records.append({"seq": seq, "prev": previous, "digest": digest, "kind": kind,
                             "agent": agent, "payload": payload, "tokens": tokens, "at": stamp})

    def ask(self, request):
        # Space out even refused attempts so rate/backoff controls are not
        # accidentally bypassed. This is a synthetic clock, not elapsed time.
        self.now += timedelta(seconds=7)
        decision = rods.admit_spawn(self.records, request, self.limits, self.roles, self.now)
        if decision["ok"]:
            payload = rods.spawn_payload(request)["payload"]
            assert payload["key"] == decision["key"]
            self.add("spawn", request["parent"], payload, tokens=request["tokens"])
            self.admitted += 1
        else:
            self.add("refusal", "rods", rods.refusal_payload(request, decision["codes"])["payload"])
        return decision

    def check(self, who, proposed):
        checked = forensics.check_equation("12 * 7", proposed)
        self.add("check", who, {"checker": CHECKER, "subject": who, "ok": checked["ok"]})
        return checked


@pytest.mark.parametrize("total", [10, 100, 1000])
def test_staged_admission_honours_caps_and_replays(total):
    fixture = ScriptedAdmission(total)
    defaults_before = dict(rods.DEFAULTS)
    # One leader plus at most 49 workers in each package. Finish each worker
    # before its successor: at most two live simulated agents, even at 1,000
    # total admitted agents. All requests cross the actual rods gate.
    for index in range(0, total, 50):
        leader = "leader-%d" % index
        package = "package-%d" % index
        leader_request = fixture.request(leader, "orchestrator", "leader", package)
        assert fixture.ask(leader_request)["ok"]
        for number in range(index + 1, min(index + 50, total)):
            request = fixture.request("worker-%d" % number, leader, "worker", package)
            if fixture.admitted == total - 1:
                costly = fixture.request("too-costly", leader, "costly-worker", package)
                assert fixture.ask(costly)["codes"] == ["over_budget"]
            assert fixture.ask(request)["ok"]
            if number == 1:
                assert rods.live_state(fixture.records)["live"] == 2
                extra = fixture.request("too-live", leader, "worker", package)
                assert fixture.ask(extra)["codes"] == ["too_many_live"]
                for wrong in ("83", "85", "86"):
                    assert not fixture.check(request["agent"], wrong)["ok"]
                progress = rods.check_progress(fixture.records, request["agent"], fixture.limits)
                assert progress["action"] == "stop" and progress["reason"] == "failed_checks"
                fixture.add("note", leader, {"stop": request["agent"], "reason": progress["reason"]})
            else:
                assert fixture.check(request["agent"], "84")["exact"]
                fixture.add("note", leader, {"done": request["agent"]})
                if number == 2:
                    duplicate = dict(request, agent="duplicate-worker", question="  " + request["question"].upper() + "  ",
                                     inputs=list(reversed(request["inputs"])))
                    assert fixture.ask(duplicate)["codes"] == ["duplicate"]
        fixture.add("note", "orchestrator", {"done": leader})
        assert rods.live_state(fixture.records)["live"] == 0

    # Zero estimated tokens isolates the total-count refusal from the exhausted
    # token budget. No accepted request is written after the total ceiling.
    extra = fixture.request("too-many", "orchestrator", "worker", "extra", tokens=0)
    assert fixture.ask(extra)["codes"] == ["too_many_total"]
    expected_refusals = {"duplicate": 1, "over_budget": 1, "too_many_live": 1, "too_many_total": 1}
    counts = rods.counters(fixture.records)
    assert counts["spawned"] == total and counts["alive"] == 0
    assert counts["finished"] == total - 1 and counts["stopped"] == 1
    assert counts["tokens"] == total * 10 and counts["refused"] == expected_refusals
    assert counts["duplicates"] == 1 and not counts["paused"] and not counts["case_stopped"]
    assert rods.fuse(fixture.records, fixture.limits, fixture.now)["state"] == "ok"
    assert len(fixture.records) < rods.MAX_RECORDS

    # A JSON serialization/restart has the same admission state and audit
    # accounting. Hashes here are of synthetic records; there is no DB writer.
    restored = json.loads(json.dumps(fixture.records))
    assert rods.live_state(restored) == rods.live_state(fixture.records)
    assert rods.counters(restored) == counts
    replay = prooflog.replay(restored)
    assert replay == prooflog.replay(fixture.records)
    assert replay["tokens"] == counts["tokens"] and replay["by_kind"]["spawn"] == total
    assert len(replay["refusals"]) == len(expected_refusals)
    assert sum(not entry["ok"] for entry in replay["checks"]) == 3
    assert replay["verdict"] is None  # a checked fixture is not a court verdict
    assert rods.admit_spawn(restored, extra, fixture.limits, fixture.roles, fixture.now)["codes"] == ["too_many_total"]
    assert rods.DEFAULTS == defaults_before
    print("staged totals:", total, "records:", len(restored), "counters:", counts,
          "chain head:", restored[-1]["digest"])
