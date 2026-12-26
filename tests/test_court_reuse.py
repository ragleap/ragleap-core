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


class Held:
    """A call that says when it has started and returns only when it is released."""
    def __init__(self, text="old", tokens=1, fails=False):
        self.started, self.release = threading.Event(), threading.Event()
        self.text, self.tokens, self.fails = text, tokens, fails

    def __call__(self):
        self.started.set()
        assert self.release.wait(30)        # longer than the guards of the tests, so that a guard always fails first
        if self.fails:
            raise RuntimeError("text of the case")
        return {"text": self.text, "tokens_in": self.tokens, "tokens_out": self.tokens}


@pytest.fixture
def start():
    """start(store, call) runs get_or_call in a thread. It returns the thread and the list that gets the result.
    At the end every held call is released, also when the test has failed."""
    calls, threads = [], []

    def run(s, call, accept=None, case="c", key="k"):
        results = []
        thread = threading.Thread(target=lambda: results.append(s.get_or_call("t", case, key, call, accept)), daemon=True)
        calls.append(call)
        threads.append(thread)
        thread.start()
        if isinstance(call, Held):
            assert call.started.wait(5), "the call was not started"
        return thread, results
    yield run
    for call in calls:
        if isinstance(call, Held):
            call.release.set()
    for thread in threads:
        thread.join(5)
    assert not any(thread.is_alive() for thread in threads)


def start_waiter(start, s, call):
    """Start a caller with the same key and return when it is about to wait for the running call."""
    running, waits = s._running[(("t", "c"), "k")], threading.Event()
    wait = running.wait

    def tell_and_wait(*args):
        waits.set()
        return wait(*args)
    running.wait = tell_and_wait
    thread, results = start(s, call)
    assert waits.wait(5), "the caller did not wait"
    return thread, results


def finish(thread, call=None):
    if call is not None:
        call.release.set()
    thread.join(5)
    assert not thread.is_alive(), "the caller is still blocked"


def kept(s):
    """Everything the store holds, whatever the name of the attribute is."""
    return {name: value for name, value in vars(s).items() if hasattr(value, "__len__") and len(value)}


NOTHING = {"calls": 0, "reused": 0, "tokens_spent": 0, "tokens_saved": 0}
OLD = {"ok": True, "text": "old", "reused": False, "tokens": 2}
NEW = {"ok": True, "text": "new", "reused": False, "tokens": 4}
FORGOTTEN = {"ok": False, "error": "forgotten"}


def test_a_call_running_when_its_case_is_erased_tells_its_caller_and_leaves_nothing(start):
    s, old = reuse.ReuseStore(), Held()
    thread, results = start(s, old)
    s.forget("t", "c")
    finish(thread, old)
    assert results == [FORGOTTEN]
    assert s.stats("t", "c") == NOTHING and kept(s) == {}
    assert s.get_or_call("t", "c", "k", Fake("new", 2, 2)) == NEW
    assert s.stats("t", "c") == {"calls": 1, "reused": 0, "tokens_spent": 4, "tokens_saved": 0}


def test_every_running_call_of_an_erased_case_leaves_nothing(start):
    s, first, second = reuse.ReuseStore(), Held(), Held("new", 2)
    first_thread, first_results = start(s, first, key="k")
    second_thread, second_results = start(s, second, key="other key")
    s.forget("t", "c")
    finish(first_thread, first)
    finish(second_thread, second)
    assert first_results == [FORGOTTEN] and second_results == [FORGOTTEN]
    assert s.stats("t", "c") == NOTHING and kept(s) == {}


def test_a_case_erased_while_its_answer_is_checked_leaves_nothing():
    s = reuse.ReuseStore()

    def accept(text):
        s.forget("t", "c")
        return True, ""
    assert s.get_or_call("t", "c", "k", Fake("old", 1, 1), accept) == FORGOTTEN
    assert s.stats("t", "c") == NOTHING and kept(s) == {}


def test_callers_waiting_when_the_case_is_erased_are_told_at_once_and_call_nothing(start):
    s, old, f = reuse.ReuseStore(), Held(), Fake()
    thread, results = start(s, old)
    waiters = [start_waiter(start, s, f) for _ in range(2)]
    s.forget("t", "c")
    for waiter, _ in waiters:
        finish(waiter)                      # the old call is not released yet
    assert [told for _, told in waiters] == [[{"ok": False, "error": "forgotten"}]] * 2
    assert f.calls == 0 and s.stats("t", "c") == NOTHING and results == []
    finish(thread, old)
    assert results == [FORGOTTEN] and f.calls == 0 and s.stats("t", "c") == NOTHING and kept(s) == {}


def test_a_call_after_the_erase_does_not_wait_and_the_old_one_does_not_touch_it(start):
    s, old, new = reuse.ReuseStore(), Held(), Held("new", 2)
    old_thread, old_results = start(s, old)
    s.forget("t", "c")
    new_thread, new_results = start(s, new)     # it starts while the old call is still running
    running = s._running[(("t", "c"), "k")]
    finish(old_thread, old)
    assert old_results == [FORGOTTEN]
    assert s._running == {(("t", "c"), "k"): running} and s._running[(("t", "c"), "k")] is running
    assert not running.is_set() and s.stats("t", "c") == NOTHING and s._items == {}
    finish(new_thread, new)
    assert new_results == [NEW] and s._running == {}
    assert s.get_or_call("t", "c", "k", Fake()) == {"ok": True, "text": "new", "reused": True, "tokens": 0}
    assert s.stats("t", "c") == {"calls": 1, "reused": 1, "tokens_spent": 4, "tokens_saved": 4}


def test_a_call_after_the_erase_is_kept_when_the_old_one_returns_last(start):
    s, old, new = reuse.ReuseStore(), Held(), Held("new", 2)
    old_thread, old_results = start(s, old)
    s.forget("t", "c")
    new_thread, new_results = start(s, new)
    finish(new_thread, new)
    finish(old_thread, old)
    assert new_results == [NEW] and old_results == [FORGOTTEN] and s._running == {}
    assert s.get_or_call("t", "c", "k", Fake()) == {"ok": True, "text": "new", "reused": True, "tokens": 0}
    assert s.stats("t", "c") == {"calls": 1, "reused": 1, "tokens_spent": 4, "tokens_saved": 4}


def test_erasing_a_case_twice_during_a_call_is_the_same_as_once(start):
    s, old = reuse.ReuseStore(), Held()
    thread, results = start(s, old)
    s.forget("t", "c")
    s.forget("t", "c")
    finish(thread, old)
    assert results == [FORGOTTEN] and s.stats("t", "c") == NOTHING and kept(s) == {}


def test_a_second_erase_also_covers_the_newer_call_and_its_waiter(start):
    s, old, new, f = reuse.ReuseStore(), Held(), Held("new", 2), Fake()
    old_thread, old_results = start(s, old)
    s.forget("t", "c")
    new_thread, new_results = start(s, new)
    waiter, told = start_waiter(start, s, f)
    s.forget("t", "c")
    finish(waiter)                          # neither call is released yet
    assert told == [{"ok": False, "error": "forgotten"}] and f.calls == 0
    finish(new_thread, new)
    finish(old_thread, old)
    assert new_results == [FORGOTTEN] and old_results == [FORGOTTEN]
    assert s.stats("t", "c") == NOTHING and kept(s) == {}


@pytest.mark.parametrize("tenant,case", [("t", "d"), ("u", "c"), ("c", "t")])
def test_erasing_another_case_does_not_touch_a_running_call(start, tenant, case):
    s, old, f = reuse.ReuseStore(), Held(), Fake()
    thread, results = start(s, old)
    waiter, reused = start_waiter(start, s, f)
    running = s._running[(("t", "c"), "k")]
    s.forget(tenant, case)
    assert s._running[(("t", "c"), "k")] is running and not running.is_set()
    finish(thread, old)
    finish(waiter)
    assert results == [OLD] and reused == [{"ok": True, "text": "old", "reused": True, "tokens": 0}] and f.calls == 0
    assert s.stats("t", "c") == {"calls": 1, "reused": 1, "tokens_spent": 2, "tokens_saved": 2}


@pytest.mark.parametrize("fails,accept", [
    (True, None),
    (False, lambda t: (False, "no"))])
def test_a_failed_or_rejected_call_of_an_erased_case_counts_nothing(start, fails, accept):
    s, old = reuse.ReuseStore(), Held(fails=fails)
    thread, results = start(s, old, accept)
    s.forget("t", "c")
    finish(thread, old)
    assert results == [FORGOTTEN] and s.stats("t", "c") == NOTHING and kept(s) == {}


def test_erasure_during_a_failing_acceptance_check_returns_only_forgotten():
    s = reuse.ReuseStore()

    def accept(text):
        s.forget("t", "c")
        raise ValueError("case text")

    assert s.get_or_call("t", "c", "k", Fake("old", 1, 1), accept) == FORGOTTEN
    assert s.stats("t", "c") == NOTHING and kept(s) == {}


def test_the_store_holds_nothing_for_erased_cases_even_while_their_calls_run(start):
    s, running = reuse.ReuseStore(), []
    for case in ("c", "d", "e"):
        s.get_or_call("t", case, "other key", Fake())
        call = Held()
        running.append((start(s, call, case=case)[0], call))
        s.forget("t", case)
        assert kept(s) == {}
    for thread, call in running:
        finish(thread, call)
    assert kept(s) == {}
