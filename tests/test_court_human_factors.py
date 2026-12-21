"""Tests for core/court/human_factors.py. Every timeline, checklist and form here is synthetic, written for these tests; none is taken from a
published accident report. Known answers are worked by hand in the comments."""
from decimal import Decimal
from fractions import Fraction

import pytest

from core.court import human_factors as H


def alarm(id_, type_, at, ref, answered_by):
    return {"id": id_, "type": type_, "at": at, "ref": ref, "answered_by": answered_by}


def action(id_, type_, at, ref):
    return {"id": id_, "type": type_, "at": at, "ref": ref}


T = "2026-03-01T10:00:"
ALARMS = [alarm("A1", "master-caution", T + "00+00:00", "E1", ["ack-caution"]),
          alarm("A2", "low-pressure", T + "05+00:00", "E2", ["pump-on", "valve-close"]),
          alarm("A3", "fire", T + "05+00:00", "E3", ["extinguish"])]
ACTIONS = [action("X1", "ack-caution", T + "02.5+00:00", "E4"),
           action("X2", "valve-close", T + "40+00:00", "E5"),
           action("X3", "pump-on", T + "20+00:00", "E6")]


# ---------------------------------------------------------------- alarm_response

def test_alarm_response_known_answer():
    r = H.alarm_response(ALARMS, ACTIONS, "30")
    assert r["ok"] is True
    rows = {row["id"]: row for row in r["alarms"]}
    assert [row["id"] for row in r["alarms"]] == ["A1", "A2", "A3"]
    # A1 at 10:00:00, X1 at 10:00:02.5: 5/2 s, inside 30 s
    assert rows["A1"]["response_s"] == {"exact": "5/2", "decimal": "2.5"}
    assert rows["A1"]["status"] == "response_within_window" and rows["A1"]["first_matching_action"]["ref"] == "E4"
    # A2 at 10:00:05: X3 (pump-on, 10:00:20) is earlier than X2 (valve-close, 10:00:40) though listed later
    assert rows["A2"]["first_matching_action"]["id"] == "X3" and rows["A2"]["response_s"]["exact"] == "15"
    # A3 has no extinguish action at all
    assert rows["A3"]["status"] == "no_matching_action_in_record" and rows["A3"]["response_s"] is None
    assert r["no_recorded_response_in_window"] == ["A3"]
    # at 10:00:05, A1 was answered at 10:00:02.5 so it is not active; A2 and A3 start together and are active together
    assert rows["A1"]["concurrent_active"] == 0
    assert rows["A2"]["concurrent_active_ids"] == ["A3"] and rows["A3"]["concurrent_active_ids"] == ["A2"]
    assert r["peak_concurrent"] == {"alarm_id": "A2", "at": T + "05+00:00", "concurrent_active": 1}
    assert r["counts"] == {"alarms": 3, "actions": 3, "no_recorded_response_in_window": 1}
    assert r["window_s"]["exact"] == "30"


def test_response_after_window_is_reported_as_a_fact():
    r = H.alarm_response(ALARMS, ACTIONS, "10")
    rows = {row["id"]: row for row in r["alarms"]}
    assert rows["A2"]["status"] == "first_response_after_window" and rows["A2"]["response_s"]["exact"] == "15"
    assert r["no_recorded_response_in_window"] == ["A2", "A3"]


def test_window_boundary_and_action_before_alarm():
    alarms = [alarm("A1", "warn", T + "10+00:00", "E1", ["ack"])]
    early = action("X0", "ack", T + "09.999999+00:00", "E2")          # before the alarm: never an answer
    exact = action("X1", "ack", T + "40+00:00", "E3")                 # exactly 30 s after
    r = H.alarm_response(alarms, [early, exact], "30")
    assert r["alarms"][0]["first_matching_action"]["id"] == "X1" and r["alarms"][0]["status"] == "response_within_window"
    r = H.alarm_response(alarms, [early, exact], "29.999999")
    assert r["alarms"][0]["status"] == "first_response_after_window"


def test_same_instant_action_answers_and_alarm_answered_at_onset_is_not_active():
    alarms = [alarm("A1", "warn", T + "00+00:00", "E1", ["ack"]), alarm("A2", "warn", T + "05+00:00", "E2", ["ack"])]
    acts = [action("X1", "ack", T + "05+00:00", "E3")]
    r = H.alarm_response(alarms, acts, "60")
    rows = {row["id"]: row for row in r["alarms"]}
    assert rows["A2"]["response_s"]["exact"] == "0"
    assert rows["A2"]["concurrent_active"] == 0                       # A1 is answered at the instant A2 starts
    assert r["shared_actions"] == [{"action_id": "X1", "alarm_ids": ["A1", "A2"]}]


def test_offsets_are_put_on_one_clock_and_ties_break_by_id():
    alarms = [alarm("A1", "warn", "2026-03-01T12:00:00+02:00", "E1", ["ack"])]     # 10:00:00 UTC
    acts = [action("X2", "ack", T + "07Z", "E3"), action("X1", "ack", "2026-03-01T05:00:07-05:00", "E2")]
    r = H.alarm_response(alarms, acts, "60")
    assert r["alarms"][0]["response_s"]["exact"] == "7" and r["alarms"][0]["first_matching_action"]["id"] == "X1"


def test_empty_actions_give_no_response_for_every_alarm():
    r = H.alarm_response(ALARMS, [], "30")
    assert r["ok"] and r["no_recorded_response_in_window"] == ["A1", "A2", "A3"]
    assert r["peak_concurrent"]["concurrent_active"] == 2               # nothing answered: all three active at 10:00:05


def without_index(value):
    if type(value) is dict:
        return {k: without_index(v) for k, v in value.items() if k != "index"}
    if type(value) is list:
        return [without_index(v) for v in value]
    return value


def test_result_is_the_same_for_any_input_order():
    a = H.alarm_response(ALARMS, ACTIONS, "30")
    b = H.alarm_response(list(reversed(ALARMS)), list(reversed(ACTIONS)), "30")
    assert without_index(a) == without_index(b)


@pytest.mark.parametrize("change, code", [
    ({"id": "A1"}, "duplicate_id"), ({"ref": "X1"}, "bad_ref"), ({"at": "2026-03-01T10:00:00"}, "bad_time"),
    ({"type": "a b"}, "bad_type"), ({"answered_by": []}, "bad_answered_by"), ({"id": ""}, "bad_id"),
])
def test_alarm_refusals_name_the_list_and_index(change, code):
    alarms = [ALARMS[0], {**ALARMS[1], **change}]
    assert H.alarm_response(alarms, ACTIONS, "30") == {"ok": False, "error": code, "where": "alarms", "index": 1}


def test_size_limits():
    many = [alarm(f"A{i}", "w", T + "00Z", "E1", ["a"]) for i in range(H.MAX_ALARMS + 1)]
    assert H.alarm_response(many, [], "1") == {"ok": False, "error": "too_big", "where": "alarms"}
    acts = [action(f"X{i}", "a", T + "00Z", "E1") for i in range(H.MAX_ACTIONS + 1)]
    assert H.alarm_response(ALARMS, acts, "1") == {"ok": False, "error": "too_big", "where": "actions"}
    assert H.alarm_response(ALARMS, ACTIONS, H.MAX_SECONDS + 1)["error"] == "bad_window"
    assert H.alarm_response(ALARMS, ACTIONS, "0.0000001")["error"] == "bad_window"
    assert H.alarm_response(ALARMS, ACTIONS, 0)["error"] == "bad_window"
    wide = [{**ALARMS[0], "answered_by": [f"t{i}" for i in range(H.MAX_ANSWERS + 1)]}]
    assert H.alarm_response(wide, [], "1") == {"ok": False, "error": "too_big", "where": "alarms", "index": 0}
    assert H.alarm_response([{**ALARMS[0], "answered_by": [f"t{i}" for i in range(H.MAX_ANSWERS)]}], [], "1")["ok"]


# ---------------------------------------------------------------- reaction_bounds

PRT = {"low": "0.7", "high": "1.5", "source": "illustrative range written for these tests, not a published value", "source_date": "2026-12-20"}


@pytest.mark.parametrize("response, relation, outside", [
    ("1", "inside", None), ("0.7", "inside", None), ("1.5", "inside", None),
    ("0.5", "faster_than", "1/5"), ("5/2", "slower_than", "1"), (0, "faster_than", "7/10"),
])
def test_reaction_bounds_known_answers(response, relation, outside):
    r = H.reaction_bounds(response, PRT)
    assert r["ok"] and r["relation"] == relation and r["reading"] == H.RELATIONS[relation]
    assert (r["outside_by_s"] or {}).get("exact") == outside
    assert r["perception_reaction_s"]["source"] == PRT["source"] and r["perception_reaction_s"]["source_date"] == "2026-12-20"


def test_reaction_bounds_with_an_interval_response():
    timing = {"low": "1.2", "high": "1.8", "source": "E7 and E8: two clocks"}
    r = H.reaction_bounds(timing, PRT)
    assert r["relation"] == "partly_inside" and r["outside_by_s"] is None and r["response_s"]["source"] == "E7 and E8: two clocks"
    assert H.reaction_bounds({**timing, "low": "1.6"}, PRT)["outside_by_s"]["exact"] == "1/10"
    assert H.reaction_bounds({**timing, "low": "0.1", "high": "0.2"}, PRT)["relation"] == "faster_than"
    assert H.reaction_bounds({**timing, "low": "0.8", "high": "1.4"}, PRT)["relation"] == "inside"


def test_reaction_bounds_takes_a_response_from_alarm_response():
    measured = H.alarm_response(ALARMS, ACTIONS, "30")["alarms"][0]["response_s"]["exact"]      # 5/2
    r = H.reaction_bounds(measured, PRT)
    assert r["relation"] == "slower_than" and r["outside_by_s"] == {"exact": "1", "decimal": "1"}
    assert H.NOTE_RANGE in r["notes"]


@pytest.mark.parametrize("response, reference, code", [
    ("-1", PRT, "bad_response"), (H.MAX_SECONDS + 1, PRT, "bad_response"), ({"low": "1", "high": "2"}, PRT, "bad_response"),
    ({"low": "2", "high": "1", "source": "s"}, PRT, "bad_bounds"), ({"low": "1", "high": "2", "source": " "}, PRT, "bad_source"),
    ("1", {**PRT, "source_date": "2026-02-30"}, "bad_source_date"), ("1", {**PRT, "source": ""}, "bad_source"),
    ("1", {**PRT, "low": "2"}, "bad_bounds"), ("1", {k: v for k, v in PRT.items() if k != "source_date"}, "bad_reference"),
])
def test_reaction_bounds_refusals(response, reference, code):
    assert H.reaction_bounds(response, reference) == {"ok": False, "error": code}


# ---------------------------------------------------------------- checklist_compare

CHECKLIST = {"source": "synthetic checklist written for these tests", "source_date": "2026-12-20",
             "steps": ["Parking brake SET", "Flaps 15", "Trim SET", "Transponder ON"]}


def recorded(*steps):
    return [{"step": step, "ref": f"E{i + 1}"} for i, step in enumerate(steps)]


def test_checklist_compare_known_answer():
    # expected A B C D, recorded B A C C X. One longest common subsequence is B C (length 2); on the first tie A is set aside.
    rec = recorded("Flaps 15", "Parking brake SET", "Trim SET", "Trim SET", "Lights ON")
    r = H.checklist_compare(CHECKLIST, rec)
    assert r["ok"] and r["same_as_expected"] is False
    assert r["matched"] == [{"expected_position": 2, "recorded_position": 1, "step": "Flaps 15", "ref": "E1"},
                            {"expected_position": 3, "recorded_position": 3, "step": "Trim SET", "ref": "E3"}]
    assert r["out_of_order"] == [{"step": "Parking brake SET", "expected_position": 1, "recorded_position": 2, "ref": "E2"}]
    assert r["missing"] == [{"expected_position": 4, "step": "Transponder ON"}]
    assert r["duplicated"] == [{"recorded_position": 4, "step": "Trim SET", "ref": "E4"}]
    assert r["extra"] == [{"recorded_position": 5, "step": "Lights ON", "ref": "E5"}]
    assert r["counts"] == {"expected": 4, "recorded": 5, "matched_in_order": 2, "missing": 1, "out_of_order": 1, "duplicated": 1, "extra": 1}
    assert r["checklist"] == {"source": CHECKLIST["source"], "source_date": "2026-12-20"}


def test_checklist_in_order_and_swapped_pair():
    r = H.checklist_compare(CHECKLIST, recorded(*CHECKLIST["steps"]))
    assert r["same_as_expected"] is True and r["counts"]["matched_in_order"] == 4
    swap = {**CHECKLIST, "steps": ["A", "B"]}
    r = H.checklist_compare(swap, recorded("B", "A"))
    assert [m["step"] for m in r["matched"]] == ["B"] and r["out_of_order"][0]["step"] == "A"


def test_checklist_repeated_expected_steps_and_empty_record():
    twice = {**CHECKLIST, "steps": ["Check", "Arm", "Check"]}
    r = H.checklist_compare(twice, recorded("Check", "Arm"))
    assert r["missing"] == [{"expected_position": 3, "step": "Check"}] and r["duplicated"] == []
    r = H.checklist_compare(CHECKLIST, [])
    assert r["ok"] and r["counts"]["missing"] == 4 and r["matched"] == []


def lcs_length(a, b):
    table = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            table[i + 1][j + 1] = table[i][j] + 1 if x == y else max(table[i][j + 1], table[i + 1][j])
    return table[-1][-1]


def test_checklist_counts_do_not_depend_on_which_alignment_is_chosen():
    import random
    rng = random.Random(1989)
    for _ in range(300):
        a = [rng.choice("ABCDE") for _ in range(rng.randint(1, 9))]
        b = [rng.choice("ABCDEF") for _ in range(rng.randint(0, 9))]
        r = H.checklist_compare({**CHECKLIST, "steps": a}, recorded(*b))
        counts, steps = r["counts"], set(a)
        assert counts["matched_in_order"] == lcs_length(a, b)
        assert counts["missing"] == sum(max(0, a.count(s) - b.count(s)) for s in steps)
        assert counts["duplicated"] == sum(max(0, b.count(s) - a.count(s)) for s in steps)
        assert counts["extra"] == sum(1 for s in b if s not in steps)
        assert counts["out_of_order"] == sum(min(a.count(s), b.count(s)) for s in steps) - lcs_length(a, b)
        positions = sorted([m["recorded_position"] for m in r["matched"]] + [m["recorded_position"] for m in r["out_of_order"]]
                           + [m["recorded_position"] for m in r["duplicated"]] + [m["recorded_position"] for m in r["extra"]])
        assert positions == list(range(1, len(b) + 1))


def test_checklist_limits_and_refusals():
    big = {**CHECKLIST, "steps": ["s"] * (H.MAX_STEPS + 1)}
    assert H.checklist_compare(big, []) == {"ok": False, "error": "too_big", "where": "expected"}
    assert H.checklist_compare(CHECKLIST, recorded(*["s"] * (H.MAX_STEPS + 1))) == {"ok": False, "error": "too_big", "where": "recorded"}
    full = {**CHECKLIST, "steps": [f"s{i}" for i in range(H.MAX_STEPS)]}
    assert H.checklist_compare(full, recorded(*[f"s{H.MAX_STEPS - 1 - i}" for i in range(H.MAX_STEPS)]))["counts"]["matched_in_order"] == 1
    assert H.checklist_compare({**CHECKLIST, "steps": ["ok", "a\tb"]}, []) == {"ok": False, "error": "bad_step", "where": "expected", "index": 1}
    assert H.checklist_compare(CHECKLIST, [{"step": "x", "ref": "E0"}]) == {"ok": False, "error": "bad_ref", "where": "recorded", "index": 0}
    assert H.checklist_compare({**CHECKLIST, "steps": []}, [])["error"] == "bad_checklist"


# ---------------------------------------------------------------- form_arithmetic

LINES = [{"line": "L1", "ref": "E1", "amount": "59.97", "quantity": 3, "unit_price": "19.99"},
         {"line": "L2", "ref": "E2", "amount": "10.00", "quantity": "2.5", "unit_price": "4"},
         {"line": "L3", "ref": "E3", "amount": "-5"},
         {"line": "L4", "ref": "E4", "amount": "0.67", "quantity": 2, "unit_price": "1/3"}]
TOTAL = {"amount": "65.64", "ref": "E5"}


def test_form_arithmetic_known_answer():
    r = H.form_arithmetic(LINES, TOTAL)
    assert r["ok"]
    rows = {row["line"]: row for row in r["lines"]}
    assert rows["L1"]["computed_amount"]["exact"] == "5997/100" and rows["L1"]["line_matches"] is True
    assert rows["L2"]["line_matches"] is True and "computed_amount" not in rows["L3"]
    # 2 * 1/3 = 2/3, stated 0.67: off by 67/100 - 2/3 = 1/300
    assert rows["L4"]["line_matches"] is False and rows["L4"]["difference"]["exact"] == "1/300"
    # 59.97 + 10 - 5 + 0.67 = 65.64
    assert r["sum_of_amounts"]["exact"] == "1641/25" and r["total_matches"] is True and r["total_difference"]["exact"] == "0"
    assert r["mismatches"] == [{"kind": "line_amount", "index": 3, "line": "L4", "ref": "E4"}]
    assert r["counts"] == {"lines": 4, "lines_with_price": 3, "mismatches": 1}


def test_form_total_mismatch_is_listed_with_its_ref():
    r = H.form_arithmetic(LINES, {"amount": "65.65", "ref": "E9"})
    assert r["total_matches"] is False and r["total_difference"] == {"exact": "1/100", "decimal": "0.01"}
    assert r["mismatches"][-1] == {"kind": "form_total", "ref": "E9"}


@pytest.mark.parametrize("change, code", [
    ({"quantity": None}, "bad_quantity"), ({"unit_price": "x"}, "bad_unit_price"), ({"amount": H.MAX_AMOUNT + 1}, "bad_amount"),
    ({"amount": "1/1000000000000000000"}, "bad_amount"), ({"line": "L1"}, "duplicate_id"), ({"ref": "E01"}, "bad_ref"),
])
def test_form_line_refusals(change, code):
    assert H.form_arithmetic([LINES[0], {**LINES[1], **change}], TOTAL) == {"ok": False, "error": code, "where": "lines", "index": 1}


def test_form_refusals_and_limits():
    only_quantity = {"line": "L9", "ref": "E1", "amount": "1", "quantity": "1"}
    assert H.form_arithmetic([only_quantity], TOTAL)["error"] == "bad_line"
    assert H.form_arithmetic(LINES, {"amount": "1"}) == {"ok": False, "error": "bad_total"}
    assert H.form_arithmetic(LINES, {"amount": 1.5, "ref": "E1"}) == {"ok": False, "error": "bad_total"}
    many = [{"line": f"L{i}", "ref": "E1", "amount": "1"} for i in range(H.MAX_LINES + 1)]
    assert H.form_arithmetic(many, TOTAL) == {"ok": False, "error": "too_big", "where": "lines"}
    primes = [p for p in range(2, 20000) if all(p % q for q in range(2, int(p ** 0.5) + 1))][:H.MAX_LINES]
    spread = [{"line": f"L{i}", "ref": "E1", "amount": f"1/{p}"} for i, p in enumerate(primes)]
    assert H.form_arithmetic(spread, TOTAL) == {"ok": False, "error": "too_big", "where": "denominators"}


# ---------------------------------------------------------------- never raises

BAD = [None, True, False, [], {}, set(), (), 0, -1, 1.5, float("nan"), float("inf"), Decimal("NaN"), Decimal(1), "x y", "", " ", b"x",
       bytearray(b"x"), object(), 10 ** 5000, -10 ** 5000, "1e999", "1/0", "²", "\ud800", "9" * 401, [[1, [2]]], {1: 0, "zz": 0},
       {"low": [], "high": {}, "source": None}, Fraction(1, 3 ** 4000), [{"ref": "E1"}], H.alarm_response]
VALID = {
    "alarm_response": (ALARMS, ACTIONS, "30"),
    "reaction_bounds": ({"low": "1.2", "high": "1.8", "source": "E7"}, PRT),
    "checklist_compare": (CHECKLIST, recorded("Flaps 15", "Parking brake SET", "Trim SET", "Trim SET", "Lights ON")),
    "form_arithmetic": (LINES, TOTAL),
}
BAD_ID = [b for b in BAD if type(b) is not str] + ["", " ", "x y", "\ud800", "x" * 61, "\u00e9", "1/0", "a\nb"]
ID_FIELDS = {"id", "type", "answered_by", "line"}
BAD_TEXT = [b for b in BAD if type(b) is not str] + ["", " ", "x" * 501, "a\nb", "\ud800"]
TEXT_FIELDS = {"source", "steps", "step"}
BAD_NUMBER = [b for b in BAD if not (type(b) is int and b in (0, -1))]          # 0 is a valid response or bound; amounts may be negative
NUMBER_FIELDS = {"low", "high", "amount", "quantity", "unit_price"}
NUMBER_POSITIONS = {("reaction_bounds", 0)}
EMPTY_OK = {("alarm_response", 1), ("checklist_compare", 1)}      # empty actions or recorded steps are a valid record
PUBLIC = sorted(VALID)
REMOVE = object()


def refused(out, where):
    assert type(out) is dict and out["ok"] is False and isinstance(out["error"], str), (where, out)


def damaged(value, path, bad):
    """A copy of `value` with the item at `path` replaced by `bad` (or removed when bad is REMOVE)."""
    if not path:
        return bad
    head, rest = path[0], path[1:]
    if type(value) is dict:
        out = dict(value)
        if rest or bad is not REMOVE:
            out[head] = damaged(value[head], rest, bad)
        else:
            del out[head]
        return out
    out = list(value)
    out[head] = damaged(value[head], rest, bad)
    return out


def leaf_paths(value, path=()):
    """Every path inside an argument: each leaf and each dict or list on the way, so whole records and whole lists are damaged too."""
    if path:
        yield path
    if type(value) is dict:
        for k, v in value.items():
            yield from leaf_paths(v, (*path, k))
    elif type(value) in (list, tuple):
        for i, v in enumerate(value):
            yield from leaf_paths(v, (*path, i))


def bad_values(path, value):
    """The bad values for a field: id fields accept "x", text fields accept "x y" and number fields accept 0 or -1, so each gets its own
    list. A whole record or list gets the general list."""
    if type(value) in (dict, list, tuple):
        return BAD
    keys = {p for p in path if type(p) is str}
    if ID_FIELDS & keys:
        return BAD_ID
    if TEXT_FIELDS & keys:
        return BAD_TEXT
    return BAD_NUMBER if NUMBER_FIELDS & keys else BAD


def test_public_functions_are_the_ones_fuzzed():
    import inspect
    names = sorted(n for n, f in inspect.getmembers(H, inspect.isfunction) if not n.startswith("_") and f.__module__ == H.__name__)
    assert names == PUBLIC


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert getattr(H, name)(*args)["ok"] is True, name


@pytest.mark.parametrize("name", PUBLIC)
def test_every_bad_value_in_every_argument_position(name):
    args = VALID[name]
    for position in range(len(args)):
        for bad in (BAD_NUMBER if (name, position) in NUMBER_POSITIONS else BAD):
            if (name, position) in EMPTY_OK and type(bad) in (list, tuple) and not bad:
                continue                                   # covered by its own test: an empty list there is valid
            trial = list(args)
            trial[position] = bad
            refused(getattr(H, name)(*trial), (name, position, bad))


@pytest.mark.parametrize("name", PUBLIC)
def test_every_bad_value_in_every_record_field(name):
    args = VALID[name]
    for position, arg in enumerate(args):
        for path in leaf_paths(arg):
            target = arg
            for step in path:
                target = target[step]
            for bad in bad_values(path, target):
                trial = list(args)
                trial[position] = damaged(arg, path, bad)
                refused(getattr(H, name)(*trial), (name, position, path, bad))


@pytest.mark.parametrize("name", PUBLIC)
def test_missing_extra_mixed_keys_and_subclasses(name):
    class Sneaky(dict):
        pass

    args = VALID[name]
    for position, arg in enumerate(args):
        dict_paths = {()} | set(leaf_paths(arg))
        for path in dict_paths:
            target = arg
            for step in path:
                target = target[step]
            if type(target) is not dict:
                continue
            for key in list(target):
                trial = list(args)
                trial[position] = damaged(arg, (*path, key), REMOVE)
                refused(getattr(H, name)(*trial), (name, position, path, "missing", key))
            for extra in ({"zz": 1}, {1: 0}, {("t",): 0}, {None: "x"}):
                trial = list(args)
                trial[position] = damaged(arg, path, {**target, **extra}) if path else {**target, **extra}
                refused(getattr(H, name)(*trial), (name, position, path, "extra", extra))
            trial = list(args)
            trial[position] = damaged(arg, path, Sneaky(target)) if path else Sneaky(target)
            refused(getattr(H, name)(*trial), (name, position, path, "subclass"))


def test_results_never_name_a_person_or_a_cause():
    words = ("the cause was", "caused by", "blame", "fault", "negligent", "incompetent", "guilty", "failed to", "missed", "late", "error by")
    outs = [getattr(H, name)(*args) for name, args in VALID.items()]
    text = repr([{k: v for k, v in out.items() if k not in ("notes", "assumptions")} for out in outs]).lower()
    for w in words:
        assert w not in text, w
    for out in outs:
        assert H.NOTE_FACTS in out["notes"]
