"""AI court mathematics: the timeline solver (core/court/timelines.py). Pure code, no database.

Every event, statement, time and number here is invented for these tests; none comes from a real case, person or timetable. The only real
coordinates are the two city centres already used in tests/test_court_geometry.py. Answers are checked by a simple checker and by a
brute-force search over small whole-number grids written in this file, by forensics.check_timeline and by geometry.feasible_travel.
"""
import ast
import inspect
import json
import pathlib
import random
import re
import sys
import time
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction

from core.court import forensics as F
from core.court import geometry as G
from core.court import timelines as T

ROOT = pathlib.Path(__file__).resolve().parent.parent
US = Fraction(1, 10 ** 6)
T0 = datetime(2024, 3, 1, 10, 0)                      # an invented reference time
T0Z = datetime.fromisoformat("2024-03-01T10:00:00+00:00")
SAT, UNSAT, OPEN = "satisfiable", "unsatisfiable", "underdetermined"
SUMMARY = {
    SAT: "Under these statements a consistent timeline exists, and every order and bound is settled.",
    UNSAT: "Under these statements no consistent timeline exists: the listed statements cannot all hold together.",
    OPEN: "Under these statements a consistent timeline exists, but the listed orders or bounds are still open.",
}
CONFLICT_NOTE = "A conflict shows that the listed statements cannot all be true together. It does not show which one is wrong, or why. There may be other conflicts."
INPUT_NOTE = "The times, durations, places and the speed limit are inputs from the case file; this code only does the arithmetic. It says nothing about who was where."
LONDON, PARIS = ["51.5074", "-0.1278"], ["48.8566", "2.3522"]


# ---------------------------------------------------------------- invented inputs

def ev(eid, actor=None, place=None):
    e = {"id": eid}
    if actor is not None:
        e["actor"] = actor
    if place is not None:
        e["place"] = place
    return e


def st(sid, kind, source=None, **keys):
    s = {"id": sid, "source": source if source is not None else "invented witness %s" % sid, "kind": kind}
    s.update({k: v for k, v in keys.items() if v is not None})
    return s


def at(sid, event, point, earliest=None, latest=None, **kw):
    return st(sid, "at", event=event, point=point, earliest=earliest, latest=latest, **kw)


def dur(sid, event, lo=None, hi=None, **kw):
    return st(sid, "duration", event=event, min_seconds=lo, max_seconds=hi, **kw)


def gap(sid, first, then, lo=None, hi=None, frm=None, to=None, **kw):
    return st(sid, "gap", first=first, then=then, min_seconds=lo, max_seconds=hi, from_point=frm, to_point=to, **kw)


def same(sid, first, then, point, **kw):
    return st(sid, "same", first=first, then=then, point=point, **kw)


def travel(sid, first, then, speed, **kw):
    return st(sid, "travel", first=first, then=then, max_speed_mps=speed, **kw)


def fixed(sid, event, start, end):
    """Two invented `at` statements that pin both points of an event."""
    return [at(sid + "s", event, "start", start, start), at(sid + "e", event, "end", end, end)]


def t(clock, zone=""):
    return "2024-03-01T" + clock + zone


def clock(seconds, zone=""):
    """The invented reference time plus a whole number of microseconds (given as seconds, a Fraction or an int), as time text."""
    us = Fraction(seconds) * 10 ** 6
    assert us.denominator == 1
    return (T0 + timedelta(microseconds=int(us))).isoformat(timespec="microseconds") + zone


def refuses(result, code):
    return result["ok"] is False and result["error"] == code


def solve(events, statements):
    return T.solve_timeline(events, statements)


def ids_of(items):
    return [x if isinstance(x, str) else x["id"] for x in items]


def open_kinds(result, kind):
    return [o for o in result["open"] if o["kind"] == kind]


def conflict_ids(result):
    return ids_of(result["conflict"]["statements"])


def when(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def since_t0(text):
    dt = when(text)
    d = dt - (T0Z if dt.tzinfo is not None else T0)
    return Fraction(d.days * 86400 + d.seconds) + Fraction(d.microseconds, 10 ** 6)


# ---------------------------------------------------------------- the second, simple checker

def holds(s, pos, need=None):
    """Does one statement hold for the positions pos(event, point) (seconds from the invented reference time)?"""
    k = s["kind"]
    if k == "at":
        v = pos(s["event"], s["point"])
        return ("earliest" not in s or v >= since_t0(s["earliest"])) and ("latest" not in s or v <= since_t0(s["latest"]))
    if k in ("duration", "gap"):
        if k == "duration":
            d = pos(s["event"], "end") - pos(s["event"], "start")
        else:
            d = pos(s["then"], s.get("to_point", "start")) - pos(s["first"], s.get("from_point", "end"))
        return ("min_seconds" not in s or d >= Fraction(s["min_seconds"])) and ("max_seconds" not in s or d <= Fraction(s["max_seconds"]))
    if k == "same":
        return pos(s["first"], s["point"]) == pos(s["then"], s["point"])
    if k == "travel":
        return pos(s["then"], "start") - pos(s["first"], "end") >= need[s["id"]]
    raise AssertionError(k)


def check_timeline_of(events, statements, r):
    """Confirm every statement and every rule end >= start on the timeline the solver returned."""
    assert r["ok"] is True and r["timeline"] is not None
    rows = {row["event"]: row for row in r["timeline"]}
    assert sorted(row["event"] for row in r["timeline"]) == sorted(e["id"] for e in events)
    rel = {(e, p): Fraction(rows[e][p + "_seconds"]) for e in rows for p in ("start", "end")}
    assert min(rel.values()) == 0
    assert all((v / US).denominator == 1 for v in rel.values())
    calendar = any(s["kind"] == "at" for s in statements)
    if calendar:
        cal = {(e, p): since_t0(rows[e][p]) for e in rows for p in ("start", "end")}
        base = cal[(events[0]["id"], "start")] - rel[(events[0]["id"], "start")]
        assert all(cal[k] - base == rel[k] for k in rel)
        pos = lambda e, p: cal[(e, p)]                                      # noqa: E731
    else:
        assert all(rows[e]["start"] is None and rows[e]["end"] is None for e in rows)
        pos = lambda e, p: rel[(e, p)]                                      # noqa: E731
    for e in rows:
        assert pos(e, "end") >= pos(e, "start"), e
    legs = {x["id"]: x for x in r["travel"]}
    strict = not open_kinds(r, "travel")
    need = {i: Fraction(x["longest_seconds"] if strict else x["shortest_seconds"]) for i, x in legs.items()}
    assert sorted(legs) == sorted(s["id"] for s in statements if s["kind"] == "travel")
    for s in statements:
        assert holds(s, pos, need), s


# ---------------------------------------------------------------- the brute-force search over a whole-number grid

def brute(ids, statements, domain, first_only=False):
    """Every assignment of whole seconds from `domain` to the points of the events that meets every statement and every rule
    end >= start. Plain enumeration, point by point; a statement is tested as soon as all its points have a value."""
    order = [(e, p) for e in ids for p in ("start", "end")]
    where = {pt: i for i, pt in enumerate(order)}
    tests = {}
    for e in ids:
        tests.setdefault(where[(e, "end")], []).append(lambda x, e=e: x[(e, "end")] >= x[(e, "start")])
    for s in statements:
        k = s["kind"]
        if k == "at":
            pts = [(s["event"], s["point"])]
        elif k == "duration":
            pts = [(s["event"], "start"), (s["event"], "end")]
        elif k == "gap":
            pts = [(s["first"], s.get("from_point", "end")), (s["then"], s.get("to_point", "start"))]
        else:
            pts = [(s["first"], s["point"]), (s["then"], s["point"])]
        tests.setdefault(max(where[p] for p in pts), []).append(lambda x, s=s: holds(s, lambda e, p: x[(e, p)]))
    found, x = [], {}

    def go(i):
        if i == len(order):
            found.append(dict(x))
            return first_only
        for v in domain:
            x[order[i]] = v
            if all(f(x) for f in tests.get(i, ())) and go(i + 1):
                return True
        del x[order[i]]
        return False

    go(0)
    return found


def anchored_case(rng):
    """Invented: 2 or 3 events, each start in a window of 0 to 7 seconds after the reference time and each duration at most 3 seconds,
    plus up to four random statements. Every timeline lies in 0..10 seconds, so the grid 0..10 holds all of them."""
    n = rng.choice([2, 3])
    ids = ["e%d" % i for i in range(n)]
    zone = rng.choice(["", "Z"])
    sts = []
    for i, e in enumerate(ids):
        a, w, hi = rng.randint(0, 4), rng.randint(0, 3), rng.randint(0, 3)
        sts.append(at("w%d" % i, e, "start", clock(a, zone), clock(a + w, zone)))
        sts.append(dur("d%d" % i, e, rng.choice([None, rng.randint(0, hi)]), str(hi)))
    for j in range(rng.randint(0, 4)):
        kind = rng.choice(["gap", "gap", "gap", "at", "same", "duration"])
        e, f = rng.sample(ids, 2)
        if kind == "gap":
            lo, hi = sorted(rng.randint(-3, 4) for _ in range(2))
            lo, hi = rng.choice([(lo, hi), (lo, None), (None, hi)])
            sts.append(gap("x%d" % j, e, f, None if lo is None else str(lo), None if hi is None else rng.choice([str(hi), hi]),
                           rng.choice([None, "start", "end"]), rng.choice([None, "start", "end"])))
        elif kind == "at":
            lo, hi = sorted(rng.randint(0, 10) for _ in range(2))
            lo, hi = rng.choice([(lo, hi), (lo, None), (None, hi)])
            sts.append(at("x%d" % j, e, rng.choice(["start", "end"]), None if lo is None else clock(lo, zone), None if hi is None else clock(hi, zone)))
        elif kind == "same":
            sts.append(same("x%d" % j, e, f, rng.choice(["start", "end"])))
        else:
            sts.append(dur("x%d" % j, e, str(rng.randint(0, 3))))
    return [ev(e) for e in ids], sts


def relative_case(rng):
    """Invented: 2 or 3 events, durations, gaps and `same` with small whole-second bounds and no `at`. Every negative bound is a
    constant c of a constraint x_v - x_u <= c; when a timeline exists, one exists with every point in 0..N, N the sum of those."""
    while True:
        n = rng.choice([2, 2, 3])
        ids = ["e%d" % i for i in range(n)]
        sts, negative = [], 0
        for j in range(rng.randint(1, 5)):
            kind = rng.choice(["gap", "gap", "duration", "same"])
            e, f = rng.sample(ids, 2)
            if kind == "gap":
                lo, hi = sorted(rng.randint(-2, 3) for _ in range(2))
                lo, hi = rng.choice([(lo, hi), (lo, None), (None, hi)])
                negative += max(0, lo or 0) + max(0, -(hi if hi is not None else 0))
                sts.append(gap("s%d" % j, e, f, None if lo is None else str(lo), None if hi is None else str(hi),
                               rng.choice([None, "start", "end"]), rng.choice([None, "start", "end"])))
            elif kind == "duration":
                hi = rng.randint(0, 3)
                lo = rng.randint(0, hi)
                negative += lo
                sts.append(dur("s%d" % j, e, str(lo), rng.choice([None, str(hi)])))
            else:
                sts.append(same("s%d" % j, e, f, rng.choice(["start", "end"])))
        if negative <= 7:
            return [ev(e) for e in ids], sts, negative


def random_cases():
    rng = random.Random(1980)
    out = []
    for _ in range(160):
        events, sts = anchored_case(rng)
        out.append(("anchored", events, sts, range(0, 11)))
    for _ in range(160):
        events, sts, negative = relative_case(rng)
        out.append(("relative", events, sts, range(0, negative + 1)))
    return out


CASES = random_cases()


def expected_orders(ids, sols):
    """For each pair: is one order or an overlap forced in every timeline found? Touching counts as before."""
    forced = {}
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            before = all(x[(a, "end")] <= x[(b, "start")] for x in sols)
            after = all(x[(b, "end")] <= x[(a, "start")] for x in sols)
            overlap = all(x[(a, "end")] > x[(b, "start")] and x[(b, "end")] > x[(a, "start")] for x in sols)
            forced[frozenset((a, b))] = before or after or overlap
    return forced


# ---------------------------------------------------------------- shape and safety

def test_the_module_the_page_and_the_two_test_files_exist():
    for name in ("core/court/timelines.py", "docs/court-timelines.md", "tests/test_court_timelines.py", "tests/test_court_timelines_doc.py"):
        assert (ROOT / name).is_file(), name


def test_the_public_functions_are_exactly_check_alibi_and_solve_timeline():
    public = sorted(n for n, f in inspect.getmembers(T, inspect.isfunction) if not n.startswith("_") and f.__module__ == T.__name__)
    assert public == ["check_alibi", "solve_timeline"]


HOSTILE = [None, True, False, 0, 1, -1, 2.5, float("nan"), "", " ", "x", "\u00b2", "\u0661", "1e999", "1/0", 10 ** 5000, "9" * 401, [], {}, [[]], [None],
           [1, 2], ["1", "x"], {"id": "a"}, [{"id": "a"}], [{}], "2024-03-01T10:00", "start", "end", "a", "b", "-1", "1/3", [2.5, 1], ["91", "0"]]


def well_formed(r):
    return isinstance(r, dict) and isinstance(r.get("ok"), bool) and (r["ok"] or isinstance(r.get("error"), str))


def base_input():
    """Invented: one actor at two places, every kind of statement once."""
    events = [ev("a", "invented-actor", ["0", "0"]), ev("b", "invented-actor", ["0.01", "0.01"]), ev("c")]
    sts = [at("s1", "a", "start", t("10:00"), t("10:05")), dur("s2", "a", "60", "600"), gap("s3", "a", "b", "0", "3600"),
           same("s4", "b", "c", "end"), travel("s5", "a", "b", "10"), gap("s6", "b", "c", "-60", frm="start", to="start")]
    return events, sts


def test_nothing_raises_on_hostile_arguments():
    rng = random.Random(3)
    for _ in range(600):
        r = T.solve_timeline(rng.choice(HOSTILE), rng.choice(HOSTILE))
        assert well_formed(r), r
        r = T.check_alibi(*[rng.choice(HOSTILE) for _ in range(6)])
        assert well_formed(r), r


def test_nothing_raises_when_one_field_of_a_valid_input_is_damaged():
    rng = random.Random(4)
    events, sts = base_input()
    assert T.solve_timeline(events, sts)["ok"] is True
    for _ in range(600):
        ev2, st2 = [dict(e) for e in events], [dict(s) for s in sts]
        target = rng.choice(ev2 + st2)
        keys = sorted(target) + ["extra", "max_second", "from_point", "to_point", "point", "kind"]
        how = rng.random()
        if how < 0.15:
            target.pop(rng.choice(sorted(target)))
        elif how < 0.2:
            (ev2 if target in ev2 else st2)[rng.randrange(len(ev2 if target in ev2 else st2))] = rng.choice(HOSTILE)
        else:
            target[rng.choice(keys)] = rng.choice(HOSTILE)
        r = T.solve_timeline(ev2, st2)
        assert well_formed(r), (ev2, st2, r)
        args = [ev2, st2, "a", "b", "10", "invented speed assumption"]
        if rng.random() < 0.3:
            args[rng.randrange(2, 6)] = rng.choice(HOSTILE)
        r = T.check_alibi(*args)
        assert well_formed(r), (args, r)


def test_the_module_is_plain_code():
    src = inspect.getsource(T)
    for word in ("float(", "total_seconds", "import math", "import random", "import re", ".isdigit(", "requests", "urllib", "socket", "subprocess",
                 "os.environ", "getenv", "numpy", "scipy", "pathlib", "shutil"):
        assert word not in src, word
    allowed = set(sys.stdlib_module_names) - {"os", "re", "math", "random", "socket", "subprocess", "urllib", "http", "pathlib", "shutil", "io",
                                               "tempfile", "multiprocessing", "ssl", "ftplib", "smtplib", "ctypes"}
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in ("open", "ev" + "al", "ex" + "ec", "compile", "__import__", "input"), node.func.id
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        for name in names:
            top = name.split(".")[0]
            assert top == "core" or top in allowed or top == "__future__", name


def test_the_same_call_gives_the_same_result_and_it_is_plain_json():
    events, sts = base_input()
    for case in ((events, sts), (events, sts + fixed("f", "c", t("11:00"), t("10:00")))):
        r1, r2 = T.solve_timeline(*case), T.solve_timeline(*case)
        assert r1 == r2 and r1["ok"] is True
        assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)
    a1 = T.check_alibi(events, sts[:4], "a", "b", "10", "invented speed assumption")
    a2 = T.check_alibi(events, sts[:4], "a", "b", "10", "invented speed assumption")
    assert a1 == a2 and a1["ok"] is True and json.dumps(a1, sort_keys=True) == json.dumps(a2, sort_keys=True)


def shuffled(rng, items):
    out = list(items)
    rng.shuffle(out)
    return out


def travel_and_conflict_cases():
    """Invented inputs with journeys, open travel items and conflicts, for the order tests."""
    events, sts = base_input()
    lp = pair(LONDON, PARIS)
    out = [(events, sts), (events, sts + fixed("f", "c", t("11:00"), t("10:00"))),
           (events, sts + [gap("s7", "a", "b", None, "100"), gap("s8", "a", "b", None, "120")]),
           (lp, [travel("t", "a", "b", "95.5"), gap("g1", "a", "b", None, "3600"), gap("g2", "a", "b", None, "3600")]),
           (lp, [travel("t", "a", "b", "94"), gap("g1", "a", "b", None, "3600"), gap("g2", "a", "b", None, "3600"), dur("d", "a", "10")]),
           (lp, cities(9, 11)[1] + [travel("t", "a", "b", "95.5"), travel("u", "a", "b", "95.6"), dur("z", "b", "3600", "3600")]),
           (lp, cities(9, 10)[1] + [travel("t", "a", "b", "96"), same("x", "a", "b", "start"), dur("y", "a", "1")])]
    return out


def test_the_order_of_statements_and_events_does_not_change_the_result():
    rng = random.Random(5)
    cases = [(events, sts) for name, events, sts, domain in CASES[:60] + CASES[160:200]] + travel_and_conflict_cases()
    seen = set()
    for events, sts in cases:
        r = solve(events, sts)
        assert r["ok"] is True, (events, sts, r)
        seen.add(r["status"])
        seen |= {o["kind"] for o in r["open"]}
        for _ in range(3):
            q = solve(shuffled(rng, events), shuffled(rng, sts))
            assert q == r, (events, sts)
    assert {SAT, UNSAT, OPEN, "travel", "order", "bound"} <= seen


def test_the_order_of_statements_and_events_does_not_change_the_alibi_result():
    rng = random.Random(6)
    for events, sts in [cities(9, 11), cities(11, 9), (cities(9, 11)[0], cities(9, 11)[1] + [dur("s9", "a", "7200"), dur("s8", "a", None, "60")])]:
        for speed in ("94", "95.5", "96"):
            r = T.check_alibi(events, sts, "a", "b", speed, ALIBI_SOURCE)
            assert r["ok"] is True
            for _ in range(3):
                assert T.check_alibi(shuffled(rng, events), shuffled(rng, sts), "a", "b", speed, ALIBI_SOURCE) == r, speed


def test_an_open_travel_item_is_the_same_whatever_the_order_of_the_statements():
    # invented: one journey from London to Paris at 95.5 m/s and two gaps of at most an hour; either gap with the journey is unclear
    events = pair(LONDON, PARIS)
    by_id = {"t": travel("t", "a", "b", "95.5"), "g1": gap("g1", "a", "b", None, "3600"), "g2": gap("g2", "a", "b", None, "3600")}
    results = [solve(events, [by_id[i] for i in order]) for order in (["t", "g1", "g2"], ["g2", "g1", "t"], ["g1", "t", "g2"])]
    assert results[0] == results[1] == results[2]
    r = results[0]
    assert r["status"] == OPEN and r["conflict"] is None
    legs = open_kinds(r, "travel")
    assert len(legs) == 1
    named = ids_of(legs[0]["statements"])
    assert named == sorted(named) and "t" in named and len(named) == 2 and set(named) < {"t", "g1", "g2"}
    assert solve(events, [by_id[i] for i in named])["status"] == OPEN
    assert solve(pair(LONDON, PARIS), [by_id["t"]])["open"] == []


def test_conflicts_list_their_statements_in_id_order():
    events = [ev("a")]
    sts = [at("z9", "a", "start", t("10:00"), t("10:00")), at("b1", "a", "end", t("09:00"), t("09:00")), dur("m5", "a", "1800")]
    for order in (sts, sts[::-1], [sts[1], sts[2], sts[0]]):
        r = solve(events, order)
        assert r["status"] == UNSAT and conflict_ids(r) == ["b1", "z9"], order


# ---------------------------------------------------------------- input rules, both sides of each boundary

def test_number_of_events():
    assert solve([ev("e%d" % i) for i in range(100)], [])["ok"] is True
    assert refuses(solve([ev("e%d" % i) for i in range(101)], []), "too_many_events")
    for bad in ([], None, "a", {"id": "a"}, 5):
        assert refuses(solve(bad, []), "no_events"), bad


def test_number_of_statements():
    assert solve([ev("a")], [dur("s%d" % i, "a", "0", "10") for i in range(400)])["ok"] is True
    assert refuses(solve([ev("a")], [dur("s%d" % i, "a", "0", "10") for i in range(401)]), "too_many_statements")
    r = solve([ev("a")], [])
    assert r["ok"] is True and r["status"] == SAT and r["open"] == [] and r["conflict"] is None
    for bad in (None, "x", {"id": "s"}, 5):
        assert refuses(solve([ev("a")], bad), "bad_statements"), bad


def test_ids():
    for good in ("a" * 64, "a-b_1", "A", "7", "9-x"):
        assert solve([ev(good)], [])["ok"] is True, good
        assert solve([ev("a")], [dur(good, "a", "1")])["ok"] is True, good
    for bad in ("a" * 65, "-a", "_a", "", "a b", "\u00e9", "\u0661", "a\u00e9", None, 5, True, ["a"]):
        assert refuses(solve([ev(bad)], []), "bad_event"), bad
        assert refuses(solve([ev("a")], [dur(bad, "a", "1")]), "bad_statement"), bad
    assert refuses(solve([ev("a"), ev("a")], []), "duplicate_id")
    assert refuses(solve([ev("a")], [dur("s1", "a", "1"), dur("s1", "a", "2")]), "duplicate_id")
    for bad in (None, "a", 5, ["a"]):
        assert refuses(solve([bad], []), "bad_event"), bad
        assert refuses(solve([ev("a")], [bad]), "bad_statement"), bad


def test_unknown_keys_missing_events_and_sources():
    assert refuses(solve([{"id": "a", "colour": "red"}], []), "bad_event")
    assert refuses(solve([ev("a")], [dict(dur("s1", "a", "1"), max_second="5")]), "bad_statement")
    assert refuses(solve([ev("a")], [dict(dur("s1", "a", "1"), point="start")]), "bad_statement")          # a key of another kind
    assert refuses(solve([ev("a")], [dict(at("s1", "a", "start", t("10:00")), min_seconds="1")]), "bad_statement")
    assert refuses(solve([ev("a")], [st("s1", "duration_of", event="a", min_seconds="1")]), "bad_statement")
    assert refuses(solve([ev("a")], [{"id": "s1", "source": "invented", "event": "a", "min_seconds": "1"}]), "bad_statement")
    assert refuses(solve([ev("a")], [at("s1", "a", "middle", t("10:00"))]), "bad_statement")
    assert refuses(solve([ev("a"), ev("b")], [same("s1", "a", "b", "middle")]), "bad_statement")
    assert refuses(solve([ev("a")], [dur("s1", "x", "1")]), "unknown_event")
    assert refuses(solve([ev("a")], [gap("s1", "a", "x", "1")]), "unknown_event")
    assert refuses(solve([ev("a")], [at("s1", "x", "start", t("10:00"))]), "unknown_event")
    assert refuses(solve([ev("a")], [same("s1", "x", "a", "end")]), "unknown_event")
    for bad in ("", "   ", "x" * 501, None, 5, ["a source"]):
        assert refuses(solve([ev("a")], [dict(dur("s1", "a", "1"), source=bad)]), "bad_source"), bad
    s = dur("s1", "a", "1")
    del s["source"]
    assert refuses(solve([ev("a")], [s]), "bad_source")
    assert solve([ev("a")], [dur("s1", "a", "1", source="x" * 500)])["ok"] is True


def test_seconds():
    for good in ("10", 10, "0.5", "1/4", "0.000001", "1000000000", "0", 0):
        assert solve([ev("a")], [dur("s1", "a", good)])["ok"] is True, good
        assert solve([ev("a")], [dur("s1", "a", None, good)])["ok"] is True, good
    for bad in ("1/3", "0.0000001", "1000000000.000001", 2.5, True, None, "x", 10 ** 5000, "1e999", "", "\u00b2"):
        assert refuses(solve([ev("a")], [dict(dur("s1", "a", "1"), min_seconds=bad)]), "bad_seconds"), bad
        assert refuses(solve([ev("a")], [dict(dur("s1", "a", None, "1"), max_seconds=bad)]), "bad_seconds"), bad
        assert refuses(solve([ev("a"), ev("b")], [dict(gap("s1", "a", "b", "1"), min_seconds=bad)]), "bad_seconds"), bad
    assert refuses(solve([ev("a")], [dur("s1", "a", "-0.000001")]), "bad_seconds")
    assert refuses(solve([ev("a")], [dur("s1", "a", None, "-0.000001")]), "bad_seconds")
    for good in ("-5", "-0.000001", "-1000000000", -7):
        assert solve([ev("a"), ev("b")], [gap("s1", "a", "b", good)])["ok"] is True, good
        assert solve([ev("a"), ev("b")], [gap("s1", "a", "b", None, good)])["ok"] is True, good
    assert refuses(solve([ev("a"), ev("b")], [gap("s1", "a", "b", "-1000000000.000001")]), "bad_seconds")


def test_bounds_that_cross_are_refused_and_equal_bounds_are_accepted():
    assert solve([ev("a")], [at("s1", "a", "start", t("10:00"), t("10:00"))])["ok"] is True
    assert refuses(solve([ev("a")], [at("s1", "a", "start", t("10:00:00.000001"), t("10:00"))]), "bad_bounds")
    assert solve([ev("a")], [dur("s1", "a", "5", "5")])["ok"] is True
    assert refuses(solve([ev("a")], [dur("s1", "a", "5.000001", "5")]), "bad_bounds")
    assert solve([ev("a"), ev("b")], [gap("s1", "a", "b", "-5", "-5")])["ok"] is True
    assert refuses(solve([ev("a"), ev("b")], [gap("s1", "a", "b", "-4.999999", "-5")]), "bad_bounds")
    assert refuses(solve([ev("a")], [at("s1", "a", "start")]), "bad_statement")
    assert refuses(solve([ev("a")], [dur("s1", "a")]), "bad_statement")
    assert refuses(solve([ev("a"), ev("b")], [gap("s1", "a", "b")]), "bad_statement")


def test_a_gap_may_name_its_points():
    # invented: a from 10:00 to 10:30, b from 10:40 to 11:00
    events = [ev("a"), ev("b")]
    pins = fixed("fa", "a", t("10:00"), t("10:30")) + fixed("fb", "b", t("10:40"), t("11:00"))
    for frm, to, secs in (("end", "start", 600), ("start", "start", 2400), ("end", "end", 1800), ("start", "end", 3600)):
        exact = solve(events, pins + [gap("g", "a", "b", str(secs), str(secs), frm, to)])
        assert exact["ok"] is True and exact["status"] == SAT, (frm, to)
        check_timeline_of(events, pins + [gap("g", "a", "b", str(secs), str(secs), frm, to)], exact)
        assert solve(events, pins + [gap("g", "a", "b", F.decimal_string(secs + US, 6), None, frm, to)])["status"] == UNSAT, (frm, to)
        assert solve(events, pins + [gap("g", "a", "b", None, F.decimal_string(secs - US, 6), frm, to)])["status"] == UNSAT, (frm, to)


def test_a_gap_without_points_runs_from_the_end_of_first_to_the_start_of_then():
    events = [ev("a"), ev("b")]
    pins = fixed("fa", "a", t("10:00"), t("10:30")) + fixed("fb", "b", t("10:40"), t("11:00"))
    for frm, to in ((None, None), ("end", None), (None, "start"), ("end", "start")):
        assert solve(events, pins + [gap("g", "a", "b", "600", "600", frm, to)])["status"] == SAT, (frm, to)
        assert solve(events, pins + [gap("g", "a", "b", "600.000001", None, frm, to)])["status"] == UNSAT, (frm, to)
    assert solve(events, pins + [gap("g", "a", "b", "2400", "2400", "start")])["status"] == SAT
    assert solve(events, pins + [gap("g", "a", "b", "1800", "1800", None, "end")])["status"] == SAT


def test_a_gap_point_that_is_not_start_or_end_is_refused():
    for bad in ("middle", "Start", "END", "", " start", None, 1, True, ["start"]):
        assert refuses(solve([ev("a"), ev("b")], [dict(gap("g", "a", "b", "0"), from_point=bad)]), "bad_statement"), bad
        assert refuses(solve([ev("a"), ev("b")], [dict(gap("g", "a", "b", "0"), to_point=bad)]), "bad_statement"), bad
    assert refuses(solve([ev("a")], [dict(dur("s1", "a", "1"), from_point="start")]), "bad_statement")
    assert refuses(solve([ev("a"), ev("b")], [dict(same("s1", "a", "b", "start"), to_point="start")]), "bad_statement")


ACCEPTED_TIMES = [t(c, z) for c in ("10:00", "10:00:30", "10:00:30.5", "10:00:30.123456") for z in ("", "Z", "+05:30", "-08:00")]
REFUSED_TIMES = ["2024-03-01T10:00+05:60", "2024-03-01T10:00-05:60", "2024-03-01T10:00+24:00", "2024-03-01T10:00-24:00", "2024-03-01T24:00:00",
                 "2024-03-01T24:00:00.000000Z", "2024-03-01T23:59:60", "2024-03-01T23:59:60.5+01:00", "2024-03-01", "2024-03-01T10:00:30.1234567", "2024-03-01T24:00", "2024-03-01T24:00Z", "2016-12-31T23:59:60Z", "2024-03-01T10:00:60",
                 "2024-03-01 10:00", "2024-03-01t10:00", "2024-03-01T10:00z", "2024-03-01T10:00+0530", "2024-03-01T10:00+05", "2024-03-01T10:00+05:30:00",
                 "2024-W09-5", "2024-W09-5T10:00", " 2024-03-01T10:00", "2024-03-01T10:00 ", "2024-03-01T10:00:30.", "2024-03-01T10",
                 "2024-3-1T10:00", "2024-03-01T1\u0660:00", "\uff12024-03-01T10:00", "2024-03-01T10:00:30.123456+05:30x", "2024-13-01T10:00",
                 "2024-02-30T10:00", "2024-03-01T25:00", "2024-03-01T10:61", "", "x", None, 20240301, 1.5, True, ["2024-03-01T10:00"]]


def test_the_accepted_time_texts_are_read_exactly():
    assert t("10:00:00.000000+05:30") and len(t("10:00:00.000000+05:30")) == 32
    for text in ACCEPTED_TIMES + [t("10:00:00.000000+05:30")]:
        r = solve([ev("a")], [at("s1", "a", "start", text, text)])
        assert r["ok"] is True, text
        assert when(r["timeline"][0]["start"]) == when(text), text


def test_the_refused_time_texts_give_bad_time():
    for text in REFUSED_TIMES:
        assert refuses(solve([ev("a")], [dict(at("s1", "a", "start", t("10:00")), earliest=text)]), "bad_time"), text
        assert refuses(solve([ev("a")], [dict(at("s1", "a", "start", None, t("10:00")), latest=text)]), "bad_time"), text


def test_zones():
    assert refuses(solve([ev("a"), ev("b")], [at("s1", "a", "start", t("10:00", "Z")), at("s2", "b", "start", t("11:00"))]), "mixed_timezones")
    assert refuses(solve([ev("a")], [at("s1", "a", "start", t("10:00", "Z"), t("11:00"))]), "mixed_timezones")
    assert solve([ev("a"), ev("b")], [at("s1", "a", "start", t("10:00", "Z")), at("s2", "b", "start", t("11:00", "+01:00"))])["ok"] is True
    assert solve([ev("a"), ev("b")], [at("s1", "a", "start", t("10:00")), at("s2", "b", "start", t("11:00"))])["ok"] is True
    pinned = [at("s1", "a", "start", t("10:00", "+01:00"), t("10:00", "+01:00")), same("s3", "a", "b", "start")]
    r = solve([ev("a"), ev("b")], pinned + [at("s2", "b", "start", t("09:00", "Z"), t("09:00", "Z"))])
    assert r["ok"] is True and r["status"] != UNSAT
    for row in r["timeline"]:
        assert when(row["start"]).utcoffset() == timedelta(0) and when(row["start"]) == when(t("09:00", "Z"))
    r = solve([ev("a"), ev("b")], pinned + [at("s2", "b", "start", t("09:00:00.000001", "Z"), t("09:00:00.000001", "Z"))])
    assert r["ok"] is True and r["status"] == UNSAT and sorted(conflict_ids(r)) == ["s1", "s2", "s3"]


def test_leap_seconds_are_not_counted():
    pin = fixed("f", "a", "2016-12-31T23:59:59Z", "2017-01-01T00:00:00Z")
    assert solve([ev("a")], pin + [dur("s1", "a", "1", "1")])["status"] == SAT
    r = solve([ev("a")], pin + [dur("s1", "a", "2", "2")])
    assert r["ok"] is True and r["status"] == UNSAT


def test_a_result_time_outside_the_years_1_to_9999_is_refused():
    early = lambda day: fixed("f", "a", "0001-01-%sT00:00" % day, "0001-01-%sT00:00" % day) + [gap("s1", "b", "a", "86400")]      # noqa: E731
    assert refuses(solve([ev("a"), ev("b")], early("01")), "out_of_range")
    r = solve([ev("a"), ev("b")], early("02"))
    assert r["ok"] is True and r["status"] != UNSAT
    late = lambda g: fixed("f", "a", "9999-12-31T00:00", "9999-12-31T00:00") + [gap("s1", "a", "c", g)]                          # noqa: E731
    assert refuses(solve([ev("a"), ev("c")], late("86400")), "out_of_range")
    r = solve([ev("a"), ev("c")], late("86399"))
    assert r["ok"] is True and r["status"] != UNSAT


# ---------------------------------------------------------------- answers

def test_every_timeline_passes_the_simple_checker():
    for name, events, sts, domain in CASES:
        r = solve(events, sts)
        assert r["ok"] is True, (events, sts, r)
        if r["status"] == UNSAT:
            assert r["timeline"] is None
        else:
            check_timeline_of(events, sts, r)


def test_the_checker_on_hand_made_timelines_with_every_kind_and_travel():
    events, sts = base_input()
    r = solve(events, sts)
    assert r["ok"] is True and r["status"] != UNSAT
    check_timeline_of(events, sts, r)
    r = solve(events[:2], [dur("s1", "a", "10", "20"), travel("s2", "a", "b", "1")])
    check_timeline_of(events[:2], [dur("s1", "a", "10", "20"), travel("s2", "a", "b", "1")], r)


# Invented system of eight difference constraints on five values x1..x5 (each an event of duration 0); "x_j - x_i <= c" is written as a
# gap from x_i to x_j with max_seconds c.
SYSTEM = [(2, 1, 0), (5, 1, -1), (5, 2, 1), (1, 3, 5), (1, 4, 4), (3, 4, -1), (3, 5, -3), (4, 5, -3)]


def system(last):
    events = [ev("x%d" % i) for i in range(1, 6)]
    sts = [dur("d%d" % i, "x%d" % i, "0", "0") for i in range(1, 6)]
    for k, (i, j, c) in enumerate(SYSTEM[:-1] + [(4, 5, last)]):
        sts.append(gap("g%d" % (k + 1), "x%d" % i, "x%d" % j, None, str(c)))
    return events, sts


def test_an_invented_system_of_difference_constraints_has_the_expected_timeline():
    events, sts = system(-3)
    r = solve(events, sts)
    assert r["ok"] is True and r["status"] != UNSAT
    assert [row["start_seconds"] for row in r["timeline"]] == ["0", "2", "5", "4", "1"]
    assert [row["end_seconds"] for row in r["timeline"]] == ["0", "2", "5", "4", "1"]
    check_timeline_of(events, sts, r)
    assert brute([e["id"] for e in events], sts, range(0, 10), first_only=True)


def test_closing_a_negative_cycle_makes_the_same_system_unsatisfiable():
    events, sts = system(-4)
    assert not brute([e["id"] for e in events], sts, range(0, 10), first_only=True)          # the negative bounds add up to 9
    r = solve(events, sts)
    assert r["ok"] is True and r["status"] == UNSAT and r["timeline"] is None and "g8" in conflict_ids(r)


def test_unsatisfiable_exactly_when_the_brute_force_search_finds_no_timeline():
    assert len(CASES) >= 300
    seen = set()
    for name, events, sts, domain in CASES:
        found = brute([e["id"] for e in events], sts, domain, first_only=True)
        r = solve(events, sts)
        assert r["ok"] is True, (events, sts, r)
        assert (r["status"] == UNSAT) == (not found), (name, events, sts, r["status"])
        seen.add((name, r["status"]))
    assert {("anchored", UNSAT), ("relative", UNSAT), ("anchored", SAT), ("anchored", OPEN), ("relative", OPEN)} <= seen


def assert_irreducible(events, sts, r):
    by_id = {s["id"]: s for s in sts}
    picked = conflict_ids(r)
    assert picked and len(set(picked)) == len(picked) and set(picked) <= set(by_id)
    assert picked == sorted(picked)                                                       # id order, whatever the input order
    assert r["conflict"]["statements"] == [{"id": i, "source": by_id[i]["source"]} for i in picked]
    assert solve(events, [by_id[i] for i in picked])["status"] == UNSAT
    for drop in picked:
        rest = solve(events, [by_id[i] for i in picked if i != drop])
        assert rest["ok"] is True and rest["status"] != UNSAT, (picked, drop)


def test_every_conflict_is_irreducible():
    n = 0
    for name, events, sts, domain in CASES:
        r = solve(events, sts)
        if r["status"] == UNSAT:
            assert_irreducible(events, sts, r)
            n += 1
    assert n >= 20


def test_a_cycle_through_a_statement_that_is_not_needed_is_cut_down():
    # invented: the start pinned at 10:00 and the end pinned at 09:00 conflict through the rule end >= start alone; a minimum duration
    # gives a second, more negative cycle through both pins that is not irreducible
    sts = [dur("s3", "a", "1800"), at("s1", "a", "start", t("10:00"), t("10:00")), at("s2", "a", "end", t("09:00"), t("09:00"))]
    r = solve([ev("a")], sts)
    assert r["ok"] is True and r["status"] == UNSAT
    assert r["conflict"] == {"statements": [{"id": "s1", "source": "invented witness s1"}, {"id": "s2", "source": "invented witness s2"}], "events": ["a"]}
    assert_irreducible([ev("a")], sts, r)
    r = solve([ev("a")], [dict(s, source="invented source %d" % i) for i, s in enumerate(sts)])
    assert [x["source"] for x in r["conflict"]["statements"]] == ["invented source 1", "invented source 2"]


def test_a_conflict_that_rests_on_end_after_start_names_the_event():
    sts = fixed("f", "a", t("10:00"), t("09:00"))
    r = solve([ev("a"), ev("b")], sts + [dur("s1", "b", "5")])
    assert r["ok"] is True and r["status"] == UNSAT and r["timeline"] is None
    assert r["conflict"] == {"statements": [{"id": "fe", "source": "invented witness fe"}, {"id": "fs", "source": "invented witness fs"}], "events": ["a"]}
    assert CONFLICT_NOTE in r["notes"] and r["summary"] == SUMMARY[UNSAT]
    r = solve([ev("a"), ev("b")], [at("s1", "a", "start", t("10:00"), t("10:00")), at("s2", "b", "start", t("09:00"), t("09:00")), same("s3", "a", "b", "start")])
    assert r["status"] == UNSAT and r["conflict"]["events"] == []


def test_windows_are_the_tightest_bounds_the_brute_force_search_finds():
    checked = 0
    for name, events, sts, domain in CASES:
        if name != "anchored":
            continue
        ids = [e["id"] for e in events]
        sols = brute(ids, sts, domain)
        r = solve(events, sts)
        if not sols:
            assert r["status"] == UNSAT
            continue
        assert sorted(w["event"] for w in r["windows"]) == sorted(ids)
        for w in r["windows"]:
            for p in ("start", "end"):
                values = [x[(w["event"], p)] for x in sols]
                assert since_t0(w[p]["earliest"]) == min(values) and since_t0(w[p]["latest"]) == max(values), (events, sts, w)
        assert open_kinds(r, "bound") == []
        checked += 1
    assert checked >= 80


def test_a_side_with_no_bound_is_none_and_open():
    r = solve([ev("a"), ev("b")], [at("s1", "a", "start", t("10:00")), gap("s2", "a", "b", "0", "60"), dur("s3", "b", None, "30")])
    assert r["ok"] is True and r["status"] == OPEN
    wa, wb = r["windows"]
    assert when(wa["start"]["earliest"]) == when(t("10:00")) and wa["start"]["latest"] is None and wa["end"]["latest"] is None
    assert when(wa["end"]["earliest"]) == when(t("10:00")) and when(wb["start"]["earliest"]) == when(t("10:00")) and when(wb["end"]["earliest"]) == when(t("10:00"))
    assert wb["start"]["latest"] is None and wb["end"]["latest"] is None
    bounds = sorted((o["event"], o["point"], o["side"]) for o in open_kinds(r, "bound"))
    assert bounds == [("a", "end", "latest"), ("a", "start", "latest"), ("b", "end", "latest"), ("b", "start", "latest")]
    r = solve([ev("a"), ev("b")], [at("s1", "a", "start", t("10:00")), at("s4", "a", "end", None, t("10:30")), gap("s2", "a", "b", "0", "60"),
                                   dur("s3", "b", None, "30")])
    assert r["status"] == SAT and open_kinds(r, "bound") == []
    assert when(r["windows"][1]["end"]["latest"]) == when(t("10:31:30"))


def test_orders_and_status_against_the_brute_force_search():
    for name, events, sts, domain in CASES:
        if name != "anchored":
            continue
        ids = [e["id"] for e in events]
        sols = brute(ids, sts, domain)
        r = solve(events, sts)
        if not sols:
            continue
        forced = expected_orders(ids, sols)
        got = {frozenset(o["events"]) for o in open_kinds(r, "order")}
        assert got == {pair for pair, f in forced.items() if not f}, (events, sts, r["open"])
        assert r["status"] == (SAT if all(forced.values()) else OPEN)


def test_touching_is_before_and_one_microsecond_earlier_is_open():
    a = fixed("fa", "a", t("10:00"), t("11:00"))
    r = solve([ev("a"), ev("b")], a + fixed("fb", "b", t("11:00"), t("12:00")))
    assert r["status"] == SAT and r["open"] == [] and r["conflict"] is None and r["summary"] == SUMMARY[SAT]
    r = solve([ev("a"), ev("b")], a + [at("w", "b", "start", t("11:00"), t("12:00")), at("e", "b", "end", t("12:00"), t("12:00"))])
    assert r["status"] == SAT and r["open"] == []
    r = solve([ev("a"), ev("b")], a + [at("w", "b", "start", t("10:59:59.999999"), t("12:00")), at("e", "b", "end", t("12:00"), t("12:00"))])
    assert r["status"] == OPEN and r["summary"] == SUMMARY[OPEN]
    assert [set(o["events"]) for o in r["open"]] == [{"a", "b"}] and r["open"][0]["kind"] == "order"
    r = solve([ev("a"), ev("b")], a + fixed("fb", "b", t("10:30"), t("11:30")))
    assert r["status"] == SAT and r["open"] == []


def test_status_is_satisfiable_exactly_when_nothing_is_open():
    for name, events, sts, domain in CASES:
        r = solve(events, sts)
        assert r["summary"] == SUMMARY[r["status"]]
        if r["status"] == UNSAT:
            assert r["conflict"] is not None
        else:
            assert r["conflict"] is None and (r["status"] == SAT) == (r["open"] == [])


def test_with_no_at_statement_the_timeline_is_relative():
    for name, events, sts, domain in CASES:
        if name != "relative":
            continue
        r = solve(events, sts)
        if r["status"] == UNSAT:
            continue
        assert r["windows"] == [] and open_kinds(r, "bound") == []
        assert all(row["start"] is None and row["end"] is None for row in r["timeline"])
        assert min(Fraction(row["start_seconds"]) for row in r["timeline"]) == 0 and "0" in [row["start_seconds"] for row in r["timeline"]]
    r = solve([ev("a"), ev("b")], [dur("s1", "a", "3600", "3600"), gap("s2", "a", "b", "0.5", "0.5")])
    assert r["windows"] == [] and r["status"] == SAT
    assert [(row["start_seconds"], row["end_seconds"]) for row in r["timeline"]] == [("0", "3600"), ("7201/2", "7201/2")]


def test_agreement_with_check_timeline():
    rng = random.Random(23)
    hits = {True: 0, False: 0}
    for _ in range(220):
        n = rng.randint(2, 4)
        ids = ["e%d" % i for i in range(n)]
        times = {}
        for e in ids:
            s = rng.randint(0, 40)
            times[e] = (s, s + (rng.randint(-2, -1) if rng.random() < 0.1 else rng.randint(0, 6)))
        pairs = [rng.sample(ids, 2) for _ in range(rng.randint(0, 4))]
        mins = [rng.randint(-20, 5) for _ in pairs]
        old = F.check_timeline([{"id": e, "start": clock(times[e][0]), "end": clock(times[e][1])} for e in ids],
                               [{"first": a, "then": b, "min_gap_seconds": m} for (a, b), m in zip(pairs, mins)])
        codes = {x["code"] for x in old["findings"]}
        sts = []
        for e in ids:
            sts += fixed(e + "_", e, clock(times[e][0]), clock(times[e][1]))
        sts += [gap("g%d" % k, a, b, str(m)) for k, ((a, b), m) in enumerate(zip(pairs, mins))]
        r = solve([ev(e) for e in ids], sts)
        broken = bool(codes & {"end_before_start", "order_violation"})
        assert (r["status"] == UNSAT) == broken, (times, pairs, mins, codes, r["status"])
        hits[broken] += 1
    assert min(hits.values()) >= 40


# ---------------------------------------------------------------- travel and alibi

def pair(place_a=("0", "0"), place_b=("0.01", "0.01"), actor_a="invented-actor", actor_b="invented-actor"):
    return [ev("a", actor_a, list(place_a) if place_a else None), ev("b", actor_b, list(place_b) if place_b else None)]


def test_travel_needs_one_actor_and_two_places():
    go = lambda events: solve(events, [travel("s1", "a", "b", "10")])           # noqa: E731
    assert go(pair())["ok"] is True
    assert refuses(go(pair(place_a=None)), "bad_travel") and refuses(go(pair(place_b=None)), "bad_travel")
    assert refuses(go(pair(actor_a=None)), "bad_travel") and refuses(go(pair(actor_a=None, actor_b=None)), "bad_travel")
    assert refuses(go(pair(actor_b="invented-other-actor")), "bad_travel") and refuses(go(pair(actor_b="Invented-actor")), "bad_travel")


def test_places_actors_and_speeds():
    go = lambda events, speed="10": solve(events, [travel("s1", "a", "b", speed)])          # noqa: E731
    for bad in ((0.5, "0"), ("91", "0"), ("-91", "0"), ("0", "181"), (10 ** 5000, "0"), ("0", 10 ** 5000), ("x", "0"), (None, "0")):
        assert refuses(go(pair(place_a=bad)), "bad_place"), bad
    for bad in (["0"], ["0", "0", "0"], "0,0", {"lat": "0"}):
        e = pair()
        e[0]["place"] = bad
        assert refuses(go(e), "bad_place"), bad
    assert go(pair(place_a=("90", "180")))["ok"] is True and go(pair(place_a=("-90", "-180")))["ok"] is True
    for bad in ("0", "1000001", 2.5, "-1", "x", None, True, 10 ** 5000):
        assert refuses(solve(pair(), [dict(travel("s1", "a", "b", "10"), max_speed_mps=bad)]), "bad_speed"), bad
    missing = travel("s1", "a", "b", "10")
    del missing["max_speed_mps"]
    assert refuses(solve(pair(), [missing]), "bad_speed")
    assert go(pair(), "1000000")["ok"] is True and go(pair(), 3)["ok"] is True and go(pair(), "0.5")["ok"] is True
    for bad in ("", "   ", "x" * 101, 5):
        assert refuses(solve(pair(actor_a=bad), []), "bad_event"), bad
    assert solve(pair(actor_a="x" * 100, actor_b="x" * 100), [travel("s1", "a", "b", "10")])["ok"] is True


def band(monkeypatch):
    monkeypatch.setattr(G, "_great_circle", lambda *a: (Decimal(1000), Decimal(0)))
    events = pair(("0", "0"), ("1", "1"))
    probe = solve(events, [travel("s1", "a", "b", "1")])
    leg = probe["travel"][0]
    return events, Fraction(leg["shortest_seconds"]), Fraction(leg["longest_seconds"])


def at_gap(events, seconds):
    sts = fixed("fa", "a", clock(0, "Z"), clock(0, "Z")) + fixed("fb", "b", clock(seconds, "Z"), clock(seconds, "Z")) + [travel("s1", "a", "b", "1")]
    return solve(events, sts)


def test_the_travel_band_reported(monkeypatch):
    events, shortest, longest = band(monkeypatch)
    probe = solve(events, [travel("s1", "a", "b", "1")])
    assert probe["travel"] == [{"id": "s1", "shortest_seconds": probe["travel"][0]["shortest_seconds"], "longest_seconds": probe["travel"][0]["longest_seconds"]}]
    assert 995 - 2 * US <= shortest < 995 and 1005 < longest <= 1005 + 2 * US
    assert (shortest / US).denominator == 1 and (longest / US).denominator == 1


def test_the_edges_of_the_travel_band(monkeypatch):
    events, shortest, longest = band(monkeypatch)
    r = at_gap(events, shortest - US)
    assert r["status"] == UNSAT and "s1" in conflict_ids(r)
    assert_irreducible(events, fixed("fa", "a", clock(0, "Z"), clock(0, "Z")) + fixed("fb", "b", clock(shortest - US, "Z"), clock(shortest - US, "Z"))
                       + [travel("s1", "a", "b", "1")], r)
    for g in (shortest, longest - US):
        r = at_gap(events, g)
        assert r["status"] == OPEN and r["conflict"] is None, g
        legs = open_kinds(r, "travel")
        assert len(legs) == 1 and "s1" in ids_of(legs[0]["statements"]) and len(r["open"]) == 1, g
        check_timeline_of(events, fixed("fa", "a", clock(0, "Z"), clock(0, "Z")) + fixed("fb", "b", clock(g, "Z"), clock(g, "Z")) + [travel("s1", "a", "b", "1")], r)
    for g in (longest, longest + US):
        r = at_gap(events, g)
        assert r["status"] == SAT and r["open"] == [] and r["conflict"] is None, g


def test_without_fixed_times_the_strict_timeline_is_returned(monkeypatch):
    events, shortest, longest = band(monkeypatch)
    sts = [travel("s1", "a", "b", "1")]
    r = solve(events, sts)
    assert r["ok"] is True and open_kinds(r, "travel") == [] and r["conflict"] is None
    check_timeline_of(events, sts, r)
    rows = {row["event"]: row for row in r["timeline"]}
    assert Fraction(rows["b"]["start_seconds"]) - Fraction(rows["a"]["end_seconds"]) >= longest


def test_agreement_with_feasible_travel():
    rng = random.Random(26)
    outcome = {"conflict": 0, "open": 0, "settled": 0}
    verdicts = set()
    for _ in range(200):
        la, lo = rng.randint(-600000, 600000), rng.randint(-1700000, 1700000)
        a = ("%.4f" % (la / 10 ** 4), "%.4f" % (lo / 10 ** 4))
        b = ("%.4f" % ((la + rng.randint(-5000, 5000)) / 10 ** 4), "%.4f" % ((lo + rng.randint(-5000, 5000)) / 10 ** 4))
        speed = rng.choice(["1", "1.5", "3", "10", "25.5", "100"])
        base = G.feasible_travel(*a, *b, "1", speed)
        lo_s, hi_s = Fraction(base["shortest_possible_m"]) / Fraction(speed), Fraction(base["longest_possible_m"]) / Fraction(speed)
        target = rng.choice([lo_s, hi_s, (lo_s + hi_s) / 2, lo_s * Fraction(rng.randint(990, 1010), 1000), hi_s * Fraction(rng.randint(990, 1010), 1000)])
        us = max(1, int(target * 10 ** 6) + rng.randint(-3, 3))
        g = Fraction(us, 10 ** 6)
        fe = G.feasible_travel(*a, *b, F.decimal_string(g, 6), speed)
        verdicts.add(fe["verdict"])
        events = pair(a, b)
        sts = fixed("fa", "a", clock(0, "Z"), clock(0, "Z")) + fixed("fb", "b", clock(g, "Z"), clock(g, "Z")) + [travel("s1", "a", "b", speed)]
        r = solve(events, sts)
        assert r["ok"] is True, (a, b, speed, g, r)
        legs = open_kinds(r, "travel")
        if r["status"] == UNSAT:
            assert fe["verdict"] == "impossible" and "s1" in conflict_ids(r), (a, b, speed, g)
            outcome["conflict"] += 1
        elif legs:
            outcome["open"] += 1
        else:
            assert fe["verdict"] == "possible", (a, b, speed, g)
            outcome["settled"] += 1
        if fe["verdict"] == "unclear":
            assert legs and r["conflict"] is None and r["status"] == OPEN, (a, b, speed, g)
    assert verdicts == {"impossible", "unclear", "possible"} and min(outcome.values()) >= 20


ALIBI_SOURCE = "invented speed assumption"
ALIBI_UNCLEAR = "Under these statements and this speed limit, being at both places cannot be settled: it depends on the true distance, which the model of the Earth gives only within half a percent."
ALIBI_SUMMARY = {
    "possible": "Under these statements and this speed limit, being at both places is possible.",
    "impossible": "Under these statements and this speed limit, being at both places is not possible: in each order the listed statements cannot all hold together.",
    "unclear": ALIBI_UNCLEAR,
}


def cities(first_hour, second_hour):
    events = pair(LONDON, PARIS)
    sts = fixed("fa", "a", t("%02d:00" % first_hour, "Z"), t("%02d:00" % (first_hour + 1), "Z")) + fixed("fb", "b", t("%02d:00" % second_hour, "Z"), t("%02d:00" % (second_hour + 1), "Z"))
    return events, sts


def test_the_alibi_verdict_follows_feasible_travel_for_london_and_paris():
    for speed, verdict in (("94", "impossible"), ("95.5", "unclear"), ("96", "possible")):
        assert G.feasible_travel(*LONDON, *PARIS, "3600", speed)["verdict"] == verdict
        for hours in ((9, 11), (11, 9)):                                   # the journey takes the hour between the two events, in either order
            events, sts = cities(*hours)
            r = T.check_alibi(events, sts, "a", "b", speed, ALIBI_SOURCE)
            assert r["ok"] is True and r["verdict"] == verdict, (speed, hours, r.get("verdict"))
            assert r["summary"] == ALIBI_SUMMARY[verdict]
            r2 = T.check_alibi(events, sts, "b", "a", speed, ALIBI_SOURCE)
            assert r2["verdict"] == verdict, (speed, hours)


def test_conflicting_statements_are_not_checked():
    events, sts = cities(9, 11)
    sts = sts + [dur("s9", "a", "7200")]
    r = T.check_alibi(events, sts, "a", "b", "96", ALIBI_SOURCE)
    assert r["ok"] is True and r["verdict"] == "not_checked" and r["summary"].startswith("Under these statements")
    assert sorted(ids_of(r["conflict"]["statements"])) == ["fae", "fas", "s9"]


def test_two_events_at_the_same_place_are_possible():
    events = pair(LONDON, LONDON)
    for sts in ([], cities(9, 11)[1], cities(9, 10)[1]):
        r = T.check_alibi(events, sts, "a", "b", "1", ALIBI_SOURCE)
        assert r["ok"] is True and r["verdict"] == "possible" and r["summary"] == ALIBI_SUMMARY["possible"]
    overlap = fixed("fa", "a", t("09:00", "Z"), t("10:00", "Z")) + fixed("fb", "b", t("09:30", "Z"), t("10:30", "Z"))
    for first, second in (("a", "b"), ("b", "a")):
        r = T.check_alibi(events, overlap, first, second, "1", ALIBI_SOURCE)
        assert r["ok"] is True and r["verdict"] == "possible" and r["summary"] == ALIBI_SUMMARY["possible"]
    r = T.check_alibi(events, overlap + [dur("s9", "a", "7200")], "a", "b", "1", ALIBI_SOURCE)
    assert r["ok"] is True and r["verdict"] == "not_checked" and sorted(ids_of(r["conflict"]["statements"])) == ["fae", "fas", "s9"]


def test_alibi_refusals():
    events, sts = cities(9, 11)
    for one in ("a", "b"):
        assert refuses(T.check_alibi(events, sts, one, one, "10", ALIBI_SOURCE), "same_event"), one
        assert refuses(T.check_alibi(pair(LONDON, LONDON), [], one, one, "10", ALIBI_SOURCE), "same_event"), one
    assert refuses(T.check_alibi(events, sts, "a", "x", "10", ALIBI_SOURCE), "unknown_event")
    for bad in ("0", "1000001", 2.5, None):
        assert refuses(T.check_alibi(events, sts, "a", "b", bad, ALIBI_SOURCE), "bad_speed"), bad
    for bad in ("", "  ", "x" * 501, None):
        assert refuses(T.check_alibi(events, sts, "a", "b", "10", bad), "bad_source"), bad
    assert refuses(T.check_alibi(pair(place_b=None), [], "a", "b", "10", ALIBI_SOURCE), "bad_travel")
    assert refuses(T.check_alibi(pair(actor_b="invented-other-actor"), [], "a", "b", "10", ALIBI_SOURCE), "bad_travel")
    assert T.check_alibi(events, sts, "a", "b", "1000000", ALIBI_SOURCE)["ok"] is True


def test_wording_and_assumptions():
    for name, events, sts, domain in CASES[:40] + CASES[160:200]:
        r = solve(events, sts)
        assert r["summary"].startswith("Under these statements") and INPUT_NOTE in r["notes"]
    events, sts = base_input()
    r = solve(events, sts)
    text = " ".join(r["assumptions"])
    for phrase in ("the speed limit is the caller's assumption", "the route is not shorter than the great circle", "the Earth is a sphere within half a percent"):
        assert phrase in text, phrase
    r = T.check_alibi(*cities(9, 11), "a", "b", "96", ALIBI_SOURCE)
    assert r["summary"].startswith("Under these statements") and "the speed limit is the caller's assumption" in " ".join(r["assumptions"])
    assert re.findall(r"\b(lied|liar|lying|guilty|innocent)\b", inspect.getsource(T).lower()) == []


# ---------------------------------------------------------------- limits and cost

def at_the_limits(closing_min):
    """Invented: 100 events of one actor in a chain; 400 statements; a gap from the last event back to the first closes a cycle through
    all 200 points (a conflict when it asks for a positive gap)."""
    ids = ["e%02d" % i for i in range(100)]
    events = [ev(e, "invented-actor", ["0.%03d" % i, "0"]) for i, e in enumerate(ids)]
    sts = [dur("d%02d" % i, e, "1", "60") for i, e in enumerate(ids)]
    sts += [gap("g%02d" % i, ids[i], ids[i + 1], "1", "600") for i in range(99)]
    sts += [gap("h%02d" % i, ids[i], ids[i + 2], "0") for i in range(98)]
    sts += [at("w%02d" % i, e, "start", t("10:00", "Z"), "2024-03-13T10:00Z") for i, e in enumerate(ids)]
    sts += [travel("t0", ids[0], ids[1], "1000"), travel("t1", ids[1], ids[2], "1000"), gap("c", ids[99], ids[0], closing_min)]
    assert len(events) == T.MAX_EVENTS and len(sts) == T.MAX_STATEMENTS
    return events, sts


def test_solve_timeline_at_the_limits_is_fast_enough():
    for closing, status in (("-1000000", {SAT, OPEN}), ("1", {UNSAT})):
        events, sts = at_the_limits(closing)
        t0 = time.perf_counter()
        r = solve(events, sts)
        assert time.perf_counter() - t0 < 20
        assert r["ok"] is True and r["status"] in status
        if r["status"] == UNSAT:
            assert "c" in conflict_ids(r)
        else:
            check_timeline_of(events, sts, r)


def test_check_alibi_at_the_limits_is_fast_enough():
    for closing, verdicts in (("-1000000", {"possible"}), ("1", {"not_checked"})):
        events, sts = at_the_limits(closing)
        t0 = time.perf_counter()
        r = T.check_alibi(events, sts, "e00", "e99", "1000", ALIBI_SOURCE)
        assert time.perf_counter() - t0 < 20
        assert r["ok"] is True and r["verdict"] in verdicts


def test_the_limits_are_the_ones_in_the_code():
    assert (T.MAX_EVENTS, T.MAX_STATEMENTS) == (100, 400)


# ---------------------------------------------------------------- one place, calendar edges, journeys

def test_a_journey_between_events_at_one_place_still_orders_them():
    events = pair(LONDON, LONDON)
    r = solve(events, [travel("t", "a", "b", "1")])
    assert r["ok"] is True and open_kinds(r, "order") == [] and r["conflict"] is None
    rows = {row["event"]: row for row in r["timeline"]}
    assert Fraction(rows["b"]["start_seconds"]) >= Fraction(rows["a"]["end_seconds"])
    assert [(x["shortest_seconds"], x["longest_seconds"]) for x in r["travel"]] == [("0", "0")]
    overlap = fixed("fa", "a", t("09:00", "Z"), t("10:00", "Z")) + fixed("fb", "b", t("09:30", "Z"), t("10:30", "Z"))
    r = solve(events, overlap + [travel("t", "a", "b", "1")])
    assert r["status"] == UNSAT and conflict_ids(r) == ["fae", "fbs", "t"]
    assert solve(events, overlap)["status"] == SAT


def test_a_time_in_year_1_with_a_day_before_it_still_gives_a_timeline():
    # invented: a starts at the earliest calendar time or later, and b ends a day before a starts
    events = [ev("a"), ev("b")]
    sts = [at("s1", "a", "start", "0001-01-01T00:00"), gap("s2", "b", "a", "86400")]
    r = solve(events, sts)
    assert r["ok"] is True and r["status"] != UNSAT
    check_timeline_of(events, sts, r)
    rows = {row["event"]: row for row in r["timeline"]}
    assert when(rows["b"]["end"]) >= datetime(1, 1, 1) and when(rows["a"]["start"]) >= datetime(1, 1, 2)


def test_a_window_side_outside_the_calendar_is_none_and_the_call_is_ok():
    # invented: a starts within the first ten days of year 1; b ends one to three days before a starts
    events = [ev("a"), ev("b")]
    sts = [at("s1", "a", "start", "0001-01-01T00:00", "0001-01-10T00:00"), gap("s2", "b", "a", "86400", "259200")]
    r = solve(events, sts)
    assert r["ok"] is True and r["status"] != UNSAT
    check_timeline_of(events, sts, r)
    wb = {w["event"]: w for w in r["windows"]}["b"]
    assert wb["end"]["earliest"] is None and when(wb["end"]["latest"]) == datetime(1, 1, 9)
    noted = "out_of_range" in json.dumps(r["notes"]) + json.dumps(r["windows"])
    assert noted or ("b", "end", "earliest") in [(o["event"], o["point"], o["side"]) for o in open_kinds(r, "bound")]


def test_the_last_microsecond_of_the_calendar():
    edge = "9999-12-31T23:59:59.999999"
    r = solve([ev("a")], fixed("f", "a", edge, edge))
    assert r["ok"] is True and r["status"] == SAT and when(r["timeline"][0]["end"]) == datetime(9999, 12, 31, 23, 59, 59, 999999)
    pin = fixed("f", "a", edge, edge)
    assert solve([ev("a"), ev("b")], pin + [gap("s1", "a", "b", "0")])["ok"] is True
    assert refuses(solve([ev("a"), ev("b")], pin + [gap("s1", "a", "b", "0.000001")]), "out_of_range")
    assert refuses(solve([ev("a")], [at("s1", "a", "start", edge), dur("s2", "a", "0.000001")]), "out_of_range")


def test_a_point_with_only_a_latest_bound_is_placed_at_it():
    for latest, want in ((t("10:00"), datetime(2024, 3, 1, 10, 0)), ("0001-01-01T00:00", datetime(1, 1, 1))):
        r = solve([ev("a")], [at("s1", "a", "start", None, latest)])
        assert r["ok"] is True, latest
        row = r["timeline"][0]
        assert when(row["start"]) == want and when(row["end"]) >= want, latest
    r = solve([ev("a")], [at("s1", "a", "end", None, "0001-01-01T00:00")])
    assert r["ok"] is True and when(r["timeline"][0]["start"]) == when(r["timeline"][0]["end"]) == datetime(1, 1, 1)


def test_two_speeds_between_the_same_places_give_two_travel_times(monkeypatch):
    monkeypatch.setattr(G, "_great_circle", lambda *a: (Decimal(1000), Decimal(0)))
    events = [ev("a", "invented-actor", ["0", "0"]), ev("b", "invented-actor", ["1", "1"]), ev("c", "invented-actor", ["1", "1"])]
    for order in ([travel("t1", "a", "b", "1"), travel("t2", "a", "c", "10")], [travel("t2", "a", "c", "10"), travel("t1", "a", "b", "1")]):
        r = solve(events, order)
        legs = {x["id"]: (Fraction(x["shortest_seconds"]), Fraction(x["longest_seconds"])) for x in r["travel"]}
        assert 995 - 2 * US <= legs["t1"][0] < 995 and 1005 < legs["t1"][1] <= 1005 + 2 * US
        assert Fraction(995, 10) - 2 * US <= legs["t2"][0] < Fraction(995, 10) and Fraction(1005, 10) < legs["t2"][1] <= Fraction(1005, 10) + 2 * US


def test_windows_and_orders_use_the_shortest_travel_time(monkeypatch):
    monkeypatch.setattr(G, "_great_circle", lambda *a: (Decimal(1000), Decimal(0)))
    events = pair(("0", "0"), ("1", "1"))
    sts = fixed("fa", "a", clock(0, "Z"), clock(0, "Z")) + [travel("t", "a", "b", "1")]
    r = solve(events, sts)
    shortest = Fraction(r["travel"][0]["shortest_seconds"])
    wb = {w["event"]: w for w in r["windows"]}["b"]
    assert since_t0(wb["start"]["earliest"]) == shortest and wb["start"]["latest"] is None
    assert open_kinds(r, "order") == []
    # with b allowed to start before the journey could end, the order of the two is still forced by the journey
    r = solve(events, sts + [at("w", "b", "start", clock(-10, "Z"), clock(2000, "Z")), at("e", "b", "end", None, clock(2000, "Z"))])
    wb = {w["event"]: w for w in r["windows"]}["b"]
    assert since_t0(wb["start"]["earliest"]) == shortest and open_kinds(r, "order") == []


def test_possible_in_one_order_wins_over_unclear_in_the_other():
    # invented: a London 09:00 to 10:00; b in Paris may start any time up to 11:00; at 95.5 m/s the journey a -> b by 11:00 is unclear,
    # while b long before a leaves time enough
    events = pair(LONDON, PARIS)
    sts = fixed("fa", "a", t("09:00", "Z"), t("10:00", "Z")) + [at("w", "b", "start", None, t("11:00", "Z"))]
    assert G.feasible_travel(*LONDON, *PARIS, "3600", "95.5")["verdict"] == "unclear"
    r = T.check_alibi(events, sts, "a", "b", "95.5", ALIBI_SOURCE)
    assert r["ok"] is True and r["verdict"] == "possible"
    r = T.check_alibi(events, sts + [at("w2", "b", "start", t("09:30", "Z"))], "a", "b", "95.5", ALIBI_SOURCE)
    assert r["ok"] is True and r["verdict"] == "unclear" and r["summary"] == ALIBI_UNCLEAR


def test_a_journey_of_more_than_1000000000_seconds_is_refused():
    events = pair(LONDON, PARIS)
    assert solve(events, [travel("t", "a", "b", "0.001")])["ok"] is True                  # about 345000000 seconds
    assert refuses(solve(events, [travel("t", "a", "b", "0.0001")]), "bad_travel")        # about 3450000000 seconds
    assert refuses(T.check_alibi(events, [], "a", "b", "0.0001", ALIBI_SOURCE), "bad_travel")


# ---------------------------------------------------------------- the calendar edge with journeys, one place, names

LAST = datetime(9999, 12, 31, 23, 59, 59, 999999)


def london_paris_band():
    r = solve(pair(LONDON, PARIS), [travel("t", "a", "b", "95.5")])
    leg = r["travel"][0]
    return Fraction(leg["shortest_seconds"]), Fraction(leg["longest_seconds"])


def before_last(seconds):
    return (LAST - timedelta(microseconds=int(Fraction(seconds) * 10 ** 6))).isoformat(timespec="microseconds")


def test_the_london_paris_band_at_95_5():
    shortest, longest = london_paris_band()
    assert abs(shortest - Fraction("3579.463373")) <= 2 * US and abs(longest - Fraction("3615.437881")) <= 2 * US


def test_a_journey_that_only_fits_the_calendar_with_the_shortest_time_is_open():
    # invented: a in London ends half-way through the band before the last microsecond of 9999; b in Paris after a journey at 95.5 m/s
    shortest, longest = london_paris_band()
    middle = before_last((shortest + longest) / 2 - (((shortest + longest) / 2) % US))
    events = pair(LONDON, PARIS)
    sts = [at("p", "a", "end", middle, middle), travel("t", "a", "b", "95.5")]
    r = solve(events, sts)
    assert r["ok"] is True and r["status"] == OPEN and r["conflict"] is None
    assert [ids_of(o["statements"]) for o in open_kinds(r, "travel")] == [["t"]]
    assert any("1 to 9999" in n for n in r["notes"])
    check_timeline_of(events, sts, r)
    a = T.check_alibi(events, [at("p", "a", "end", middle, middle)], "a", "b", "95.5", ALIBI_SOURCE)
    assert a["ok"] is True and [d["verdict"] for d in a["directions"]] == ["unclear", "possible"] and a["verdict"] == "possible"


def test_an_alibi_direction_with_no_timeline_inside_the_calendar_is_unclear():
    events = pair(LONDON, PARIS)
    first_day = [at("p", "a", "start", "0001-01-01T00:00", "0001-01-01T00:00")]
    r = T.check_alibi(events, first_day, "a", "b", "95.5", "s")
    assert r["ok"] is True and [d["verdict"] for d in r["directions"]] == ["possible", "unclear"] and r["verdict"] == "possible"
    assert "1 to 9999" in json.dumps(r)
    last = before_last(0)
    last_day = [at("q", "a", "end", last, last)]
    r = T.check_alibi(events, last_day, "a", "b", "95.5", "s")
    assert r["ok"] is True and [d["verdict"] for d in r["directions"]] == ["unclear", "possible"] and r["verdict"] == "possible"
    both = first_day + last_day
    r = T.check_alibi(events, both, "a", "b", "95.5", "s")
    assert r["ok"] is True and [d["verdict"] for d in r["directions"]] == ["unclear", "unclear"] and r["verdict"] == "unclear"
    assert r["summary"] == ALIBI_UNCLEAR
    assert refuses(solve(events, both + [travel("t", "a", "b", "95.5")]), "out_of_range")


def test_a_statement_named_journey_is_kept_apart_from_the_journey_of_the_alibi_check():
    events, sts = cities(9, 11)
    for speed in ("94", "95.5", "96"):
        named = T.check_alibi(events, sts + [dur("journey", "b", "3600", "3600")], "a", "b", speed, ALIBI_SOURCE)
        other = T.check_alibi(events, sts + [dur("other", "b", "3600", "3600")], "a", "b", speed, ALIBI_SOURCE)
        assert named["ok"] is True and named["verdict"] == other["verdict"] == G.feasible_travel(*LONDON, *PARIS, "3600", speed)["verdict"], speed
    r = T.check_alibi(events, sts + [dur("journey", "a", "7200")], "a", "b", "96", ALIBI_SOURCE)
    assert r["verdict"] == "not_checked"
    assert {"id": "journey", "source": "invented witness journey"} in r["conflict"]["statements"]


def tiny(monkeypatch, metres):
    monkeypatch.setattr(G, "_great_circle", lambda *a: (Decimal(metres), Decimal(0)))


def test_one_place_ends_where_the_journey_takes_a_microsecond(monkeypatch):
    # invented: a 10:00 to 11:00 and b 11:00 to 12:00 touch; the two places are less than a micrometre apart, then a little more
    events = pair(("0", "0"), ("1", "1"))
    touching = fixed("fa", "a", t("10:00"), t("11:00")) + fixed("fb", "b", t("11:00"), t("12:00"))
    tiny(monkeypatch, "0.0000005")
    r = T.check_alibi(events, touching, "a", "b", "1", ALIBI_SOURCE)
    assert r["ok"] is True and r["verdict"] == "possible" and r["directions"] == []
    r = solve(events, touching + [travel("t", "a", "b", "1")])
    assert r["travel"][0]["shortest_seconds"] == "0" and r["status"] != UNSAT
    tiny(monkeypatch, "0.0000011")
    r = T.check_alibi(events, touching, "a", "b", "1", ALIBI_SOURCE)
    assert r["ok"] is True and r["verdict"] == "impossible" and len(r["directions"]) == 2
    r = solve(events, touching + [travel("t", "a", "b", "1")])
    assert r["travel"][0]["shortest_seconds"] == "1/1000000" and r["status"] == UNSAT and "t" in conflict_ids(r)


def test_an_open_travel_item_is_irreducible_among_redundant_gaps():
    # invented: one journey London -> Paris at 95.5 m/s; several gaps each cut it below the longest travel time, one through a stop c
    events = pair(LONDON, PARIS) + [ev("c")]
    by_id = {s["id"]: s for s in [travel("t", "a", "b", "95.5"), gap("g1", "a", "b", None, "3600"), gap("g2", "a", "b", None, "3600"),
                                    gap("g3", "a", "b", "0"), gap("g4", "a", "b", None, "3610"), gap("h1", "a", "c", None, "1800"),
                                    gap("h2", "c", "b", None, "1800"), dur("h3", "c", None, "0")]}
    rng = random.Random(7)
    first = None
    for _ in range(4):
        r = solve(events, shuffled(rng, list(by_id.values())))
        assert r["ok"] is True and r["status"] == OPEN and r["conflict"] is None
        legs = open_kinds(r, "travel")
        assert len(legs) == 1
        named = ids_of(legs[0]["statements"])
        assert first in (None, named)
        first = named
    assert named == sorted(named) and "t" in named and len(named) >= 2
    assert open_kinds(solve(events, [by_id[i] for i in named]), "travel")
    for drop in named:
        rest = solve(events, [by_id[i] for i in named if i != drop])
        assert rest["ok"] is True and rest["status"] != UNSAT and open_kinds(rest, "travel") == [], drop
