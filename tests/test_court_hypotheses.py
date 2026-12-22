"""AI court: evidence grades and the competing-hypotheses matrix (pure code, no database)."""
import ast
import copy
import hashlib
import itertools
import json
import pathlib
import re

import pytest

from core.court import hypotheses as H
from core.court import prooflog
from core.court.tokens import VERDICTS

ROOT = pathlib.Path(__file__).resolve().parent.parent
C, I, N = "consistent", "inconsistent", "neutral"


def hyps(n):
    return [{"id": "H%d" % i, "text": "Hypothesis number %d" % i} for i in range(1, n + 1)]


def refs(n):
    return ["E%d" % i for i in range(1, n + 1)]


def full(hs, ev, mark=N):
    return {e: {h["id"]: mark for h in hs} for e in ev}


def run(hs=None, ev=None, cells=None, grades=None):
    hs = hyps(2) if hs is None else hs
    ev = refs(2) if ev is None else ev
    return H.compare(hs, ev, full(hs, ev) if cells is None else cells, grades)


def matrix(rows):
    """rows: {evidence id: (mark for H1, mark for H2, ...)} -> (hypotheses, evidence, cells)."""
    n = len(next(iter(rows.values())))
    hs = hyps(n)
    return hs, list(rows), {e: {"H%d" % (i + 1): m for i, m in enumerate(marks)} for e, marks in rows.items()}


def fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


# ---------------------------------------------------------------- the scales

def test_the_scales_are_fixed_strongest_first():
    assert H.SOURCE == ("A", "B", "C", "D", "E", "F")
    assert H.INFORMATION == (1, 2, 3, 4, 5, 6)


# ---------------------------------------------------------------- hypotheses

def test_two_to_ten_hypotheses():
    assert run(hyps(2))["ok"] is True
    assert run(hyps(10))["ok"] is True
    assert run(hyps(1)) == fail("needs_two_hypotheses")
    assert run([]) == fail("needs_two_hypotheses")
    assert run(hyps(11)) == fail("bad_hypotheses")


@pytest.mark.parametrize("hid", ["H1", "H9", "H10", "H" + "1" * 11])
def test_a_well_formed_hypothesis_id_is_accepted(hid):
    hs = [{"id": hid, "text": "one"}, {"id": "H99", "text": "two"}] if hid != "H99" else hyps(2)
    assert run(hs)["ok"] is True


@pytest.mark.parametrize("hid", ["H0", "H01", "h1", "H", "H1\u00b2", "H\uff11", "H" + "1" * 12, "1", "", " H1", "H1 ", 1, ["H1"], None, {"id": "H1"}])
def test_a_bad_hypothesis_id_is_refused(hid):
    hs = [{"id": hid, "text": "one"}, {"id": "H2", "text": "two"}]
    cells = {"E1": {"H2": N}, "E2": {"H2": N}}
    assert H.compare(hs, refs(2), cells) == fail("bad_hypotheses")


def test_the_same_id_twice_is_a_duplicate():
    hs = [{"id": "H1", "text": "one"}, {"id": "H1", "text": "two"}]
    assert H.compare(hs, refs(1), {"E1": {"H1": N}}) == fail("duplicate_hypothesis")
    hs3 = [{"id": "H1", "text": "one"}, {"id": "H2", "text": "two"}, {"id": "H2", "text": "three"}]
    assert H.compare(hs3, refs(1), {"E1": {"H1": N, "H2": N}}) == fail("duplicate_hypothesis")


@pytest.mark.parametrize("text", ["x" * 500, "x", "  padded  ", "caf\u00e9 \u4e2d\u6587", "a\u200db"])
def test_a_good_text_is_accepted(text):
    hs = [{"id": "H1", "text": text}, {"id": "H2", "text": "two"}]
    assert run(hs)["ok"] is True


@pytest.mark.parametrize("text", ["x" * 501, "", "   ", "\t\n", "a\u0007b", "a\x00b", "a\ud800b", "a\u202eb", "a\u061cb", "a\u200eb", "a\u200fb",
                                  "a\u202ab", "a\u2066b", "a\u2069b", None, 5, ["text"]])
def test_a_bad_text_is_refused(text):
    hs = [{"id": "H1", "text": text}, {"id": "H2", "text": "two"}]
    assert run(hs) == fail("bad_hypotheses")


@pytest.mark.parametrize("text", ["a\u2028b", "a\u2029b", "line one\u2029line two"])
def test_a_line_or_paragraph_separator_in_a_text_is_refused(text):
    hs = [{"id": "H1", "text": text}, {"id": "H2", "text": "two"}]
    assert run(hs) == fail("bad_hypotheses")
    assert H.render(hs, refs(2), full(hs, refs(2))) == fail("bad_hypotheses")


def test_a_separator_cannot_add_a_row_to_the_rendered_matrix():
    hs = [{"id": "H1", "text": "a\u2028E9 -- C C *"}, {"id": "H2", "text": "two"}]
    r = H.render(hs, refs(1), {"E1": {"H1": N, "H2": N}})
    assert r == fail("bad_hypotheses") and "text" not in r


class Text(str):
    pass


def test_a_str_subclass_is_not_an_id():
    hs = [{"id": Text("H1"), "text": "one"}, {"id": "H2", "text": "two"}]
    assert H.compare(hs, refs(1), {"E1": {"H1": N, "H2": N}}) == fail("bad_hypotheses")
    assert H.compare(hyps(2), ["E1", Text("E2")], full(hyps(2), refs(2))) == fail("bad_evidence_refs")
    assert H.claim_grade([Text("E1")], {"E1": {"source": "A", "information": 1}}) == fail("bad_evidence_refs")
    rows = {Text("E1"): {"H1": N, "H2": N}, "E2": {"H1": N, "H2": N}}
    r = H.compare(hyps(2), refs(2), rows)
    assert r["ok"] is False and r["error"] == "unknown_cell"
    marks = {"E1": {Text("H1"): N, "H2": N}, "E2": {"H1": N, "H2": N}}
    r = H.compare(hyps(2), refs(2), marks)
    assert r["ok"] is False and r["error"] == "unknown_cell"


@pytest.mark.parametrize("entry", [{"id": "H1", "text": "one", "weight": 2}, {"id": "H1"}, {"text": "one"}, {}, "H1", ["H1", "one"], None, 5])
def test_an_entry_must_be_a_dict_with_exactly_id_and_text(entry):
    assert H.compare([entry, {"id": "H2", "text": "two"}], refs(1), {"E1": {"H2": N}}) == fail("bad_hypotheses")


@pytest.mark.parametrize("hs", [None, "H1", 5, {"H1": "one", "H2": "two"}, ({"id": "H1", "text": "one"}, {"id": "H2", "text": "two"})])
def test_hypotheses_must_be_a_list(hs):
    assert H.compare(hs, refs(1), {"E1": {"H1": N, "H2": N}}) == fail("bad_hypotheses")


# ---------------------------------------------------------------- evidence ids

def test_one_to_two_hundred_evidence_ids():
    assert run(ev=refs(1))["ok"] is True
    assert run(ev=refs(200))["ok"] is True
    assert run(ev=[], cells={}) == fail("bad_evidence_refs")
    assert run(ev=refs(201)) == fail("bad_evidence_refs")


@pytest.mark.parametrize("bad", ["E0", "E01", "e1", "E", "E\uff11", "E1\u00b2", "E" + "1" * 12, " E1", "H1", {}, None, 1, ["E1"]])
def test_a_bad_evidence_id_is_refused_and_nothing_raises(bad):
    cells = {"E1": {"H1": N, "H2": N}}
    assert H.compare(hyps(2), ["E1", bad], cells) == fail("bad_evidence_refs")


def test_a_twelve_character_evidence_id_is_accepted_and_a_repeat_is_not():
    long = "E" + "1" * 11
    assert run(ev=["E1", long])["ok"] is True
    assert H.compare(hyps(2), ["E1", "E1"], {"E1": {"H1": N, "H2": N}}) == fail("bad_evidence_refs")


@pytest.mark.parametrize("ev", [None, "E1", 5, {"E1": 1}, ("E1",)])
def test_evidence_must_be_a_list(ev):
    assert H.compare(hyps(2), ev, {"E1": {"H1": N, "H2": N}}) == fail("bad_evidence_refs")


# ---------------------------------------------------------------- cells

def test_a_complete_matrix_is_accepted():
    hs, ev = hyps(3), refs(4)
    assert H.compare(hs, ev, full(hs, ev))["ok"] is True


def test_a_missing_cell_is_named():
    hs, ev = hyps(3), refs(4)
    cells = full(hs, ev)
    del cells["E3"]["H2"]
    assert H.compare(hs, ev, cells) == fail("missing_cell", evidence="E3", hypothesis="H2")


def test_a_missing_row_names_its_first_cell():
    hs, ev = hyps(3), refs(4)
    cells = full(hs, ev)
    del cells["E2"]
    assert H.compare(hs, ev, cells) == fail("missing_cell", evidence="E2", hypothesis="H1")


def test_the_first_missing_cell_is_found_in_numeric_id_order():
    hs = [{"id": "H%d" % i, "text": "t"} for i in (1, 2, 10)]
    ev = ["E10", "E2", "E1"]
    cells = full(hs, ev)
    del cells["E10"]["H1"]
    del cells["E2"]["H10"]
    del cells["E2"]["H2"]
    assert H.compare(hs, ev, cells) == fail("missing_cell", evidence="E2", hypothesis="H2")


def test_a_missing_cell_is_never_filled_in_as_neutral():
    hs, ev = hyps(2), refs(1)
    assert H.compare(hs, ev, {"E1": {"H1": N}}) == fail("missing_cell", evidence="E1", hypothesis="H2")
    assert H.compare(hs, ev, {"E1": {}}) == fail("missing_cell", evidence="E1", hypothesis="H1")
    assert H.compare(hs, ev, {}) == fail("missing_cell", evidence="E1", hypothesis="H1")


def test_a_row_for_an_unlisted_evidence_id_is_unknown_and_not_echoed():
    hs, ev = hyps(2), refs(3)
    cells = full(hs, ev)
    del cells["E2"]
    cells["E777"] = {"H1": N, "H2": N}
    r = H.compare(hs, ev, cells)
    assert r["ok"] is False and r["error"] == "unknown_cell" and "E777" not in repr(r)
    cells = full(hs, ev)
    del cells["E2"]
    cells["secret-key-\u202e"] = {"H1": N, "H2": N}
    r = H.compare(hs, ev, cells)
    assert r["ok"] is False and r["error"] == "unknown_cell" and "secret-key" not in repr(r)


def test_a_mark_for_an_unlisted_hypothesis_id_is_unknown_and_not_echoed():
    hs, ev = hyps(2), refs(3)
    cells = full(hs, ev)
    del cells["E2"]["H2"]
    cells["E2"]["H777"] = N
    r = H.compare(hs, ev, cells)
    assert r["ok"] is False and r["error"] == "unknown_cell" and "H777" not in repr(r)


@pytest.mark.parametrize("key", [5, None, ("E1",), 1.5])
def test_a_key_that_is_not_text_is_unknown_and_never_raises(key):
    hs, ev = hyps(2), refs(2)
    cells = full(hs, ev)
    del cells["E2"]
    cells[key] = {"H1": N, "H2": N}
    r = H.compare(hs, ev, cells)
    assert r["ok"] is False and r["error"] == "unknown_cell"
    cells = full(hs, ev)
    del cells["E2"]["H2"]
    cells["E2"][key] = N
    r = H.compare(hs, ev, cells)
    assert r["ok"] is False and r["error"] == "unknown_cell"


def test_bad_cells():
    hs, ev = hyps(2), refs(2)
    for cells in (None, [], "cells", 5, [("E1", {"H1": N})]):
        assert H.compare(hs, ev, cells) == fail("bad_cells"), cells
    for row in (None, [], [N, N], "neutral", 5):
        assert H.compare(hs, ev, {"E1": {"H1": N, "H2": N}, "E2": row}) == fail("bad_cells"), row
    more_rows = dict(full(hs, ev), E3={"H1": N, "H2": N})
    assert H.compare(hs, ev, more_rows) == fail("bad_cells")
    more_marks = full(hs, ev)
    more_marks["E1"]["H3"] = N
    assert H.compare(hs, ev, more_marks) == fail("bad_cells")


# ---------------------------------------------------------------- marks

@pytest.mark.parametrize("mark", [C, I, N])
def test_the_three_marks_are_accepted(mark):
    hs, ev = hyps(2), refs(2)
    cells = full(hs, ev)
    cells["E2"]["H2"] = mark
    assert H.compare(hs, ev, cells)["ok"] is True


class Mark(str):
    pass


@pytest.mark.parametrize("mark", ["Consistent", "c", "C", "", " neutral", "neutral ", "NEUTRAL", None, True, 1, 0.0, ["neutral"], {"m": N}, Mark("neutral"), Mark("consistent")])
def test_any_other_mark_is_refused_with_the_cell(mark):
    hs, ev = hyps(2), refs(2)
    cells = full(hs, ev)
    cells["E2"]["H2"] = mark
    assert H.compare(hs, ev, cells) == fail("bad_mark", evidence="E2", hypothesis="H2")


# ---------------------------------------------------------------- diagnostic

@pytest.mark.parametrize("marks,diagnostic", [
    ((C, I), True), ((I, C), True), ((C, N), True), ((N, C), True), ((I, N), True), ((N, I), True),
    ((C, C), False), ((I, I), False), ((N, N), False),
    ((C, C, N), True), ((C, C, C), False), ((N, N, N), False), ((I, I, I), False), ((C, I, N), True), ((I, I, N), True),
])
def test_an_item_is_diagnostic_when_its_marks_are_not_all_the_same(marks, diagnostic):
    hs, ev, cells = matrix({"E1": marks})
    r = H.compare(hs, ev, cells)
    assert r["ok"] is True
    assert r["matrix"][0]["diagnostic"] is diagnostic
    assert r["diagnostic"] == (["E1"] if diagnostic else []) and r["not_diagnostic"] == ([] if diagnostic else ["E1"])


def test_the_two_lists_hold_every_evidence_id_once_in_numeric_order():
    hs, ev, cells = matrix({"E10": (C, I), "E2": (C, C), "E1": (N, I), "E3": (I, I), "E21": (N, C), "E12": (N, N)})
    r = H.compare(hs, ev, cells)
    assert r["diagnostic"] == ["E1", "E10", "E21"]
    assert r["not_diagnostic"] == ["E2", "E3", "E12"]
    assert [row["evidence"] for row in r["matrix"]] == ["E1", "E2", "E3", "E10", "E12", "E21"]
    assert [row["diagnostic"] for row in r["matrix"]] == [True, False, False, True, False, True]


# ---------------------------------------------------------------- ranking

def example():
    """H1 is contradicted by nothing, H2 by E3, H3 by E1 and E4."""
    return matrix({"E1": (C, C, I), "E2": (C, N, N), "E3": (N, I, C), "E4": (C, C, I)})


def test_the_ranking_counts_what_contradicts_each_hypothesis():
    hs, ev, cells = example()
    r = H.compare(hs, ev, cells)
    assert r["ranking"] == [
        {"hypothesis": "H1", "rank": 1, "inconsistent": 0, "contradicted_by": []},
        {"hypothesis": "H2", "rank": 2, "inconsistent": 1, "contradicted_by": ["E3"]},
        {"hypothesis": "H3", "rank": 3, "inconsistent": 2, "contradicted_by": ["E1", "E4"]},
    ]
    assert r["least_contradicted"] == ["H1"]


@pytest.mark.parametrize("cell,new", [(("E2", "H1"), N), (("E3", "H1"), C), (("E2", "H2"), C), (("E1", "H1"), N), (("E3", "H3"), N)])
def test_consistent_and_neutral_add_nothing(cell, new):
    hs, ev, cells = example()
    before = H.compare(hs, ev, cells)
    assert cells[cell[0]][cell[1]] != new
    cells[cell[0]][cell[1]] = new
    after = H.compare(hs, ev, cells)
    assert after["ranking"] == before["ranking"] and after["least_contradicted"] == before["least_contradicted"]


def test_a_mark_changed_to_inconsistent_adds_exactly_one():
    hs, ev, cells = example()
    cells["E2"]["H2"] = I
    r = H.compare(hs, ev, cells)
    by = {x["hypothesis"]: x for x in r["ranking"]}
    assert by["H2"]["inconsistent"] == 2 and by["H2"]["contradicted_by"] == ["E2", "E3"]
    assert by["H1"]["inconsistent"] == 0 and by["H3"]["inconsistent"] == 2


def test_an_item_that_contradicts_every_hypothesis_counts_for_each_and_changes_no_order():
    hs, ev, cells = example()
    before = H.compare(hs, ev, cells)
    ev2 = ev + ["E5"]
    cells["E5"] = {"H1": I, "H2": I, "H3": I}
    after = H.compare(hs, ev2, cells)
    assert [x["inconsistent"] for x in after["ranking"]] == [1, 2, 3]
    assert [(x["hypothesis"], x["rank"]) for x in after["ranking"]] == [(x["hypothesis"], x["rank"]) for x in before["ranking"]]
    assert after["least_contradicted"] == ["H1"]


def test_ties_share_a_rank_and_the_next_rank_skips():
    hs = [{"id": "H%d" % i, "text": "t"} for i in (10, 2, 3)]
    ev = ["E1", "E2", "E3"]
    cells = {"E1": {"H2": I, "H3": I, "H10": C}, "E2": {"H2": C, "H3": I, "H10": I}, "E3": {"H2": N, "H3": I, "H10": N}}
    r = H.compare(hs, ev, cells)
    assert r["ranking"] == [
        {"hypothesis": "H2", "rank": 1, "inconsistent": 1, "contradicted_by": ["E1"]},
        {"hypothesis": "H10", "rank": 1, "inconsistent": 1, "contradicted_by": ["E2"]},
        {"hypothesis": "H3", "rank": 3, "inconsistent": 3, "contradicted_by": ["E1", "E2", "E3"]},
    ]
    assert r["least_contradicted"] == ["H2", "H10"]


def test_one_hypothesis_alone_at_the_lowest_count():
    hs, ev, cells = matrix({"E1": (I, C, I), "E2": (I, N, C)})
    r = H.compare(hs, ev, cells)
    assert r["least_contradicted"] == ["H2"]
    assert [(x["hypothesis"], x["rank"]) for x in r["ranking"]] == [("H2", 1), ("H3", 2), ("H1", 3)]


def test_all_tied():
    hs, ev, cells = matrix({"E1": (N, N, N)})
    r = H.compare(hs, ev, cells)
    assert [x["rank"] for x in r["ranking"]] == [1, 1, 1] and r["least_contradicted"] == ["H1", "H2", "H3"]


def test_the_answer_has_exactly_the_documented_keys_and_hypotheses_in_order():
    hs = [{"id": "H10", "text": "ten"}, {"id": "H2", "text": "two"}]
    cells = {"E1": {"H10": C, "H2": I}}
    r = H.compare(hs, ["E1"], cells)
    assert set(r) == {"ok", "hypotheses", "matrix", "diagnostic", "not_diagnostic", "ranking", "least_contradicted"}
    assert r["hypotheses"] == [{"id": "H2", "text": "two"}, {"id": "H10", "text": "ten"}]
    assert r["matrix"] == [{"evidence": "E1", "grade": None, "marks": {"H10": C, "H2": I}, "diagnostic": True}]


# ---------------------------------------------------------------- grades in the matrix

def test_grades_do_not_change_the_ranking():
    hs, ev, cells = example()
    plain = H.compare(hs, ev, cells)
    best = H.compare(hs, ev, cells, {e: {"source": "A", "information": 1} for e in ev})
    worst = H.compare(hs, ev, cells, {e: {"source": "F", "information": 6} for e in ev})
    mixed = H.compare(hs, ev, cells, {"E1": {"source": "F", "information": 6}, "E3": {"source": "A", "information": 1}})
    for r in (best, worst, mixed):
        assert r["ok"] is True
        for key in ("ranking", "diagnostic", "not_diagnostic", "least_contradicted"):
            assert r[key] == plain[key], key


def test_each_row_carries_its_grade_or_none():
    hs, ev, cells = example()
    grades = {"E1": {"source": "B", "information": 2}, "E2": None, "E4": {"source": "F", "information": 6}}
    r = H.compare(hs, ev, cells, grades)
    assert [row["grade"] for row in r["matrix"]] == [{"source": "B", "information": 2}, None, None, {"source": "F", "information": 6}]
    assert [row["grade"] for row in H.compare(hs, ev, cells)["matrix"]] == [None] * 4
    assert [row["grade"] for row in H.compare(hs, ev, cells, {})["matrix"]] == [None] * 4


@pytest.mark.parametrize("source", ["A", "B", "C", "D", "E", "F"])
@pytest.mark.parametrize("information", [1, 2, 3, 4, 5, 6])
def test_every_grade_on_the_scale_is_accepted(source, information):
    g = {"E1": {"source": source, "information": information}}
    assert run(grades=g)["matrix"][0]["grade"] == {"source": source, "information": information}
    assert H.claim_grade(["E1"], g)["ok"] is True


BAD_ENTRIES = (
    [{"source": s, "information": 1} for s in ("G", "a", " A", "A ", "\uff21", "", "AB", 1, None, ["A"], b"A")]
    + [{"source": "A", "information": v} for v in (0, 7, -1, True, False, 3.0, "3", None, [3], 2 ** 70)]
    + [["A", 1], ("A", 1), "A1", 5, {"source": "A"}, {"information": 1}, {}]
)


@pytest.mark.parametrize("entry", BAD_ENTRIES)
def test_a_bad_grade_is_refused_with_its_evidence_id(entry):
    assert run(grades={"E1": {"source": "A", "information": 1}, "E2": entry}) == fail("bad_grade", evidence="E2")
    assert H.claim_grade(["E1", "E2"], {"E1": {"source": "A", "information": 1}, "E2": entry}) == fail("bad_grade", evidence="E2")


@pytest.mark.parametrize("grades", [[], [{"source": "A", "information": 1}], "A1", 5, ("E1",)])
def test_grades_that_are_not_a_dict_are_refused(grades):
    assert run(grades=grades) == fail("bad_grades")
    assert H.claim_grade(["E1"], grades) == fail("bad_grades")


def test_a_grade_for_an_evidence_id_that_is_not_listed_is_ignored_valid_or_not():
    grades = {"E9": {"source": "G", "information": 0}, "E10": "junk", 5: [], None: None, ("E1",): 1, "E1": {"source": "C", "information": 3, "note": "ignored"}}
    r = run(grades=grades)
    assert r["ok"] is True and r["matrix"][0]["grade"] == {"source": "C", "information": 3} and r["matrix"][1]["grade"] is None
    assert H.claim_grade(["E1"], grades)["ok"] is True


def test_every_cell_comes_back_as_given():
    hs = hyps(4)
    ev = refs(6)
    marks = itertools.cycle([C, I, N, N, C, I, I])
    cells = {e: {h["id"]: next(marks) for h in hs} for e in ev}
    r = H.compare(hs, ev, cells)
    assert len(r["matrix"]) == 6
    for row in r["matrix"]:
        assert set(row["marks"]) == {h["id"] for h in hs}
        for h in hs:
            assert row["marks"][h["id"]] == cells[row["evidence"]][h["id"]]


# ---------------------------------------------------------------- determinism

def test_the_answer_does_not_depend_on_order_and_the_inputs_are_not_changed():
    hs = [{"id": "H%d" % i, "text": "Hypothesis %d" % i} for i in (1, 2, 10)]
    ev = ["E1", "E2", "E10"]
    cells = {"E1": {"H1": C, "H2": I, "H10": N}, "E2": {"H1": I, "H2": I, "H10": I}, "E10": {"H1": N, "H2": C, "H10": I}}
    grades = {"E1": {"source": "B", "information": 2}, "E10": None}
    first = H.compare(hs, ev, cells, grades)
    assert first["ok"] is True
    for hp in itertools.permutations(hs):
        for ep in itertools.permutations(ev):
            hs2, ev2 = [dict(h) for h in hp], list(ep)
            order = list(reversed(ep))
            cells2 = {e: {h["id"]: cells[e][h["id"]] for h in reversed(hp)} for e in order}
            grades2 = {k: grades[k] for k in reversed(list(grades))}
            snapshot = copy.deepcopy((hs2, ev2, cells2, grades2))
            assert H.compare(hs2, ev2, cells2, grades2) == first
            assert (hs2, ev2, cells2, grades2) == snapshot
    assert H.compare(hs, ev, cells, grades) == first


def test_refusals_do_not_change_the_inputs_either():
    hs, ev = hyps(2), refs(2)
    cells = full(hs, ev)
    cells["E2"]["H2"] = "maybe"
    snapshot = copy.deepcopy((hs, ev, cells))
    H.compare(hs, ev, cells)
    assert (hs, ev, cells) == snapshot


# ---------------------------------------------------------------- the grade of a claim

def test_a_claim_is_no_stronger_than_its_weakest_item_on_each_axis():
    grades = {"E1": {"source": "B", "information": 2}, "E2": {"source": "D", "information": 1}, "E3": {"source": "A", "information": 4}}
    assert H.claim_grade(["E1", "E2", "E3"], grades) == {
        "ok": True, "cited": 3, "source": "D", "information": 4, "source_items": ["E2"], "information_items": ["E3"], "ungraded": []}


def test_f_is_weaker_than_e_and_six_weaker_than_five():
    grades = {"E1": {"source": "E", "information": 6}, "E2": {"source": "F", "information": 5}}
    r = H.claim_grade(["E1", "E2"], grades)
    assert (r["source"], r["source_items"], r["information"], r["information_items"]) == ("F", ["E2"], 6, ["E1"])


def test_items_sharing_the_weakest_value_are_all_listed():
    grades = {"E1": {"source": "D", "information": 3}, "E2": {"source": "B", "information": 3}, "E3": {"source": "D", "information": 1}}
    r = H.claim_grade(["E1", "E2", "E3"], grades)
    assert r["source"] == "D" and sorted(r["source_items"]) == ["E1", "E3"]
    assert r["information"] == 3 and sorted(r["information_items"]) == ["E1", "E2"]


def test_one_cited_item_alone():
    assert H.claim_grade(["E7"], {"E7": {"source": "A", "information": 1}}) == {
        "ok": True, "cited": 1, "source": "A", "information": 1, "source_items": ["E7"], "information_items": ["E7"], "ungraded": []}


@pytest.mark.parametrize("missing", ["absent", "none"])
def test_a_claim_with_an_ungraded_item_has_no_grade(missing):
    grades = {"E1": {"source": "A", "information": 1}, "E3": {"source": "F", "information": 6}}
    if missing == "none":
        grades["E2"] = None
    assert H.claim_grade(["E1", "E2", "E3"], grades) == {
        "ok": True, "cited": 3, "source": None, "information": None, "source_items": [], "information_items": [], "ungraded": ["E2"]}


def test_a_claim_citing_nothing():
    assert H.claim_grade([], {}) == {
        "ok": True, "cited": 0, "source": None, "information": None, "source_items": [], "information_items": [], "ungraded": []}


def test_limits_and_repeats():
    grades = {e: {"source": "C", "information": 3} for e in refs(201)}
    r = H.claim_grade(refs(200), grades)
    assert r["ok"] is True and r["cited"] == 200 and r["source"] == "C" and len(r["source_items"]) == 200
    assert H.claim_grade(refs(201), grades) == fail("bad_evidence_refs")
    assert H.claim_grade(["E1", "E2", "E1"], grades) == fail("bad_evidence_refs")
    for bad in (None, "E1", 5, {"E1": 1}, ["E0"], ["E01"], ["e1"], ["E\uff11"], [None], [{}], [["E1"]]):
        assert H.claim_grade(bad, grades) == fail("bad_evidence_refs"), bad


def test_grades_may_not_be_none_for_a_claim():
    assert H.claim_grade(["E1"], None) == fail("bad_grades")
    assert H.claim_grade([], None) == fail("bad_grades")


# ---------------------------------------------------------------- render

LAST = "Marks and grades are inputs. Fewest contradictions does not mean true."


def _has(line, token):
    """The token stands alone in the line: H1 is not found in H10, nor 1 in E10."""
    return re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(token), line) is not None


def _row_line(text, ref):
    lines = [line for line in text.splitlines() if line.split() and line.split()[0].strip(":|") == ref]
    assert len(lines) == 1, (ref, lines)
    return lines[0]


def test_render_shows_the_whole_matrix_as_text():
    hs = [{"id": "H1", "text": "The tenant left early"}, {"id": "H2", "text": "The landlord changed the lock"}, {"id": "H10", "text": "Nobody was there"}]
    ev = ["E1", "E2", "E10"]
    cells = {"E1": {"H1": C, "H2": I, "H10": N}, "E2": {"H1": N, "H2": N, "H10": N}, "E10": {"H1": I, "H2": I, "H10": C}}
    grades = {"E1": {"source": "B", "information": 2}, "E10": {"source": "F", "information": 6}}
    r = H.render(hs, ev, cells, grades)
    assert r["ok"] is True and set(r) == {"ok", "text"}
    text = r["text"]
    lines = text.splitlines()
    for h in hs:
        assert [line for line in lines if h["text"] in line and _has(line, h["id"])], h
    for ref, grade, marks, diagnostic in (("E1", "B2", "CIN", True), ("E2", "--", "NNN", False), ("E10", "F6", "IIC", True)):
        line = _row_line(text, ref)
        assert _has(line, grade), (ref, line)
        rest = line.replace(ref, "", 1).replace(grade, "", 1)
        assert "".join(c for c in rest if c in "CIN") == marks, (ref, line)
        assert ("*" in rest) is diagnostic, (ref, line)
    for hid, count, by in (("H1", "1", ["E10"]), ("H2", "2", ["E1", "E10"]), ("H10", "0", [])):
        found = [line for line in lines if _has(line, hid) and _has(line, count) and all(_has(line, e) for e in by)]
        assert found, (hid, count, by)
    assert lines[-1] == LAST


@pytest.mark.parametrize("args", [
    (hyps(1), refs(1), {"E1": {"H1": N}}),
    (hyps(2), refs(2), {"E1": {"H1": N, "H2": N}}),
    (hyps(2), refs(1), {"E1": {"H1": N, "H2": "maybe"}}),
    (hyps(2), [], {}),
    (None, None, None),
    (hyps(2), refs(1), {"E1": {"H1": N, "H2": N}}, {"E1": {"source": "G", "information": 1}}),
    (hyps(2), refs(1), {"E1": {"H1": N, "H2": N}}, []),
])
def test_render_refuses_what_compare_refuses(args):
    r = H.render(*args)
    assert r["ok"] is False and r == H.compare(*args)


# ---------------------------------------------------------------- no verdict word, plain code

def _tree(name):
    return ast.parse((ROOT / "core" / "court" / name).read_text(encoding="utf-8"))


def _keys(value):
    stack, out = [value], set()
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            out.update(item)
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return out


@pytest.mark.parametrize("name", ["hypotheses.py", "grades.py"])
def test_no_verdict_word_in_either_module(name):
    tree = _tree(name)
    words = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    assert words and not [w for w in words if w in VERDICTS]
    named = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    named |= {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    assert "VERDICTS" not in named


def test_no_key_of_an_answer_is_a_verdict_word():
    hs, ev, cells = example()
    r = H.compare(hs, ev, cells, {"E1": {"source": "A", "information": 1}})
    assert r["ok"] is True and not (_keys(r) & set(VERDICTS))
    assert not (_keys(H.claim_grade(["E1"], {"E1": {"source": "A", "information": 1}})) & set(VERDICTS))


def test_the_module_is_plain_code():
    tree = _tree("hypotheses.py")
    imports = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    imports += [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    assert sorted(imports) == ["json", "unicodedata"]                # json: the size of a matrix record is measured as the log measures it
    calls = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert not calls & {"int", "float", "eval", "exec", "compile", "__import__", "open"}
    used = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    used |= {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not used & {"isdigit", "isdecimal", "isnumeric"}


def _deep(n):
    x = []
    for _ in range(n):
        x = [x]
    return x


GOOD = {"hypotheses": hyps(2), "evidence": refs(1), "cells": {"E1": {"H1": N, "H2": N}}, "grades": {"E1": {"source": "A", "information": 1}}}
HOSTILE = [None, 0, 7, -1, 1.5, True, "H1", "", _deep(5000), {1: "a", None: 2, (1,): 3}]


def _calls():
    g = GOOD
    yield "compare", lambda a, v: H.compare(*[v if k == a else g[k] for k in ("hypotheses", "evidence", "cells", "grades")]), ("hypotheses", "evidence", "cells", "grades")
    yield "render", lambda a, v: H.render(*[v if k == a else g[k] for k in ("hypotheses", "evidence", "cells", "grades")]), ("hypotheses", "evidence", "cells", "grades")
    yield "claim_grade", lambda a, v: H.claim_grade(*[v if k == a else (refs(1) if k == "evidence" else g[k]) for k in ("evidence", "grades")]), ("evidence", "grades")


def test_hostile_inputs_are_refused_by_every_public_function_and_nothing_raises():
    public = sorted(n for n in dir(H) if not n.startswith("_") and callable(getattr(H, n)) and getattr(getattr(H, n), "__module__", "") == H.__name__)
    assert {"compare", "claim_grade", "render"} <= set(public)
    for name, call, args in _calls():
        for a in args:
            for v in HOSTILE:
                if a == "grades" and (v is None and name != "claim_grade" or isinstance(v, dict)):
                    continue                     # no grades is allowed where they are optional; a dict of grades is read by lookup only
                r = call(a, v)
                assert isinstance(r, dict) and r.get("ok") is False, (name, a, type(v).__name__, r)
    deep = _deep(5000)
    for hs, ev, cells in (([deep, deep], refs(1), {}), (hyps(2), [deep], {}), (hyps(2), refs(1), {"E1": deep}), (hyps(2), refs(1), {"E1": {"H1": deep, "H2": N}}),
                          ([{"id": deep, "text": "t"}, {"id": "H2", "text": "t"}], refs(1), {}), ([{"id": "H1", "text": deep}, {"id": "H2", "text": "t"}], refs(1), {})):
        assert H.compare(hs, ev, cells)["ok"] is False
        assert H.render(hs, ev, cells)["ok"] is False
    assert H.compare(hyps(2), refs(1), {"E1": {"H1": N, "H2": N}}, {"E1": deep})["ok"] is False
    assert H.claim_grade([deep], {})["ok"] is False and H.claim_grade(["E1"], {"E1": deep})["ok"] is False


# ================================================================ the matrix as one proof log record: matrix_entry and recorded_matrix

LETTER = {C: "C", I: "I", N: "N"}
READ_CODES = {"bad_record", "bad_hypotheses", "needs_two_hypotheses", "duplicate_hypothesis", "bad_evidence_refs", "bad_cells", "unknown_cell",
              "missing_cell", "bad_mark"}
NO_MATRIX = {"ok": True, "count": 0, "seqs": [], "seq": None, "by": None, "problem": None, "hypotheses": None, "evidence": None, "cells": None}


def by_number(ids):
    return sorted(ids, key=lambda i: int(i[1:]))


def payload_of(hs, ev, cells):
    """The payload of the matrix record, written out by hand from the rules of the page (not with the module)."""
    texts = {h["id"]: h["text"] for h in hs}
    return {"hypotheses": "matrix", "v": 1, "list": [{"id": h, "text": texts[h]} for h in by_number(texts)], "evidence": by_number(ev),
            "marks": ["".join(LETTER[cells[e][h]] for h in by_number(texts)) for e in by_number(ev)]}


def canonical_size(payload):
    return len(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True))


def log_record(payload, seq=7, agent="Asha Rao", kind="note", tokens=0):
    """A record in the shape prooflog.read returns, after its payload went through JSON text."""
    return {"seq": seq, "prev": "0" * 64, "digest": "1" * 64, "kind": kind, "agent": agent, "payload": json.loads(json.dumps(payload)), "tokens": tokens,
            "at": "2026-12-20T00:00:00+00:00"}


def three():
    """Three hypotheses and three items, given out of order. Every row and every column of marks is different."""
    hs = [{"id": "H10", "text": "Nobody was there"}, {"id": "H2", "text": "The landlord changed the lock"}, {"id": "H1", "text": "The tenant left early"}]
    cells = {"E10": {"H10": C, "H1": I, "H2": N}, "E2": {"H2": C, "H10": I, "H1": N}, "E1": {"H1": C, "H2": I, "H10": I}}
    return hs, ["E10", "E1", "E2"], cells


THREE_PAYLOAD = {"hypotheses": "matrix", "v": 1,
                 "list": [{"id": "H1", "text": "The tenant left early"}, {"id": "H2", "text": "The landlord changed the lock"}, {"id": "H10", "text": "Nobody was there"}],
                 "evidence": ["E1", "E2", "E10"], "marks": ["CII", "NCI", "INC"]}


def big(n_hyp=10, n_ev=200, text="x" * 500):
    """A large matrix whose marks follow a rule that differs from row to row and from column to column."""
    hs = [{"id": "H%d" % h, "text": text} for h in range(1, n_hyp + 1)]
    cells = {"E%d" % e: {"H%d" % h: (C, I, N)[(e * h + e // 7 + h // 3) % 3] for h in range(1, n_hyp + 1)} for e in range(1, n_ev + 1)}
    return hs, refs(n_ev), cells


def written_out(hs, ev, cells, grades=None):
    """The text of render, built here from the rules of the page. Only for ids that are already in numeric order."""
    wide_h, wide_e = max(len(h["id"]) for h in hs), max([4] + [len(e) for e in ev])
    out = ["Hypotheses"] + [h["id"].ljust(wide_h) + "  " + h["text"] for h in hs]
    out += ["", "Matrix (C consistent, I inconsistent, N neutral, * diagnostic; grade -- means not graded)",
            ("Item".ljust(wide_e) + "  Grade  " + "  ".join(h["id"].ljust(wide_h) for h in hs)).rstrip()]
    against = {h["id"]: [e for e in ev if cells[e][h["id"]] == I] for h in hs}
    for e in ev:
        g = (grades or {}).get(e)
        row = [LETTER[cells[e][h["id"]]] for h in hs]
        out.append((e.ljust(wide_e) + "  " + ("--" if g is None else g["source"] + str(g["information"])).ljust(5) + "  "
                    + "  ".join(m.ljust(wide_h) for m in row) + "  " + ("*" if len(set(row)) > 1 else "")).rstrip())
    out += ["", "Items marked inconsistent with each hypothesis, fewest first"]
    for h in sorted(against, key=lambda h: (len(against[h]), int(h[1:]))):
        out.append(("%s  %d inconsistent  %s" % (h.ljust(wide_h), len(against[h]), ", ".join(against[h]))).rstrip())
    return "\n".join(out + ["", LAST])


# ---------------------------------------------------------------- AC-1, AC-2: the entry

def test_matrix_ac1_a_valid_matrix_becomes_one_note_with_exactly_the_documented_payload():
    hs, ev, cells = three()
    r = H.matrix_entry(hs, ev, cells, "  Asha Rao ")
    assert r == {"ok": True, "entries": [{"kind": "note", "agent": "Asha Rao", "payload": THREE_PAYLOAD, "tokens": 0}]}
    entry = r["entries"][0]
    assert type(entry["tokens"]) is int and type(entry["payload"]["v"]) is int
    assert payload_of(hs, ev, cells) == THREE_PAYLOAD                 # the helper of these tests agrees with the payload written by hand


@pytest.mark.parametrize("args,code", [
    ((None, None, None), "bad_hypotheses"),
    ((hyps(11), refs(1), {}), "bad_hypotheses"),
    (([{"id": "H01", "text": "one"}, {"id": "H2", "text": "two"}], refs(1), {}), "bad_hypotheses"),
    (([{"id": "H1", "text": "a\u202eb"}, {"id": "H2", "text": "two"}], refs(1), {}), "bad_hypotheses"),
    (([{"id": "H1", "text": "x" * 501}, {"id": "H2", "text": "two"}], refs(1), {}), "bad_hypotheses"),
    ((hyps(1), refs(1), {"E1": {"H1": N}}), "needs_two_hypotheses"),
    (([{"id": "H1", "text": "one"}, {"id": "H1", "text": "two"}], refs(1), {"E1": {"H1": N}}), "duplicate_hypothesis"),
    ((hyps(2), [], {}), "bad_evidence_refs"),
    ((hyps(2), refs(201), {}), "bad_evidence_refs"),
    ((hyps(2), ["E1", "E1"], {}), "bad_evidence_refs"),
    ((hyps(2), refs(1), []), "bad_cells"),
    ((hyps(2), refs(2), {"E1": {"H1": N, "H2": N}, "E9": {"H1": N, "H2": N}}), "unknown_cell"),
    ((hyps(2), refs(2), {"E1": {"H1": N, "H2": N}, "E2": {"H1": N}}), "missing_cell"),
    ((hyps(2), refs(2), {"E1": {"H1": N, "H2": N}, "E2": {"H1": N, "H2": "C"}}), "bad_mark"),
])
def test_matrix_ac2_what_compare_refuses_is_refused_with_the_same_answer(args, code):
    r = H.matrix_entry(*args, "Asha Rao")
    assert r == H.compare(*args) and r["ok"] is False and r["error"] == code


# ---------------------------------------------------------------- AC-3: the name

@pytest.mark.parametrize("given,kept", [("x" * 100, "x" * 100), ("  Asha Rao  ", "Asha Rao"), ("\u5c71\u7530", "\u5c71\u7530"), ("a", "a"),
                                        (" " * 60 + "x" * 100 + " ", "x" * 100)],
                         ids=["hundred", "padded", "non-ascii", "one", "hundred-after-the-spaces"])
def test_matrix_ac3_a_name_is_kept_without_the_spaces_at_its_ends(given, kept):
    r = H.matrix_entry(*three(), given)
    assert r["ok"] is True and r["entries"][0]["agent"] == kept
    assert H.MAX_NAME == 100


@pytest.mark.parametrize("name", ["x" * 101, "", "   ", None, 5, True, ["Asha"], {"a": 1}, b"Asha", Text("Asha"), "As\u0007ha", "As\ud800ha", "As\u2028ha",
                                  "As\u2029ha", "As\u202eha", "As\u200eha", "As\u2066ha"])
def test_matrix_ac3_a_bad_name_is_refused(name):
    assert H.matrix_entry(*three(), name) == fail("bad_by")


# ---------------------------------------------------------------- AC-4, AC-5: the size and the shape of the payload

def exactly(size, unit="\u00e9"):
    """A 10 by 200 matrix whose payload is exactly `size` characters of canonical JSON: 250 characters of `unit` in each text, then ASCII filler."""
    hs, ev, cells = big(text=unit * 250)
    missing = size - canonical_size(payload_of(hs, ev, cells))
    assert 0 <= missing <= 10 * 250, missing
    for i, h in enumerate(hs):
        h["text"] += "x" * (missing // 10 + (1 if i < missing % 10 else 0))
    assert canonical_size(payload_of(hs, ev, cells)) == size
    return hs, ev, cells


def test_matrix_ac4_the_size_limit_is_exact_and_is_measured_on_the_canonical_text():
    fits, over = exactly(20000), exactly(20001)
    r = H.matrix_entry(*fits, "Asha Rao")
    assert r["ok"] is True and r["entries"][0]["payload"] == payload_of(*fits)              # whole: nothing was cut
    assert len(prooflog.canonical(r["entries"][0]["payload"])) == 20000
    assert H.matrix_entry(*over, "Asha Rao") == fail("matrix_too_big", size=20001, limit=20000)
    assert H.MAX_RECORD == prooflog.MAX_PAYLOAD == 20000


@pytest.mark.parametrize("text,fits", [("x" * 500, True), ('"' * 500, True), ("\u00e9" * 250, True), ("\u00e9" * 300, False), ("\U0001f600" * 500, False)],
                         ids=["ascii-500", "quotes-500", "non-ascii-250", "non-ascii-300", "astral-500"])
def test_matrix_ac4_ten_hypotheses_and_two_hundred_items(text, fits):
    args = big(text=text)
    size = canonical_size(payload_of(*args))
    assert (size <= 20000) is fits
    r = H.matrix_entry(*args, "Asha Rao")
    if fits:
        assert r["ok"] is True and r["entries"][0]["payload"] == payload_of(*args)
        assert len(prooflog.canonical(r["entries"][0]["payload"])) == size <= prooflog.MAX_PAYLOAD
    else:
        assert r == fail("matrix_too_big", size=size, limit=20000)


def test_matrix_ac5_the_payload_is_flat_and_uses_no_key_another_reader_of_the_log_acts_on():
    payload = H.matrix_entry(*three(), "Asha Rao")["entries"][0]["payload"]
    assert set(payload) == {"hypotheses", "v", "list", "evidence", "marks"}
    assert not set(payload) & {"missing", "crossexam", "stop", "done", "fuse", "answered", "ladder", "reason", "package", "action", "target", "id"}

    def depth(value):
        inner = value.values() if isinstance(value, dict) else value if isinstance(value, (list, tuple)) else None
        return 0 if inner is None else 1 + max([depth(x) for x in inner] or [0])
    assert depth(payload) <= 3


# ---------------------------------------------------------------- AC-6, AC-7: round trip and order

LONG_IDS = ([{"id": "H" + "9" * 11, "text": "last"}, {"id": "H" + "1" * 11, "text": "first"}], ["E" + "9" * 11, "E" + "1" * 11, "E3"],
            {"E" + "9" * 11: {"H" + "9" * 11: C, "H" + "1" * 11: I}, "E" + "1" * 11: {"H" + "9" * 11: I, "H" + "1" * 11: N},
             "E3": {"H" + "9" * 11: N, "H" + "1" * 11: C}})


@pytest.mark.parametrize("args", [three(), big(2, 1), big(2, 200), big(10, 1), big(10, 200), LONG_IDS, big(3, 12, "caf\u00e9 \u4e2d\u6587 \U0001f600 a\u200db")],
                         ids=["three", "2x1", "2x200", "10x1", "10x200", "long-ids", "non-ascii"])
def test_matrix_ac6_a_matrix_comes_back_from_its_record_as_it_went_in(args):
    hs, ev, cells = args
    entry = H.matrix_entry(hs, ev, cells, "Asha Rao")["entries"][0]
    back = H.recorded_matrix([log_record(entry["payload"], 4, entry["agent"], entry["kind"], entry["tokens"])])
    texts = {h["id"]: h["text"] for h in hs}
    assert back == {"ok": True, "count": 1, "seqs": [4], "seq": 4, "by": "Asha Rao", "problem": None,
                    "hypotheses": [{"id": h, "text": texts[h]} for h in by_number(texts)], "evidence": by_number(ev), "cells": cells}
    before, after = H.compare(hs, ev, cells), H.compare(back["hypotheses"], back["evidence"], back["cells"])
    assert before["ok"] is True and before == after


def test_matrix_ac6_a_record_written_by_hand_is_read_in_the_order_of_its_lists():
    back = H.recorded_matrix([log_record(THREE_PAYLOAD)])
    assert back["cells"] == three()[2] and back["evidence"] == ["E1", "E2", "E10"] and [h["id"] for h in back["hypotheses"]] == ["H1", "H2", "H10"]


def test_matrix_ac7_the_entry_does_not_depend_on_order_and_the_inputs_are_not_changed():
    hs, ev, cells = three()
    kept = copy.deepcopy((hs, ev, cells))
    for order in itertools.permutations(range(3)):
        hs2, ev2 = [hs[i] for i in order], [ev[i] for i in order]
        cells2 = {e: {h["id"]: cells[e][h["id"]] for h in hs2} for e in ev2}
        r = H.matrix_entry(hs2, ev2, cells2, "Asha Rao")
        assert r["ok"] is True and r["entries"][0]["payload"] == THREE_PAYLOAD
    record = log_record(THREE_PAYLOAD)
    records = [record]
    before = copy.deepcopy(records)
    H.matrix_entry(hs, ev, cells, "Asha Rao")
    H.recorded_matrix(records)
    assert (hs, ev, cells) == kept and records == before


# ---------------------------------------------------------------- AC-8, AC-9, AC-10: which record is read

OTHERS = [log_record({"crossexam": "open", "round": 1, "limit": 2}, 1), log_record({"event": "grade", "evidence": "E1", "source": "B", "information": 2}, 2, kind="human"),
          log_record({"verdict": "likely", "basis": ["C1"]}, 3, "chief", "verdict"), log_record({}, 4), log_record({"hypotheses": "other"}, 5),
          log_record({"hypotheses": ["matrix"]}, 6), log_record({"hypotheses": "Matrix"}, 7)]


@pytest.mark.parametrize("records", [[], OTHERS], ids=["empty", "others"])
def test_matrix_ac8_a_log_without_a_matrix_record(records):
    assert H.recorded_matrix(records) == NO_MATRIX


def test_matrix_ac8_records_of_other_modules_are_passed_over():
    r = H.recorded_matrix(OTHERS + [log_record(THREE_PAYLOAD, 8)] + [dict(o, seq=o["seq"] + 8) for o in OTHERS])
    assert r["ok"] is True and (r["count"], r["seqs"], r["seq"], r["problem"]) == (1, [8], 8, None)


def _numbered(text):
    return dict(THREE_PAYLOAD, list=[dict(THREE_PAYLOAD["list"][0], text=text)] + THREE_PAYLOAD["list"][1:])


def test_matrix_ac9_the_last_of_several_matrix_records_is_read():
    records = [log_record(_numbered("from %d" % n), n, "person %d" % n) if n in (5, 9, 12) else log_record({}, n) for n in range(1, 15)]
    r = H.recorded_matrix(records)
    assert (r["count"], r["seqs"], r["seq"], r["by"], r["problem"]) == (3, [5, 9, 12], 12, "person 12", None)
    assert r["hypotheses"][0]["text"] == "from 12"


def test_matrix_ac9_at_most_the_last_fifty_numbers_are_listed():
    r = H.recorded_matrix([log_record(THREE_PAYLOAD, n) for n in range(1, 61)])
    assert r["count"] == 60 and r["seqs"] == list(range(11, 61)) and r["seq"] == 60


def test_matrix_ac10_a_bad_last_record_is_not_replaced_by_an_earlier_one():
    r = H.recorded_matrix([log_record(THREE_PAYLOAD, 5), log_record(dict(THREE_PAYLOAD, v=2), 9), log_record({}, 10)])
    assert r["ok"] is True and (r["count"], r["seqs"], r["seq"]) == (2, [5, 9], 9)
    assert r["problem"] in READ_CODES and (r["by"], r["hypotheses"], r["evidence"], r["cells"]) == (None, None, None, None)
    # a good record after the bad one is read
    assert H.recorded_matrix([log_record(dict(THREE_PAYLOAD, v=2), 5), log_record(THREE_PAYLOAD, 9)])["problem"] is None


# ---------------------------------------------------------------- AC-11, AC-12: forged, malformed and hostile records

def _payload(**changes):
    return lambda rec: rec["payload"].update(changes)


def _first_text(text):
    return lambda rec: rec["payload"]["list"][0].update(text=text)


def _whole(hs, ev, cells):
    return lambda rec: rec.update(payload=payload_of(hs, ev, cells))


def _repeated_hypothesis(rec):
    rec["payload"]["list"][1]["id"] = "H1"


def _leading_zero(rec):
    rec["payload"]["list"][0]["id"] = "H01"


# (label, what is changed in a usable record): every one of them must make the record unusable
FORGED = [
    ("kind human", lambda rec: rec.update(kind="human")),
    ("tokens 1", lambda rec: rec.update(tokens=1)),
    ("tokens True", lambda rec: rec.update(tokens=True)),
    ("tokens False", lambda rec: rec.update(tokens=False)),
    ("agent empty", lambda rec: rec.update(agent="")),
    ("agent with a control character", lambda rec: rec.update(agent="As\u0007ha")),
    ("agent with a space at the front", lambda rec: rec.update(agent=" x")),
    ("agent with a space at the end", lambda rec: rec.update(agent="x ")),
    ("agent too long", lambda rec: rec.update(agent="x" * 101)),
    ("extra key", _payload(grades={})),
    ("no marks", lambda rec: rec["payload"].pop("marks")),
    ("no version", lambda rec: rec["payload"].pop("v")),
    ("v 2", _payload(v=2)),
    ("v True", _payload(v=True)),
    ("v 1.0", _payload(v=1.0)),
    ("v text", _payload(v="1")),
    ("list not a list", _payload(list={"H1": "one", "H2": "two"})),
    ("list None", _payload(list=None)),
    ("evidence not a list", _payload(evidence="E1")),
    ("marks not a list", _payload(marks="CII")),
    ("eleven hypotheses", _whole(*big(11, 3, "t"))),
    ("one hypothesis", _whole(*big(1, 3, "t"))),
    ("repeated hypothesis", _repeated_hypothesis),
    ("H01", _leading_zero),
    ("hypothesis with an extra key", lambda rec: rec["payload"]["list"][0].update(weight=1)),
    ("text with U+0007", _first_text("a\u0007b")),
    ("text with U+202E", _first_text("a\u202eb")),
    ("text with U+2028", _first_text("a\u2028b")),
    ("text of 501", _first_text("x" * 501)),
    ("fewer marks than items", _payload(marks=["CII", "NCI"])),
    ("more marks than items", _payload(marks=["CII", "NCI", "INC", "CCC"])),
    ("201 items", _whole(*big(2, 201, "t"))),
    ("no items", _payload(evidence=[], marks=[])),
    ("E0", _payload(evidence=["E0", "E2", "E10"])),
    ("repeated item", _payload(evidence=["E1", "E1", "E10"])),
    ("row too short", _payload(marks=["CI", "NCI", "INC"])),
    ("row too long", _payload(marks=["CIIN", "NCI", "INC"])),
    ("row in lower case", _payload(marks=["cii", "NCI", "INC"])),
    ("row with X", _payload(marks=["CIX", "NCI", "INC"])),
    ("row that is a list", _payload(marks=[["C", "I", "I"], "NCI", "INC"])),
    ("hypotheses out of order", lambda rec: rec["payload"].update(list=rec["payload"]["list"][::-1], marks=[m[::-1] for m in rec["payload"]["marks"]])),
    ("items in text order", _payload(evidence=["E1", "E10", "E2"], marks=["CII", "INC", "NCI"])),
    ("payload over the limit", _whole(*exactly(20001))),
]
FORGED_IDS = [label.replace(" ", "-") for label, _ in FORGED]


def forged(change):
    rec = log_record(THREE_PAYLOAD)
    change(rec)
    return rec


@pytest.mark.parametrize("change", [c for _, c in FORGED], ids=FORGED_IDS)
def test_matrix_ac11_a_forged_record_is_not_usable(change):
    assert H.recorded_matrix([log_record(THREE_PAYLOAD)])["problem"] is None              # the same record without the change is usable
    r = H.recorded_matrix([forged(change)])
    assert r["ok"] is True and (r["count"], r["seqs"], r["seq"]) == (1, [7], 7)
    assert r["problem"] in READ_CODES, r["problem"]
    assert (r["by"], r["hypotheses"], r["evidence"], r["cells"]) == (None, None, None, None)


@pytest.mark.parametrize("seq,shown", [(0, 0), (True, None), ("3", None), (None, None), ("absent", None)], ids=["zero", "true", "text", "none", "absent"])
def test_matrix_ac11_a_record_without_a_proper_number_is_not_usable(seq, shown):
    rec = log_record(THREE_PAYLOAD, seq)
    if seq == "absent":
        del rec["seq"]
    r = H.recorded_matrix([rec])
    assert r["ok"] is True and r["count"] == 1 and r["problem"] in READ_CODES and r["hypotheses"] is None
    assert r["seq"] == shown and type(r["seq"]) is type(shown) and r["seqs"] == ([] if shown is None else [shown])


def test_matrix_ac12_hostile_input_is_an_answer_and_never_an_error():
    hs, ev, cells = three()
    for v in HOSTILE:
        for args in ((v, ev, cells, "Asha"), (hs, v, cells, "Asha"), (hs, ev, v, "Asha"), (v, v, v, v)):
            assert H.matrix_entry(*args)["ok"] is False, type(v).__name__
        if v != "H1":                                             # the one value of the table that is a proper name
            assert H.matrix_entry(hs, ev, cells, v) == fail("bad_by"), type(v).__name__
        if type(v) is not list:
            assert H.recorded_matrix(v) == fail("bad_records"), type(v).__name__
        for records in ([v], [v, v], [log_record({}, 1), v], [dict(log_record({}), payload=v)]):
            assert H.recorded_matrix(records) == NO_MATRIX, type(v).__name__
        for key in ("v", "list", "evidence", "marks"):
            r = H.recorded_matrix([dict(log_record({}), payload=dict(THREE_PAYLOAD, **{key: v}))])
            assert r["ok"] is True and r["count"] == 1 and r["problem"] in READ_CODES, (key, type(v).__name__)
        for inner in (dict(THREE_PAYLOAD, list=[v, v, v]), dict(THREE_PAYLOAD, evidence=[v, v, v]), dict(THREE_PAYLOAD, marks=[v, v, v]),
                      dict(THREE_PAYLOAD, list=[{"id": v, "text": v}] * 3)):
            r = H.recorded_matrix([dict(log_record({}), payload=inner)])
            assert r["ok"] is True and r["problem"] in READ_CODES, type(v).__name__
        for key in ("kind", "agent", "tokens", "seq"):
            r = H.recorded_matrix([dict(log_record(THREE_PAYLOAD), **{key: v})])
            usable = (key, v) in (("agent", "H1"), ("seq", 7)) and type(v) in (str, int) or key == "tokens" and type(v) is int and v == 0
            assert r["ok"] is True and (r["problem"] is None) is usable, (key, type(v).__name__)
    assert H.recorded_matrix((log_record(THREE_PAYLOAD),)) == fail("bad_records")


# ---------------------------------------------------------------- AC-13: the text of render is unchanged

RENDER_EXAMPLE = """Hypotheses
H1   The tenant left early
H2   The landlord changed the lock
H10  Nobody was there

Matrix (C consistent, I inconsistent, N neutral, * diagnostic; grade -- means not graded)
Item  Grade  H1   H2   H10
E1    B2     C    I    N    *
E2    --     N    N    N
E10   F6     I    I    C    *

Items marked inconsistent with each hypothesis, fewest first
H10  0 inconsistent
H1   1 inconsistent  E10
H2   2 inconsistent  E1, E10

Marks and grades are inputs. Fewest contradictions does not mean true."""


def test_matrix_ac13_the_layout_is_the_text_render_printed_before():
    hs = [{"id": "H1", "text": "The tenant left early"}, {"id": "H2", "text": "The landlord changed the lock"}, {"id": "H10", "text": "Nobody was there"}]
    ev = ["E1", "E2", "E10"]
    cells = {"E1": {"H1": C, "H2": I, "H10": N}, "E2": {"H1": N, "H2": N, "H10": N}, "E10": {"H1": I, "H2": I, "H10": C}}
    grades = {"E1": {"source": "B", "information": 2}, "E10": {"source": "F", "information": 6}}
    assert H.render(hs, ev, cells, grades) == {"ok": True, "text": RENDER_EXAMPLE}
    assert "\n".join(H._layout(H.compare(hs, ev, cells, grades), lambda t: t)) == RENDER_EXAMPLE
    shown = H._layout(H.compare(hs, ev, cells, grades), lambda t: "<%s>" % t)
    assert "\n".join(shown) == RENDER_EXAMPLE.replace("The tenant left early", "<The tenant left early>").replace(
        "The landlord changed the lock", "<The landlord changed the lock>").replace("Nobody was there", "<Nobody was there>")


# the SHA-256 of the text render gave for this matrix before the layout was taken out of it (main at dd15c331)
BIG_TEXT_SHA256 = "d57ac903a8ddbb27e514bc2536a6d5f53017132ee91aeae15e630f58d073d284"


def test_matrix_ac13_the_text_of_a_large_matrix_is_unchanged():
    hs, ev, cells = big()
    grades = {"E%d" % n: {"source": "ABCDEF"[n % 6], "information": 1 + n % 5} for n in range(1, 201) if n % 4}
    text = H.render(hs, ev, cells, grades)["text"]
    assert text == written_out(hs, ev, cells, grades)
    assert hashlib.sha256(text.encode("utf-8")).hexdigest() == BIG_TEXT_SHA256
    assert "\n".join(H._layout(H.compare(hs, ev, cells, grades), lambda t: t)) == text
