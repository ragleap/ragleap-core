"""Strategy ladder (#2157): boundaries and counts that a mutation run showed no test was checking. Adds tests only."""
from core.court import strategies as S
from tests.test_court_strategies import Log, nxt, registry, strat, stuck_log

NOTHING = "Nothing was recorded as missing or unanswered, so the log does not say which data would settle the case."


def only_no_fit():
    """A registry whose only strategy fits no current signal, so a stuck case ends `exhausted` and the report is built."""
    return registry(strat("only", fits=["failed_checks"]))


def chosen(log, sid, signals=("no_gain",)):
    log.add("note", "", {"ladder": "chosen", "strategy": sid, "signals": list(signals)})


# ---------------------------------------------------------------- limits at their edges

def test_a_registry_holds_at_most_one_hundred_strategies():
    assert S.MAX_STRATEGIES == 100
    assert S.validate_registry(registry(*[strat("s%d" % i) for i in range(100)]))["ok"] is True
    assert S.validate_registry(registry(*[strat("s%d" % i) for i in range(101)])) == {"ok": False, "error": "too_big", "what": "strategies", "limit": 100}


def test_at_most_one_thousand_ids_of_one_kind_can_be_registered():
    assert S.MAX_REGISTERED == 1000
    assert S.validate_strategy(strat("x"), {"templates": ["t%d" % i for i in range(1000)]})["ok"] is True
    assert S.validate_strategy(strat("x"), {"templates": ["t%d" % i for i in range(1001)]}) == {"ok": False, "error": "bad_registered"}


def test_an_unknown_field_name_is_cut_to_forty_characters_in_the_answer():
    out = S.validate_strategy(dict(strat("x"), **{"f" * 60: 1}))
    assert out == {"ok": False, "error": "unknown_field", "field": "f" * 40}


def test_the_report_shows_at_most_twenty_missing_items_of_at_most_three_hundred_characters():
    assert (S.MAX_SHOWN, S.MAX_CUT, S.MAX_TRIED, S.MAX_CHECKED) == (20, 300, 50, 200)
    log = stuck_log()
    log.add("note", "", {"missing": ["item %d" % i for i in range(25)]})
    missing = nxt(log.records, only_no_fit())["report"]["settle"]["missing"]
    assert missing == ["item %d" % i for i in range(20)]
    log = stuck_log()
    log.add("note", "", {"missing": ["item %d" % i for i in range(19)]})
    log.add("note", "", {"missing": ["y" * 301, "late item"]})
    missing = nxt(log.records, only_no_fit())["report"]["settle"]["missing"]
    assert len(missing) == 20 and missing[-1] == "y" * 300                      # the 20th fits, cut to 300; the next one does not fit
    log = stuck_log()
    log.add("note", "", {"missing": ["x" * 300]})
    assert nxt(log.records, only_no_fit())["report"]["settle"]["missing"] == ["x" * 300]


def test_the_report_lists_at_most_fifty_strategies_that_were_tried():
    reg = registry(*[strat("s%02d" % i) for i in range(51)])
    log = stuck_log()
    for i in range(51):
        chosen(log, "s%02d" % i, ["no_gain", "stop_splitting"])
    out = nxt(log.records, reg)
    assert out["outcome"] == "exhausted" and len(out["report"]["tried"]) == 50 and out["report"]["tried"][0]["strategy"] == "s00"
    assert len(out["entries"][0]["payload"]["tried"]) == 50


# ---------------------------------------------------------------- how often each strategy was used

def test_the_number_of_uses_counts_only_the_same_strategy():
    reg = registry(strat("a", fits=["no_gain", "stop_splitting"], max_uses=3), strat("b", fits=["no_gain"]), strat("c", fits=["no_gain"]))
    log = stuck_log()
    for sid in ("b", "c", "a"):
        chosen(log, sid)                                                     # tried on the signal no_gain only: the situation has changed since
    out = nxt(log.records, reg)
    assert out["outcome"] == "chosen" and out["strategy"]["id"] == "a" and out["use"] == 2
    assert "use 2 of 3" in out["reason"] and out["entries"][0]["payload"]["use"] == 2


def test_the_report_numbers_each_use_of_a_strategy_by_that_strategy_alone():
    reg = registry(strat("a", fits=["no_gain", "stop_splitting"]), strat("b", fits=["no_gain", "stop_splitting"]), strat("c", fits=["no_gain", "stop_splitting"]))
    log = stuck_log()
    for sid in ("b", "c", "a"):
        chosen(log, sid, ["no_gain", "stop_splitting"])
    out = nxt(log.records, reg)
    assert out["outcome"] == "exhausted"
    assert [(t["strategy"], t["use"]) for t in out["report"]["tried"]] == [("b", 1), ("c", 1), ("a", 1)]
    twice = registry(strat("a", fits=["failed_checks"], max_uses=3), strat("b", fits=["failed_checks"], max_uses=3))
    log = stuck_log()
    for sid in ("a", "b", "a"):
        chosen(log, sid)
    out = nxt(log.records, twice)
    assert [(t["strategy"], t["use"]) for t in out["report"]["tried"]] == [("a", 1), ("b", 1), ("a", 2)]


# ---------------------------------------------------------------- what the report says

def test_the_report_says_the_log_does_not_name_the_missing_data_only_when_neither_is_recorded():
    log = stuck_log()
    says = nxt(log.records, only_no_fit())["report"]["says"]
    assert NOTHING in says and "No vote was recorded, so no possibility can be ranked." in says
    log = stuck_log()
    log.add("note", "", {"missing": ["the original file"]})
    out = nxt(log.records, only_no_fit())
    assert NOTHING not in out["report"]["says"] and out["report"]["settle"]["missing"] == ["the original file"] and out["report"]["settle"]["unanswered"] == []
    log = Log()
    log.unanswered()
    out = nxt(log.records, only_no_fit())
    assert out["outcome"] == "exhausted" and out["report"]["settle"]["missing"] == [] and out["report"]["settle"]["unanswered"] != []
    assert NOTHING not in out["report"]["says"]


# ---------------------------------------------------------------- what the log may hold

def test_a_value_is_plain_only_if_the_log_can_hold_it():
    for good in (None, True, 1, 2.5, "x", [], {}, [None, 1, "a", {"k": [1]}], {"a": None}):
        assert S._plain(good) is True, good
    for bad in (object(), b"x", (1, 2), {1, 2}, {1: 2}, {"a": {1: 2}}, [object()], {"a": b"x"}, [(1,)], {None: 1}, lambda: 1):
        assert S._plain(bad) is False, bad
    deep = [1]
    for _ in range(S.MAX_DEPTH):
        deep = [deep]
    assert S._plain(deep) is False and S._plain([[[1]]]) is True
