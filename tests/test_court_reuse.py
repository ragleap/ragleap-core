"""Token measures and reuse (#2083 part 1). Every model here is a fake: no number below is a real saving."""
import threading

import pytest

from core.court import observe, reuse


class Fake:
    def __init__(self, text="ok [E1]", tokens_in=1000, tokens_out=100):
        self.calls, self.out = 0, {"text": text, "tokens_in": tokens_in, "tokens_out": tokens_out}

    def __call__(self, *a):
        self.calls += 1
        return dict(self.out)


def test_the_same_call_is_made_once():
    s, f = reuse.ReuseStore(), Fake()
    assert s.get_or_call("t", "c", "k", f) == {"ok": True, "text": "ok [E1]", "reused": False, "tokens": 1100}
    assert s.get_or_call("t", "c", "k", f) == {"ok": True, "text": "ok [E1]", "reused": True, "tokens": 0}
    assert f.calls == 1 and s.stats("t", "c") == {"calls": 1, "reused": 1, "tokens_spent": 1100, "tokens_saved": 1100}


def test_keys_are_exact_so_chemistry_is_not_mixed_up():
    assert len({reuse.key_of(q) for q in ("Is CO toxic?", "Is Co toxic?", "Is  CO toxic?")}) == 3
    assert reuse.key_of("a", "b") != reuse.key_of("ab") and reuse.key_of({"a": 1, "b": 2}) == reuse.key_of({"b": 2, "a": 1})
    with pytest.raises(ValueError):
        reuse.key_of(float("nan"))


def test_nothing_crosses_a_tenant_or_a_case():
    s, f = reuse.ReuseStore(), Fake()
    for tenant, case in (("t", "c"), ("u", "c"), ("t", "d")):
        assert s.get_or_call(tenant, case, "k", f)["reused"] is False
    assert f.calls == 3
    s.forget("t", "c")
    assert s.get_or_call("t", "c", "k", f)["reused"] is False and s.stats("t", "c")["reused"] == 0
    assert s.get_or_call("u", "c", "k", f)["reused"] is True


def test_the_store_is_bounded_and_keeps_the_recently_used():
    s, f = reuse.ReuseStore(max_entries=2), Fake()
    for key in ("a", "b", "a", "c"):
        s.get_or_call("t", "c", key, f)
    assert s.get_or_call("t", "c", "a", f)["reused"] and not s.get_or_call("t", "c", "b", f)["reused"]


@pytest.mark.parametrize("bad", [lambda: 1 / 0, lambda: None, lambda: {"text": "x"},
                                 lambda: {"text": 5, "tokens_in": 1, "tokens_out": 1},
                                 lambda: {"text": "x", "tokens_in": -1, "tokens_out": 1},
                                 lambda: {"text": "x", "tokens_in": 1, "tokens_out": True}])
def test_a_failed_call_is_not_kept_and_is_tried_again(bad):
    s, f = reuse.ReuseStore(), Fake()
    assert s.get_or_call("t", "c", "k", bad) == {"ok": False, "error": "call_failed"}
    assert s.get_or_call("t", "c", "k", f)["ok"] and s.stats("t", "c")["calls"] == 2


@pytest.mark.parametrize("accept", [lambda t: (False, "no"), lambda t: 1 / 0])
def test_a_rejected_answer_is_counted_but_not_kept(accept):
    s, f = reuse.ReuseStore(), Fake()
    assert s.get_or_call("t", "c", "k", f, accept) == {"ok": False, "error": "not_accepted", "tokens": 1100}
    s.get_or_call("t", "c", "k", f, accept)
    assert f.calls == 2 and s.stats("t", "c")["tokens_spent"] == 2200


def test_a_very_long_answer_is_returned_but_not_kept():
    s, f = reuse.ReuseStore(), Fake("x" * (reuse.MAX_TEXT + 1))
    assert s.get_or_call("t", "c", "k", f)["ok"] and not s.get_or_call("t", "c", "k", f)["reused"]


@pytest.mark.parametrize("args", [("", "c", "k"), ("t", "", "k"), ("t", "c", ""), ("t", "c", 5)])
def test_bad_requests_call_nothing(args):
    f = Fake()
    assert reuse.ReuseStore().get_or_call(*args, f)["error"] == "bad_request" and f.calls == 0


def race(first_fails):
    s, entered, release, calls, results = reuse.ReuseStore(), threading.Event(), threading.Event(), [], []

    def call():
        calls.append(1)
        entered.set()
        release.wait(5)
        if first_fails and len(calls) == 1:
            raise RuntimeError
        return {"text": "a", "tokens_in": 1, "tokens_out": 1}

    threads = [threading.Thread(target=lambda: results.append(s.get_or_call("t", "c", "k", call)), daemon=True)
               for _ in range(4)]
    threads[0].start()
    assert entered.wait(5)
    for t in threads[1:]:
        t.start()
    threads[-1].join(0.2)
    release.set()
    for t in threads:
        t.join(5)
    return len(calls), results


def test_identical_calls_at_the_same_time_are_made_once():
    calls, results = race(False)
    assert calls == 1 and len(results) == 4 and sum(r["reused"] for r in results) == 3


def test_if_the_first_of_them_fails_one_waiter_tries_again():
    calls, results = race(True)
    assert calls == 2 and len(results) == 4 and sum(r["ok"] for r in results) == 3


def test_a_source_is_summarized_once_and_must_be_cited():
    s, f = reuse.ReuseStore(), Fake()
    args = dict(source="long text", evidence_id="E1", model="m", prompt_version="1", summarizer=f)
    assert s.summarize("t", "c", **args)["ok"] and s.summarize("t", "c", **args)["reused"]
    for change in ({"source": "long text."}, {"model": "n"}, {"prompt_version": "2"}):
        assert s.summarize("t", "c", **{**args, **change})["reused"] is False
    assert s.summarize("t", "c", **{**args, "evidence_id": "E2"})["error"] == "not_accepted"
    assert s.summarize("t", "c", **{**args, "source": ""})["error"] == "bad_request"
    assert f.calls == 5


def workload(sources, askers):
    s, f, plain = reuse.ReuseStore(), Fake(), 0
    for _ in range(askers):
        for source in sources:
            plain += 1100
            s.summarize("t", "c", source, "E1", "m", "1", f)
    return plain, s.stats("t", "c")["tokens_spent"]


def test_fake_before_and_after_including_the_case_that_saves_nothing():
    assert workload(["a", "b", "c"], 4) == (13200, 3300)
    assert workload(["a", "b", "c"], 1) == (3300, 3300)


def test_measures_by_agent_side_and_closed_package():
    bus = observe.Bus(lambda: 1, enabled=True)

    def p(kind, **kw):
        bus.publish("t", "c", kind, **kw)
    p("spawn", agent="a", side="for")
    p("spawn", agent="b", side="for")
    p("spawn", agent="z", side="against")
    p("spawn", agent="chief")
    for agent, package, tokens in (("a", "p1", 100), ("b", "p1", 50), ("z", "p2", 70), ("chief", "p3", 10)):
        p("model_call_end", agent=agent, package=package, tokens_in=tokens, tokens_out=1)
    p("admission", agent="a", status="verified")
    p("admission", agent="a", status="verified")
    p("admission", agent="z", status="refused")
    p("checkpoint", package="p1", status="package.closed")
    p("checkpoint", package="p2", status="step.saved")
    p("checkpoint", package="p9", status="package.closed")
    m = reuse.measures(bus.events("t", "c"))
    assert m["agents"]["a"] == {"tokens": 101, "verified": 2, "tokens_per_verified": 50}
    assert m["agents"]["z"] == {"tokens": 71, "verified": 0, "tokens_per_verified": None}
    assert m["sides"]["for"] == {"tokens": 152, "verified": 2, "tokens_per_verified": 76}
    assert m["sides"]["none"]["tokens"] == 11 and m["sides"]["against"]["tokens_per_verified"] is None
    assert (m["tokens"], m["verified"], m["tokens_per_verified"]) == (234, 2, 117)
    assert m["closed_packages"] == 2 and m["tokens_per_closed_package"] == 76
    assert reuse.measures([])["tokens_per_closed_package"] is None


def test_erasing_a_case_erases_its_counts():
    s = reuse.ReuseStore()
    s.get_or_call("t", "c", "k", Fake())
    s.forget("t", "c")
    assert s.stats("t", "c") == {"calls": 0, "reused": 0, "tokens_spent": 0, "tokens_saved": 0}


@pytest.mark.parametrize("outcome", ["accepted", "rejected", "failed"])
def test_a_call_finishing_after_forget_cannot_restore_answers_or_counts(outcome):
    s, entered, release, results = reuse.ReuseStore(), threading.Event(), threading.Event(), []

    def call():
        entered.set()
        assert release.wait(5)
        if outcome == "failed":
            raise RuntimeError("old case")
        return Fake("old case")()

    worker = threading.Thread(
        target=lambda: results.append(s.get_or_call("t", "c", "k", call,
                                                    lambda text: (outcome != "rejected", ""))),
        daemon=True)
    worker.start()
    try:
        assert entered.wait(5)
        s.forget("t", "c")
    finally:
        release.set()
        worker.join(5)
    assert not worker.is_alive()
    assert s.stats("t", "c") == {"calls": 0, "reused": 0, "tokens_spent": 0, "tokens_saved": 0}
    assert results == [{"ok": False, "error": "case_erased"}]

    fresh = Fake("new case")
    assert s.get_or_call("t", "c", "k", fresh)["text"] == "new case"
    assert fresh.calls == 1


def test_forget_releases_waiters_without_retrying_and_new_calls_do_not_join_old_ones(monkeypatch):
    s, entered, release, waiting = reuse.ReuseStore(), threading.Event(), threading.Event(), threading.Event()
    old_results, waiter_results = [], []
    stale = Fake("stale waiter")
    fresh = Fake("new case")

    def old_call():
        entered.set()
        assert release.wait(15)
        return Fake("old case")()

    old = threading.Thread(target=lambda: old_results.append(s.get_or_call("t", "c", "k", old_call)),
                           daemon=True)
    waiter = threading.Thread(target=lambda: waiter_results.append(s.get_or_call("t", "c", "k", stale)),
                              daemon=True)
    old.start()
    try:
        assert entered.wait(5)
        # Observe the wait on the running call without assuming a scheduling delay.
        original_wait = threading.Event.wait

        def observed_wait(event, timeout=None):
            if threading.current_thread() is waiter:
                waiting.set()
            return original_wait(event, timeout)

        monkeypatch.setattr(threading.Event, "wait", observed_wait)
        waiter.start()
        assert waiting.wait(5)
        s.get_or_call("other", "c", "k", Fake("other tenant"))
        s.get_or_call("t", "another", "k", Fake("other case"))

        s.forget("t", "c")
        waiter.join(5)
        assert not waiter.is_alive() and waiter_results == [{"ok": False, "error": "case_erased"}]
        assert stale.calls == 0
        assert s.stats("t", "c")["calls"] == 0
        # The forgotten owner is still blocked. A fresh request must not wait for it.
        assert old.is_alive()
        assert s.get_or_call("t", "c", "k", fresh) == {
            "ok": True, "text": "new case", "reused": False, "tokens": 1100}
    finally:
        release.set()
        old.join(5)
        if waiter.ident is not None:
            waiter.join(5)

    assert not old.is_alive()
    assert old_results == [{"ok": False, "error": "case_erased"}]
    assert s.get_or_call("t", "c", "k", fresh)["text"] == "new case" and fresh.calls == 1
    assert s.stats("t", "c") == {"calls": 1, "reused": 1, "tokens_spent": 1100, "tokens_saved": 1100}
    assert s.get_or_call("other", "c", "k", fresh)["text"] == "other tenant"
    assert s.get_or_call("t", "another", "k", fresh)["text"] == "other case"
    # Tracking active requests does not keep tombstones for erased or completed cases.
    assert not s._active


def test_forget_during_answer_acceptance_discards_the_result():
    s = reuse.ReuseStore()

    def accept(text):
        s.forget("t", "c")
        return True, ""

    assert s.get_or_call("t", "c", "k", Fake("old case"), accept) == {
        "ok": False, "error": "case_erased"}
    assert s.stats("t", "c") == {"calls": 0, "reused": 0, "tokens_spent": 0, "tokens_saved": 0}
    assert s.get_or_call("t", "c", "k", Fake("new case"))["text"] == "new case"
