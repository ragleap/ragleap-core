"""Resume where it stopped (#2082 part 1): crash at every store write, leases, retries."""
import pytest

from core.court import resume

STEPS = [{"name": "read", "inputs": {"doc": "d1"}}, {"name": "reason", "inputs": {}}, {"name": "judge", "inputs": {}}]


class Crash(BaseException):
    pass


class Clock:
    now = 1000

    def __call__(self):
        return self.now


class Model:
    def __init__(self):
        self.calls = []

    def __call__(self, step, earlier, attempt, heartbeat):
        self.calls.append(step["name"])
        return {"step": step["name"], "seen": len(earlier)}


class CrashingStore(resume.MemoryStore):
    """Dies just before or just after the n-th write."""

    def __init__(self, n, after):
        super().__init__()
        self.n, self.after, self.writes, self.hit = n, after, 0, None

    def _write(self, name, call):
        self.writes += 1
        here = self.writes == self.n
        if here:
            self.hit = name
        if here and not self.after:
            raise Crash
        out = call()
        if here:
            raise Crash
        return out

    def put(self, *a):
        return self._write("put", lambda: resume.MemoryStore.put(self, *a))

    def save_result(self, *a):
        return self._write("save", lambda: resume.MemoryStore.save_result(self, *a))


def run(store, model, clock, owner="w1", steps=STEPS, **kw):
    return resume.run_package(store, "t1", "c1", "p1", steps, model, owner=owner, clock=clock, **kw)


def clean():
    store = CrashingStore(0, False)
    result = run(store, Model(), Clock())
    return result, store.writes


def test_a_clean_run_calls_each_step_once_and_closes():
    store, model = resume.MemoryStore(), Model()
    result = run(store, model, Clock())
    assert result["ok"] and result["reused"] == 0 and model.calls == ["read", "reason", "judge"]
    assert store.get("t1", "c1", "p1")[0]["state"] == "closed"


@pytest.mark.parametrize("after", [False, True])
def test_a_crash_at_every_write_resumes_to_the_identical_result(after):
    expected, writes = clean()
    for n in range(1, writes + 1):
        store, model, clock = CrashingStore(n, after), Model(), Clock()
        with pytest.raises(Crash):
            run(store, model, clock)
        saved = len(store._results)
        clock.now += 61
        result = run(store, model, clock, owner="w2")
        assert result["ok"] and result["results"] == expected["results"], (n, after)
        repeated = len(model.calls) - len(STEPS)
        # only a crash that lost an answer (after the call, before the save) may repeat it, and only that one
        assert repeated == (1 if store.hit == "save" and not after else 0), (n, after, model.calls)
        assert result["reused"] == saved, (n, after)


def test_a_finished_package_costs_nothing_to_run_again():
    store, model = resume.MemoryStore(), Model()
    first = run(store, model, Clock())
    again = run(store, model, Clock(), owner="w2")
    assert again["results"] == first["results"] and again["reused"] == 3 and len(model.calls) == 3


def test_changed_inputs_on_a_closed_package_are_refused_and_run_nothing():
    store, model = resume.MemoryStore(), Model()
    run(store, model, Clock())
    changed = [{"name": "read", "inputs": {"doc": "d2"}}] + STEPS[1:]
    assert run(store, model, Clock(), steps=changed)["error"] == "closed_with_other_steps" and len(model.calls) == 3


def test_the_key_covers_case_package_step_inputs_and_earlier_results():
    base = ("c", "p", "s", {"a": 1}, [])
    for i, other in enumerate(("d", "q", "t", {"a": 2}, [1])):
        changed = list(base)
        changed[i] = other
        assert resume.step_key(*changed) != resume.step_key(*base)


def test_a_live_lease_keeps_a_second_worker_out_until_it_expires():
    store, clock = resume.MemoryStore(), Clock()

    def dies(*a):
        raise Crash
    with pytest.raises(Crash):
        run(store, dies, clock)
    assert run(store, Model(), clock, owner="w2")["error"] == "leased"
    assert resume.resumable(store, "t1", "c1", clock.now) == []
    clock.now += 60
    assert resume.resumable(store, "t1", "c1", clock.now) == ["p1"]
    assert run(store, Model(), clock, owner="w2")["ok"]
    assert resume.resumable(store, "t1", "c1", clock.now) == []


def test_the_same_worker_may_pick_its_own_package_up_at_once():
    store, clock = resume.MemoryStore(), Clock()

    def dies(*a):
        raise Crash
    with pytest.raises(Crash):
        run(store, dies, clock)
    assert run(store, Model(), clock)["ok"]


def test_a_worker_that_lost_its_lease_stops_and_the_first_saved_result_wins():
    store, clock = resume.MemoryStore(), Clock()
    other = {}

    def slow(step, earlier, attempt, heartbeat):
        clock.now += 61
        other["result"] = run(store, lambda s, *a: {"from": "w2", "step": s["name"]}, clock, owner="w2")
        other["beat"] = heartbeat()
        return {"from": "w1"}
    assert run(store, slow, clock)["error"] == "lease_lost"
    assert other["beat"] is False
    assert other["result"]["results"][0] == {"from": "w2", "step": "read"}
    assert run(store, Model(), clock)["results"] == other["result"]["results"]


def test_a_heartbeat_keeps_the_lease_alive():
    store, clock = resume.MemoryStore(), Clock()

    seen = []

    def long_step(step, earlier, attempt, heartbeat):
        for _ in range(3):
            clock.now += 50
            seen.append((heartbeat(), run(store, Model(), clock, owner="w2")["error"]))
        return 1
    assert run(store, long_step, clock)["ok"] and seen == [(True, "leased")] * 9


def test_a_step_that_keeps_failing_stops_the_package_and_keeps_no_message():
    store, events, seen = resume.MemoryStore(), [], []

    def fails(step, earlier, attempt, heartbeat):
        seen.append(attempt)
        raise ValueError("private case text")
    result = run(store, fails, Clock(), on_event=lambda n, d: events.append((n, d)))
    record = store.get("t1", "c1", "p1")[0]
    assert result["error"] == "stopped" and seen == [1, 2, 3]
    assert record["state"] == "stopped" and record["reason"].startswith("cannot decide") and "ValueError" in record["reason"]
    assert "private" not in repr(events) + repr(record)
    assert run(store, Model(), Clock())["error"] == "stopped"
    assert resume.resumable(store, "t1", "c1", 10**9) == []


def test_a_failure_then_success_is_fine():
    def flaky(step, earlier, attempt, heartbeat):
        if attempt < 3:
            raise TimeoutError
        return attempt
    assert run(resume.MemoryStore(), flaky, Clock())["results"] == [3, 3, 3]


def test_a_step_that_keeps_killing_the_process_still_stops():
    store, clock, calls = resume.MemoryStore(), Clock(), []

    def kills(*a):
        calls.append(1)
        raise Crash
    for _ in range(3):
        with pytest.raises(Crash):
            run(store, kills, clock)
    assert run(store, kills, clock)["error"] == "stopped" and len(calls) == 3


@pytest.mark.parametrize("value", [object(), float("nan"), "x" * resume.MAX_RESULT])
def test_an_unusable_result_fails_the_package(value):
    store = resume.MemoryStore()
    assert run(store, lambda *a: value, Clock())["error"] == "failed"
    assert store.get("t1", "c1", "p1")[0]["state"] == "failed"
    assert run(store, Model(), Clock())["error"] == "failed"


def test_events_carry_no_results():
    events = []
    run(resume.MemoryStore(), lambda *a: "private answer", Clock(), on_event=lambda n, d: events.append((n, d)))
    assert [n for n, _ in events] == ["step.started", "step.saved"] * 3 + ["package.closed"]
    assert "private" not in repr(events)


def test_tenants_and_cases_never_share_state():
    store, model = resume.MemoryStore(), Model()
    run(store, model, Clock())
    for tenant, case in (("t2", "c1"), ("t1", "c2")):
        resume.run_package(store, tenant, case, "p1", STEPS, model, owner="w1", clock=Clock())
    assert len(model.calls) == 9
    assert list(store.packages("t1", "c1")) == ["p1"] and store.packages("t3", "c1") == {}


def test_a_step_cannot_change_the_saved_inputs_or_results():
    def rude(step, earlier, attempt, heartbeat):
        step["inputs"]["x"] = 1
        earlier.append("junk")
        return 1
    assert run(resume.MemoryStore(), rude, Clock(), steps=[{"name": "a", "inputs": {}}, {"name": "b", "inputs": {}}])["results"] == [1, 1]


@pytest.mark.parametrize("kw", [{"owner": ""}, {"steps": []}, {"steps": STEPS + [STEPS[0]]}, {"steps": [{"name": "a"}]},
                                {"steps": [{"name": "a", "inputs": object()}]}, {"lease_seconds": 0}, {"max_attempts": 11},
                                {"max_attempts": 0}])
def test_bad_requests_run_nothing(kw):
    model = Model()
    assert run(resume.MemoryStore(), model, Clock(), **kw)["error"] == "bad_request" and model.calls == []


def test_a_broken_store_is_reported_not_raised():
    class Broken(resume.MemoryStore):
        def load_result(self, *a):
            raise OSError("down")
    model = Model()
    assert run(Broken(), model, Clock())["error"] == "store" and model.calls == []


def test_the_memory_store_refuses_a_stale_version_and_keeps_the_first_result():
    store = resume.MemoryStore()
    assert store.put("t", "c", "p", {"n": 1}, 0) is True
    assert store.put("t", "c", "p", {"n": 2}, 0) is False and store.get("t", "c", "p") == ({"n": 1}, 1)
    assert store.save_result("t", "c", "k", "first") == "first"
    assert store.save_result("t", "c", "k", "second") == "first" and store.load_result("t", "c", "k") == "first"


def test_a_refused_write_while_running_means_the_lease_is_lost():
    class Refuses(resume.MemoryStore):
        puts = 0

        def put(self, *a):
            self.puts += 1
            return super().put(*a) if self.puts == 1 else False
    model = Model()
    assert run(Refuses(), model, Clock())["error"] == "lease_lost" and model.calls == []


def test_a_closed_package_holds_no_lease():
    store = resume.MemoryStore()
    run(store, Model(), Clock())
    record = store.get("t1", "c1", "p1")[0]
    assert record["owner"] is None and record["lease_until"] == 0


def test_the_result_saved_first_is_the_one_returned():
    class Beaten(resume.MemoryStore):
        def save_result(self, tenant, case, key, text):
            super().save_result(tenant, case, key, '"theirs"')
            return super().save_result(tenant, case, key, text)
    assert run(Beaten(), lambda *a: "mine", Clock())["results"] == ["theirs"] * 3
