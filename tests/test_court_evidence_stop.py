"""Synthetic regression tests for the offline missing-evidence guard."""

import unittest
from concurrent.futures import ThreadPoolExecutor

from core.court.evidence_stop import EvidenceStop, MissingEvidence


def guard(*, requests=2, rounds=2, tokens=10):
    return EvidenceStop(
        (MissingEvidence("invoice", "Original sample invoice", "records_team"),
         MissingEvidence("receipt", "Sample signed receipt", "archive")),
        max_requests=requests, max_rounds=rounds, extra_tokens=tokens,
    )


class EvidenceStopTests(unittest.TestCase):
    def test_limit_accepts_last_slot_then_closes_on_next_request(self):
        g = guard(requests=1)
        self.assertTrue(g.begin_round()["ok"])
        self.assertTrue(g.request("invoice", "manual", reserve_tokens=4)["ok"])
        self.assertTrue(g.answer("invoice", actual_tokens=3, admitted_ref="E1")["admitted"])
        self.assertFalse(g.request("receipt", "connector", reserve_tokens=1)["ok"])
        result = g.snapshot()
        self.assertEqual(result["reason"], "request_limit")
        self.assertEqual(result["verdict"], "cannot decide")
        self.assertEqual(result["missing"], [
            {"key": "receipt", "description": "Sample signed receipt", "provider": "archive"},
        ])

    def test_zero_limits_and_round_boundary(self):
        g = guard(rounds=0)
        self.assertFalse(g.begin_round()["ok"])
        self.assertEqual(g.snapshot()["reason"], "round_limit")
        g = guard(requests=0)
        g.begin_round()
        self.assertFalse(g.request("invoice", "manual", reserve_tokens=1)["ok"])
        self.assertEqual(g.snapshot()["requests"], 0)
        g = guard(rounds=2)
        self.assertEqual(g.begin_round()["round"], 1)
        self.assertEqual(g.begin_round()["round"], 2)
        self.assertFalse(g.begin_round()["ok"])
        self.assertEqual(g.snapshot()["rounds"], 2)

    def test_token_boundary_includes_in_flight_reservations(self):
        g = guard(tokens=10)
        g.begin_round()
        self.assertTrue(g.request("invoice", "connector", reserve_tokens=6)["ok"])
        self.assertTrue(g.request("receipt", "web", reserve_tokens=4)["ok"])
        self.assertEqual(g.snapshot()["budget"]["remaining"], 0)
        g.answer("invoice", actual_tokens=6)
        g.answer("receipt", actual_tokens=4)
        self.assertEqual(g.finish()["budget"]["used"], 10)
        g = guard(tokens=0)
        g.begin_round()
        self.assertFalse(g.request("invoice", "manual", reserve_tokens=1)["ok"])
        self.assertEqual(g.snapshot()["reason"], "token_limit")
        g = guard(tokens=10)
        g.begin_round()
        g.request("invoice", "connector", reserve_tokens=6)
        self.assertFalse(g.request("receipt", "web", reserve_tokens=5)["ok"])
        self.assertEqual(g.snapshot()["reason"], "token_limit")

    def test_repeated_request_and_each_rejection_are_logged(self):
        for channel in ("manual", "web", "connector"):
            with self.subTest(channel=channel):
                g = guard()
                g.begin_round()
                self.assertTrue(g.request("invoice", channel, reserve_tokens=2)["ok"])
                budget = g.snapshot()["budget"]
                for _ in range(2):
                    self.assertEqual(g.request("invoice", channel, reserve_tokens=2),
                                     {"ok": False, "error": "duplicate_request"})
                self.assertEqual(g.events(), [
                    {"seq": 1, "kind": "request", "key": "invoice", "channel": channel,
                     "round": 1, "reserved": 2},
                    {"seq": 2, "kind": "refused", "reason": "duplicate_request",
                     "key": "invoice", "channel": channel},
                    {"seq": 3, "kind": "refused", "reason": "duplicate_request",
                     "key": "invoice", "channel": channel},
                ])
                self.assertEqual(g.snapshot()["requests"], 1)
                self.assertEqual(g.snapshot()["budget"], budget)

    def test_duplicate_request_across_channels_and_rounds(self):
        g = guard()
        g.begin_round()
        g.request("invoice", "web", reserve_tokens=2)
        self.assertEqual(g.request("invoice", "connector", reserve_tokens=1)["error"],
                         "duplicate_request")
        self.assertEqual(g.events()[-1], {
            "seq": 2, "kind": "refused", "reason": "duplicate_request",
            "key": "invoice", "channel": "connector",
        })
        self.assertEqual(g.begin_round()["error"], "pending_answers")
        g.answer("invoice", actual_tokens=2)
        g.begin_round()
        self.assertEqual(g.request("invoice", "manual", reserve_tokens=1)["error"],
                         "duplicate_request")
        self.assertEqual(g.events()[-1], {
            "seq": 5, "kind": "refused", "reason": "duplicate_request",
            "key": "invoice", "channel": "manual",
        })
        self.assertEqual(g.snapshot()["requests"], 1)
        self.assertEqual([e["kind"] for e in g.events()].count("request"), 1)

    def test_late_answer_is_logged_and_no_outcome_can_reopen(self):
        g = guard()
        g.begin_round()
        g.request("receipt", "manual", reserve_tokens=5)
        closed = g.finish()
        self.assertEqual(closed["verdict"], "cannot decide")
        self.assertEqual(g.answer("receipt", actual_tokens=2, admitted_ref="E2")["error"],
                         "late_answer")
        self.assertEqual(g.snapshot()["missing"], closed["missing"])
        self.assertEqual(g.snapshot()["budget"]["used"], 2)
        self.assertIn("late", [e.get("outcome") for e in g.events()])
        self.assertFalse(g.begin_round()["ok"])

    def test_overrun_and_invalid_answer_fail_closed(self):
        for actual, ref, reason, charged in (
                (3, "E1", "token_overrun", 3), (True, "E1", "invalid_answer", 2),
                (1, "bad ref", "invalid_answer", 2)):
            with self.subTest(reason=reason, actual=actual):
                g = guard()
                g.begin_round()
                g.request("invoice", "manual", reserve_tokens=2)
                self.assertFalse(g.answer("invoice", actual_tokens=actual, admitted_ref=ref)["ok"])
                report = g.snapshot()
                self.assertEqual(report["reason"], reason)
                self.assertEqual(report["budget"]["used"], charged)
                self.assertEqual(report["budget"]["reserved"], 0)
                self.assertEqual(report["admitted"], {})

    def test_concurrent_duplicate_only_one_admitted(self):
        g = guard()
        g.begin_round()
        with ThreadPoolExecutor(max_workers=8) as pool:
            got = list(pool.map(lambda _: g.request("invoice", "manual", reserve_tokens=1), range(24)))
        self.assertEqual(sum(r["ok"] for r in got), 1)
        self.assertEqual(g.snapshot()["budget"]["reserved"], 1)

    def test_all_evidence_does_not_invent_a_verdict(self):
        g = guard(rounds=1)
        g.begin_round()
        for i, key in enumerate(("invoice", "receipt"), 1):
            g.request(key, "manual", reserve_tokens=1)
            g.answer(key, actual_tokens=1, admitted_ref=f"E{i}")
        self.assertEqual(g.begin_round()["reason"], "requirements_met")
        result = g.finish()
        self.assertEqual(result["missing"], [])
        self.assertNotIn("verdict", result)

    def test_refusal_audit_resource_bound_and_sequence(self):
        g = guard()
        g.begin_round()
        g.request("receipt", "manual", reserve_tokens=2)
        for _ in range(520):
            self.assertFalse(g.request("receipt", "manual", reserve_tokens=1)["ok"])
        self.assertEqual(g.snapshot()["reason"], "audit_limit")
        self.assertGreater(g.snapshot()["unlogged_refusals"], 0)
        self.assertEqual(g.answer("receipt", actual_tokens=1, admitted_ref="E1")["error"],
                         "late_answer")
        self.assertEqual([e["seq"] for e in g.events()], list(range(1, len(g.events()) + 1)))
