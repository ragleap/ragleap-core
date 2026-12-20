"""Links inside one case (#1979): plain code, synthetic graphs with a known answer."""

import copy
from fractions import Fraction

import pytest

from core.court import graph as G


def edge(a, b, ref, amount=None, unit=None):
    e = {"from": a, "to": b, "ref": ref}
    if amount is not None:
        e["amount"] = amount
    if unit is not None:
        e["unit"] = unit
    return e


LOOP = [edge("acct-1", "acct-2", "E1", "1000"), edge("acct-2", "acct-3", "E2", "950"), edge("acct-3", "acct-1", "E3", "900"),
        edge("acct-1", "acct-3", "E4", "50")]
SEPARATE = [edge("dev-9", "acct-7", "E5", "10")]


def items(rows):
    return [r["items"] for r in rows]


def test_components_groups_linked_items_and_lists_their_evidence():
    r = G.components(LOOP + SEPARATE)
    assert r["ok"] is True
    assert items(r["groups"]) == [["acct-1", "acct-2", "acct-3"], ["acct-7", "dev-9"]]
    assert r["groups"][0]["evidence"] == ["E1", "E2", "E3", "E4"]
    assert r["items"] == 5 and r["links"] == 5


def test_shortest_and_all_paths_with_the_evidence_for_every_step():
    r = G.paths(LOOP, "acct-1", "acct-3")
    assert r["connected"] is True and r["shortest_length"] == 1
    assert items(r["shortest"]) == [["acct-1", "acct-3"]]
    assert items(r["paths"]) == [["acct-1", "acct-3"], ["acct-1", "acct-2", "acct-3"]]
    assert r["paths"][1]["steps"] == [{"from": "acct-1", "to": "acct-2", "refs": ["E1"]}, {"from": "acct-2", "to": "acct-3", "refs": ["E2"]}]


def test_direction_matters_unless_turned_off():
    one_way = [edge("a", "b", "E1"), edge("c", "b", "E2")]
    assert G.paths(one_way, "a", "c")["connected"] is False
    r = G.paths(one_way, "a", "c", directed=False)
    assert r["connected"] is True and items(r["shortest"]) == [["a", "b", "c"]]


def test_two_records_of_the_same_link_are_one_step_with_both_refs():
    r = G.paths([edge("a", "b", "E7"), edge("a", "b", "E2")], "a", "b")
    assert r["shortest"][0]["steps"] == [{"from": "a", "to": "b", "refs": ["E2", "E7"]}]


def test_path_lists_stop_at_the_limit_and_say_so():
    ladder = []
    for i in range(6):
        ladder += [edge(f"n{i}", f"u{i}", "E1"), edge(f"n{i}", f"d{i}", "E2"), edge(f"u{i}", f"n{i + 1}", "E3"), edge(f"d{i}", f"n{i + 1}", "E4")]
    r = G.paths(ladder, "n0", "n6", limit=5)
    assert len(r["shortest"]) == 5 and r["shortest_truncated"] is True
    assert len(r["paths"]) == 5 and r["paths_truncated"] is True
    full = G.paths(ladder, "n0", "n6", limit=100)
    assert len(full["shortest"]) == 64 and full["shortest_truncated"] is False
    assert G.paths(ladder, "n0", "n6", max_length=11)["paths"] == []        # every route takes 12 steps


def test_loops_are_found_once_each_with_the_most_that_could_have_gone_round():
    r = G.cycles(LOOP)
    assert items(r["loops"]) == [["acct-1", "acct-3", "acct-1"], ["acct-1", "acct-2", "acct-3", "acct-1"]]
    assert [Fraction(loop["smallest_amount"]["amount"]["exact"]) for loop in r["loops"]] == [50, 900]
    assert r["truncated"] is False
    assert G.NOTE_LOOP in r["notes"]


def test_a_loop_with_a_missing_amount_or_mixed_units_has_no_smallest_amount():
    no_amount = [edge("a", "b", "E1", "5"), edge("b", "a", "E2")]
    assert "smallest_amount" not in G.cycles(no_amount)["loops"][0]
    mixed = [edge("a", "b", "E1", "5", "EUR"), edge("b", "a", "E2", "5", "USD")]
    assert "smallest_amount" not in G.cycles(mixed)["loops"][0]


def test_loops_stop_at_the_limit_and_respect_the_length():
    full = [edge(a, b, "E1") for a in "abcde" for b in "abcde" if a != b]
    r = G.cycles(full, limit=10)
    assert len(r["loops"]) == 10 and r["truncated"] is True
    assert all(len(loop["items"]) == 3 for loop in G.cycles(full, max_length=2)["loops"])


def test_flow_balance_is_exact_and_lists_claims_that_do_not_match():
    r = G.flow_balance(LOOP, expected={"acct-1": "-150", "acct-2": "0"})
    nets = {row["item"]: Fraction(row["net"]["exact"]) for row in r["items"]}
    assert nets == {"acct-1": -150, "acct-2": 50, "acct-3": 100}
    assert sum(nets.values()) == 0
    assert r["matches"] is False
    assert [m["item"] for m in r["mismatches"]] == ["acct-2"]
    assert Fraction(r["mismatches"][0]["computed"]["exact"]) == 50


def test_flow_balance_with_fractions_and_one_unit():
    r = G.flow_balance([edge("a", "b", "E1", "0.10", "EUR"), edge("a", "b", "E2", "1/5", "EUR")], expected={"b": "0.3"})
    assert r["matches"] is True and r["unit"] == "EUR"


def test_flow_balance_needs_every_amount_and_one_unit():
    assert G.flow_balance([edge("a", "b", "E1", "5"), edge("b", "c", "E2")]) == {"ok": False, "error": "missing_amount", "index": 1}
    assert G.flow_balance([edge("a", "b", "E1", "5", "EUR"), edge("b", "c", "E2", "5", "USD")])["error"] == "mixed_units"
    assert G.flow_balance(LOOP, expected={"acct-9": "0"})["error"] == "unknown_item"
    assert G.flow_balance(LOOP, expected=["acct-1"])["error"] == "bad_expected"
    assert G.flow_balance(LOOP, expected={"acct-1": 1.5})["error"] == "bad_expected"


def test_every_link_must_cite_evidence_and_bad_input_is_refused_with_a_code():
    assert G.components([{"from": "a", "to": "b"}]) == {"ok": False, "error": "bad_ref", "index": 0}
    assert G.components([edge("a", "b", "evidence 1")])["error"] == "bad_ref"
    assert G.components([edge("a b", "c", "E1")])["error"] == "bad_item"
    assert G.components([edge("a", "b", "E1") | {"weight": 3}])["error"] == "unknown_field"
    assert G.components([edge("a", "b", "E1", "-5")])["error"] == "bad_amount"
    assert G.components([edge("a", "b", "E1", 5.0)])["error"] == "bad_amount"
    assert G.components([edge("a", "b", "E1", "5", "")])["error"] == "bad_unit"
    assert G.components(["a->b"])["error"] == "bad_edge"
    assert G.components("a,b")["error"] == "bad_edges"
    assert G.components([edge("a", "b", "E1")] * (G.MAX_EDGES + 1))["error"] == "bad_edges"
    assert G.paths(LOOP, "acct-1", "acct-9")["error"] == "unknown_item"
    assert G.paths(LOOP, "acct-1", "acct-1")["error"] == "bad_item"
    assert G.paths(LOOP, "acct-1", "acct-2", directed="yes")["error"] == "bad_directed"
    assert G.paths(LOOP, "acct-1", "acct-2", max_length=0)["error"] == "bad_max_length"
    assert G.paths(LOOP, "acct-1", "acct-2", limit=G.MAX_RESULTS + 1)["error"] == "bad_limit"
    assert G.cycles(LOOP, limit=True)["error"] == "bad_limit"


def test_an_empty_case_is_valid():
    assert G.components([])["groups"] == []
    assert G.cycles([])["loops"] == []
    assert G.flow_balance([])["items"] == []


def test_results_never_score_or_accuse_an_item():
    for r in (G.components(LOOP), G.paths(LOOP, "acct-1", "acct-3"), G.cycles(LOOP), G.flow_balance(LOOP)):
        text = repr(r).lower()
        for word in ("score", "suspect", "guilty", "fraud", "launder", "central"):
            assert word not in text.replace("being central does not make an item suspicious", ""), word


def test_inputs_are_not_changed():
    given = copy.deepcopy(LOOP)
    G.components(given)
    G.paths(given, "acct-1", "acct-3")
    G.cycles(given)
    G.flow_balance(given, expected={"acct-1": "0"})
    assert given == LOOP


def test_a_total_too_long_to_print_is_shown_as_too_large_and_never_raises():
    links = [edge("a", "b", "E1", f"1/{10_000_000 + i}") for i in range(900)]
    r = G.flow_balance(links)
    assert r["ok"] is True and r["total"]["exact"] == "too large to show"
    assert r["total"]["decimal"].startswith("0.0000899")


def test_refs_as_long_as_the_ledger_allows_are_accepted():
    assert G.components([edge("a", "b", "E12345678901")])["ok"] is True
    assert G.components([edge("a", "b", "E123456789012")])["error"] == "bad_ref"


def test_huge_int_amount_is_refused_not_raised():
    edge = {"from": "a", "to": "b", "ref": "E1", "amount": 10**5000, "unit": "x"}
    assert G.flow_balance([edge])["error"] == "bad_amount"


@pytest.mark.parametrize("edge", [{1: 0, "zz": 0}, {None: 1, "b": 2}, {(1,): 2, "from": "a"}])
def test_mixed_type_field_names_are_refused_not_raised(edge):
    for result in (G.components([edge]), G.paths([edge], "a", "b"), G.cycles([edge]), G.flow_balance([edge])):
        assert result["ok"] is False and result["error"] == "unknown_field"
