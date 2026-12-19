"""Provenance gaps (#1988): plain code. Every case here is synthetic, invented for the test; no published provenance record is used."""
import ast
import inspect
import random
import sys
from datetime import date
from fractions import Fraction

from core.court import provenance as P
from core.court import timelines

WINDOW = ("1933", "1945")


def entry(ref, holder, begin, end):
    return {"ref": ref, "holder": holder, "from": begin, "to": end}


def run(entries, start="1933", end="1945", object_id="obj-1"):
    r = P.provenance_gaps(object_id, entries, start, end)
    assert r["ok"] is True, r
    return r


def gaps(r, kind):
    return [(g["from"], g["to"]) for g in r["gaps"] if g["kind"] == kind]


# ---------------------------------------------------------------- exact dates

def test_a_complete_chain_has_no_gap_and_full_share():
    r = run([entry("E1", "H1", "1920", "1938-05-11"), entry("E2", "H2", "1938-05-12", "1950")])
    assert r["gaps"] == [] and r["overlaps"] == [] and r["inconsistent"] == []
    assert r["documented_share"]["under_every_reading"]["exact"] == "1"
    assert r["documented_share"]["under_some_reading"]["exact"] == "1"


def test_an_exact_missing_period_is_a_certain_gap():
    r = run([entry("E1", "H1", "1930-01-01", "1938-03-31"), entry("E2", "H2", "1946-01-01", "1960-01-01")])
    assert gaps(r, "certain") == [("1938-04-01", "1945-12-31")] and gaps(r, "possible") == []
    days = (date(1945, 12, 31) - date(1938, 4, 1)).days + 1
    assert r["gap_days"] == {"certain": days, "possible": 0}
    total = r["period"]["days"]
    assert Fraction(r["documented_share"]["under_every_reading"]["exact"]) == Fraction(total - days, total)


def test_no_entries_leaves_the_whole_period_as_a_certain_gap():
    r = run([])
    assert gaps(r, "certain") == [("1933-01-01", "1945-12-31")]
    assert r["documented_days"] == {"under_every_reading": 0, "under_some_reading": 0}


def test_the_period_is_a_caller_argument():
    entries = [entry("E1", "H1", "1900", "1910")]
    r = run(entries, "1905", "1915-06")
    assert r["period"] == {"from": "1905-01-01", "to": "1915-06-30", "days": (date(1915, 6, 30) - date(1905, 1, 1)).days + 1}
    assert gaps(r, "certain") == [("1911-01-01", "1915-06-30")]


def test_one_shared_day_is_a_hand_over_and_two_are_an_overlap():
    touch = run([entry("E1", "H1", "1930", "1938-05-12"), entry("E2", "H2", "1938-05-12", "1950")])
    assert touch["overlaps"] == [] and touch["gaps"] == []
    two = run([entry("E1", "H1", "1930", "1938-05-13"), entry("E2", "H2", "1938-05-12", "1950")])
    (row,) = two["overlaps"]
    assert row["kind"] == "certain" and row["entries"] == [0, 1] and row["holders"] == ["H1", "H2"]
    assert row["shared_under_every_reading"] == {"from": "1938-05-12", "to": "1938-05-13", "days": 2}


def test_an_overlap_that_reaches_into_the_period_by_one_day_is_still_an_overlap():
    r = run([entry("E1", "H1", "1920-01-01", "1933-01-01"), entry("E2", "H2", "1925-01-01", "1950-01-01")])
    (row,) = r["overlaps"]
    assert row["kind"] == "certain" and row["shared_under_every_reading"] == {"from": "1933-01-01", "to": "1933-01-01", "days": 1}
    outside = run([entry("E1", "H1", "1920-01-01", "1932-12-31"), entry("E2", "H2", "1925-01-01", "1950-01-01")])
    assert outside["overlaps"] == []


def test_a_year_only_start_at_the_window_edge_gives_a_possible_gap():
    r = run([entry("E1", "H1", "1933", "1945-12-31")])
    assert gaps(r, "possible") == [("1933-01-01", "1933-12-30")] and gaps(r, "certain") == []


def test_the_same_holder_twice_is_not_an_overlap():
    r = run([entry("E1", "H1", "1930", "1940"), entry("E2", "H1", "1935", "1950")])
    assert r["overlaps"] == [] and r["overlaps_total"] == 0


def test_entries_outside_the_period_are_listed_and_not_used():
    r = run([entry("E1", "H1", "1900", "1920"), entry("E2", "H2", "1933-01-01", "1945-12-31")])
    assert r["entries_outside_period"] == [0] and r["entries_used"] == 1 and r["gaps"] == []


# ---------------------------------------------------------------- uncertain dates

def test_a_year_only_end_gives_a_possible_gap_not_a_certain_one():
    r = run([entry("E1", "H1", "1930", "1938"), entry("E2", "H2", "1939-01-01", "1950")])
    assert gaps(r, "certain") == [] and gaps(r, "possible") == [("1938-01-02", "1938-12-31")]


def test_a_month_and_an_interval_date_give_the_expected_ranges():
    r = run([entry("E1", "H1", "1930", "1938-05"), entry("E2", "H2", {"earliest": "1939", "latest": "1940-06"}, "1950")])
    assert gaps(r, "certain") == [("1938-06-01", "1938-12-31")]
    assert gaps(r, "possible") == [("1938-05-02", "1938-05-31"), ("1939-01-01", "1940-06-29")]


def test_two_vague_dates_in_one_year_give_a_possible_overlap_and_a_possible_gap():
    r = run([entry("E1", "H1", "1930", "1938"), entry("E2", "H2", "1938", "1950")])
    (row,) = r["overlaps"]
    assert row["kind"] == "possible" and row["shared_under_every_reading"] is None
    assert row["shared_under_some_reading"] == {"from": "1938-01-01", "to": "1938-12-31", "days": 365}
    assert gaps(r, "possible") == [("1938-01-02", "1938-12-30")] and gaps(r, "certain") == []


def test_inconsistent_entries_are_found_certain_and_possible():
    r = run([entry("E1", "H1", "1940", "1939"), entry("E2", "H2", "1938-06", "1938"), entry("E3", "H3", "1933", "1945")])
    kinds = [(row["entry"], row["kind"]) for row in r["inconsistent"]]
    assert kinds == [(0, "certain"), (1, "possible")]
    assert r["entries_used"] == 2                      # the certain one is not used for gaps or overlaps
    assert [row["entries"] for row in r["overlaps"]] == [[1, 2]]


def test_february_29_and_month_ends_are_exact():
    assert run([], "1940-02", "1940-02")["period"]["days"] == 29
    assert run([], "1900-02", "1900-02")["period"]["days"] == 28
    assert P.provenance_gaps("o", [], "1900-02-29", "1901")["error"] == "bad_period"


# ---------------------------------------------------------------- brute force against every reading

def _random_date(rng, base):
    a = base + rng.randrange(-5, 34)
    if rng.random() < 0.5:
        return date.fromordinal(a).isoformat(), (a, a)
    b = a + rng.randrange(0, 5)
    return {"earliest": date.fromordinal(a).isoformat(), "latest": date.fromordinal(b).isoformat()}, (a, b)


def _readings(span_from, span_to):
    return [(f, t) for f in range(span_from[0], span_from[1] + 1) for t in range(span_to[0], span_to[1] + 1) if f <= t]


def test_every_result_matches_a_brute_force_over_every_reading():
    rng = random.Random(1988)
    base = date(2001, 2, 1).toordinal()
    lo, hi = base, base + 27
    for _ in range(150):
        raw, spans = [], []
        for i in range(rng.randrange(0, 5)):
            (f_text, f_span), (t_text, t_span) = _random_date(rng, base), _random_date(rng, base)
            raw.append(entry(f"E{i + 1}", rng.choice(["H1", "H2", "H3"]), f_text, t_text))
            spans.append((f_span, t_span))
        r = P.provenance_gaps("o", raw, "2001-02-01", "2001-02-28")
        assert r["ok"] is True
        days = range(lo, hi + 1)
        valid = [_readings(f, t) for f, t in spans]
        cover_some = [{d for f, t in rs for d in range(f, t + 1)} for rs in valid]
        cover_every = [set.intersection(*[set(range(f, t + 1)) for f, t in rs]) if rs else set() for rs in valid]
        certain = [d for d in days if not any(d in c for c in cover_some)]
        possible = [d for d in days if not any(d in c for c in cover_every) and d not in certain]

        def listed(kind, r=r):
            out = []
            for g in r["gaps"]:
                if g["kind"] == kind:
                    out += range(date.fromisoformat(g["from"]).toordinal(), date.fromisoformat(g["to"]).toordinal() + 1)
            return out
        assert listed("certain") == certain and listed("possible") == possible, (raw, r["gaps"])
        every = len({d for c in cover_every for d in c if lo <= d <= hi})
        some = len({d for c in cover_some for d in c if lo <= d <= hi})
        assert r["documented_days"] == {"under_every_reading": every, "under_some_reading": some}
        assert [row["entry"] for row in r["inconsistent"] if row["kind"] == "certain"] == [i for i, rs in enumerate(valid) if not rs]

        expected = []
        for i in range(len(raw)):
            for j in range(i + 1, len(raw)):
                if not valid[i] or not valid[j] or raw[i]["holder"] == raw[j]["holder"]:
                    continue
                fits = [len(both) >= 2 and any(lo <= d <= hi for d in both)
                        for a, b in valid[i] for c, e in valid[j] for both in [set(range(a, b + 1)) & set(range(c, e + 1))]]
                if any(fits):
                    expected.append(([i, j], "certain" if all(fits) else "possible"))
        assert [(row["entries"], row["kind"]) for row in r["overlaps"]] == expected, (raw, r["overlaps"])


def test_the_input_order_does_not_change_gaps_or_shares():
    entries = [entry("E1", "H1", "1930", "1938"), entry("E2", "H2", {"earliest": "1939", "latest": "1940-06"}, "1942"),
               entry("E3", "H3", "1943-03", "1950")]
    a, b = run(entries), run(list(reversed(entries)))
    assert a["gaps"] == b["gaps"] and a["documented_share"] == b["documented_share"]
    assert run(entries) == a


# ---------------------------------------------------------------- what every result says

def test_every_result_says_a_gap_is_not_evidence_of_wrongdoing():
    for entries in ([], [entry("E1", "H1", "1930", "1938")], [entry("E1", "H1", "1930", "1940"), entry("E2", "H2", "1939", "1950")]):
        r = run(entries)
        assert P.GAP_NOTE in r["notes"] and P.HOLDER_NOTE in r["notes"]
        assert "not evidence of theft, loss or wrongdoing" in P.GAP_NOTE
        assert r["summary"].startswith("Under these assumptions the calculation gives")
        assert r["assumptions"] == P.ASSUMPTIONS
        assert "cause" not in r["summary"]


def test_too_many_entries_is_too_big():
    entries = [entry(f"E{i + 1}", "H1", "1933", "1934") for i in range(P.MAX_ENTRIES + 1)]
    assert P.provenance_gaps("o", entries, *WINDOW) == {"ok": False, "error": "too_big"}
    assert P.provenance_gaps("o", entries[:-1], *WINDOW)["ok"] is True


def test_overlaps_beyond_the_reported_limit_are_counted_and_flagged():
    entries = [entry(f"E{i + 1}", f"H{i}", "1933", "1945") for i in range(50)]
    r = run(entries)
    assert r["overlaps_total"] == 50 * 49 // 2 and len(r["overlaps"]) == P.MAX_REPORTED and r["overlaps_truncated"] is True


# ---------------------------------------------------------------- chronology: solve_timeline already does it

def test_before_and_after_with_uncertain_dates_is_already_solve_timeline():
    """chronology_check is not built: timelines.solve_timeline takes uncertain dates as at windows and before/after as gaps of at least 0."""
    events = [{"id": "sale"}, {"id": "export"}]
    statements = [
        {"id": "s1", "source": "invented", "kind": "at", "event": "sale", "point": "start", "earliest": "1938-01-01T00:00", "latest": "1938-12-31T23:59"},
        {"id": "s2", "source": "invented", "kind": "at", "event": "export", "point": "start", "earliest": "1937-01-01T00:00", "latest": "1937-12-31T23:59"},
        {"id": "s3", "source": "invented", "kind": "gap", "first": "sale", "then": "export", "min_seconds": "0"},
    ]
    r = timelines.solve_timeline(events, statements)
    assert r["ok"] is True and r["status"] == "unsatisfiable"
    assert [s["id"] for s in r["conflict"]["statements"]] == ["s1", "s2", "s3"]


# ---------------------------------------------------------------- never raises

class _BadLen(str):
    def __len__(self):
        raise RuntimeError("boom")


class _Odd:
    def __eq__(self, other):
        raise RuntimeError("boom")

    __hash__ = object.__hash__


BAD = [None, True, False, 0, 1, -1, 1.5, float("nan"), float("inf"), 10 ** 5000, -10 ** 5000, Fraction(1, 3), "", " ", "a b", "١٩٣٨",
       "１９３８", "1938/05", "1938-05-12T10:00", b"1938", bytearray(b"E1"),
       {}, {1: 0, "zz": 0}, {"earliest": "1938"}, {"earliest": "1939", "latest": "1938"}, {"earliest": {"earliest": "1938", "latest": "1939"}, "latest": "1940"},
       [[]], [None], ["1938"], (1, 2), {1, 2}, frozenset(), object(), _Odd(), {_Odd(): 1}, "E" * 5000, "9" * 5000, "x" * 65, "-H1", _BadLen("E1")]
DATE_JUNK = ["1938-13", "1938-02-30", "1938-00", "0000", "10000", "1938-5", "19380", "E1", "H1"]   # valid ids, but not dates
REF_JUNK = ["E0", "E01", "E1x", "e1", "H1", "1938", "E1234567890123"]                           # valid ids, but not ledger refs
EXTRA = {1: [], 2: DATE_JUNK, 3: DATE_JUNK}
FIELD_EXTRA = {"ref": REF_JUNK + DATE_JUNK[:3], "holder": [], "from": DATE_JUNK, "to": DATE_JUNK, "extra": DATE_JUNK + REF_JUNK}
VALID = ("obj-1", [entry("E1", "H1", "1930", "1938"), entry("E2", "H2", {"earliest": "1939", "latest": "1940"}, "1950")], "1933", "1945")


def _refused(out):
    return type(out) is dict and out["ok"] is False and isinstance(out["error"], str)


def test_every_bad_value_in_every_argument_position_is_refused():
    assert P.provenance_gaps(*VALID)["ok"] is True
    for position in range(len(VALID)):
        for bad in BAD + ([[]] if position != 1 else []) + ([] if position == 0 else EXTRA[position]):
            trial = list(VALID)
            trial[position] = bad
            assert _refused(P.provenance_gaps(*trial)), (position, bad)


def test_every_bad_value_in_every_entry_field_is_refused():
    for which in (0, 1):
        for key in (*P.FIELDS, "extra"):
            for bad in BAD + [[]] + FIELD_EXTRA[key]:
                entries = [dict(e) for e in VALID[1]]
                entries[which] = {**entries[which], key: bad}
                assert _refused(P.provenance_gaps(VALID[0], entries, *VALID[2:])), (which, key, bad)
        for key in P.FIELDS:
            entries = [dict(e) for e in VALID[1]]
            del entries[which][key]
            assert _refused(P.provenance_gaps(VALID[0], entries, *VALID[2:])), (which, key)
        for bad in BAD:
            entries = [dict(e) for e in VALID[1]]
            entries[which] = bad
            assert _refused(P.provenance_gaps(VALID[0], entries, *VALID[2:])), (which, bad)


def test_every_bad_value_in_the_bounds_of_an_uncertain_date_is_refused():
    for bound in (*P.BOUNDS, "extra"):
        for bad in BAD + [[]] + DATE_JUNK:
            entries = [dict(e) for e in VALID[1]]
            entries[1]["from"] = {**entries[1]["from"], bound: bad}
            assert _refused(P.provenance_gaps(VALID[0], entries, *VALID[2:])), (bound, bad)


def test_random_junk_never_raises():
    rng = random.Random(7)
    pool = BAD + list(VALID) + [[]]
    for _ in range(2000):
        out = P.provenance_gaps(*[rng.choice(pool) for _ in range(4)])
        assert type(out) is dict and isinstance(out.get("ok"), bool)


def test_refusals_name_the_entry_and_field():
    entries = [dict(e) for e in VALID[1]]
    entries[1] = {**entries[1], "to": "1938-13"}
    assert P.provenance_gaps("o", entries, *WINDOW) == {"ok": False, "error": "bad_date", "index": 1, "field": "to"}
    assert P.provenance_gaps("o", [entry("E1", "a b", "1933", "1934")], *WINDOW) == {"ok": False, "error": "bad_holder", "index": 0}
    assert P.provenance_gaps("o", [entry("e1", "H1", "1933", "1934")], *WINDOW) == {"ok": False, "error": "bad_ref", "index": 0}
    assert P.provenance_gaps("o", [], "1946", "1945") == {"ok": False, "error": "bad_period"}
    window = {"earliest": "1933", "latest": "1934"}
    assert P.provenance_gaps("o", [], window, "1945") == P.provenance_gaps("o", [], "1933", window) == {"ok": False, "error": "bad_period"}


def test_the_module_is_plain_code():
    src = inspect.getsource(P)
    for word in ("float(", "import math", "import random", "import re", ".isdigit(", "fromisoformat", "requests", "urllib", "socket",
                 "subprocess", "os.environ", "getenv", "numpy", "scipy", "pathlib", "shutil", "open("):
        assert word not in src, word
    allowed = set(sys.stdlib_module_names) - {"os", "re", "math", "random", "socket", "subprocess", "urllib", "http", "pathlib", "shutil"}
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            assert all(a.name.split(".")[0] in allowed for a in node.names)
        if isinstance(node, ast.ImportFrom) and node.module != "core.court":
            assert node.module.split(".")[0] in allowed, node.module
