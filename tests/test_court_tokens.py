"""AI court C3: budgets, digests, the small-model-first ladder, the cache and the bench's early stop, all with fake models."""
import inspect
import itertools
import random
import threading

import pytest

from core import budget as product_budget
from core.court import tokens as t


# ---------------------------------------------------------------- estimate and allocate

def test_the_estimate_is_the_one_the_product_uses():
    for text in ("", "a", "abcd", "abcde", "x" * 1000, None, 12, "é" * 7):
        assert t.estimate_tokens(text) == (product_budget.estimate_tokens(text) if isinstance(text, str) or text is None else 0)


def test_allocate_adds_up_exactly_and_is_proportional():
    assert t.allocate(100, {"a": 1, "b": 1}) == {"a": 50, "b": 50}
    assert t.allocate(10, {"a": 1, "b": 1, "c": 1}) == {"a": 4, "b": 3, "c": 3}          # the spare token goes by largest remainder, ties by name
    assert t.allocate(100, {"a": 3, "b": 1}) == {"a": 75, "b": 25}
    assert t.allocate(0, {"a": 1, "b": 2}) == {"a": 0, "b": 0}
    assert t.allocate(7, {"a": 0, "b": 5}) == {"a": 0, "b": 7}
    rnd = random.Random(5)
    for _ in range(300):
        weights = {"k%d" % i: rnd.randint(0, 9) for i in range(rnd.randint(1, 8))}
        total = rnd.randint(0, 100000)
        out = t.allocate(total, weights)
        if sum(weights.values()) == 0:
            assert out == {}
            continue
        assert sum(out.values()) == total
        for k, w in weights.items():
            assert abs(out[k] - total * w / sum(weights.values())) < 1


def test_allocate_ties_go_by_name_not_by_order_given():
    assert t.allocate(1, {"bb": 1, "a": 1}) == {"a": 1, "bb": 0}
    assert t.allocate(2, {"zz": 1, "y": 1, "x": 1}) == {"x": 1, "y": 1, "zz": 0}


def test_allocate_refuses_bad_input():
    for total, weights in ((-1, {"a": 1}), (1.5, {"a": 1}), (True, {"a": 1}), (10, {}), (10, {"a": 0}), (10, {"a": -1}), (10, {"a": 1.5}),
                           (10, None), (10, [1, 2]), (None, {"a": 1})):
        assert t.allocate(total, weights) == {}


# ---------------------------------------------------------------- the budget

def test_default_role_caps_add_up_to_the_case():
    b = t.Budget(10000)
    assert sum(b.role_caps.values()) == 10000 and set(b.role_caps) == set(t.DEFAULT_SHARES)
    assert b.role_caps["judge"] == 2500 and b.role_caps["clerk"] == 500


def test_reserve_and_settle_keep_exact_books():
    b = t.Budget(1000, role_caps={"judge": 600, "critic": 600})
    r = b.reserve("j1", "judge", 300)
    assert r["ok"] and b.remaining() == 700 and b.used() == 0
    assert b.settle(r["reservation"], 100, 50) is True
    assert b.used() == 150 and b.remaining() == 850                                      # the unused part of the reservation is given back
    assert b.snapshot()["by_role"] == {"judge": 150} and b.snapshot()["by_agent"] == {"j1": 150} and b.snapshot()["reserved"] == 0
    assert b.settle(r["reservation"], 1, 1) is False and b.used() == 150                   # a reservation settles once
    over = b.reserve("j1", "judge", 100)["reservation"]
    assert b.settle(over, 100, 60) is True and b.used() == 310 and b.snapshot()["overruns"] == 1      # more than reserved: counted and charged
    assert b.snapshot()["by_role"] == {"judge": 310}


def test_the_caps_are_hard_at_every_level_and_the_boundary_is_allowed():
    b = t.Budget(1000, role_caps={"judge": 500, "critic": 800}, agent_cap=300)
    assert b.reserve("a", "judge", 300)["ok"]
    assert b.reserve("a", "judge", 1) == {"ok": False, "reason": "agent"}
    assert b.reserve("b", "judge", 201) == {"ok": False, "reason": "role"}
    assert b.reserve("b", "judge", 200)["ok"]                                              # exactly the role cap
    assert b.reserve("c", "critic", 300)["ok"] and b.reserve("d", "critic", 200)["ok"]    # now 1000 in use
    assert b.stopped is None
    assert b.reserve("e", "critic", 1) == {"ok": False, "reason": "case"} and b.stopped == "budget" and b.exhausted()
    assert b.remaining() == 0


def test_bad_requests_are_refused_without_touching_the_books():
    b = t.Budget(100, role_caps={"judge": 100})
    for agent, role, n in (("a", "judge", 0), ("a", "judge", -5), ("a", "judge", 1.5), ("a", "judge", True), ("", "judge", 5), (None, "judge", 5), ("a", "judge", "5")):
        assert b.reserve(agent, role, n) == {"ok": False, "reason": "bad_amount"}
    assert b.reserve("a", "nobody", 5) == {"ok": False, "reason": "unknown_role"}
    assert b.snapshot()["reserved"] == 0 and b.snapshot()["used"] == 0 and not b.exhausted()
    for bad in (-1, 1.5, True, None):
        with pytest.raises(ValueError):
            t.Budget(bad)
    with pytest.raises(ValueError):
        t.Budget(10, agent_cap=-1)
    with pytest.raises(ValueError):
        t.Budget(10, role_caps={"judge": -1})


def test_cancel_gives_the_reservation_back_once():
    b = t.Budget(100, role_caps={"judge": 100})
    r = b.reserve("a", "judge", 60)["reservation"]
    assert b.cancel(r) is True and b.remaining() == 100 and b.cancel(r) is False and b.settle(r, 1, 1) is False
    assert b.snapshot()["by_role"] == {"judge": 0} and b.snapshot()["by_agent"] == {"a": 0} and b.used() == 0


def test_settle_rejects_junk_and_a_full_case_after_settling_is_exhausted():
    b = t.Budget(100, role_caps={"judge": 100})
    r = b.reserve("a", "judge", 100)["reservation"]
    for args in ((-1, 5), (5, -1), (1.5, 1), ("1", 1), (True, 1)):
        assert b.settle(r, *args) is False
    assert b.settle("not a reservation", 1, 1) is False
    assert b.settle(r, 60, 40) is True and b.exhausted() and b.snapshot()["overruns"] == 0       # exactly what was reserved is not an overrun
    assert t.stop_result(b) == {"verdict": "cannot decide", "reason": "budget exhausted", "used": 100, "cap": 100}
    assert t.stop_result(t.Budget(100)) is None


def test_the_books_are_safe_when_many_threads_reserve_at_once():
    b = t.Budget(300, role_caps={"judge": 300})
    wins = []

    def work(i):
        r = b.reserve("a%d" % i, "judge", 10)
        if r["ok"]:
            wins.append(r["reservation"])
    threads = [threading.Thread(target=work, args=(i,)) for i in range(80)]
    [x.start() for x in threads]
    [x.join() for x in threads]
    assert len(wins) == 30 and b.remaining() == 0 and b.snapshot()["reserved"] == 300


def test_events_record_every_step():
    b = t.Budget(100, role_caps={"judge": 100})
    r = b.reserve("a", "judge", 60)["reservation"]
    b.reserve("b", "judge", 60)
    b.settle(r, 20, 10)
    kinds = [(e["kind"], e["agent"], e["tokens"]) for e in b.events()]
    assert kinds == [("reserved", "a", 60), ("refused", "b", 60), ("settled", "a", 30)]
    assert b.events()[1]["reason"] == "case" or b.events()[1]["reason"] == "role"


# ---------------------------------------------------------------- digests

EVIDENCE = {"E1": "alpha " * 100, "E2": {"text": "beta"}, "E3": "gamma " * 1000, "E4": 5, "E5": {"nope": 1}}


def test_a_digest_holds_only_the_cited_items_in_order_and_cut_to_size():
    r = t.build_context(EVIDENCE, ["E2", "E1", "E2", "E9", "E4"], per_item_tokens=50, total_tokens=1000)
    assert r["included"] == ["E2", "E1"] and r["missing"] == ["E9", "E4"] and r["cut"] == ["E1"] and r["omitted"] == []
    lines = r["text"].split("\n")
    assert lines[0] == "[E2] beta" and lines[1] == "[E1] " + ("alpha " * 100)[:200]              # 50 tokens are 200 characters
    assert r["tokens"] == sum(t.estimate_tokens(x) for x in lines)
    assert "gamma" not in r["text"]


def test_a_digest_stops_at_the_total_and_names_what_it_left_out():
    r = t.build_context(EVIDENCE, ["E3", "E1", "E2"], per_item_tokens=200, total_tokens=230)
    assert r["included"] == ["E3"] and r["omitted"] == ["E1", "E2"] or r["included"] == ["E3", "E2"]
    r = t.build_context(EVIDENCE, ["E3", "E1"], per_item_tokens=100, total_tokens=150)
    assert r["included"] == ["E3"] and r["omitted"] == ["E1"] and r["tokens"] <= 150


def test_the_total_is_a_hard_limit_at_the_exact_boundary():
    ev = {"E1": "abcd"}                                                                    # the line "[E1] abcd" is 9 characters: 3 tokens
    assert t.build_context(ev, ["E1"], total_tokens=3)["included"] == ["E1"]
    assert t.build_context(ev, ["E1"], total_tokens=2)["omitted"] == ["E1"]


def test_a_digest_copes_with_bad_input():
    assert t.build_context(None, ["E1"]) == {"text": "", "tokens": 0, "included": [], "cut": [], "omitted": [], "missing": ["E1"]}
    assert t.build_context(EVIDENCE, None)["included"] == [] and t.build_context(EVIDENCE, "E1")["included"] == []
    assert t.build_context({}, [])["text"] == ""


# ---------------------------------------------------------------- citations

@pytest.mark.parametrize("text,ids", [
    ("It was so [E1].", ["E1"]), ("Both [E1, E2] and [E2] and [E3].", ["E1", "E2", "E3"]), ("[ E1 ,E2 ]", ["E1", "E2"]),
    ("[[E1]]", ["E1"]), ("[5] and [ 5,000 users ] and [1]", []), ("unclosed [E1 and [E2]", ["E2"]), ("[E1,]", []), ("[]", []),
    ("[E-1_x]", ["E-1_x"]), ("[" + "E" * 41 + "]", []), ("[" + "E" * 40 + "]", ["E" * 40]), ("[E1 E2]", []), ("no brackets", []), ("", []), (None, []),
    ("[S1][S2]", ["S1", "S2"]), ("[E1, [E2]]", ["E2"]),
])
def test_cited_ids(text, ids):
    assert t.cited_ids(text) == ids


def test_a_very_long_citation_list_is_not_read():
    short = "[" + ", ".join("E%d" % i for i in range(20)) + "]"
    long_ = "[" + ", ".join("E%d" % i for i in range(40)) + "]"
    assert len(t.cited_ids(short)) == 20 and len(short) < 168 and 168 < len(long_) < 240 and t.cited_ids(long_) == []


def test_require_citations():
    accept = t.require_citations({"E1", "E2"})
    assert accept("It is so [E1].") == (True, "ok")
    assert accept("It is so.") == (False, "no_citation")
    assert accept("It is so [E7].") == (False, "unknown_evidence_id")
    assert accept("It is so [E1, E7].") == (False, "unknown_evidence_id")
    two = t.require_citations({"E1", "E2"}, minimum=2)
    assert two("[E1]") == (False, "no_citation") and two("[E1] [E2]") == (True, "ok")


# ---------------------------------------------------------------- cache

def test_the_cache_key_ignores_case_and_spacing_but_not_tier_or_evidence():
    k = t.AnswerCache.key
    assert k("What  happened?\n", "small", "h1") == k("what happened?", "small", "h1")
    assert k("q", "small", "h1") != k("q", "large", "h1") and k("q", "small", "h1") != k("q", "small", "h2") and k("q1", "s") != k("q2", "s")
    assert len(k("q", "s")) == 64


def test_the_cache_evicts_the_oldest_and_counts():
    c = t.AnswerCache(max_entries=2)
    assert c.get("a") is None
    c.put("a", "1"); c.put("b", "2")
    assert c.get("a") == "1"                                                               # a is now the newest
    c.put("c", "3")
    assert c.get("b") is None and c.get("a") == "1" and c.get("c") == "3" and len(c) == 2
    assert (c.hits, c.misses) == (3, 2)
    assert c.put("d", None) is False and c.put("d", "x" * (t.MAX_CACHE_TEXT + 1)) is False and c.put("d", "x" * t.MAX_CACHE_TEXT) is True
    assert t.AnswerCache(max_entries=0).max_entries == 1


# ---------------------------------------------------------------- the ladder

class Fake:
    """A fake model: a list of canned answers, a record of calls."""
    def __init__(self, answers, tokens=None):
        self.answers, self.calls, self.tokens = list(answers), [], tokens

    def __call__(self, prompt, max_output):
        self.calls.append((prompt, max_output))
        a = self.answers.pop(0)
        if isinstance(a, tuple) and a[0] == "raw":
            return a[1]
        if isinstance(a, Exception):
            raise a
        if isinstance(a, dict):
            return a
        out = {"text": a}
        if self.tokens:
            out["tokens_in"], out["tokens_out"] = self.tokens
        return out


OK = t.require_citations({"E1", "E2"})


def ladder(small, large, **kw):
    b = kw.pop("budget", None) or t.Budget(100000, role_caps={"judge": 100000})
    tiers = [{"name": "small", "model": small, "max_output": 100}, {"name": "large", "model": large, "max_output": 300}]
    return b, t.run_ladder(kw.pop("prompt", "Judge the claim."), tiers, kw.pop("accept", OK), b, kw.pop("agent", "j1"), "judge", **kw)


def test_the_small_model_answers_and_the_large_one_is_never_called():
    small, large = Fake(["Supported [E1]."], tokens=(40, 10)), Fake(["unused"])
    b, r = ladder(small, large)
    assert r["ok"] and r["tier"] == "small" and r["text"] == "Supported [E1]." and r["tokens"] == 50 and large.calls == []
    assert r["attempts"] == [{"tier": "small", "tokens": 50, "cached": False, "accepted": True, "reason": "ok"}]
    assert b.used() == 50 and b.remaining() == 100000 - 50 and small.calls == [("Judge the claim.", 100)]


def test_an_answer_that_fails_the_check_goes_up_one_tier():
    small, large = Fake(["Probably true."], tokens=(40, 10)), Fake(["Supported [E2]."], tokens=(40, 30))
    b, r = ladder(small, large)
    assert r["ok"] and r["tier"] == "large" and r["tokens"] == 120 and b.used() == 120
    assert [a["reason"] for a in r["attempts"]] == ["no_citation", "ok"] and large.calls == [("Judge the claim.", 300)]
    b, r = ladder(Fake(["Wrong [E9]."]), Fake(["Right [E1]."]))
    assert r["attempts"][0]["reason"] == "unknown_evidence_id" and r["tier"] == "large"


def test_a_failing_model_is_a_failed_attempt_and_its_message_is_not_kept():
    secret = "s" + "k-" + "secret-key-" + "123"          # built in pieces so a secret scanner does not mistake it for a real key
    small, large = Fake([RuntimeError("auth failed " + secret)]), Fake(["Fine [E1]."])
    b, r = ladder(small, large)
    assert r["ok"] and r["tier"] == "large" and secret not in repr(r) and r["attempts"][0] == {
        "tier": "small", "tokens": 0, "cached": False, "accepted": False, "reason": "model_error"}
    assert b.snapshot()["reserved"] == 0 and b.used() == b.snapshot()["by_role"]["judge"]          # the failed call's reservation was given back


@pytest.mark.parametrize("bad", [("raw", None), ("raw", "text"), ("raw", 5), ("raw", []), {"text": 5}, {"nope": 1}, {"text": None}])
def test_a_wrong_shaped_answer_is_a_failed_attempt(bad):
    b, r = ladder(Fake([bad]), Fake(["Fine [E1]."]))
    assert r["ok"] and r["attempts"][0]["reason"] == "bad_response" and b.snapshot()["reserved"] == 0


def test_the_budget_stops_the_ladder_before_a_call_is_made():
    small, large = Fake(["x"]), Fake(["y"])
    tiny = t.Budget(10, role_caps={"judge": 10})
    b, r = ladder(small, large, budget=tiny)
    assert r["ok"] is False and r["stopped"] == "budget" and r["reason"] == "case" and small.calls == [] and large.calls == [] and r["attempts"] == []
    assert tiny.exhausted()
    # enough for the small tier only: the small answer fails, the large one cannot start
    small, large = Fake(["no cite"], tokens=(5, 5)), Fake(["y"])
    prompt = "p" * 40                                                                    # 10 tokens + 100 output = 110 needed for small, 310 for large
    b, r = ladder(small, large, prompt=prompt, budget=t.Budget(200, role_caps={"judge": 200}))
    assert r["stopped"] == "budget" and len(r["attempts"]) == 1 and r["last_text"] == "no cite" and large.calls == []


def test_when_no_tier_gives_an_acceptable_answer_the_last_text_is_returned_for_the_log():
    b, r = ladder(Fake(["a"]), Fake(["b"]))
    assert r == {"ok": False, "stopped": "no_acceptable_answer", "last_text": "b", "attempts": r["attempts"]} and len(r["attempts"]) == 2


def test_the_check_itself_failing_counts_as_not_accepted():
    def broken(text):
        raise ValueError("boom")
    b, r = ladder(Fake(["a"]), Fake(["b"]), accept=broken)
    assert [a["reason"] for a in r["attempts"]] == ["accept_error", "accept_error"] and r["ok"] is False


def test_tokens_come_from_the_model_when_it_says_and_are_estimated_when_it_does_not():
    b, r = ladder(Fake(["Fine [E1]."]), Fake(["x"]), prompt="p" * 400)
    assert r["tokens"] == 100 + t.estimate_tokens("Fine [E1].")
    b, r = ladder(Fake([{"text": "Fine [E1].", "tokens_in": "many", "tokens_out": -4}]), Fake(["x"]), prompt="p" * 400)
    assert r["tokens"] == 100 + t.estimate_tokens("Fine [E1].")
    over = t.Budget(100000, role_caps={"judge": 100000})
    b, r = ladder(Fake([{"text": "Fine [E1].", "tokens_in": 5000, "tokens_out": 5000}]), Fake(["x"]), budget=over)
    assert over.used() == 10000 and over.snapshot()["overruns"] == 1


def test_a_repeated_question_costs_nothing_and_never_calls_a_model():
    cache = t.AnswerCache()
    small, large = Fake(["Supported [E1]."], tokens=(40, 10)), Fake(["unused"])
    b, r1 = ladder(small, large, cache=cache, extra="h1")
    small2 = Fake(["never"])
    b2, r2 = ladder(small2, large, cache=cache, extra="h1")
    assert r2["ok"] and r2["text"] == r1["text"] and r2["tokens"] == 0 and small2.calls == [] and b2.used() == 0
    assert r2["attempts"] == [{"tier": "small", "tokens": 0, "cached": True, "accepted": True, "reason": "ok"}]
    small3 = Fake(["Supported [E2]."], tokens=(1, 1))
    b3, r3 = ladder(small3, large, cache=cache, extra="h2")                                   # changed evidence: no reuse
    assert r3["text"] == "Supported [E2]." and len(small3.calls) == 1


def test_bad_answers_are_not_cached_and_a_cached_answer_must_still_pass_the_check():
    cache = t.AnswerCache()
    ladder(Fake(["no cite"]), Fake(["no cite either"]), cache=cache)
    assert len(cache) == 0
    cache.put(cache.key("Judge the claim.", "small", ""), "Supported [E1].")
    strict = t.require_citations({"E5"})
    small, large = Fake(["x"]), Fake(["Fine [E5]."])
    b, r = ladder(small, large, cache=cache, accept=strict)
    assert r["ok"] and r["tier"] == "large" and r["attempts"][0] == {"tier": "small", "tokens": 0, "cached": True, "accepted": False, "reason": "unknown_evidence_id"}
    assert small.calls == []


def test_a_ladder_with_one_tier_and_with_none():
    b = t.Budget(1000, role_caps={"judge": 1000})
    only = Fake(["Fine [E1]."])
    one = t.run_ladder("q", [{"name": "only", "model": only}], OK, b, "a", "judge")
    assert one["ok"] and one["tier"] == "only" and only.calls == [("q", 500)]                  # the default answer size is 500 tokens
    assert t.run_ladder("q", [], OK, b, "a", "judge") == {"ok": False, "stopped": "no_acceptable_answer", "attempts": [], "last_text": ""}


# ---------------------------------------------------------------- the bench

def final(votes, size):
    return t.bench_state(votes, size)


def v(judge, verdict):
    return {"judge": judge, "verdict": verdict}


def test_a_majority_ends_the_bench_early_and_names_the_dissent():
    r = final([v("a", "proven"), v("b", "proven")], 3)
    assert r["decided"] and r["verdict"] == "proven" and r["reason"] == "majority" and r["pending"] == 1 and r["dissent"] == [] and r["needed"] == 2
    r = final([v("a", "proven"), v("b", "likely"), v("c", "proven")], 3)
    assert r["verdict"] == "proven" and r["dissent"] == ["b"] and r["counts"]["likely"] == 1
    assert final([v("a", "proven")], 3) == {"decided": False, "verdict": None, "reason": None, "counts": {"proven": 1, "likely": 0, "not proven": 0, "cannot decide": 0},
                                            "pending": 2, "needed": 2, "dissent": []}


def test_the_bench_gives_up_when_no_majority_is_possible():
    r = final([v("a", "proven"), v("b", "likely")], 3)
    assert r["decided"] is False                                                           # the third judge can still break the tie... but only to a one-vote lead
    r = final([v("a", "proven"), v("b", "likely"), v("c", "not proven")], 3)
    assert r["decided"] and r["verdict"] == "cannot decide" and r["reason"] == "no_majority_possible" and r["dissent"] == ["a", "b", "c"]
    r = final([v("a", "proven"), v("b", "likely")], 4)
    assert r["decided"] is False and r["needed"] == 3
    r = final([v("a", "proven"), v("b", "likely"), v("c", "not proven")], 4)
    assert r["decided"] and r["verdict"] == "cannot decide" and r["pending"] == 1          # the last judge cannot give anyone the 3 votes needed
    r = final([v("a", "proven"), v("b", "proven"), v("c", "likely")], 4)
    assert r["decided"] is False                                                           # the last judge could still make 3 for "proven"


def test_odd_cases_and_input_rules():
    assert final([v("a", "anything else")], 1)["verdict"] == "cannot decide"                 # unknown verdicts count as cannot decide
    assert final([v("a", "proven"), v("a", "likely")], 3)["counts"]["likely"] == 0           # a judge's second vote is ignored
    assert sum(final([v(str(i), "proven") for i in range(9)], 3)["counts"].values()) == 3    # votes beyond the bench are ignored
    assert final([v("", "proven"), {"verdict": "proven"}, "x", None, v(5, "proven")], 3)["counts"]["proven"] == 0
    for bad in (0, -1, 1.5, True, None, "3"):
        assert final([], bad) == {"decided": False, "error": "bad_size"}
    assert final(None, 3)["pending"] == 3 and final("votes", 3)["pending"] == 3
    assert final([v("a", "likely"), v("b", "likely")], 2)["verdict"] == "likely" and final([v("a", "likely"), v("b", "proven")], 2)["verdict"] == "cannot decide"


@pytest.mark.parametrize("size", [1, 2, 3, 4, 5])
def test_an_early_decision_never_changes_whatever_the_remaining_judges_say(size):
    for seq in itertools.product(t.VERDICTS, repeat=size):
        full = final([v("j%d" % i, x) for i, x in enumerate(seq)], size)
        assert full["decided"]
        for k in range(size):
            early = final([v("j%d" % i, x) for i, x in enumerate(seq[:k])], size)
            if early["decided"]:
                assert early["verdict"] == full["verdict"], (seq, k)


@pytest.mark.parametrize("size", [3, 5])
def test_the_bench_stops_asking_as_soon_as_it_can(size):
    for seq in itertools.product(t.VERDICTS, repeat=size):
        stop = next((k for k in range(size + 1) if final([v("j%d" % i, x) for i, x in enumerate(seq[:k])], size)["decided"]), size)
        if len(set(seq[:size // 2 + 1])) == 1:
            assert stop <= size // 2 + 1, seq                                               # a majority at the start ends it at once


# ---------------------------------------------------------------- the whole idea: far fewer tokens than the naive way

def test_a_court_run_with_digests_and_the_ladder_uses_a_fraction_of_the_naive_tokens():
    docs = {"E%d" % i: ("evidence sentence number %d. " % i) * 400 for i in range(12)}            # about 2900 tokens each
    whole = "\n".join("[%s] %s" % (k, x) for k, x in docs.items())
    agents = [("adv1", "advocate"), ("adv2", "advocate"), ("crit1", "critic"), ("crit2", "critic"), ("j1", "judge"), ("j2", "judge"), ("j3", "judge")]
    naive = sum(t.estimate_tokens(whole) + 300 for _ in agents)

    cited = {"adv1": ["E1", "E2", "E3"], "adv2": ["E4", "E5"], "crit1": ["E1", "E4"], "crit2": ["E2", "E5"], "j1": ["E1", "E2", "E4"], "j2": ["E1", "E2", "E4"], "j3": ["E1", "E2", "E4"]}
    big = t.Budget(40000)
    cache = t.AnswerCache()
    calls = {"small": 0, "large": 0}

    def small(prompt, n):
        calls["small"] += 1
        if "crit2" in prompt and calls["large"] == 0:                                    # one small answer is not acceptable: the ladder goes up once
            return {"text": "No citation at all."}
        return {"text": "Reasoned answer [%s]." % t.cited_ids(prompt)[0]}

    def large(prompt, n):
        calls["large"] += 1
        return {"text": "Careful answer [E1]."}

    spent = 0
    for agent, role in agents:
        ctx = t.build_context(docs, cited[agent], per_item_tokens=150, total_tokens=600)
        prompt = "%s: judge from this evidence only.\n%s" % (agent, ctx["text"])
        r = t.run_ladder(prompt, [{"name": "small", "model": small, "max_output": 100}, {"name": "large", "model": large, "max_output": 100}],
                         t.require_citations(set(docs)), big, agent, role, cache=cache, extra="h")
        assert r["ok"], agent
        spent += r["tokens"]
    assert spent == big.used() and spent <= naive * 0.15, (spent, naive)
    assert calls["large"] == 1 and calls["small"] == len(agents) and big.snapshot()["overruns"] == 0


def test_a_case_that_runs_out_of_budget_ends_with_cannot_decide_not_a_guess():
    b = t.Budget(1000, role_caps={"judge": 1000})
    last = None
    for i in range(50):
        last = t.run_ladder("question %d %s" % (i, "x" * 200), [{"name": "s", "model": Fake(["Fine [E1]."]), "max_output": 100}], OK, b, "a%d" % i, "judge")
        if not last["ok"]:
            break
    assert last["ok"] is False and last["stopped"] == "budget" and last["reason"] == "case" and b.exhausted()
    assert b.used() + 150 > 1000 and b.used() <= 1000                                      # it stopped only when the next call no longer fitted
    assert t.stop_result(b) == {"verdict": "cannot decide", "reason": "budget exhausted", "used": b.used(), "cap": 1000}


def test_a_role_that_used_its_share_is_refused_while_the_case_goes_on():
    b = t.Budget(1000)                                                                     # the judges' share is 250
    results = [t.run_ladder("q%d %s" % (i, "x" * 200), [{"name": "s", "model": Fake(["Fine [E1]."]), "max_output": 100}], OK, b, "j%d" % i, "judge") for i in range(3)]
    assert [r["ok"] for r in results] == [True, True, False] and results[2]["reason"] == "role" and not b.exhausted()
    assert t.run_ladder("q", [{"name": "s", "model": Fake(["Fine [E1]."]), "max_output": 100}], OK, b, "c1", "critic")["ok"] is True


# ---------------------------------------------------------------- the module itself

def test_the_module_does_no_io_no_regex_and_no_float():
    src = inspect.getsource(t)
    for token in ("socket", "requests", "subprocess", "open(", "os.system", "import re\n", "re.compile", "re.search", "float(", "ev" + "al(", "ex" + "ec(", "pickle", "random"):
        assert token not in src, token


def test_build_context_lists_an_id_that_is_not_text_as_missing_and_does_not_raise():
    ev = {"E1": "first"}
    out = t.build_context(ev, ["E1", {"a": 1}, ["E1"], 5, None, "E1"])
    assert out["included"] == ["E1"] and out["missing"] == ["{'a': 1}", "['E1']", "5", "None"]
    assert t.build_context(ev, [["y" * 100]])["missing"] == ["['" + "y" * 38]
