"""Live feed, alerts and replay (#2081 part 2)."""
import json
import threading

import pytest

from core.court import live_feed as lf, observe


class Clock:
    now = 0

    def __call__(self):
        self.now += 1
        return self.now


def bus(**kw):
    return observe.Bus(Clock(), enabled=True, **kw)


def yes(viewer, tenant, case):
    return True


def feed_of(b, **kw):
    kw.setdefault("may_read", yes)
    result = lf.open_feed(b, "t", "c", "ana", **kw)
    assert result["ok"], result
    return result["feed"]


def ids(frames):
    return [int(f.split("\n")[0].rsplit(":", 1)[-1]) for f in frames if f.startswith("id:") and "\nevent: reset\n" not in f]


def cursor(frame):
    return frame.split("\n")[0][4:]


def test_a_frame_is_plain_sse_with_the_event_as_one_json_line():
    b = bus()
    b.publish("t", "c", "spawn", agent="a", package="p")
    frame = lf.encode(b.events("t", "c")[0])
    head, kind, data, end = frame.split("\n")[:4]
    assert (head, kind) == ("id: 1", "event: spawn") and frame.endswith("\n\n") and end == ""
    assert json.loads(data[len("data: "):])["agent"] == "a" and frame.count("\n") == 4


@pytest.mark.parametrize("event", [None, {}, {"kind": "spawn\nevent: evil", "id": 1}, {"kind": "spawn", "id": "1"},
                                   {"kind": "spawn", "id": True}, {"kind": "gossip", "id": 1}])
def test_a_bad_event_gives_no_frame(event):
    assert lf.encode(event) is None


def test_last_event_id_accepts_new_cursors_and_legacy_plain_digits():
    assert lf.parse_last_event_id(None) == lf.parse_last_event_id("") == {"ok": True, "id": 0}
    assert lf.parse_last_event_id("42") == {"ok": True, "id": 42}
    generation = "a" * 32
    assert lf.parse_last_event_id(generation + ":42") == {"ok": True, "generation": generation, "id": 42}
    for bad in ("-1", "4 2", "4\n2", "1e3", "١٢", "9" * 13, 5, "abc", generation + ":",
                generation + ":42\n", generation + ":" + "9" * 13, "g" * 32 + ":1", generation + ":1:2"):
        assert lf.parse_last_event_id(bad) == {"ok": False, "error": "bad_last_event_id"}


def test_a_new_viewer_sees_what_happened_and_then_what_happens():
    b = bus()
    b.publish("t", "c", "spawn", agent="a")
    b.publish("t", "c", "spawn", agent="b")
    feed = feed_of(b)
    assert ids(feed.poll()["frames"]) == [1, 2]
    b.publish("t", "c", "stop", agent="a")
    assert ids(feed.poll()["frames"]) == [3]
    assert feed.poll() == {"ok": True, "frames": [lf.KEEPALIVE], "last_id": 3}


def test_after_a_dropped_connection_nothing_is_missed_or_repeated():
    b = bus()
    for _ in range(5):
        b.publish("t", "c", "stop", agent="a")
    first = feed_of(b)
    frames = first.poll(limit=3)["frames"]
    seen = ids(frames)
    first.close()
    b.publish("t", "c", "stop", agent="a")
    second = feed_of(b, last_event_id=cursor(frames[-1]))
    assert seen == [1, 2, 3] and ids(second.poll()["frames"]) == [4, 5, 6]


@pytest.mark.parametrize("old_sequence,new_count", [(5, 1), (2, 2), (2, 5)])
def test_reconnect_after_restart_replays_new_generation_even_after_ids_catch_up(old_sequence, new_count):
    old = bus()
    for _ in range(old_sequence):
        old.publish("t", "c", "spawn")
    last = cursor(feed_of(old).poll()["frames"][-1])
    new = bus()
    for _ in range(new_count):
        new.publish("t", "c", "error")
    feed = feed_of(new, last_event_id=last)
    out = feed.poll()
    assert "\nevent: reset\n" in out["frames"][0]
    assert ids(out["frames"]) == list(range(1, new_count + 1))
    assert out["last_id"] == new_count
    assert lf.parse_last_event_id(cursor(out["frames"][0]))["id"] == 0
    assert feed.poll()["frames"] == [lf.KEEPALIVE]
    resumed = feed_of(new, last_event_id=cursor(out["frames"][-1]))
    assert resumed.poll()["frames"] == [lf.KEEPALIVE]


def test_legacy_cursor_ahead_of_new_sequence_recovers():
    b = bus()
    b.publish("t", "c", "error")
    out = feed_of(b, last_event_id="5").poll()
    assert "\nevent: reset\n" in out["frames"][0]
    assert ids(out["frames"]) == [1]


def test_connected_viewer_recovers_after_case_eviction_even_when_ids_catch_up():
    b = bus(max_cases=1, max_events=2)
    b.publish("t", "c", "spawn")
    feed = feed_of(b)
    assert ids(feed.poll()["frames"]) == [1]
    b.publish("t", "another_case", "spawn")
    assert feed.poll()["frames"] == [lf.KEEPALIVE]
    for _ in range(3):
        b.publish("t", "c", "error")
    out = feed.poll(limit=1)
    assert "\nevent: reset\n" in out["frames"][0]
    assert out["frames"][1].startswith("event: gap")
    assert ids(out["frames"]) == [2]
    assert ids(feed.poll()["frames"]) == [3]
    assert feed.poll()["frames"] == [lf.KEEPALIVE]


def test_reset_is_sent_even_when_no_events_match_filters():
    old = bus()
    old.publish("t", "c", "spawn")
    last = cursor(feed_of(old).poll()["frames"][0])
    new = bus()
    new.publish("t", "c", "error", agent="other")
    feed = feed_of(new, last_event_id=last, agent="mine")
    out = feed.poll()
    assert len(out["frames"]) == 1 and "\nevent: reset\n" in out["frames"][0]
    assert out["last_id"] == 1
    assert feed.poll()["frames"] == [lf.KEEPALIVE]


def test_filters_by_agent_package_and_side():
    b = bus()
    b.publish("t", "c", "spawn", agent="a", package="p", side="for")
    b.publish("t", "c", "spawn", agent="z", package="q", side="against")
    assert ids(feed_of(b, agent="a").poll()["frames"]) == [1]
    assert ids(feed_of(b, package="q").poll()["frames"]) == [2]
    assert ids(feed_of(b, side="against").poll()["frames"]) == [2]
    b.publish("t", "c", "spawn", agent="a", package="p")
    live = feed_of(b, agent="z")
    b.publish("t", "c", "stop", agent="a")
    b.publish("t", "c", "stop", agent="z")
    assert ids(live.poll()["frames"]) == [2, 5]


def test_a_viewer_who_may_not_read_gets_the_same_refusal_as_for_a_missing_case():
    b = bus()
    b.publish("t", "c", "spawn", agent="a")
    denied = lf.open_feed(b, "t", "c", "eve", lambda *a: False)
    missing = lf.open_feed(b, "t", "nope", "eve", lambda *a: False)
    assert denied == missing == {"ok": False, "error": "forbidden"}
    for bad in (lambda *a: 1, lambda *a: "yes", lambda *a: None, lambda *a: 1 / 0):
        assert lf.open_feed(b, "t", "c", "eve", bad) == {"ok": False, "error": "forbidden"}
    assert lf.open_feed(observe.Bus(Clock()), "t", "c", "ana", yes) == {"ok": False, "error": "forbidden"}


def test_the_role_is_asked_again_on_every_poll_and_a_revoked_viewer_is_cut_off():
    b, allowed = bus(), [True]
    b.publish("t", "c", "spawn", agent="a")
    feed = feed_of(b, may_read=lambda *a: allowed[0])
    assert feed.poll()["ok"]
    allowed[0] = False
    b.publish("t", "c", "stop", agent="a")
    assert feed.poll() == {"ok": False, "error": "forbidden"}
    assert feed.poll() == {"ok": False, "error": "closed"}
    assert b.publish("t", "c", "stop", agent="a")["ok"]


def test_the_roles_function_gets_the_viewer_the_tenant_and_the_case():
    seen = []
    b = bus()
    lf.open_feed(b, "t", "c", "ana", lambda *a: seen.append(a) or True)
    assert seen == [("ana", "t", "c")]


def test_a_viewer_who_fell_behind_the_bounded_bus_is_told_which_ids_were_lost():
    b = bus(max_events=3)
    for _ in range(6):
        b.publish("t", "c", "stop", agent="a")
    out = feed_of(b).poll()
    assert out["frames"][0].startswith("event: gap")
    assert json.loads(out["frames"][0].split("data: ")[1]) == {"missed_from": 1, "missed_to": 3}
    assert ids(out["frames"]) == [4, 5, 6]
    later = feed_of(b, last_event_id="4")
    assert ids(later.poll()["frames"]) == [5, 6] and not later.poll()["frames"][0].startswith("event: gap")


def test_a_big_backlog_is_sent_in_pieces_and_memory_does_not_grow():
    b = bus()
    for _ in range(250):
        b.publish("t", "c", "stop", agent="a")
    feed = feed_of(b)
    first, second, third = (ids(feed.poll()["frames"]) for _ in range(3))
    assert (len(first), len(second), len(third)) == (100, 100, 50) and first + second + third == list(range(1, 251))
    assert not hasattr(feed, "_buffer")


def test_wait_wakes_when_something_is_published_and_refuses_odd_timeouts():
    b = bus()
    feed = feed_of(b)
    assert feed.wait(0) is False
    b.publish("t", "c", "stop", agent="a")
    assert feed.wait(0) is True and feed.wait(0) is False
    assert feed.wait(-1) is False and feed.wait("5") is False and feed.wait(61) is False


@pytest.mark.parametrize("limit", [0, 101, True, "5"])
def test_a_bad_poll_limit_is_refused(limit):
    assert feed_of(bus()).poll(limit=limit) == {"ok": False, "error": "bad_request"}


@pytest.mark.parametrize("kw", [{"last_event_id": "x"}, {"agent": "a b"}, {"may_read": None}])
def test_bad_requests_to_open_a_feed(kw):
    kw.setdefault("may_read", yes)
    assert lf.open_feed(bus(), "t", "c", "ana", **kw)["ok"] is False


def test_closing_ends_the_subscription_and_other_cases_stay_out():
    b = bus()
    feed = feed_of(b)
    b.publish("t", "other", "stop", agent="a")
    feed.close()
    b.publish("t", "c", "stop", agent="a")
    assert feed.poll()["error"] == "closed" and b.events("t", "c")[0]["id"] == 1


def test_many_threads_publishing_and_one_viewer_see_every_event_once_in_order():
    b = bus()
    feed = feed_of(b)

    def work():
        for _ in range(50):
            b.publish("t", "c", "stop", agent="a")
    threads = [threading.Thread(target=work) for _ in range(4)]
    seen = []
    for t in threads:
        t.start()
    while any(t.is_alive() for t in threads):
        seen += ids(feed.poll()["frames"])
    for t in threads:
        t.join()
    for _ in range(5):
        seen += ids(feed.poll()["frames"])
    assert seen == list(range(1, 201))


def sample():
    b = bus()
    p = lambda kind, **kw: b.publish("t", "c", kind, **kw)
    p("spawn", agent="chief")
    p("spawn", agent="w", parent_agent="chief", package="p1")
    p("model_call_end", agent="w", package="p1", tokens_in=80, tokens_out=10)
    p("spawn", agent="x", parent_agent="chief", package="p2")
    p("model_call_end", agent="x", package="p2", tokens_in=10, tokens_out=0)
    p("checkpoint", package="p2", status="package.closed")
    p("error", agent="w", package="p1")
    return b.events("t", "c")


def test_budget_alerts_warn_before_the_limit_and_again_at_it():
    events = sample()
    assert lf.alerts(events, 0, case_budget=1000)["alerts"] == []
    assert lf.alerts(events, 0, case_budget=110)["alerts"] == [{"alert": "budget_nearly_spent", "scope": "case", "used": 100, "limit": 110}]
    assert lf.alerts(events, 0, case_budget=100)["alerts"][0]["alert"] == "budget_spent"
    pb = lf.alerts(events, 0, package_budgets={"p1": 100, "p2": 11, "p3": 5})["alerts"]
    assert [(a["scope"], a["alert"]) for a in pb] == [("p1", "budget_nearly_spent"), ("p2", "budget_nearly_spent")]
    assert lf.alerts(events, 0, case_budget=125, warn_at=0.9)["alerts"] == []


def test_a_package_that_is_open_and_quiet_is_stalled_but_a_closed_one_is_not():
    events = sample()
    last_p1 = max(e["at"] for e in events if e.get("package") == "p1")
    quiet = lf.alerts(events, last_p1 + 10, stall_after=10)["alerts"]
    assert quiet == [{"alert": "package_stalled", "scope": "p1", "idle": 10}]
    assert lf.alerts(events, last_p1 + 9, stall_after=10)["alerts"] == []
    assert lf.alerts(events, last_p1 + 10)["alerts"] == []


@pytest.mark.parametrize("status", ["package.closed", "package.stopped", "package.failed"])
def test_terminal_packages_are_not_reported_as_stalled(status):
    b = bus()
    def publish(kind, **kw):
        return b.publish("t", "c", kind, **kw)

    publish("spawn", agent="worker", package="p1")
    publish("model_call_end", agent="worker", package="p1", tokens_in=10, tokens_out=0)
    publish("checkpoint", package="p1", status=status)
    events = b.events("t", "c")
    last_p1 = max(e["at"] for e in events if e.get("package") == "p1")

    assert lf.alerts(events, last_p1 + 10, stall_after=10)["alerts"] == []


@pytest.mark.parametrize("kw", [{"case_budget": 0}, {"case_budget": True}, {"package_budgets": {"p": 0}}, {"warn_at": 1},
                                {"warn_at": 0}, {"stall_after": 0}, {"package_budgets": []}])
def test_bad_alert_settings_are_refused(kw):
    assert lf.alerts([], 0, **kw) == {"ok": False, "error": "bad_request"}
    assert lf.alerts("x", 0)["ok"] is False and lf.alerts([], "0")["ok"] is False


def test_replay_shows_the_case_after_any_number_of_events():
    events = sample()
    start, mid, end = (lf.replay_at(events, n) for n in (0, 3, len(events)))
    assert start["event"] is None and start["tree"] == [] and start["totals"]["tokens"] == 0
    assert mid["event"]["id"] == 3 and mid["totals"]["tokens"] == 90 and [n["agent"] for n in mid["tree"]] == ["chief", "w"]
    assert end["totals"]["tokens"] == 100 and end["totals"]["errors"] == 1
    assert [lf.replay_at(events, n)["ok"] for n in (-1, len(events) + 1, True)] == [False] * 3
    assert lf.replay_at(events * 800, 0)["ok"] is False and lf.replay_at("x", 0)["ok"] is False


def test_the_timeline_keeps_running_totals():
    lines = lf.timeline(sample())["lines"]
    assert [(l["id"], l["tokens"], l["calls"], l["errors"]) for l in lines] == [
        (1, 0, 0, 0), (2, 0, 0, 0), (3, 90, 1, 0), (4, 90, 1, 0), (5, 100, 2, 0), (6, 100, 2, 0), (7, 100, 2, 1)]
    assert lf.timeline([None] * 5001)["ok"] is False and lf.timeline(5)["ok"] is False


def test_a_frame_is_ascii_even_for_an_event_made_by_hand():
    frame = lf.encode({"kind": "spawn", "id": 1, "agent": "é\u2028"})
    assert frame.isascii() and frame.count("\n") == 4


def test_the_role_check_inside_poll_needs_exactly_true_and_survives_a_crashing_function():
    for bad in (lambda *a: 1, lambda *a: "yes", lambda *a: 1 / 0):
        b, state = bus(), [True]
        feed = feed_of(b, may_read=lambda *a: True if state[0] else bad(*a))
        assert feed.poll()["ok"]
        state[0] = False
        assert feed.poll() == {"ok": False, "error": "forbidden"}


def test_closing_a_feed_frees_its_place():
    b = bus(max_subscribers=1)
    first = feed_of(b)
    assert lf.open_feed(b, "t", "c", "ana", yes) == {"ok": False, "error": "forbidden"}
    first.close()
    assert lf.open_feed(b, "t", "c", "ana", yes)["ok"]


def test_a_missing_role_function_is_a_bad_request_not_a_denial():
    assert lf.open_feed(bus(), "t", "c", "ana", None) == {"ok": False, "error": "bad_request"}


def test_alerts_fire_exactly_at_the_warning_line_and_in_a_fixed_order():
    events = sample()
    assert lf.alerts(events, 0, case_budget=125)["alerts"][0]["alert"] == "budget_nearly_spent"
    both = lf.alerts(events, 0, package_budgets={"p2": 11, "p1": 100})["alerts"]
    assert [a["scope"] for a in both] == ["p1", "p2"]


def test_a_package_budget_counts_tokens_in_and_out():
    b = bus()
    b.publish("t", "c", "model_call_end", agent="a", package="p", tokens_in=70, tokens_out=15)
    assert lf.alerts(b.events("t", "c"), 0, package_budgets={"p": 100})["alerts"] == [
        {"alert": "budget_nearly_spent", "scope": "p", "used": 85, "limit": 100}]
