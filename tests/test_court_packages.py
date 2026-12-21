"""AI court: work packages (core/court/packages.py): the definition, the budget sum, spawns through the control rods, results. No database."""
import ast
import copy
import itertools
import json
import pathlib
import random
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo

import pytest

from core.court import crossexam, ledger, prooflog, registry, rods, specialist_cards, strategies, tokens
from core.court import messages as M
from core.court import orchestrator as O

SOURCE = pathlib.Path(__file__).resolve().parent.parent / "core" / "court" / "packages.py"
CASE = "3f2b8c1a-5d4e-4f6a-8b7c-9d0e1f2a3b4c"
T0 = datetime(2026, 12, 21, 9, 0, 0, tzinfo=timezone.utc)
MICRO = timedelta(microseconds=1)
NOW, END = T0.isoformat(), (T0 + timedelta(minutes=30)).isoformat()
TOTAL = 10_000
FIELDS = frozenset({"documents", "internet", "numbers"})
TOOLS = frozenset({"ledger_read", "quote_find"})
EVIDENCE = [{"ref": "E%d" % n, "kind": "document", "source": "", "sha256": "a1" * 32, "reliability": "unknown", "length": 9} for n in range(1, 6)]
KEYS = ("id", "question", "field", "inputs", "budget", "max_depth", "deadline", "must_cite", "allowed_tools")
FORBIDDEN = {"stop", "done", "fuse", "answered", "missing", "crossexam", "ladder", "verdict"}
EMOJI = "\U0001f600"            # twelve characters in the canonical form: the largest a character can get
QUESTION = "Which page says that the barn was red?"
PLANT = "PLANTED text"          # not an id, so no form check lets it pass


def _module():
    from core.court import packages                  # imported here so that each test reports its own failure
    return packages


def package(pid="p1", **change):
    base = {"id": pid, "question": QUESTION, "field": "documents", "inputs": ["E1", "E2"], "budget": 1000, "max_depth": 2, "deadline": END,
            "must_cite": True, "allowed_tools": ["ledger_read"]}
    base.update(change)
    return base


def other(pid, **change):
    """A package whose question no other package has."""
    return package(pid, **dict({"question": "What does item %s say?" % pid}, **change))


def add(records, result, at=NOW):
    """The records after the caller wrote every entry (of this result, or of this list) to the log, chained the way prooflog._write does it."""
    entries = result if type(result) is list else result["entries"]
    records = list(records)
    for entry in copy.deepcopy(entries):
        prev, seq = records[-1]["digest"] if records else prooflog.GENESIS, len(records) + 1
        digest = prooflog.record_digest(prev, CASE, seq, entry["kind"], entry["agent"], prooflog.canonical(entry["payload"]), entry["tokens"], at)
        records.append(dict(entry, seq=seq, prev=prev, digest=digest, at=at))
    return records


def chain(records):
    """What prooflog.verify answers for these records."""
    return {"ok": True, "length": len(records), "head": records[-1]["digest"] if records else prooflog.GENESIS}


def note(**payload):
    return {"kind": "note", "agent": "clerk", "payload": payload, "tokens": 0}


def owners_of(packages):
    """A different owner for each package, so that the count for one owner plays no part."""
    return {p["id"]: "own-%d" % n for n, p in enumerate(packages) if type(p) is dict and type(p.get("id")) is str}


def define(records, *packages, owners="one each", evidence=EVIDENCE, **kw):
    args = dict(case_tokens=TOTAL, fields=FIELDS, tools=TOOLS, now=NOW)
    args.update(kw)
    return _module().define(records, chain(records), evidence, list(packages), owners_of(packages) if owners == "one each" else owners, **args)


def defined(*packages, records=(), **kw):
    r = define(list(records), *packages, **kw)
    assert r["ok"] is True, r
    return add(records, r)


def state(records, **kw):
    s = _module().state(records, chain(records), **dict(dict(case_tokens=TOTAL), **kw))
    assert s["ok"] is True, s
    return s


def ids(records, **kw):
    return sorted(state(records, **kw)["packages"])


def merged(records, **kw):
    return dict(state(records, **kw)["merged"])


def counters(s):
    return s["skipped"], s["ignored"]


def refusal(subject, codes, **more):
    return {"kind": "refusal", "agent": "", "payload": dict({"gate": "packages", "subject": subject, "codes": list(codes)}, **more), "tokens": 0}


def refused(result, *codes):
    """`define` refused for exactly these rules, and the stop can be recorded."""
    assert result["ok"] is False and result["error"] == "refused", result
    assert result["codes"] == list(codes) and result["entries"] == [refusal("define", codes)], result
    assert {p["code"] for p in result["problems"]} == set(codes) and len(result["problems"]) <= 64
    assert all(set(p) == {"code", "package"} for p in result["problems"])
    return result


def failed(result, code, **more):
    """The arguments or the log cannot be used: an error, and nothing to record."""
    assert result["ok"] is False and result["error"] == code, result
    assert "entries" not in result and "codes" not in result and "packages" not in result, result
    assert all(result[k] == v for k, v in more.items()), result
    return result


def texts(value):
    """Every text inside an answer, keys and values."""
    found, stack = [], [value]
    while stack:
        item = stack.pop()
        if type(item) is dict:
            stack.extend(list(item) + list(item.values()))
        elif type(item) is list:
            stack.extend(item)
        elif type(item) is str:
            found.append(item)
        else:
            assert type(item) in (int, bool) or item is None, type(item)
    return found


def unchecked(answer, given=()):
    """The texts of an answer that are no id, word, key, ref or time, and not one of the texts that are allowed here."""
    def fine(text):
        return not text or rods._ID.fullmatch(text) or text in given or (rods._when(text) is not None and rods._when(text).isoformat() == text)
    return [t for t in texts(answer) if not fine(t)]


# ================================================================ packages: the definition, the budget sum and merged duplicates

def test_a_package_with_the_nine_keys_becomes_one_defined_entry():                                                  # AC-1
    r = define([], package(), owners={"p1": "lead-docs"})
    assert r["ok"] is True and len(r["entries"]) == 1, r
    entry = r["entries"][0]
    key = entry["payload"]["key"]
    assert entry == {"kind": "note", "agent": "", "tokens": 0, "payload": {
        "packages": "defined", "package": "p1", "owner": "lead-docs", "key": key, "question": QUESTION, "field": "documents", "inputs": ["E1", "E2"],
        "budget": 1000, "max_depth": 2, "deadline": END, "must_cite": True, "allowed_tools": ["ledger_read"]}}
    assert len(key) == 64 and all(c in M.HEX for c in key)
    assert _module().KEYS == KEYS


def test_the_state_shows_a_counted_package_as_it_was_defined():                                                     # AC-1, D-10
    s = state(defined(package(), owners={"p1": "lead-docs"}))
    shown = s["packages"]["p1"]
    for name, value in dict(package(), owner="lead-docs").items():
        if name != "id":
            assert shown[name] == value and type(shown[name]) is type(value), name
    assert s["merged"] == {} and counters(s) == (0, 0)
    assert state([]) == dict(state([]), packages={}, merged={}, skipped=0, ignored=0)


BAD_VALUES = {
    "id": ["", "-p", ".p", "p 1", "p/1", "p\n", "x" * 65, "\u0440" + "1", 5, None, True, b"p1", ["p1"]],
    "question": ["", "   ", "\u3000", "x" * 2001, "a\nb", "a\x00b", "a\u202eb", "\ud800", 5, None, [QUESTION]],
    "field": ["", "Documents", "1documents", "docu ments", "x" * 49, 5, None, ["documents"]],
    "inputs": ["E1", ("E1",), {"E1": 1}, None, 5, ["E1", "E1"], ["C1"], ["e1"], ["E0"], ["E01"], ["E"], ["E\u0661"], ["E1 "], [1], [None], [["E1"]]],
    "budget": [0, -1, True, 1.0, "1000", None, [1000]],
    "max_depth": [0, -1, True, 2.0, "2", None],
    "deadline": ["", "2026-12-21", "2026-12-21T09:30:00", "tomorrow", "0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-14:00", 5, None, T0.timestamp()],
    "must_cite": [False, 1, "yes", None, []],
    "allowed_tools": ["ledger_read", ("ledger_read",), None, 5, ["ledger_read", "ledger_read"], ["Ledger"], [""], [5], [None], {"ledger_read": 1}],
}


@pytest.mark.parametrize("name", KEYS)
def test_each_way_a_key_can_be_wrong_is_refused_with_its_name(name):                                                 # AC-1
    assert define([], package())["ok"] is True
    owners = {"p1": "own-0", **{v: "own-0" for v in BAD_VALUES["id"] if type(v) is str}}
    for value in BAD_VALUES[name]:
        failed(define([], package(**{name: value}), owners=owners), "bad_package", where=name)


@pytest.mark.parametrize("name", KEYS)
def test_a_missing_key_is_refused_with_its_name(name):                                                              # AC-1
    short = package()
    del short[name]
    failed(define([], short, owners={"p1": "own-0"}), "bad_package", where=name)


def test_an_extra_key_is_refused_and_so_is_a_package_that_is_not_a_dict():                                          # AC-1, T8
    for bad in (package(claim="C1"), package(priority=None), {**package(), 5: 1}, [], "p1", None, 5):
        r = failed(define([], bad, owners={"p1": "own-0"}), "bad_package")
        assert "where" not in r, r                                               # `where` is one of the nine keys, and none of them is wrong
    failed(define([], other("p0"), package(claim="C1")), "bad_package")          # one bad package refuses the whole call


def test_the_smallest_and_the_largest_values_of_each_key_are_accepted():                                            # AC-1, AC-21
    for change in (dict(id="a"), dict(id="Z" * 64), dict(id="a.b:c-d_9"), dict(id="9"), dict(question="?"), dict(question="x" * 2000), dict(inputs=[]),
                   dict(budget=1), dict(budget=TOTAL), dict(max_depth=1), dict(max_depth=3), dict(allowed_tools=[]),
                   dict(allowed_tools=["ledger_read", "quote_find"]), dict(field="numbers")):
        assert ids(defined(package(**change))) == [change.get("id", "p1")], change


def test_the_forms_are_the_forms_of_the_other_modules():                                                            # D-13
    """The private helpers this module uses are held against what the public functions of their modules accept."""
    request = dict(agent="a1", parent="orchestrator", template="reader", question=QUESTION, inputs=[], expected="x", accept="y")
    for pid in ("p1", "documents-01", "pkg.C1.quote-check", "a" * 64, "a" * 65, "_a", "a b", "\u00e9", "a\n", "0"):
        assert define([], package(pid), owners={pid: "own-0"})["ok"] is rods.spawn_payload(dict(request, package=pid))["ok"], pid
    for name in ("documents", "a", "a-b_9", "x" * 48, "x" * 49, "Documents", "9a", "", "a.b", "a\n"):
        card = specialist_cards.validate_card(
            dict(card_id="c", version=1, name="n", field=name, checker_ids=[], tool_ids=[], model_tier="small", token_cap=1, must_cite=True, leader_id="l"),
            fields=frozenset({name}), checkers=frozenset(), tools=frozenset(), leaders=frozenset({"l"}), max_tokens=5)
        good = frozenset({"documents", name}) if card else FIELDS
        assert define([], package(field=name), fields=good)["ok"] is (card is not None), name
        assert define([], package(allowed_tools=[name]), tools=good)["ok"] is (card is not None), name
    for ref in ("E1", "E12345678901", "E123456789012", "E0", "E01", "E", "C1", "e1", "E\u0661", "E1\n"):
        valid = M.validate({"v": 1, "case": CASE, "seq": 1, "from": "a", "to": "b", "kind": "objection", "evidence": [ref]})["ok"]
        r = define([], package(inputs=[ref]), evidence=[{"ref": ref}] if valid else EVIDENCE)
        assert r["ok"] is valid, ref
    for text in ("2026-12-22T00:00:00Z", "2026-12-22T00:00:00+05:30", "20261222T000000+0000", "2026-12-22", "2026-12-22T00:00:00", "x"):
        known = rods.admit_spawn([], dict(request, package="p1"), None, {"reader": "specialist"}, text)["ok"]
        assert define([], package(deadline=text))["ok"] is known, text


def test_the_helpers_of_other_modules_do_what_this_module_relies_on():
    """They are private there, so a change in their module must be seen here."""
    P = _module()
    assert all(getattr(P, name) is getattr(crossexam, name) for name in ("_dict", "_hash_ok", "_same", "_text", "_whole"))
    assert [crossexam._text(v) for v in ("a", Text("a"), None, 5)] == ["a", "", "", ""]
    assert [crossexam._dict(v) for v in ({}, {"a": 1}, {"a": 1, 5: 1}, {Text("a"): 1}, Table(a=1), [], None)] == [True, True] + [False] * 5
    assert [crossexam._whole(v, 1, 3) for v in (0, 1, 3, 4, True, 2.0, "2", Number(2))] == [False, True, True] + [False] * 5
    assert [crossexam._hash_ok(v) for v in ("a1" * 32, "a" * 63, "a" * 65, "A1" * 32, "g" * 64, Text("a1" * 32), None)] == [True] + [False] * 6
    same = [(1, 1), ("a", "a"), ({"a": [1, {"b": None}]}, {"a": [1, {"b": None}]})]
    other_ = [(True, 1), (1, True), (1.0, 1), (0, False), (Text("a"), "a"), (["a", "b"], ["b", "a"]), (["a"], ["a", "b"]), ({"a": 1, "b": 1}, {"a": 1}),
              ({}, {"a": None}), ({"a": [True]}, {"a": [1]}), (("a",), ["a"]), (None, "")]
    assert all(crossexam._same(*pair) for pair in same) and not any(crossexam._same(*pair) for pair in other_)

    assert (strategies.MAX_DEPTH, strategies.MAX_NODES) == (prooflog.MAX_DEPTH, 10_000)          # what the log can hold is not dropped

    def nested(depth):
        value = []
        for _ in range(depth - 1):
            value = [value]
        return value
    assert all(strategies._plain(v) for v in ("a", 1, 1.5, True, None, {"a": [1]}, nested(strategies.MAX_DEPTH), [0] * (strategies.MAX_NODES - 1)))
    assert not any(strategies._plain(v) for v in (Text("a"), Number(1), Table(), ("a",), {"a"}, b"a", {5: 1}, {"a": [("b",)]}, nested(strategies.MAX_DEPTH + 1),
                                                  [0] * strategies.MAX_NODES))
    assert rods._lim(None) == (rods.DEFAULTS, None) and rods._lim(None)[0] is not rods.DEFAULTS
    assert rods._lim({"max_depth": 2}) == rods._lim(rods.limits(max_depth=2)) == (dict(rods.DEFAULTS, max_depth=2), None)
    assert [rods._lim(v)[1]["error"] for v in (5, {5: 1}, {"max_depth": 0}, {"max_sleep": 1})] == ["bad_limits", "bad_limits", "bad_limit", "unknown_limit"]


@pytest.mark.parametrize("change,code", [
    (dict(field="astronomy"), "unknown_field"), (dict(allowed_tools=["ledger_read", "web_fetch"]), "unknown_tool"),
    (dict(inputs=["E1", "E6"]), "unknown_evidence"), (dict(max_depth=4), "depth_over_limit"), (dict(deadline=NOW), "deadline_passed")])
def test_each_rule_of_one_package_has_its_own_refusal(change, code):                                                 # AC-1, AC-8, AC-9
    assert define([], package())["ok"] is True
    r = refused(define([], package(**change)), code)
    assert r["problems"] == [{"code": code, "package": "p1"}]


def test_the_id_define_is_reserved():                                                                               # T9
    """It is the subject of a refused definition, so a package with this id could not be told from one."""
    failed(define([], package("define"), owners={"define": "own-0"}), "bad_package", where="id")
    assert ids(defined(package("defined"))) == ["defined"]
    entry = define([], package("p1"))["entries"][0]
    unchanged([], changed(entry, package="define"), "a package with the reserved id")


def test_a_refusal_names_every_problem_and_defines_nothing():                                                       # AC-8
    """All or nothing: the good package of the call is not defined either."""
    r = define([], other("p3"), other("p2", field="astronomy", allowed_tools=["web_fetch"]), other("p1", field="astronomy"))
    refused(r, "unknown_field", "unknown_tool")
    assert r["problems"] == [{"code": "unknown_field", "package": "p1"}, {"code": "unknown_field", "package": "p2"},
                             {"code": "unknown_tool", "package": "p2"}]
    assert ids(add([], r)) == []


def test_at_most_sixty_four_problems_are_named():                                                                   # AC-8
    many = [other("p%d" % n, field="astronomy", allowed_tools=["web_fetch"], budget=1) for n in range(40)]
    r = refused(define([], *many), "unknown_field", "unknown_tool")
    assert len(r["problems"]) == 64
    assert len(refused(define([], *many[:32]), "unknown_field", "unknown_tool")["problems"]) == 64


def test_the_same_id_twice_in_one_call_and_an_id_the_log_holds_are_refused():                                       # rule 3
    refused(define([], package("p1"), other("p1"), owners={"p1": "own-0"}), "duplicate_id")
    records = defined(package("p1"))
    refused(define(records, other("p1")), "package_exists")
    refused(define(records, package("p1")), "package_exists")                    # the very same package again
    refused(define(records, package("p1", budget=2000)), "package_exists")       # and one with more room
    records = defined(package("p2"), records=records)
    assert merged(records) == {"p2": "p1"}
    refused(define(records, other("p2")), "package_exists")                      # the id of a merged duplicate cannot be used again
    assert define(records, other("p3"))["ok"] is True


# ---------------------------------------------------------------- the budget sum

def test_the_budgets_may_add_up_to_the_case_budget_and_no_further():                                                # AC-2
    pair = [other("p1", budget=6000), other("p2", budget=4000)]
    assert ids(defined(*pair)) == ["p1", "p2"]
    refused(define([], pair[0], dict(pair[1], budget=4001)), "over_budget")
    refused(define([], *pair, case_tokens=9999), "over_budget")
    assert define([], *pair, other("p3", budget=1), case_tokens=10_001)["ok"] is True


def test_the_sum_counts_the_packages_the_log_already_holds():                                                       # AC-2
    records = defined(other("p1", budget=6000))
    assert define(records, other("p2", budget=4000))["ok"] is True
    refused(define(records, other("p2", budget=4001)), "over_budget")
    full = defined(other("p2", budget=4000), records=records)
    refused(define(full, other("p3", budget=1)), "over_budget")


def test_one_package_alone_cannot_have_more_than_the_case_budget():                                                 # AC-2, T7
    assert define([], package(budget=TOTAL))["ok"] is True
    refused(define([], package(budget=TOTAL + 1)), "over_budget")                # a rule, so the stop is recorded
    records = defined(package("p1"))                                             # also when it would only be merged
    assert define(records, package("p2", budget=TOTAL))["ok"] is True
    refused(define(records, package("p2", budget=TOTAL + 1)), "over_budget")
    entry = define(records, package("p2", budget=TOTAL + 1), case_tokens=TOTAL + 1001)["entries"][0]
    assert entry["payload"]["packages"] == "merged"
    alone = define([], package("p2", budget=TOTAL + 1), case_tokens=TOTAL + 1)["entries"][0]
    unchanged(records, alone, "a duplicate over the case budget")


def test_the_sum_is_kept_when_the_log_is_read_back():                                                               # AC-2, AC-16
    records = defined(other("p1", budget=6000))
    beyond, within = (define([], other("p2", budget=n))["entries"] for n in (4001, 4000))
    s = state(add(records, beyond))
    assert sorted(s["packages"]) == ["p1"] and counters(s) == (1, 0)
    assert ids(add(records, within)) == ["p1", "p2"]
    assert ids(add(add(records, beyond), within)) == ["p1", "p2"]                # the one that did not count used nothing
    assert ids(add(records, within), case_tokens=9999) == ["p1"]


def test_a_share_is_exact_and_always_fits():                                                                        # AC-3
    rng = random.Random(1924)
    share = _module().share
    for n in range(500):
        weights = {"p%d" % i: rng.randint(1, 50) for i in range(rng.randint(1, 12))}
        total = rng.randint(1000, 2_000_000)
        r = share(total, weights)
        assert r == {"ok": True, "budgets": tokens.allocate(total, weights)}, (n, r)
        assert sum(r["budgets"].values()) == total and all(type(v) is int and v >= 1 for v in r["budgets"].values())
        packages = [other(pid, budget=size) for pid, size in r["budgets"].items()]
        assert define([], *packages, case_tokens=total)["ok"] is True, n
        packages[rng.randrange(len(packages))]["budget"] += 1
        assert define([], *packages, case_tokens=total)["ok"] is False, n


def test_weights_that_cannot_be_shared_are_refused():                                                               # AC-3
    share = _module().share
    assert share(100, {"a": 1, "b": 2})["ok"] is True
    for bad in (None, [], {}, "ab", 5, [("a", 1)], {"a": 0}, {"a": 1, "b": 0}, {"a": -1, "b": 2}, {"a": True}, {"a": 1.5}, {"a": "1"}, {"a": None}, {5: 1},
                {"a": 1, 5: 1}, {"a": 1, None: 1}, {("a",): 1}):
        failed(share(100, bad), "bad_weights")
    assert share(3, {"a": 1, "b": 1, "c": 1})["budgets"] == {"a": 1, "b": 1, "c": 1}
    r = share(2, {"a": 1, "b": 1, "c": 1})                                       # one of them would get nothing, and no package can have a budget of 0
    failed(r, "bad_weights")
    for pid in ("p 1", "", "x" * 65, "define"):                                  # the budgets are for packages, so the keys are package ids
        failed(share(100, {"a": 1, pid: 1}), "bad_weights")


def test_the_case_budget_is_a_whole_number_up_to_the_budget_of_a_case():                                            # AC-21
    P, high = _module(), ledger.MAX_BUDGET
    records = defined(package())
    calls = [lambda n: P.share(n, {"a": 1}), lambda n: define([], package(budget=1), case_tokens=n),
             lambda n: P.state(records, chain(records), case_tokens=n)]
    for call in calls:
        assert call(high)["ok"] is True and call(1)["ok"] is True
        for bad in (0, -1, high + 1, True, 1.0, "5", None):
            failed(call(bad), "bad_budget")


# ---------------------------------------------------------------- the counts

def many(n, start=0, **change):
    return [other("p%03d" % i, budget=1, **change) for i in range(start, start + n)]


def one_owner(packages):
    return {p["id"]: "lead-docs" for p in packages}


def test_a_case_holds_sixty_four_packages_and_not_one_more():                                                       # AC-4, AC-21
    assert (O.MAX_PACKAGES, O.MAX_CHILDREN) == (64, 8)
    records = defined(*many(64))
    assert len(ids(records)) == 64
    refused(define([], *many(65)), "too_many_packages")
    refused(define(records, *many(1, 64)), "too_many_packages")
    assert define(defined(*many(63)), *many(1, 63))["ok"] is True


def test_an_owner_holds_eight_packages_and_not_one_more():                                                          # AC-4
    assert len(ids(defined(*many(8), owners=one_owner(many(8))))) == 8
    refused(define([], *many(9), owners=one_owner(many(9))), "too_many_children")
    records = defined(*many(8), owners=one_owner(many(8)))
    refused(define(records, *many(1, 8), owners=one_owner(many(1, 8))), "too_many_children")
    assert define(records, *many(1, 8), owners={"p008": "lead-net"})["ok"] is True


def test_the_two_counts_can_be_lowered_and_never_raised():                                                          # AC-4
    assert define([], *many(3), max_packages=3)["ok"] is True
    refused(define([], *many(4), max_packages=3), "too_many_packages")
    assert define([], *many(3), owners=one_owner(many(3)), max_children=3)["ok"] is True
    refused(define([], *many(4), owners=one_owner(many(4)), max_children=3), "too_many_children")
    refused(define(defined(*many(3)), *many(1, 3), max_packages=3), "too_many_packages")
    assert define([], package(), max_packages=64, max_children=8)["ok"] is True
    for bad in (dict(max_packages=65), dict(max_children=9), dict(max_packages=0), dict(max_children=0), dict(max_packages=-1), dict(max_children=-1), dict(max_packages=True),
                dict(max_children=True), dict(max_packages="3"), dict(max_children=None), dict(max_packages=3.0)):
        failed(define([], package(), **bad), "bad_count")


def test_the_two_counts_are_kept_when_the_log_is_read_back():                                                       # AC-16
    records = defined(*many(64))
    s = state(add(records, define([], *many(1, 64))["entries"]))
    assert len(s["packages"]) == 64 and "p064" not in s["packages"] and counters(s) == (1, 0)
    records = defined(*many(8), owners=one_owner(many(8)))
    s = state(add(records, define([], *many(1, 8), owners=one_owner(many(1, 8)))["entries"]))
    assert len(s["packages"]) == 8 and counters(s) == (1, 0)
    assert len(ids(add(records, define([], *many(1, 8))["entries"]))) == 9       # the same package of another owner counts


def test_a_case_holds_sixty_four_merged_ids_and_not_one_more():                                                     # AC-21
    copies = [package("q%03d" % n) for n in range(65)]
    records = defined(package("a"), *copies[:64])
    s = state(records)
    assert sorted(s["packages"]) == ["a"] and len(s["merged"]) == 64
    refused(define([], package("a"), *copies), "too_many_merged")
    refused(define(records, copies[64]), "too_many_merged")
    extra = define(defined(package("a")), copies[64])["entries"]
    s = state(add(records, extra))
    assert "q064" not in s["merged"] and counters(s) == (1, 0)


# ---------------------------------------------------------------- depth and deadline

def test_the_depth_of_a_package_is_at_most_the_depth_of_the_rods():                                                 # AC-5
    assert rods.DEFAULTS["max_depth"] == 3
    assert define([], package(max_depth=3))["ok"] is True
    refused(define([], package(max_depth=4)), "depth_over_limit")
    for limits in ({"max_depth": 5}, rods.limits(max_depth=5)):
        records = defined(package(max_depth=5), limits=limits)
        assert state(records)["packages"]["p1"]["max_depth"] == 5
        refused(define([], package(max_depth=6), limits=limits), "depth_over_limit")
    refused(define([], package(max_depth=2), limits={"max_depth": 1}), "depth_over_limit")


def test_the_answers_of_the_rods_about_limits_are_passed_on():                                                      # stable codes
    failed(define([], package(), limits={"max_depth": 0}), "bad_limit", name="max_depth")
    failed(define([], package(), limits={"max_sleep": 1}), "unknown_limit")
    failed(define([], package(), limits=5), "bad_limits")


class Number(int):
    """A number subclass that behaves: only the exact type gives it away."""


class Table(dict):
    """The same for a dict."""


def test_the_limits_hold_only_values_of_exact_types():                                                              # T13
    good = {"max_depth": 3}
    assert define([], package(), limits=good)["ok"] is True
    for bad in (Table(good), {"max_depth": Number(3)}, {Text("max_depth"): 3}, {"ok": True, "limits": Table(good)}, {"ok": True, "limits": {"max_depth": Number(3)}}):
        failed(define([], package(), limits=bad), "bad_limits")


def test_a_deadline_is_later_than_now():                                                                            # AC-6
    for later in (MICRO, timedelta(days=400)):
        assert define([], package(deadline=(T0 + later).isoformat()))["ok"] is True
    for early in (timedelta(0), -MICRO):
        refused(define([], package(deadline=(T0 + early).isoformat())), "deadline_passed")
    refused(define([], package(deadline="2026-12-21T10:30:00+02:00")), "deadline_passed")      # compared as moments, not as text
    assert define([], package(deadline="2026-12-21T08:30:00-02:00"))["ok"] is True


def test_a_deadline_is_stored_in_utc():                                                                             # contract
    for text, stored in (("2026-12-21T12:30:00+02:00", "2026-12-21T10:30:00+00:00"), ("2026-12-21T10:30:00Z", "2026-12-21T10:30:00+00:00")):
        records = defined(package(deadline=text))
        assert records[0]["payload"]["deadline"] == stored == state(records)["packages"]["p1"]["deadline"]


def test_now_is_an_aware_time():                                                                                    # AC-6
    assert define([], package(), now=T0) == define([], package(), now=NOW) == define([], package(), now="2026-12-21T10:00:00+01:00")
    assert define([], package(), now=T0)["ok"] is True
    for bad in (None, "", "2026-12-21", "2026-12-21T09:00:00", T0.replace(tzinfo=None), 5, True, T0.date()):
        failed(define([], package(), now=bad), "bad_now")


class Zone(tzinfo):
    """A time zone of the caller: here it works, but its code could do anything."""

    def utcoffset(self, moment):
        return timedelta(0)

    def dst(self, moment):
        return timedelta(0)


class Moment(datetime):
    """A datetime subclass that behaves."""


class Offset(ZoneInfo):
    """A ZoneInfo subclass that behaves."""


def test_the_time_zone_of_now_is_one_of_the_standard_library():                                                     # T14
    for good in (T0.astimezone(ZoneInfo("UTC")), T0.astimezone(timezone(timedelta(hours=-5)))):
        assert define([], package(), now=good)["ok"] is True
    for bad in (T0.replace(tzinfo=Zone()), T0.replace(tzinfo=Offset("UTC")), Moment(2026, 12, 21, 9, tzinfo=timezone.utc), Text(NOW)):
        assert rods._when(bad) == T0                                             # the rods would take it
        failed(define([], package(), now=bad), "bad_now")


# ---------------------------------------------------------------- merged duplicates

def test_the_same_question_and_inputs_are_one_package():                                                            # AC-11
    for question, inputs in ((QUESTION, ["E1", "E2"]), (QUESTION.upper(), ["E1", "E2"]), ("  Which page  says that the\u00a0barn was red ", ["E1", "E2"]),
                             (QUESTION, ["E2", "E1"]), ("\uff37hich page says that the barn was red?!", ["E2", "E1"])):
        question = question.replace("\u00a0", " ")
        records = defined(package("p1"), package("p2", question=question, inputs=inputs))
        assert ids(records) == ["p1"] and merged(records) == {"p2": "p1"}, question
        assert merged(defined(package("p2", question=question, inputs=inputs), records=defined(package("p1")))) == {"p2": "p1"}


def test_another_input_or_another_question_is_another_package():                                                    # AC-11
    for change in (dict(inputs=["E1"]), dict(inputs=["E1", "E3"]), dict(inputs=["E1", "E2", "E3"]), dict(inputs=[]),
                   dict(question="Which page says that the barn was blue?")):
        records = defined(package("p1"), package("p2", **change))
        assert ids(records) == ["p1", "p2"] and merged(records) == {}, change


def test_a_merged_entry_names_both_ids_the_owner_and_what_differs():                                                # AC-11
    later = (T0 + timedelta(hours=2)).isoformat()
    second = package("p2", field="numbers", budget=700, max_depth=1, deadline=later, allowed_tools=[])
    r = define([], package("p1"), second, owners={"p1": "lead-docs", "p2": "lead-net"})
    first, entry = r["entries"]
    differs = entry["payload"]["differs"]
    assert entry == {"kind": "note", "agent": "", "tokens": 0, "payload": {
        "packages": "merged", "package": "p2", "owner": "lead-net", "into": "p1", "key": first["payload"]["key"], "differs": differs}}
    assert sorted(differs) == ["allowed_tools", "budget", "deadline", "field", "max_depth"]
    kept = state(add([], r))["packages"]["p1"]
    assert (kept["owner"], kept["budget"], kept["deadline"], kept["field"], kept["max_depth"]) == ("lead-docs", 1000, END, "documents", 2)
    assert define([], package("p1"), package("p2"))["entries"][1]["payload"]["differs"] == []
    assert define([], package("p1"), package("p2", budget=999))["entries"][1]["payload"]["differs"] == ["budget"]
    assert define([], package("p1"), package("p2", deadline="2026-12-21T10:30:00+01:00"))["entries"][1]["payload"]["differs"] == []


def test_the_field_does_not_make_another_package():                                                                 # AC-11
    records = defined(package("p1"), package("p2", field="numbers"))
    assert ids(records) == ["p1"] and merged(records) == {"p2": "p1"}


def test_inputs_are_stored_by_number_and_tools_by_name():                                                           # T10
    rows, tools = [{"ref": "E%d" % n} for n in (2, 10, 100)], frozenset({"b-tool", "a-tool", "c-tool"})
    r = define([], package(inputs=["E100", "E2", "E10"], allowed_tools=["c-tool", "a-tool", "b-tool"]), evidence=rows, tools=tools)
    payload = r["entries"][0]["payload"]
    assert payload["inputs"] == ["E2", "E10", "E100"] and payload["allowed_tools"] == ["a-tool", "b-tool", "c-tool"]
    shown = state(add([], r))["packages"]["p1"]
    assert (shown["inputs"], shown["allowed_tools"]) == (payload["inputs"], payload["allowed_tools"])
    unchanged([], changed(r["entries"][0], inputs=["E10", "E100", "E2"]), "inputs in the order of text")
    unchanged([], changed(r["entries"][0], allowed_tools=["b-tool", "a-tool", "c-tool"]), "tools out of order")


def test_what_differs_never_names_the_question_the_inputs_or_the_id():                                              # T10
    records = defined(package("p1", allowed_tools=["ledger_read", "quote_find"]))
    r = define(records, package("p2", question=QUESTION.upper(), inputs=["E2", "E1"], allowed_tools=["quote_find", "ledger_read"], budget=5, field="numbers"))
    entry = r["entries"][0]
    assert entry["payload"]["differs"] == ["field", "budget"]                    # in the order of the nine keys
    for name, differs in {"question": ["question"], "inputs": ["inputs"], "id": ["id"], "must_cite": ["must_cite"], "twice": ["budget", "budget"],
                          "order": ["budget", "field"], "None": None}.items():
        unchanged(records, changed(entry, differs=differs), name)


def test_the_smallest_id_is_kept_whatever_the_order_of_the_list():                                                  # AC-11
    group = [package("b", budget=30), package("a", budget=20), package("c", budget=10), other("d", budget=5)]
    owners, answers = {"a": "own-a", "b": "own-b", "c": "own-c", "d": "own-d"}, []
    for order in itertools.permutations(group):
        answers.append(define([], *order, owners=owners))
    assert all(a == answers[0] for a in answers)
    records = add([], answers[0])
    assert ids(records) == ["a", "d"] and merged(records) == {"b": "a", "c": "a"} and state(records)["packages"]["a"]["budget"] == 20


def test_the_package_the_log_held_first_is_kept():                                                                  # AC-11
    records = defined(package("z", budget=50))
    records = defined(package("a", budget=90), records=records)
    assert ids(records) == ["z"] and merged(records) == {"a": "z"} and state(records)["packages"]["z"]["budget"] == 50


def test_a_merged_budget_is_not_in_the_sum():                                                                       # AC-11, rule 1
    records = defined(package("p1", budget=6000), package("p2", budget=6000))
    assert ids(records) == ["p1"]
    records = defined(package("p3", budget=9000), records=records)
    assert merged(records) == {"p2": "p1", "p3": "p1"}
    assert define(records, other("p4", budget=4000))["ok"] is True
    refused(define(records, other("p4", budget=4001)), "over_budget")
    pair = [package("p1", budget=6000), package("p2", budget=6000)]              # and not inside one call either
    assert define([], *pair, other("p4", budget=4000))["ok"] is True
    refused(define([], *pair, other("p4", budget=4001)), "over_budget")


def test_a_duplicate_that_was_written_as_defined_is_read_as_merged():                                               # AC-16
    records = add(defined(package("p1", budget=6000)), define([], package("p2", budget=4000))["entries"])
    s = state(records)
    assert sorted(s["packages"]) == ["p1"] and dict(s["merged"]) == {"p2": "p1"} and s["packages"]["p1"]["budget"] == 6000
    assert counters(s) == (0, 0)                                                 # it is read as what it is, so it is in no counter (T11)
    assert define(records, other("p3", budget=4000))["ok"] is True               # its budget does not count
    refused(define(records, other("p3", budget=4001)), "over_budget")


def test_the_key_uses_the_normal_form_of_the_rods():                                                                # AC-12
    words = ["Is CO in the air?", "is co in the air", "Is Co in the air ?", "Is  CO in the air", "Is C O in the air?", "\uff29s CO in the air?", "Stra\u00dfe 5",
             "STRASSE 5", "strasse 5.", "Stra\u00dfe 6", "\ufb01le 1", "file 1", "File \u2460", "What?!", "what", "?", "!?", "a.b", "a b", "a. b", "What: x", "What x"]

    def normal(q):
        return rods.spawn_payload(dict(agent="a", parent="orchestrator", package="p", template="t", question=q, inputs=[]))["payload"]["question"]

    keys = {q: define([], package(question=q))["entries"][0]["payload"]["key"] for q in words}
    for one, two in itertools.combinations(words, 2):
        assert (keys[one] == keys[two]) is (normal(one) == normal(two)), (one, two)


# ---------------------------------------------------------------- what the caller passes

def test_the_evidence_is_a_list_of_ledger_rows():                                                                   # stable codes
    assert define([], package(inputs=[]), evidence=[])["ok"] is True
    refused(define([], package(), evidence=EVIDENCE[:1]), "unknown_evidence")
    for bad in (None, {}, "E1", 5, [None], ["E1"], [{}], [{"ref": 5}], [{"ref": "C1"}], [{"ref": "E01"}], EVIDENCE + [{"ref": None}]):
        failed(define([], package(), evidence=bad), "bad_evidence")


def test_the_owners_name_exactly_the_packages_of_the_call():                                                        # T12
    pair, names = [other("p1"), other("p2")], {"p1": "own-1", "p2": "own-2"}
    assert define([], *pair, owners=names)["ok"] is True
    for bad in ({"p1": "own-1"}, dict(names, p3="own-3"), {"p1": "own-1", "p3": "own-3"}):
        failed(define([], *pair, owners=bad), "bad_owners")


def test_every_package_has_an_owner_with_the_form_of_a_name():                                                      # stable codes
    assert define([], package(), owners={"p1": "lead_docs"})["ok"] is True
    for bad in (None, [], "lead-docs", 5, {}, {"p2": "lead-docs"}, {"p1": None}, {"p1": 5}, {"p1": ""}, {"p1": "a b"}, {"p1": "a\n"}, {"p1": "x" * 5000},
                {"p1": ["lead-docs"]}):
        failed(define([], package(), owners=bad), "bad_owners")


def test_the_catalogues_and_the_list_of_packages_have_one_shape():                                                  # stable codes
    for bad in (None, 5, "documents", frozenset({5}), frozenset({"documents", "Not An Id"})):
        failed(define([], package(), fields=bad), "bad_catalogue")
        failed(define([], package(), tools=bad), "bad_catalogue")
    P = _module()
    failed(define([]), "bad_packages")                                           # no package at all (T12)
    for bad in (None, 5, "p1", package(), {"p1": package()}):
        failed(P.define([], chain([]), EVIDENCE, bad, {"p1": "own-0"}, case_tokens=TOTAL, fields=FIELDS, tools=TOOLS, now=NOW), "bad_packages")


# ---------------------------------------------------------------- the log: whole, and with a chain that was checked

# Every function that reads the log, as a call with (records, chain) that is accepted when the log holds p1. The later parts of this file add theirs.
READERS = {"state": lambda r, c: _module().state(r, c, case_tokens=TOTAL),
           "define": lambda r, c: _module().define(r, c, EVIDENCE, [other("n1")], {"n1": "own-n"}, case_tokens=TOTAL, fields=FIELDS, tools=TOOLS, now=NOW)}


def test_a_chain_that_was_not_verified_is_refused_before_anything_is_read():                                        # AC-18
    records = defined(package())
    good = chain(records)
    for name, call in READERS.items():
        assert call(records, good)["ok"] is True, name
        for ok in (False, 1, "true", None):
            failed(call(records, dict(good, ok=ok)), "chain_not_verified")
        failed(call(records, {"ok": False, "error": "chain_broken", "seq": 1, "problem": "digest"}), "chain_not_verified")
        failed(call(records, {k: good[k] for k in ("length", "head")}), "chain_not_verified")
        for bad in (None, 5, "ok", [good], {"ok": True}, dict(good, length=True), dict(good, length="1"), dict(good, length=None), dict(good, head=None),
                    dict(good, head="x"), {"ok": True, "length": 1}, {"ok": True, "head": good["head"]}):
            failed(call(records, bad), "bad_chain")


def test_the_records_must_be_the_whole_log():                                                                       # AC-18
    records = add(defined(package(), other("p2")), [note(i=n) for n in range(3)])
    good = chain(records)
    swapped = records[:1] + [records[2], records[1]] + records[3:]
    renumbered = [dict(r, seq=n) for n, r in enumerate(records[1:], 1)]
    gap = records[:2] + [dict(r, seq=r["seq"] + 1) for r in records[2:]]
    cases = {"a cut tail": (records[:-1], good), "only the length differs": (records, dict(good, length=6)), "a shorter length": (records, dict(good, length=4)),
             "a missing first record": (records[1:], dict(good, length=4)), "a missing middle record": (records[:2] + records[3:], dict(good, length=4)),
             "a missing first record, numbered again": (renumbered, good), "two records in the wrong order": (swapped, good), "a gap in the numbers": (gap, good),
             "a wrong head": (records, dict(good, head="b" * 64)), "the head of an earlier record": (records, dict(good, head=records[-2]["digest"])),
             "no digest": (records[:-1] + [{k: v for k, v in records[-1].items() if k != "digest"}], good),
             "no number": (records[:1] + [{k: v for k, v in records[1].items() if k != "seq"}] + records[2:], good),
             "True for the first number": ([dict(records[0], seq=True)] + records[1:], good),
             "nothing": ([], good), "an empty log with another head": ([], {"ok": True, "length": 0, "head": "b" * 64})}
    for name, call in READERS.items():
        assert call(records, good)["ok"] is True, name
        for what, (recs, ch) in cases.items():
            r = call(recs, ch)
            assert r == {"ok": False, "error": "log_not_whole"}, (name, what, r)


def test_the_records_are_a_list_of_dicts():                                                                         # stable codes
    for name, call in READERS.items():
        for bad in (None, {}, "x", 5, [None], [[]], defined(package()) + ["x"]):
            r = call(bad, {"ok": True, "length": 1, "head": "a" * 64})
            assert r == {"ok": False, "error": "bad_records"}, (name, r)


def test_five_thousand_records_are_read_and_not_one_more():                                                         # AC-21
    assert rods.MAX_RECORDS == 5000
    records = add(defined(package()), [note(i=1)] * 5000)
    for name, call in READERS.items():
        assert call(records[:5000], chain(records[:5000]))["ok"] is True, name
        assert call(records, chain(records)) == {"ok": False, "error": "too_many_records"}, name


# ---------------------------------------------------------------- size limits

def test_a_package_has_fifty_inputs_and_not_one_more():                                                             # AC-21
    rows = [{"ref": "E%d" % n} for n in range(1, 60)]
    refs = sorted(r["ref"] for r in rows)
    assert ids(defined(package(inputs=refs[:50]), evidence=rows)) == ["p1"]
    failed(define([], package(inputs=refs[:51]), evidence=rows), "bad_package", where="inputs")


def test_a_package_has_twenty_four_tools_and_not_one_more():                                                        # AC-21
    names = ["tool-%02d" % n for n in range(30)]
    assert ids(defined(package(allowed_tools=names[:24]), tools=frozenset(names))) == ["p1"]
    failed(define([], package(allowed_tools=names[:25]), tools=frozenset(names)), "bad_package", where="allowed_tools")


def test_a_deadline_has_forty_characters_and_not_one_more():                                                        # AC-21
    base = "2026-12-21T10:00:00."
    fits, over = (base + "0" * (n - len(base) - 6) + "+00:00" for n in (40, 41))
    assert (len(fits), len(over)) == (40, 41) and rods._when(over) is not None
    assert define([], package(deadline=fits))["ok"] is True
    failed(define([], package(deadline=over)), "bad_package", where="deadline")


def test_five_thousand_evidence_rows_are_read_and_not_one_more():                                                   # AC-21
    rows = [{"ref": "E%d" % n} for n in range(1, 5002)]
    assert define([], package(), evidence=rows[:5000])["ok"] is True
    failed(define([], package(), evidence=rows), "bad_evidence")


def test_a_defined_entry_must_fit_the_proof_log():                                                                  # AC-21
    """The payload text is measured, not the question: characters outside the basic plane count twelve times."""
    size = len(prooflog.canonical(define([], package(question="x"))["entries"][0]["payload"])) - 1
    emoji, rest = divmod(prooflog.MAX_PAYLOAD - size, 12)
    exact = EMOJI * (emoji - 20) + "x" * (rest + 240)
    assert len(exact) <= rods.MAX_TEXT
    entry = define([], package(question=exact))["entries"][0]
    assert len(prooflog.canonical(entry["payload"])) == prooflog.MAX_PAYLOAD
    assert prooflog._prepare(entry["kind"], entry["agent"], entry["payload"], entry["tokens"])[1] is None
    refused(define([], package(question=exact + "x")), "too_big")
    refused(define([], package(question=exact + "x", field="astronomy")), "unknown_field")      # the size is looked at last


# ---------------------------------------------------------------- what counts when the log is read back

class Text(str):
    """A text subclass that behaves: only the exact type gives it away."""


def changed(entry, drop=None, **change):
    """The entry with other payload values, or without one."""
    payload = {k: v for k, v in dict(entry["payload"], **change).items() if k != drop}
    return dict(entry, payload=payload)


def disguised(entry):
    """The same record in every other form that must not count: another kind, an extra key, an agent, tokens, a number for a truth value."""
    out = {"kind " + kind: dict(entry, kind=kind) for kind in prooflog.KINDS if kind != entry["kind"]}
    out.update({"extra key": changed(entry, extra=1), "extra empty key": changed(entry, extra=None), "agent": dict(entry, agent="clerk"),
                "tokens": dict(entry, tokens=1), "tokens False": dict(entry, tokens=False), "text subclass": changed(entry, package=Text(entry["payload"]["package"]))})
    for name in entry["payload"]:
        out["without " + name] = changed(entry, drop=name)
    return out


def unchanged(records, entry, name, skipped=1, ignored=0, **kw):
    """The record does not count: every package is as before, and it is in the right counter (a record that is not in it is an ordinary one)."""
    before, after = state(records, **kw), state(add(records, [entry]), **kw)
    assert after["packages"] == before["packages"] and after["merged"] == before["merged"], name
    assert counters(after) == (before["skipped"] + skipped, before["ignored"] + ignored), (name, counters(after))


def test_a_defined_record_with_one_thing_wrong_does_not_count():                                                    # AC-16, AC-17
    records = defined(package("p1"))
    entry = define([], other("p2", max_depth=1, budget=1))["entries"][0]
    assert ids(add(records, [entry])) == ["p1", "p2"]                            # the control
    question, key = entry["payload"]["question"], records[0]["payload"]["key"]
    wrong = {"id form": dict(package="p 2"), "id length": dict(package="x" * 65), "owner form": dict(owner="a b"), "owner type": dict(owner=5),
             "key of another": dict(key=key), "key form": dict(key="x"), "key case": dict(key=entry["payload"]["key"].upper()),
             "another question": dict(question="What is that?"), "another input": dict(inputs=["E1", "E3"]), "input twice": dict(inputs=["E1", "E1", "E2"]),
             "input form": dict(inputs=["E1", "X2"]), "question length": dict(question=question + " " * 2000), "question line": dict(question=question.replace(" ", "\n", 1)),
             "question type": dict(question=[question]), "field form": dict(field="No Field"), "budget 0": dict(budget=0), "budget True": dict(budget=True),
             "budget float": dict(budget=1.0), "budget over": dict(budget=TOTAL + 1), "depth 0": dict(max_depth=0), "depth True": dict(max_depth=True),
             "depth over the highest": dict(max_depth=rods.HIGHEST["max_depth"] + 1), "deadline zone": dict(deadline="2026-12-21T10:30:00+01:00"),
             "deadline Z": dict(deadline="2026-12-21T09:30:00Z"), "deadline without a zone": dict(deadline="2026-12-21T09:30:00"), "deadline type": dict(deadline=5),
             "must_cite False": dict(must_cite=False), "must_cite 1": dict(must_cite=1), "tool twice": dict(allowed_tools=["ledger_read"] * 2),
             "tool form": dict(allowed_tools=["No Tool"]), "too many tools": dict(allowed_tools=["t%02d" % n for n in range(25)]), "word": dict(packages="define"),
             "word type": dict(packages=["defined"]), "word None": dict(packages=None)}
    for name, change in wrong.items():
        unchanged(records, changed(entry, **change), name)
    for name, forged in disguised(entry).items():
        if name in ("text subclass", "without packages"):                        # nothing says that it is a record of this module
            unchanged(records, forged, name, skipped=0)
        else:
            unchanged(records, forged, name)


def test_a_blank_question_in_the_log_does_not_count():                                                              # AC-16
    entry = define([], package(question="?"))["entries"][0]
    assert ids(add([], [entry])) == ["p1"]
    unchanged([], changed(entry, question=" "), "blank")                         # the same normal form, so the same key


def test_the_deepest_package_of_the_highest_limits_counts():                                                        # AC-16
    records = defined(package(max_depth=10), limits={"max_depth": 10})
    assert state(records)["packages"]["p1"]["max_depth"] == 10


def test_a_later_definition_of_a_known_id_changes_nothing():                                                        # AC-10, AC-17
    """Nobody can give a package more room: the first record for an id counts."""
    records = defined(package("p1"), package("p2"))
    for name, change in {"more tokens": dict(budget=9000), "more inputs": dict(inputs=["E1", "E2", "E3"]), "deeper": dict(max_depth=3),
                         "later": dict(deadline=(T0 + timedelta(hours=5)).isoformat()), "another question": dict(question="What else?"),
                         "the same": {}}.items():
        for pid in ("p1", "p2"):                                                 # p2 is a merged id: it is known as well
            entry = define([], package(pid, **change), owners={pid: "thief"})["entries"][0]
            unchanged(records, entry, name, skipped=0, ignored=1)
    entry = define([], package("p1", budget=9000), owners={"p1": "thief"})["entries"][0]
    longer = add(records, [entry])
    assert define(longer, other("p3", budget=9000))["ok"] is True                # and its budget is not in the sum
    refused(define(longer, other("p3", budget=9001)), "over_budget")


def test_a_merged_record_with_one_thing_wrong_does_not_count():                                                     # AC-16, AC-17
    records = defined(package("p1"), other("p2"))
    entry = define(records, package("p3", budget=5))["entries"][0]
    assert merged(add(records, [entry])) == {"p3": "p1"} and counters(state(add(records, [entry]))) == (0, 0)          # the control
    for name, change in {"into no package": dict(into="p9"), "into another package": dict(into="p2"), "into itself": dict(into="p3"), "key": dict(key="c" * 64),
                         "key of the other": dict(key=records[1]["payload"]["key"]), "id form": dict(package="p 3"), "owner form": dict(owner="a b"),
                         "differs type": dict(differs="budget"), "differs word": dict(differs=["colour"]), "differs number": dict(differs=[1])}.items():
        unchanged(records, changed(entry, **change), name)
    for name, forged in disguised(entry).items():
        unchanged(records, forged, name, skipped=0 if name in ("text subclass", "without packages") else 1)
    unchanged(records, changed(entry, package="p2"), "a counted package", skipped=0, ignored=1)
    unchanged(add(records, [entry]), entry, "the same again", skipped=0, ignored=1)
    unchanged([], entry, "before the package it points at")
    s = state(add(records, [entry, changed(entry, package="p4", into="p3")]))
    assert dict(s["merged"]) == {"p3": "p1"} and counters(s) == (1, 0)           # a merged id is not a package to merge into


def test_an_ordinary_record_is_passed_over_and_not_counted():                                                       # AC-16
    records = defined(package())
    for kind in prooflog.KINDS:
        for payload in ({}, {"subject": "p1"}, {"text": "packages"}, {"gate": "proof", "codes": ["no_quote"]}):
            unchanged(records, {"kind": kind, "agent": "clerk", "payload": payload, "tokens": 0}, kind, skipped=0)


def test_a_payload_written_as_json_text_is_read_once():                                                             # who reads the log
    records = defined(package())
    text = [dict(records[0], payload=prooflog.canonical(records[0]["payload"]))]
    assert _module().state(text, chain(text), case_tokens=TOTAL) == state(records)


# ---------------------------------------------------------------- no stored text without a check

def planted():
    """Records that do not count, with the marker in every place a text can be."""
    entry = define([], other("p7"))["entries"][0]
    out = [changed(entry, **{name: PLANT}) for name in entry["payload"]] + [changed(entry, **{name: [PLANT]}) for name in entry["payload"]]
    out += [dict(entry, agent=PLANT), dict(entry, kind=PLANT), changed(entry, extra=PLANT), changed(entry, **{PLANT: 1})]
    double = define(defined(package("p1")), package("p8"))["entries"][0]
    out += [changed(double, **{name: PLANT}) for name in double["payload"]] + [changed(double, differs=[PLANT])]
    out += [note(packages=PLANT), note(packages={PLANT: PLANT}), note(stop=PLANT, done=PLANT, fuse=PLANT, text=PLANT),
            {"kind": "human", "agent": PLANT, "payload": {"action": "stop", "target": "package", "id": PLANT}, "tokens": 0}]
    return out


def test_a_text_that_was_not_checked_is_never_in_an_answer_about_packages():                                        # AC-20
    records = add(defined(package("p1"), package("p2")), planted())
    answers = [state(records), define(records, other("p3")), define(records, package("p4")), define(records, package("p1")),
               define(records, other("p5", field="astronomy"))]
    assert [a["ok"] for a in answers] == [True, True, True, False, False]
    for n, answer in enumerate(answers):
        assert PLANT not in json.dumps(answer), n
        assert unchecked(answer, [QUESTION, other("p3")["question"]]) == [], n
    for bad in (define(records, package(PLANT)), define(records, other("p3", field=PLANT)), define(records, other("p3", question=PLANT + "\n")),
                define(records, other("p3", **{PLANT: 1})), define(records, other("p3"), owners={"p3": PLANT}), define(records, other("p3"), now=PLANT),
                define(records, other("p3"), fields=frozenset({PLANT})), define(records, other("p3"), evidence=[{"ref": PLANT}]),
                _module().state(records, dict(chain(records), head=PLANT), case_tokens=TOTAL), _module().state(records, {"ok": PLANT, "error": PLANT}, case_tokens=TOTAL),
                _module().share(100, {PLANT: 0})):
        assert bad["ok"] is False and PLANT not in json.dumps(bad), bad


def test_the_ids_of_records_that_do_not_count_are_not_shown():                                                      # AC-20
    entry = define([], other("hidden-id"), owners={"hidden-id": "hidden-owner"})["entries"][0]
    records = add(defined(package()), [changed(entry, budget=0), changed(entry, must_cite=False), dict(entry, kind="check")])
    assert "hidden" not in json.dumps(state(records))


# ---------------------------------------------------------------- every entry fits the log

def fits_the_log(entries):
    assert entries
    for entry in entries:
        assert set(entry) == {"kind", "agent", "payload", "tokens"}
        prepared, error = prooflog._prepare(entry["kind"], entry["agent"], entry["payload"], entry["tokens"])
        assert error is None and prepared[1] == entry["agent"], error
        back = json.loads(prooflog.canonical(entry["payload"]))
        assert back == entry["payload"] and [type(back[k]) for k in entry["payload"]] == [type(v) for v in entry["payload"].values()]
        assert not FORBIDDEN & set(entry["payload"]), entry
        if entry["kind"] == "refusal":
            assert "package" not in entry["payload"], entry


def test_every_entry_of_define_fits_the_proof_log():                                                                # AC-22
    ok = define([], package("p1"), package("p2", budget=5), other("p3"))
    fits_the_log(ok["entries"] + define([], package(field="astronomy"))["entries"])
    assert [e["payload"]["packages"] for e in ok["entries"]].count("defined") == 2 and len(ok["entries"]) == 3
    rows = [(r["seq"], r["prev"], r["digest"], r["kind"], r["agent"], prooflog.canonical(r["payload"]), r["tokens"], datetime.fromisoformat(r["at"]))
            for r in add([], ok)]
    assert prooflog._chain(CASE, rows) == chain(add([], ok))                     # the helper of this file writes the chain of the real log


# ---------------------------------------------------------------- the ids of the two planners

def orchestrator_plan(*caps):
    cards = [dict(card_id="docs_%d" % n, version=1, name="Quote checker", field="documents", checker_ids=[], tool_ids=["ledger_read"], model_tier="small",
                  token_cap=cap, must_cite=True, leader_id="lead_docs") for n, cap in enumerate(caps)]
    case = {"id": "case-1", "claims": [{"id": "C%d" % n} for n in range(1, len(caps) + 1)]}
    r = O.plan(case, cards, fields=FIELDS, checkers=frozenset(), tools=TOOLS, leaders=frozenset({"lead_docs"}), case_tokens=2 * TOTAL)
    assert r["ok"] is True, r
    return r["plan"]


def registry_plan():
    def template(role, field, accept="quote"):
        return {"name": field, "role": role, "fields": [field], "checkers": ["quote"], "accept": accept, "expected": "a cited answer", "token_cap": 500, "level": "B"}
    reg = {"version": 1, "checkers": {"quote": {"level": "B"}}, "generic": "any-reader", "limits": {}, "templates": {
        "lead-docs": template("leader", "documents"), "quote-check": template("specialist", "documents"), "any-reader": template("specialist", "general")}}
    claims = [{"id": "C1", "question": "Is the quote there?", "fields": ["documents"], "inputs": ["E1"]},
              {"id": "C2", "question": "Whose crest is this?", "fields": ["heraldry"], "inputs": ["E2"]}]
    r = registry.plan({"id": "case-1", "tokens": TOTAL, "claims": claims}, reg)
    assert r["ok"] is True, r
    return r["plan"]


def test_the_package_ids_of_both_planners_are_accepted():                                                           # AC-24
    first = [a["package"] for a in orchestrator_plan(400, 300)["assignments"]]
    second = sorted({a["package"] for a in registry_plan()["agents"]})
    assert first == ["documents-01", "documents-02"] and second == ["pkg.C2.any-reader", "pkg.lead-docs"]
    names = first + second
    assert ids(defined(*[other(pid, budget=100) for pid in names])) == sorted(names)


# ---------------------------------------------------------------- the same answer twice, and no argument that raises

def _reversed(value):
    """An equal value with the keys of every dict written in the opposite order."""
    if isinstance(value, dict):
        return {k: _reversed(value[k]) for k in reversed(list(value))}
    return [_reversed(x) for x in value] if isinstance(value, list) else value


def same_twice(call, *args):
    before = copy.deepcopy(args)
    one, two, three = call(*args), call(*args), call(*_reversed(list(args)))
    assert one == two == three and json.dumps(one, sort_keys=True) == json.dumps(three, sort_keys=True)
    assert list(args) == list(before)                                            # and no call changed what it was given
    return one


def test_the_same_arguments_give_the_same_answer():                                                                 # AC-25
    P, records = _module(), defined(package("p1"), package("p2"), other("p3"))
    ch, packages = chain(records), [package("p5"), other("p4"), other("p6")]
    owners = owners_of(packages)
    catalogue = dict(case_tokens=TOTAL, fields=FIELDS, tools=TOOLS, now=NOW)
    assert same_twice(lambda r, c, e, p, o: P.define(r, c, e, p, o, **catalogue), records, ch, EVIDENCE, packages, owners)["ok"] is True
    assert same_twice(lambda r, c, e, p, o: P.define(r, c, e, p, o, **catalogue), records, ch, EVIDENCE, [package("p1")], {"p1": "own-0"})["codes"] == ["package_exists"]
    assert same_twice(lambda r, c: P.state(r, c, case_tokens=TOTAL), records, ch)["ok"] is True
    assert same_twice(lambda w: P.share(100, w), {"b": 1, "a": 1, "c": 1})["ok"] is True


def _raises(*args, **kw):
    raise RuntimeError("a value of a caller was trusted")


HOOKS = {n: _raises for n in ("__eq__", "__ne__", "__lt__", "__gt__", "__le__", "__ge__", "__hash__", "__len__", "__iter__", "__getitem__", "__contains__", "__bool__")}
EvilText = type("EvilText", (str,), dict(HOOKS, strip=_raises, isprintable=_raises, casefold=_raises))
EvilList = type("EvilList", (list,), dict(HOOKS))
EvilDict = type("EvilDict", (dict,), dict(HOOKS, keys=_raises, get=_raises, items=_raises, values=_raises))
EvilInt = type("EvilInt", (int,), {n: _raises for n in ("__eq__", "__ne__", "__lt__", "__gt__", "__le__", "__ge__", "__hash__", "__add__", "__radd__", "__bool__", "__index__")})


def hostile():
    """name: value. No test prints one of these values: some cannot be printed."""
    loop, deep, nest = [], [], {}
    loop.append(loop)
    for _ in range(100_000):
        deep, nest = [deep], {"a": nest}
    return {"None": None, "zero": 0, "minus": -1, "True": True, "float": 1.5, "nan": float("nan"), "inf": float("inf"), "bytes": b"p1", "tuple": ("p1",),
            "set": {"p1"}, "empty text": "", "empty list": [], "empty dict": {}, "text subclass": EvilText("p1"), "list subclass": EvilList(["p1"]),
            "dict subclass": EvilDict({"id": "p1"}), "int subclass": EvilInt(7), "keys that are not text": {5: 1, None: 2, ("a",): 3, "a": 4},
            "a list that holds itself": loop, "a deep list": deep, "a deep dict": nest, "a huge number": 10 ** 5000, "a lone surrogate": "\ud800", "NUL": "a\x00b",
            "a long text": "x" * 2_000_000, "a time without a zone": datetime(2026, 12, 21), "the first moment": datetime.min.replace(tzinfo=timezone(timedelta(hours=14))),
            "the last moment": datetime.max.replace(tzinfo=timezone(timedelta(hours=-14))), "a function": _raises, "a class": dict}


def swapped(value, bad):
    """The value itself replaced, then every place inside it, then one more item or key."""
    yield bad
    if type(value) is dict:
        for key in value:
            for inner in swapped(value[key], bad):
                yield dict(value, **{key: inner})
        yield dict(value, extra=bad)
        yield {**value, 5: bad}
    elif type(value) is list:
        for n, item in enumerate(value):
            for inner in swapped(item, bad):
                yield value[:n] + [inner] + value[n + 1:]
        yield value + [bad]


def never_raises(call, args):
    """call(**args) with every hostile value at every place of every argument answers with a dict and "ok"."""
    assert call(**args)["ok"] is True
    for name, bad in hostile().items():
        for arg in args:
            for n, value in enumerate(swapped(args[arg], bad)):
                try:
                    r = call(**dict(args, **{arg: value}))
                except Exception as e:
                    pytest.fail("%s in %s (place %d): %s" % (name, arg, n, type(e).__name__), pytrace=False)
                assert type(r) is dict and type(r["ok"]) is bool, (name, arg, n)
                assert r["ok"] or "entries" not in r or len(r["entries"]) > 0


def test_no_argument_of_define_state_or_share_raises():                                                             # AC-19
    P = _module()
    records = defined(package("p1"), package("p2"))
    log = dict(records=records, chain=chain(records))
    never_raises(P.state, dict(log, case_tokens=TOTAL))
    never_raises(P.share, dict(case_tokens=TOTAL, weights={"a": 1, "b": 2}))
    never_raises(P.define, dict(log, evidence=EVIDENCE[:2], packages=[package("p3"), other("p4")], owners={"p3": "own-3", "p4": "own-4"}, case_tokens=TOTAL,
                                fields=["documents"], tools=["ledger_read"], now=NOW, limits={"max_depth": 3}, max_packages=64, max_children=8))


def junk_log(rng, valid, length):
    """A log of real entries, and of real entries with one or two values of another one or of nothing at all."""
    values = [None, True, 0, 1, -5, 1.5, "", "p1", "p2", "E1", "C1", "x" * 70, [], ["C1"], ["E1", "E1"], {}, {"a": [1]}, "claims", "result", "defined", 10 ** 30]
    out = []
    for _ in range(length):
        entry = copy.deepcopy(rng.choice(valid))
        for _ in range(rng.choice([0, 0, 1, 2])):
            source = rng.choice(valid)["payload"]
            entry["payload"][rng.choice(list(entry["payload"]) + ["extra"])] = rng.choice(values + list(source.values()))
        if rng.random() < 0.15:
            entry["kind"] = rng.choice(prooflog.KINDS)
        if rng.random() < 0.1:
            entry["tokens"] = rng.choice([0, 5, 700])
        out.append(entry)
    return out


def test_no_log_of_mixed_records_raises_the_total_or_changes_a_package():                                           # AC-17, AC-19
    rng = random.Random(1924)
    base = defined(package("p1", budget=4000), package("p2"))
    held = state(base)["packages"]["p1"]
    valid = [define([], *group)["entries"][-1] for group in ([other("p2", budget=3000)], [other("p3", budget=5000)], [other("p4", budget=3000)],
             [package("p1", budget=9000)], [package("p5")], [package("p1"), package("p6")])] + [note(i=1)] + define([], package(field="x"))["entries"]
    seen = set()
    for n in range(400):
        records = add(base, junk_log(rng, valid, rng.randint(1, 12)))
        s = state(records)
        assert all(s["packages"]["p1"][k] == held[k] for k in ("question", "inputs", "budget", "max_depth", "deadline", "owner", "allowed_tools", "key")), n
        assert sum(p["budget"] for p in s["packages"].values()) <= TOTAL and not set(s["packages"]) & set(s["merged"]), n
        assert all(into in s["packages"] for into in dict(s["merged"]).values()), n
        seen.update(s["packages"])
        r = define(records, other("p9", budget=1))
        assert r["ok"] is True or r["codes"] == ["over_budget"], (n, r)
    assert {"p1", "p3", "p4"} <= seen                                            # the run did reach records that count


def test_the_module_is_plain_code_without_a_clock():                                                                # AC-29
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    imported, called, used = set(), set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(part for a in node.names for part in a.name.split("."))
        elif isinstance(node, ast.ImportFrom):
            imported.update((node.module or "").split("."))
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.Call):
            called.add(node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", ""))
        elif isinstance(node, ast.ExceptHandler):
            names = [n.id for n in ast.walk(node.type) if isinstance(n, ast.Name)] if node.type else ["Exception"]
            assert not {"Exception", "BaseException"} & set(names), "a blanket except"
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in ("prooflog", "ledger"):
            used.add(node.attr)
    assert "rods" in imported, "the walk must find the imports"
    assert not imported & {"time", "random", "os", "socket", "subprocess", "urllib", "http", "requests", "httpx", "psycopg", "psycopg2", "asyncio", "threading",
                           "agent_loop", "subagents", "document_store", "closure"}
    assert not called & {"now", "utcnow", "today", "open", "eval", "exec", "__import__", "import_module"}
    assert not used & {"append", "read", "verify", "report", "log_gate_result", "add_claim", "add_evidence", "list_claims", "list_evidence", "get_case", "case_file"}
