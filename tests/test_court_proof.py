"""AI court: the three proof rules are enforced in code. Real database; every test tries to get a bad claim or verdict through."""
import inspect
import os
import threading
import uuid

import pytest

from core import document_store, tenant
from core.court import closure
from core.court import ledger as L
from core.court import proof as P
from core.court import prooflog as G

PFX = "pytest-courtproof-"


def _sql(sql, args=(), fetch=False):
    conn = document_store._connect()
    try:
        cur = conn.cursor()
        cur.execute(sql, args)
        rows = cur.fetchall() if fetch else None
        conn.commit()
        return rows
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def clean():
    _sql("DELETE FROM court_cases WHERE title LIKE %s", (PFX + "%",))
    yield
    _sql("DELETE FROM court_cases WHERE title LIKE %s", (PFX + "%",))


@pytest.fixture(autouse=True)
def no_endless_lock_wait(monkeypatch):
    """A second connection that waits for a row this process has locked gets a database error after 5 seconds instead of hanging the run."""
    monkeypatch.setenv("PGOPTIONS", (os.environ.get("PGOPTIONS", "") + " -c lock_timeout=5000").strip())


def new_case():
    cid = L.create_case(PFX + str(uuid.uuid4())[:8], "What were the sales?")["case"]["id"]
    assert L.add_evidence(cid, "Sales were 1,200 units at 3.50 each in 2020. The manager said: \u201cwe doubled in March\u201d.")["ref"] == "E1"
    assert L.add_evidence(cid, "A second report lists 40 stores and a 15% rise.")["ref"] == "E2"
    return cid


def codes(r):
    return sorted(v["code"] for v in r["violations"])


def n_claims(cid):
    return len(L.list_claims(cid)["claims"])


# ---------------------------------------------------------------- rule 2: no calculation without verification

def test_a_verified_calculation_lets_a_new_figure_in():
    cid = new_case()
    r = P.admit_claim(cid, "Revenue in 2020 was 4,200.", ["E1"], calculations=[{"expression": "1200 * 3.5", "claimed": "4200"}], agent="adv1", role="advocate")
    assert r["ok"] and r["ref"] == "C1" and r["status"] == "supported" and r["evidence"] == ["E1"]
    assert {"kind": "calculation", "expression": "1200 * 3.5", "claimed": "4200", "result": "4200"} in r["checks"]
    assert {"kind": "numbers", "checked": 2} in r["checks"] or any(c["kind"] == "numbers" for c in r["checks"])
    assert L.list_claims(cid)["claims"][0]["agent"] == "adv1"


def test_a_figure_that_nothing_supports_blocks_the_claim():
    cid = new_case()
    r = P.admit_claim(cid, "Revenue in 2020 was 4,200.", ["E1"])
    assert r["ok"] is False and r["error"] == "blocked" and codes(r) == ["unverified_number"] and r["violations"][0]["text"] == "4,200"
    assert r["violations"][0]["position"] == len("Revenue in 2020 was ")
    assert n_claims(cid) == 0


def test_a_calculation_that_does_not_add_up_blocks_the_claim_and_the_wrong_result_is_not_trusted():
    cid = new_case()
    r = P.admit_claim(cid, "Revenue in 2020 was 4,300.", ["E1"], calculations=[{"expression": "1200 * 3.5", "claimed": "4300"}])
    assert codes(r) == ["calculation_wrong", "unverified_number"]
    wrong = [v for v in r["violations"] if v["code"] == "calculation_wrong"][0]
    assert wrong["computed"] == "4200" and wrong["claimed"] == "4300" and n_claims(cid) == 0


@pytest.mark.parametrize("calc,detail", [({"expression": "1200 *", "claimed": "4200"}, "syntax_not_allowed"), ({"expression": "__imp" + "ort__('os')", "claimed": "1"}, "syntax_not_allowed"),
                                          ({"expression": "1/0", "claimed": "1"}, "division_by_zero"), ({"expression": "1200 * 3.5", "claimed": "abc"}, "syntax_not_allowed"),
                                          ({"expression": 5, "claimed": "5"}, "empty"), ({"claimed": "5"}, "empty"), ({"expression": "5"}, "empty")])
def test_an_impossible_calculation_blocks_the_claim(calc, detail):
    cid = new_case()
    r = P.admit_claim(cid, "It was 4,200.", ["E1"], calculations=[calc])
    assert "calculation_invalid" in codes(r) and n_claims(cid) == 0


def test_only_the_claimed_result_of_a_verified_calculation_is_trusted_not_other_numbers():
    cid = new_case()
    r = P.admit_claim(cid, "Revenue was 4,200 and profit was 900.", ["E1"], calculations=[{"expression": "1200 * 3.5", "claimed": "4200"}])
    assert codes(r) == ["unverified_number"] and r["violations"][0]["text"] == "900"
    assert P.admit_claim(cid, "Revenue was 4,200 and profit was 900.", ["E1"], calculations=[{"expression": "1200 * 3.5", "claimed": "4200"}, {"expression": "4200 - 3300", "claimed": "900"}])["ok"]


def test_figures_must_come_from_the_evidence_the_claim_cites_not_from_the_rest_of_the_case():
    cid = new_case()
    r = P.admit_claim(cid, "There are 40 stores.", ["E1"])                       # 40 is in E2, which this claim does not cite
    assert codes(r) == ["unverified_number"]
    assert P.admit_claim(cid, "There are 40 stores.", ["E2"])["ok"] and P.admit_claim(cid, "There are 40 stores.", ["E1", "E2"])["ok"]


def test_a_claim_with_a_figure_and_no_evidence_is_blocked_but_one_without_figures_is_stored_as_unsupported():
    cid = new_case()
    assert codes(P.admit_claim(cid, "It sold 5,000 units.")) == ["unverified_number"]
    r = P.admit_claim(cid, "It sold well.")
    assert r["ok"] and r["status"] == "unsupported" and r["evidence"] == []
    assert P.admit_claim(cid, "It sold 5,000 units.", calculations=[{"expression": "2500 * 2", "claimed": "5000"}])["status"] == "unsupported"      # figure verified, still no evidence


def test_the_sign_and_the_separators_do_not_hide_a_figure():
    cid = new_case()
    assert P.admit_claim(cid, "Down 1200 units.", ["E1"])["ok"] and P.admit_claim(cid, "1200 units.", ["E1"])["ok"]
    assert codes(P.admit_claim(cid, "1,201 units.", ["E1"])) == ["unverified_number"]
    assert codes(P.admit_claim(cid, "Between [ 5,000 and 6,000 ] units.", ["E1"])) == ["unverified_number", "unverified_number"]


# ---------------------------------------------------------------- the gate's own rounding of a result that does not end (#2511)

THIRD = {"expression": "100/3", "claimed": "100/3"}
SHOWN = "33.333333333333 (rounded)"
EXTRA = {"rounded": True, "exact": "100/3", "worked_out": True}


def test_the_check_holds_the_exact_value_and_the_figure_and_closure_counts_it():
    cid = new_case()
    r = P.admit_claim(cid, "The result is %s." % SHOWN, ["E1"], [THIRD], [{"ref": "E1", "quote": "we doubled in March"}])
    assert r["ok"], r
    calculation = {"expression": "100/3", "claimed": "100/3", "result": "33.333333333333"}
    assert dict(calculation, kind="calculation") in r["checks"] and {"kind": "numbers", "checked": 1} in r["checks"]
    assert G.log_gate_result(cid, "gate", r["ref"], r)["ok"]
    records = G.read(cid)["records"]
    detail = {x["payload"]["checker"]: x["payload"]["detail"] for x in records}
    assert detail["calculation"] == calculation and detail["numbers"] == {"checked": 1}
    done = closure.evaluate(L.case_file(cid), records, G.verify(cid), L.verify_integrity(cid), [{"id": "sums-01", "claims": ["C1"], "replication": None}])
    package = done["packages"]["sums-01"]
    assert package["closed"] and package["conditions"]["figures"] is True and package["coverage"]["figures"] == 1, package


def test_a_nonzero_result_is_never_reported_as_zero():
    cid = new_case()
    wrong = P.admit_claim(cid, "It is small.", ["E1"], [{"expression": "1/10**15", "claimed": "0"}])
    assert codes(wrong) == ["calculation_wrong"] and wrong["violations"][0]["computed"] == "0.000000000000001"
    tiny = P.admit_claim(cid, "It is small.", ["E1"], [{"expression": "1/10**40", "claimed": "1/10**40"}])
    assert "0" not in [x.get(k) for x in tiny.get("checks", []) + tiny.get("violations", []) for k in ("result", "computed")], tiny


@pytest.mark.parametrize("mark", ["", " (rounded)"])
@pytest.mark.parametrize("claimed", ["33.33", "33.333333333333"])
def test_a_rounded_claimed_result_is_wrong_with_or_without_the_mark(claimed, mark):
    cid = new_case()
    r = P.admit_claim(cid, "The result is %s%s." % (claimed, mark), ["E1"], [{"expression": "100/3", "claimed": claimed}])
    assert r["ok"] is False and "calculation_wrong" in codes(r) and n_claims(cid) == 0


@pytest.mark.parametrize("figure", ["33.33 (rounded)", "33.333333333334 (rounded)", "33.333333333333", "133.333333333333 (rounded)", "33.3333333333333 (rounded)",
                                    "33.333333333333(rounded)", "33.333333333333 (about)", "33.333333333333 units (rounded)"])
def test_only_the_gates_own_rounding_with_the_mark_passes(figure):
    cid = new_case()
    r = P.admit_claim(cid, "The result is %s." % figure, ["E1"], [THIRD])
    assert codes(r) == ["unverified_number"] and n_claims(cid) == 0


@pytest.mark.parametrize("figure, calculations, wanted", [
    (SHOWN, [], ["unverified_number"]),
    (SHOWN, [{"expression": "100/3", "claimed": "33"}], ["calculation_wrong", "unverified_number"]),
    (SHOWN, [{"expression": "100/3"}], ["calculation_invalid", "unverified_number"]),
    (SHOWN, [{"expression": "12/7", "claimed": "12/7"}], ["unverified_number"]),
    ("1.714285714286 (rounded)", [THIRD, {"expression": "12/7", "claimed": "1.71"}], ["calculation_wrong", "unverified_number"])])
def test_a_marked_figure_needs_its_own_calculation_that_checked_out(figure, calculations, wanted):
    cid = new_case()
    r = P.admit_claim(cid, "The result is %s." % figure, ["E1"], calculations)
    assert codes(r) == wanted and n_claims(cid) == 0


@pytest.mark.parametrize("text, bad", [("The result is %s and the profit was 900." % SHOWN, "900"), ("Of 900 units the result is %s." % SHOWN, "900"),
                                       ("The result is %s, so 33.333333333333." % SHOWN, "33.333333333333"), ("The result is %s, or 900 (rounded)." % SHOWN, "900")])
def test_one_rounded_figure_does_not_let_another_figure_in(text, bad):
    cid = new_case()
    r = P.admit_claim(cid, text, ["E1"], [THIRD])
    assert [(v["code"], v["text"], v["position"]) for v in r["violations"]] == [("unverified_number", bad, text.rindex(bad))] and n_claims(cid) == 0


@pytest.mark.parametrize("claimed, figure, wanted", [("100/3", SHOWN, None), ("100/3", "33.33 (rounded)", ["unverified_number"]), ("100/3", "33.333333333333", ["unverified_number"]),
                                                     ("33.33", "33.33 (rounded)", ["calculation_wrong", "unverified_number"])])
def test_extra_keys_in_a_calculation_change_nothing(claimed, figure, wanted):
    cid = new_case()
    plain, extra = (P.admit_claim(cid, "The result is %s." % figure, ["E1"], [dict(more, expression="100/3", claimed=claimed)]) for more in ({}, EXTRA))
    assert plain.get("checks") == extra.get("checks") and plain.get("violations") == extra.get("violations")
    assert plain["ok"] is extra["ok"] is (wanted is None) and (wanted is None or codes(extra) == wanted)


NEGATIVE = {"expression": "0-100/3", "claimed": "0-100/3"}
SEVENTHS = {"expression": "5000/7", "claimed": "5000/7"}                 # 714.285714285714..., which can look like the end of 1,714.285714285714


def admit_figure(text, calculation):
    """The gate's answer when the small figures around the rounded one are in the evidence, so that only the rounded one can be refused."""
    cid = new_case()
    assert L.add_evidence(cid, "Of 10 trucks 3 stayed, 5 left and 1 failed.")["ref"] == "E3"
    return P.admit_claim(cid, text, ["E3"], [calculation])


@pytest.mark.parametrize("before, calculation", [
    ("-", THIRD), ("\u2212", THIRD), ("\u2013", THIRD), ("-$", THIRD), ("", NEGATIVE), ("\u2212", NEGATIVE), ("\u2013", NEGATIVE), ("--", NEGATIVE), ("+", THIRD), ("<", THIRD), (">", THIRD)])
def test_a_rounded_figure_with_another_sign_is_refused(before, calculation):
    assert codes(admit_figure("The result is %s%s." % (before, SHOWN), calculation)) == ["unverified_number"]


@pytest.mark.parametrize("before", ["1,", "1 ", "1\u00a0", "1'", "1\u200b", "1\u200b ", "1 $", "."])
def test_the_end_of_a_longer_figure_is_not_a_rounded_result(before):
    assert codes(admit_figure("The result is %s714.285714285714 (rounded)." % before, SEVENTHS)) == ["unverified_number"]


@pytest.mark.parametrize("before", ["1\ufe0f ", "1\u034f ", "1\u3164 ", "1\u0301 ", "1\ufe0f\u00a0", "1 \ufe0f ", "1\u00a0 ", "\u4e94\ufe0f ", "1\u20dd ", "1\u0903 "])
def test_an_invisible_character_does_not_hide_the_start_of_a_longer_figure(before):
    assert codes(admit_figure("The result is %s714.285714285714 (rounded)." % before, SEVENTHS)) == ["unverified_number"]


@pytest.mark.parametrize("blank", ["\u115f", "\u1160", "\u3164", "\uffa0", "\u2800", "\ufffc", "\U0001d159", "\U00013441", "\U00013442", "\ufe0f", "\x01"])
def test_a_blank_character_does_not_split_a_longer_figure(blank):
    for before in ("1%s ", "1 %s", "1%s"):
        r = admit_figure("The result is %s714.285714285714 (rounded)." % (before % blank), SEVENTHS)
        assert r["ok"] is False and codes(r) == ["unverified_number"], before


@pytest.mark.parametrize("space", ["\x1c", "\x1d", "\x1e", "\x1f", "\x85", "\u2009", "\u200a", "\u202f", "\u2028", "\x0b"])
def test_white_space_that_hardly_shows_does_not_separate_a_figure_from_what_stands_before_it(space):
    thousand = {"expression": "1000/3", "claimed": "1000/3"}
    for before, figure, calculation in (("1,%s", "333.333333333333", thousand), ("1.%s", "33.333333333333", THIRD), ("1'%s", "33.333333333333", THIRD),
                                        ("1/%s", "33.333333333333", THIRD), ("-%s", "33.333333333333", THIRD), ("1%s", "714.285714285714", SEVENTHS)):
        r = admit_figure("The result is %s%s (rounded)." % (before % space, figure), calculation)
        assert r["ok"] is False and codes(r) == ["unverified_number"], before


@pytest.mark.parametrize("before", ["The result is\u202f", "The result is\u2009", "The result,\t", "The result.\r", "The result.\r\n", "The result,\u00a0", "The result,\u3000"])
def test_white_space_after_a_word_or_a_space_that_shows_is_accepted(before):
    assert admit_figure(before + SHOWN, THIRD)["ok"]


@pytest.mark.parametrize("text", ["0 (rounded)", "7 (rounded)", "7"])
def test_a_calculation_without_a_figure_lets_no_figure_in(text):
    r = admit_figure("The result is %s." % text, {"expression": "1/10**40", "claimed": "1/10**40"})
    assert codes(r) == ["unverified_number"]


@pytest.mark.parametrize("before", ["At the caf\u00e9 ", "\u041f\u0440\u043e\u0434\u0430\u0436\u0438 \u0432\u044b\u0440\u043e\u0441\u043b\u0438. ", "\u9500\u552e\u589e\u957f\u3002 ", "The result \u2013 ",
                                    "\u0418\u0437 3 \u043c\u0430\u0433\u0430\u0437\u0438\u043d\u043e\u0432 ", "Of 3 shops ", "At the cafe\u0301 ", "\u092c\u093f\u0915\u094d\u0930\u0940 ", "\u0628\u064e\u064a\u0652\u0639\u064c ", "Sales rose.\n"])
def test_other_scripts_and_a_dash_before_a_rounded_figure_are_accepted(before):
    assert admit_figure(before + SHOWN, THIRD)["ok"]


@pytest.mark.parametrize("before, calculation", [("1/", THIRD), ("1e-", THIRD), ("10^", THIRD), ("3*", THIRD), ("\u4e94*", THIRD), ("10-", THIRD), ("10", NEGATIVE)])
def test_a_rounded_figure_inside_a_sum_is_refused(before, calculation):
    figure = SHOWN if calculation is THIRD else "-" + SHOWN
    assert codes(admit_figure("The result is %s%s." % (before, figure), calculation)) == ["unverified_number"]


@pytest.mark.parametrize("figure", [SHOWN + "e5", SHOWN + "x", SHOWN + "5", "33.333333333333 (Rounded)", "33.333333333333\u00a0(rounded)", "33.333333333333 (rounded\u00a0)"])
def test_the_mark_must_be_exact_and_end_there(figure):
    assert codes(admit_figure("The result is %s." % figure, THIRD)) == ["unverified_number"]


@pytest.mark.parametrize("text", ["The result is %s.", "%s is the result.", "The result (%s) is new.", "The result is **%s**.", "The result is _**%s**_.", "It cost $%s.",
                                  "It cost \u20ac%s.", "We found mean=%s.", "We found mean:%s.", "It is ~%s.", "It is \u2248%s.", "It is `%s`.", "|%s|", "Results:\n- %s\n", "He said \"%s\".", "He said '%s'.",
                                  "He said \u201c%s\u201d."])
def test_plain_writing_around_a_rounded_figure_is_accepted(text):
    r = admit_figure(text % SHOWN, THIRD)
    assert r["ok"] and {"kind": "numbers", "checked": 1} in r["checks"], r


@pytest.mark.parametrize("text", ["The result is -%s.", "-%s is the result.", "The result is **-%s**."])
def test_a_negative_rounded_figure_is_accepted_with_its_minus(text):
    assert admit_figure(text % SHOWN, NEGATIVE)["ok"]


HUGE = "(10**60)**6*10**30/3"                                             # its decimal form is too long to read back


@pytest.mark.parametrize("expression, claimed, text, result", [("10-10", "0", "The result is 0.", "0"), ("1/30", "1/30", "The result is 0.0333333333333 (rounded).", "0.0333333333333"),
                                                              (HUGE, HUGE, "It is large.", "1" + "0" * 390 + "/3")])
def test_the_check_shows_the_figure_or_the_exact_value(expression, claimed, text, result):
    r = admit_figure(text, {"expression": expression, "claimed": claimed})
    assert r["ok"] and [c["result"] for c in r["checks"] if c["kind"] == "calculation"] == [result], r


# ---------------------------------------------------------------- quotes and citations

def test_a_quote_must_really_be_in_the_evidence_it_cites():
    cid = new_case()
    r = P.admit_claim(cid, "The manager reported growth.", ["E1"], quotes=[{"ref": "E1", "quote": "we doubled in March"}])
    assert r["ok"] and [c for c in r["checks"] if c["kind"] == "quote"][0]["ref"] == "E1"
    bad = P.admit_claim(cid, "The manager reported growth.", ["E1"], quotes=[{"ref": "E1", "quote": "we tripled in March"}])
    assert codes(bad) == ["quote_not_found"] and bad["violations"][0]["ref"] == "E1"
    near = P.admit_claim(cid, "The manager reported growth.", ["E1"], quotes=[{"ref": "E1", "quote": "We doubled in april"}])
    assert codes(near) == ["quote_not_found"]
    assert n_claims(cid) == 1


def test_typed_citation_locators_are_checked_against_admitted_bounds_and_stored():
    cid = L.create_case(PFX + str(uuid.uuid4())[:8], "Where is the statement?")["case"]["id"]
    bounds = {"kind": "pdf", "lines_per_page": [2]}
    assert L.add_evidence(cid, "A source with two lines.", locator_bounds=bounds)["ref"] == "E1"
    locator = {"kind": "pdf", "page": 1, "line": 2}
    admitted = P.admit_claim(cid, "The source contains a statement.", ["E1"], evidence_locators={"E1": locator})
    assert admitted["ok"] is True
    assert L.list_claims(cid)["claims"][0]["evidence_locators"] == {"E1": locator}
    assert P.admit_claim(cid, "This position is outside the page.", ["E1"], evidence_locators={
        "E1": {"kind": "pdf", "page": 1, "line": 3}
    }) == {"ok": False, "error": "locator_out_of_bounds", "ref": "E1"}
    assert P.admit_claim(cid, "This source has no image geometry.", ["E1"], evidence_locators={
        "E1": {"kind": "image", "x": 0, "y": 0, "w": 1, "h": 1}
    }) == {"ok": False, "error": "locator_bounds_unavailable", "ref": "E1"}
    assert n_claims(cid) == 1


def test_a_quote_of_an_item_the_claim_does_not_cite_is_refused():
    cid = new_case()
    r = P.admit_claim(cid, "Growth.", ["E1"], quotes=[{"ref": "E2", "quote": "a 15% rise"}])
    assert codes(r) == ["quote_ref_not_cited"]
    assert codes(P.admit_claim(cid, "Growth.", ["E1"], quotes=[{"quote": "x" * 10}])) == ["quote_ref_not_cited"]
    assert codes(P.admit_claim(cid, "Growth.", quotes=[{"ref": "E1", "quote": "we doubled in March"}])) == ["quote_ref_not_cited"]
    assert codes(P.admit_claim(cid, "Growth.", ["E1"], quotes=[{"ref": "E1", "quote": "short"}])) == ["quote_not_found"]          # too short to count as a quote


def test_an_invented_citation_is_refused_and_nothing_is_stored():
    cid = new_case()
    r = P.admit_claim(cid, "As the audit found.", ["E1", "E9"])
    assert r == {"ok": False, "error": "unknown_evidence", "unknown": ["E9"]} and n_claims(cid) == 0
    assert P.admit_claim(cid, "As the audit found.", ["e1"]) == {"ok": False, "error": "bad_refs"}
    other = new_case()
    L.add_evidence(other, "Only in the other case.")
    L.add_evidence(other, "Second only in the other case.")
    L.add_evidence(other, "Third only in the other case.")
    assert P.admit_claim(cid, "Borrowed.", ["E3"])["error"] == "unknown_evidence"


def test_an_unknown_citation_is_reported_before_any_other_check():
    cid = new_case()
    r = P.admit_claim(cid, "It made 9,999.", ["E1", "E9"], calculations=[{"expression": "2 + 2", "claimed": "5"}], quotes=[{"ref": "E9", "quote": "no such text here"}])
    assert r == {"ok": False, "error": "unknown_evidence", "unknown": ["E9"]}


def test_evidence_too_big_to_check_blocks_a_claim_that_has_figures():
    cid = L.create_case(PFX + "big", "q")["case"]["id"]
    for i in range(6):
        assert L.add_evidence(cid, "a" * 999_990 + "%010d" % i)["ok"]
    r = P.admit_claim(cid, "It made 5 units.", ["E%d" % i for i in range(1, 7)])
    assert r["ok"] is False and codes(r) == ["evidence_too_big_to_check"] and n_claims(cid) == 0
    assert P.admit_claim(cid, "It made 5 units.", ["E1"])["ok"] is False                     # E1 alone is small enough, but 5 is not in it
    assert P.admit_claim(cid, "It was a good year.", ["E1", "E2", "E3", "E4", "E5", "E6"])["ok"] is True      # no figures: nothing to compare, nothing too big


def test_all_violations_are_reported_together():
    cid = new_case()
    r = P.admit_claim(cid, "It made 9,999.", ["E1"], calculations=[{"expression": "2 + 2", "claimed": "5"}], quotes=[{"ref": "E1", "quote": "nothing like this text"}])
    assert codes(r) == ["calculation_wrong", "quote_not_found", "unverified_number"] and n_claims(cid) == 0


# ---------------------------------------------------------------- rule 1: no assumption as proof (claims)

def test_an_assumption_is_stored_as_an_assumption_without_the_checks():
    cid = new_case()
    r = P.admit_claim(cid, "Assume 99,999 units sold.", ["E1"], assumption=True)
    assert r["ok"] and r["status"] == "assumption" and r["checks"] == [{"kind": "skipped", "reason": "assumption"}]
    for odd in ("yes", 1, 0, None):
        assert P.admit_claim(cid, "Assume it.", assumption=odd) == {"ok": False, "error": "bad_assumption"}      # only a real True or False is accepted
    assert n_claims(cid) == 1


# ---------------------------------------------------------------- bad shapes

@pytest.mark.parametrize("kw,code", [
    (dict(calculations="x"), "bad_calculations"), (dict(calculations=[1]), "bad_calculations"), (dict(calculations=[{}] * 21), "bad_calculations"),
    (dict(quotes="x"), "bad_quotes"), (dict(quotes=[None]), "bad_quotes"), (dict(quotes=[{}] * 21), "bad_quotes"),
])
def test_bad_shapes_are_refused(kw, code):
    cid = new_case()
    assert P.admit_claim(cid, "Fine.", ["E1"], **kw) == {"ok": False, "error": code}
    assert P.admit_claim(cid, "Fine.", ["E1"], calculations=None, quotes=None)["ok"]


def test_ledger_errors_pass_through():
    cid = new_case()
    assert P.admit_claim("nope", "x") == {"ok": False, "error": "bad_id"}
    assert P.admit_claim(str(uuid.uuid4()), "x") == {"ok": False, "error": "not_found"}
    assert P.admit_claim(cid, "") == {"ok": False, "error": "bad_claim"} and P.admit_claim(cid, None)["error"] == "bad_claim"
    assert P.admit_claim(cid, "x", "E1") == {"ok": False, "error": "bad_refs"}
    L.close_case(cid)
    assert P.admit_claim(cid, "late", ["E1"]) == {"ok": False, "error": "case_not_open", "status": "closed"}


# ---------------------------------------------------------------- rule 3: no conclusion without evidence

def v(judge, verdict):
    return {"judge": judge, "verdict": verdict}


def case_with_claims():
    cid = new_case()
    assert P.admit_claim(cid, "Sales were 1,200 units.", ["E1"])["ref"] == "C1"
    assert P.admit_claim(cid, "There are 40 stores.", ["E2"])["ref"] == "C2"
    assert P.admit_claim(cid, "It sold well.")["ref"] == "C3"                                    # unsupported
    assert P.admit_claim(cid, "Assume the data is complete.", ["E1"], assumption=True)["ref"] == "C4"
    return cid


def test_a_verdict_without_a_bench_is_refused():
    cid = case_with_claims()
    r = P.admit_verdict(cid, "proven", basis=["C1"])
    assert codes(r) == ["votes_required"] and L.get_case(cid)["case"]["status"] == "open"


def test_a_bench_that_has_not_decided_or_decided_otherwise_is_refused():
    cid = case_with_claims()
    r = P.admit_verdict(cid, "proven", votes=[v("a", "proven")], bench_size=3, basis=["C1"])
    assert codes(r) == ["bench_not_decided"]
    r = P.admit_verdict(cid, "proven", votes=[v("a", "likely"), v("b", "likely"), v("c", "proven")], bench_size=3, basis=["C1"])
    assert codes(r) == ["verdict_contradicts_votes"] and r["violations"][0] == {"code": "verdict_contradicts_votes", "bench": "likely", "verdict": "proven"}
    r = P.admit_verdict(cid, "proven", votes=[v("a", "proven"), v("b", "proven")], bench_size=2, basis=["C1"])
    assert "bench_too_small" in codes(r)
    for bad in (None, 0, -1, 2.5, True, "3"):
        assert "bad_bench_size" in codes(P.admit_verdict(cid, "proven", votes=[v("a", "proven")], bench_size=bad, basis=["C1"]))
    assert L.get_case(cid)["case"]["status"] == "open"


def test_a_strong_verdict_needs_a_basis_made_of_supported_claims_only():
    cid = case_with_claims()
    votes = [v("a", "proven"), v("b", "proven"), v("c", "proven")]
    assert codes(P.admit_verdict(cid, "proven", votes=votes, bench_size=3)) == ["basis_required"]
    assert codes(P.admit_verdict(cid, "proven", votes=votes, bench_size=3, basis=[])) == ["basis_required"]
    assert codes(P.admit_verdict(cid, "proven", votes=votes, bench_size=3, basis="C1")) == ["basis_required"]
    r = P.admit_verdict(cid, "proven", votes=votes, bench_size=3, basis=["C1", "C3", "C4", "C9", 7])
    assert codes(r) == ["assumption_as_proof", "claim_without_evidence", "unknown_claim", "unknown_claim"]
    assert L.get_case(cid)["case"]["status"] == "open"


def test_a_verdict_that_passes_records_the_evidence_of_its_basis_and_the_dissent():
    cid = case_with_claims()
    r = P.admit_verdict(cid, "likely", summary="Most likely.", votes=[v("a", "likely"), v("b", "proven"), v("c", "likely")], bench_size=3, basis=["C2", "C1", "C1"])
    assert r == {"ok": True, "verdict": "likely", "evidence": ["E1", "E2"], "dissent": ["b"], "basis": ["C1", "C2"], "log": {"seq": 1, "digest": G.verify(cid)["head"]}}
    f = L.case_file(cid)
    assert f["verdict"]["verdict"] == "likely" and f["verdict"]["dissent"] == ["b"] and f["verdict"]["evidence"] == ["E1", "E2"] and f["case"]["status"] == "decided"
    assert f["verdict"]["votes"] == [v("a", "likely"), v("b", "proven"), v("c", "likely")]


def test_the_evidence_recorded_is_what_the_basis_cites_not_what_the_caller_says():
    cid = case_with_claims()
    r = P.admit_verdict(cid, "proven", votes=[v("a", "proven"), v("b", "proven"), v("c", "proven")], bench_size=3, basis=["C1"])
    assert r["evidence"] == ["E1"] and L.case_file(cid)["verdict"]["evidence"] == ["E1"]


def test_the_recorded_evidence_has_no_repeats_and_is_in_numeric_order():
    cid = case_with_claims()
    assert P.admit_claim(cid, "There are 40 stores.", ["E2"])["ref"] == "C5"
    assert P.admit_claim(cid, "Sales were 1,200 units.", ["E1"])["ref"] == "C6"
    assert P.admit_claim(cid, "Again sales were 1,200 units.", ["E1"])["ref"] == "C7"
    r = P.admit_verdict(cid, "proven", votes=[v("a", "proven"), v("b", "proven"), v("c", "proven")], bench_size=3, basis=["C5", "C6", "C7"])
    assert r["evidence"] == ["E1", "E2"] and r["basis"] == ["C5", "C6", "C7"] and L.case_file(cid)["verdict"]["evidence"] == ["E1", "E2"]


def test_a_five_judge_bench_stops_at_three_and_a_split_bench_cannot_prove():
    cid = case_with_claims()
    ok = P.admit_verdict(cid, "proven", votes=[v("a", "proven"), v("b", "proven"), v("c", "proven")], bench_size=5, basis=["C1"])
    assert ok["ok"] and ok["dissent"] == []
    other = case_with_claims()
    split = P.admit_verdict(other, "proven", votes=[v("a", "proven"), v("b", "likely"), v("c", "not proven")], bench_size=3, basis=["C1"])
    assert codes(split) == ["verdict_contradicts_votes"] and split["violations"][0]["bench"] == "cannot decide"
    assert P.admit_verdict(other, "cannot decide", votes=[v("a", "proven"), v("b", "likely"), v("c", "not proven")], bench_size=3)["ok"]


def test_the_honest_verdicts_need_no_bench_or_basis_but_votes_if_given_must_agree():
    for verdict in ("not proven", "cannot decide"):
        cid = case_with_claims()
        r = P.admit_verdict(cid, verdict, summary="Nothing to go on.")
        assert r == {"ok": True, "verdict": verdict, "evidence": [], "dissent": [], "basis": [], "log": {"seq": 1, "digest": G.verify(cid)["head"]}}
    cid = case_with_claims()
    assert codes(P.admit_verdict(cid, "not proven", votes=[v("a", "proven"), v("b", "proven"), v("c", "proven")], bench_size=3)) == ["verdict_contradicts_votes"]
    assert codes(P.admit_verdict(cid, "cannot decide", votes=[v("a", "proven")], bench_size=3)) == ["bench_not_decided"]
    assert codes(P.admit_verdict(cid, "cannot decide", votes=[], bench_size=None)) == ["bad_bench_size"]


def test_evidence_changed_in_the_database_stops_every_verdict_but_cannot_decide():
    cid = case_with_claims()
    _sql("UPDATE court_evidence SET content = 'quietly rewritten' WHERE case_id = %s AND ref = 'E2'", (cid,))
    votes = [v("a", "proven"), v("b", "proven"), v("c", "proven")]
    r = P.admit_verdict(cid, "proven", votes=votes, bench_size=3, basis=["C1"])
    assert codes(r) == ["evidence_changed"] and r["violations"][0]["changed"] == ["E2"]
    assert codes(P.admit_verdict(cid, "not proven")) == ["evidence_changed"]
    assert P.admit_verdict(cid, "cannot decide", summary="The record was altered.")["ok"]


def _not_counted(r):
    return [x for x in r.get("violations", []) if x.get("code") == "votes_not_counted"]


def test_ac8_a_second_vote_from_the_same_judge_is_refused_and_nothing_is_stored():
    cid = case_with_claims()
    r = P.admit_verdict(cid, "proven", votes=[v("a", "proven"), v("b", "proven"), v("c", "proven"), v("a", "proven")], bench_size=3, basis=["C1"])
    assert r["ok"] is False and r["error"] == "blocked" and codes(r) == ["votes_not_counted"]
    assert _not_counted(r) == [{"code": "votes_not_counted", "count": 1}]
    assert L.get_case(cid)["case"]["status"] == "open" and L.case_file(cid)["verdict"] is None


def test_ac8_a_vote_beyond_the_bench_is_refused():
    cid = case_with_claims()
    r = P.admit_verdict(cid, "proven", votes=[v("a", "proven"), v("b", "proven"), v("c", "proven"), v("d", "not proven")], bench_size=3, basis=["C1"])
    assert codes(r) == ["votes_not_counted"] and _not_counted(r) == [{"code": "votes_not_counted", "count": 1}]
    assert L.get_case(cid)["case"]["status"] == "open"


def test_ac8_malformed_votes_are_refused():
    cid = case_with_claims()
    clean = [v("a", "proven"), v("b", "proven"), v("c", "proven")]
    r = P.admit_verdict(cid, "proven", votes=["x", clean[0], {"verdict": "proven"}, clean[1], clean[2]], bench_size=3, basis=["C1"])
    assert codes(r) == ["votes_not_counted"] and _not_counted(r) == [{"code": "votes_not_counted", "count": 2}]
    r = P.admit_verdict(cid, "proven", votes=[{"judge": "", "verdict": "proven"}, {"judge": 7, "verdict": "proven"}] + clean, bench_size=3, basis=["C1"])
    assert codes(r) == ["votes_not_counted"] and _not_counted(r) == [{"code": "votes_not_counted", "count": 2}]
    assert L.get_case(cid)["case"]["status"] == "open"
    assert P.admit_verdict(cid, "proven", votes=clean, bench_size=3, basis=["C1"])["ok"]       # a clean list goes through as before
    assert L.case_file(cid)["verdict"]["votes"] == clean


def test_a_decided_case_takes_no_second_verdict():
    cid = case_with_claims()
    assert P.admit_verdict(cid, "cannot decide")["ok"]
    assert P.admit_verdict(cid, "not proven") == {"ok": False, "error": "case_not_open", "status": "decided"}


def test_bad_verdicts_and_ids():
    cid = case_with_claims()
    assert P.admit_verdict(cid, "guilty") == {"ok": False, "error": "bad_verdict"} and P.admit_verdict(cid, None)["error"] == "bad_verdict"
    assert P.admit_verdict("nope", "cannot decide") == {"ok": False, "error": "bad_id"}
    assert P.admit_verdict(str(uuid.uuid4()), "cannot decide") == {"ok": False, "error": "not_found"}


# ---------------------------------------------------------------- #1882: the gate writes the verdict record, in the transaction of the verdict row

BENCH = [v("a", "proven"), v("b", "proven"), v("c", "proven")]


def verdict_records(cid):
    return [r for r in G.read(cid, limit=1000)["records"] if r["kind"] == "verdict"]


def assert_undecided(cid, log):
    """The case is open, has no verdict row, and its log is what it was (`log` is an earlier answer of verify)."""
    f = L.case_file(cid)
    assert f["case"]["status"] == "open" and f["verdict"] is None
    assert _sql("SELECT count(*) FROM court_verdicts WHERE case_id = %s", (cid,), fetch=True) == [(0,)]
    assert G.verify(cid) == log


def test_gate_log_ac1_an_admitted_verdict_writes_one_record_with_the_verdict_and_its_basis_only():
    cid = case_with_claims()
    votes = [v("a", "likely"), v("b", "proven"), v("c", "likely")]
    assert P.admit_verdict(cid, "likely", summary="Most likely.", votes=votes, bench_size=3, basis=["C2", "C1", "C1"])["ok"]
    recs = G.read(cid)["records"]
    assert [(r["kind"], r["agent"], r["tokens"], r["payload"]) for r in recs] == [("verdict", "", 0, {"verdict": "likely", "basis": ["C1", "C2"]})]
    check = G.verify(cid)
    assert check["ok"] is True and check["length"] == 1


def test_gate_log_ac2_ac4_the_answer_names_the_record_which_continues_the_chain():
    cid = case_with_claims()
    for _ in range(6):
        assert L.add_claim(cid, "More of the same.", ["E1"])["ok"]                              # up to C10, which sorts after C2
    assert G.append(cid, "note", "clerk", {"n": 1})["ok"]
    assert G.log_gate_result(cid, "adv1", "C1", {"ok": True, "checks": [{"kind": "quote"}, {"kind": "numbers"}]})["seqs"] == [2, 3]
    before = G.verify(cid)
    r = P.admit_verdict(cid, "proven", votes=BENCH, bench_size=3, basis=["C10", "C2", "C1"])
    assert set(r) == {"ok", "verdict", "evidence", "dissent", "basis", "log"}
    rec = G.read(cid, after=3)["records"][0]
    assert rec["kind"] == "verdict" and rec["seq"] == 4 and rec["prev"] == before["head"]
    assert r["log"] == {"seq": 4, "digest": rec["digest"]} and G.verify(cid) == {"ok": True, "length": 4, "head": rec["digest"]}
    assert r["basis"] == rec["payload"]["basis"] == ["C1", "C2", "C10"]


@pytest.mark.parametrize("word", ["not proven", "cannot decide"])
def test_gate_log_ac3_an_honest_verdict_is_logged_with_an_empty_basis(word):
    cid = case_with_claims()
    assert P.admit_verdict(cid, word, basis=["C1"])["ok"]
    assert [r["payload"] for r in G.read(cid)["records"]] == [{"verdict": word, "basis": []}]


def test_gate_log_ac5_a_blocked_verdict_writes_no_record():
    cid = case_with_claims()
    empty = G.verify(cid)
    likely = [v("a", "likely"), v("b", "likely"), v("c", "likely")]
    for kw, code in ((dict(basis=["C1"]), "votes_required"), (dict(votes=likely, bench_size=3, basis=["C1"]), "verdict_contradicts_votes"),
                     (dict(votes=BENCH, bench_size=3), "basis_required"), (dict(votes=BENCH, bench_size=3, basis=["C1", "C4"]), "assumption_as_proof")):
        assert codes(P.admit_verdict(cid, "proven", **kw)) == [code]
        assert_undecided(cid, empty)
    _sql("UPDATE court_evidence SET content = 'quietly rewritten' WHERE case_id = %s AND ref = 'E2'", (cid,))
    assert codes(P.admit_verdict(cid, "proven", votes=BENCH, bench_size=3, basis=["C1"])) == ["evidence_changed"]
    assert_undecided(cid, empty)
    assert P.admit_verdict(cid, "cannot decide")["log"]["seq"] == 1                              # the first record is the admitted verdict


def test_gate_log_ac6_a_refused_verdict_writes_no_record():
    cid = case_with_claims()
    empty = G.verify(cid)
    for bad_id, error in (("nope", "bad_id"), (str(uuid.uuid4()), "not_found")):
        assert P.admit_verdict(bad_id, "cannot decide") == {"ok": False, "error": error}
    assert P.admit_verdict(cid, "guilty") == {"ok": False, "error": "bad_verdict"}
    assert P.admit_verdict(cid, "cannot decide", summary="s" * 5001) == {"ok": False, "error": "bad_summary"}
    assert_undecided(cid, empty)
    assert P.admit_verdict(cid, "cannot decide")["ok"]
    assert P.admit_verdict(cid, "not proven") == {"ok": False, "error": "case_not_open", "status": "decided"}
    assert [r["payload"]["verdict"] for r in G.read(cid)["records"]] == ["cannot decide"]


@pytest.mark.parametrize("failure,error", [("statement", "database"), ("refusal", "not_found")], ids=["ac7-postgresql-error", "ac8-refusal"])
def test_gate_log_ac7_ac8_a_log_write_that_fails_takes_the_verdict_back(monkeypatch, failure, error):
    cid = case_with_claims()
    assert G.append(cid, "note", "clerk")["ok"]
    before, real, seen = G.verify(cid), G._write, []

    def failing(cur, *args):
        assert real(cur, *args)["ok"]                                                            # the log row and the verdict row are both in by now
        cur.execute("SELECT (SELECT count(*) FROM court_verdicts WHERE case_id = %s), (SELECT count(*) FROM court_log WHERE case_id = %s)", (cid, cid))
        seen.append(cur.fetchone())
        if failure == "statement":
            cur.execute("SELECT 1/0")
        return {"ok": False, "error": error}
    monkeypatch.setattr(G, "_write", failing)
    assert P.admit_verdict(cid, "proven", votes=BENCH, bench_size=3, basis=["C1"]) == {"ok": False, "error": error}
    assert seen == [(1, 2)]
    assert_undecided(cid, before)
    monkeypatch.setattr(G, "_write", real)
    r = P.admit_verdict(cid, "proven", votes=BENCH, bench_size=3, basis=["C1"])                  # nothing is left behind: the same call now succeeds
    assert r["ok"] and r["log"]["seq"] == 2 and G.verify(cid) == {"ok": True, "length": 2, "head": r["log"]["digest"]}


def test_gate_log_ac9_the_verdict_and_its_record_use_one_connection_and_one_transaction(monkeypatch):
    cid = case_with_claims()
    connect, record, opened, inside = L._connect, L.record_verdict, [], []

    def counted():
        if inside:
            opened.append(1)
            if len(opened) > 1:
                raise RuntimeError("a second connection while the case is locked")               # it would wait for the first one
        return connect()

    def watched(*args, **kw):
        inside.append(1)
        try:
            return record(*args, **kw)
        finally:
            inside.clear()
    monkeypatch.setattr(L, "_connect", counted)
    monkeypatch.setattr(L, "record_verdict", watched)
    assert P.admit_verdict(cid, "cannot decide")["ok"] and len(opened) == 1
    assert len(verdict_records(cid)) == 1
    ids = _sql("SELECT v.xmin::text, l.xmin::text, c.xmin::text FROM court_cases c JOIN court_verdicts v ON v.case_id = c.id "
               "JOIN court_log l ON l.case_id = c.id AND l.kind = 'verdict' WHERE c.id = %s", (cid,), fetch=True)
    assert len(ids) == 1 and len(set(ids[0])) == 1


def test_gate_log_ac10_of_two_gates_at_once_one_decides_and_the_numbers_have_no_gaps():
    cid = case_with_claims()
    start, answers, notes = threading.Barrier(5, timeout=30), [], []

    def gate():
        start.wait()
        answers.append(P.admit_verdict(cid, "cannot decide"))

    def writer():
        start.wait()
        notes.extend(G.append(cid, "note", "w", {"j": j})["ok"] for j in range(5))
    threads = [threading.Thread(target=f, daemon=True) for f in (gate, gate, writer, writer, writer)]
    [t.start() for t in threads]
    [t.join(timeout=60) for t in threads]
    assert not any(t.is_alive() for t in threads), "a writer hangs"
    assert notes == [True] * 15 and len(answers) == 2
    assert [a for a in answers if not a["ok"]] == [{"ok": False, "error": "case_not_open", "status": "decided"}]
    assert len(verdict_records(cid)) == 1 and [r["seq"] for r in G.read(cid)["records"]] == list(range(1, 17))
    assert G.verify(cid)["ok"] is True


def test_gate_log_ac11_the_record_belongs_to_the_tenant_of_the_case(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("tcp-a"):
        cid, still_open = new_case(), new_case()
        assert P.admit_verdict(cid, "cannot decide")["ok"]
    with tenant.use_tenant("tcp-b"):
        for other in (cid, still_open):
            assert P.admit_verdict(other, "cannot decide") == {"ok": False, "error": "not_found"}
            assert G.read(other) == {"ok": True, "records": []}
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    assert _sql("SELECT case_id::text, kind, tenant_id FROM court_log WHERE case_id::text IN (%s, %s)", (cid, still_open), fetch=True) == [(cid, "verdict", "tcp-a")]


def test_gate_log_ac12_the_report_takes_the_result_from_the_log():
    cid = case_with_claims()
    assert G.append(cid, "note", "clerk")["ok"]
    assert P.admit_verdict(cid, "proven", votes=BENCH, bench_size=3, basis=["C1"])["ok"]
    r = G.report(cid)
    assert (r["result"], r["result_source"], r["mismatch"], r["chain_ok"]) == ("proven", "log", False, True)
    assert "Source: log record 2, covered by the chain." in r["text"] and "The case file table says the same." in r["text"]


# ---------------------------------------------------------------- audit

def test_the_audit_counts_claims_and_finds_a_changed_record():
    cid = case_with_claims()
    a = P.audit_case(cid)
    assert a == {"ok": True, "problems": [], "claims": {"supported": 2, "unsupported": 1, "assumption": 1}}
    _sql("UPDATE court_evidence SET content = 'x' WHERE case_id = %s AND ref = 'E1'", (cid,))
    assert P.audit_case(cid)["problems"] == [{"code": "evidence_changed", "changed": ["E1"]}]
    assert P.audit_case("nope") == {"ok": False, "error": "bad_id"}


def test_the_audit_finds_a_strong_verdict_that_was_put_in_by_a_side_door():
    cid = new_case()                                                    # no supported claim at all
    assert L.record_verdict(cid, "proven", evidence_refs=["E1"])["error"] == "verdict_needs_evidence"      # the ledger itself refuses
    _sql("INSERT INTO court_verdicts (case_id, verdict, evidence_refs, tenant_id) VALUES (%s, 'proven', '[]', ragleap_tenant())", (cid,))
    _sql("UPDATE court_cases SET status = 'decided' WHERE id = %s", (cid,))
    problems = sorted(p["code"] for p in P.audit_case(cid)["problems"])
    assert problems == ["verdict_without_evidence", "verdict_without_supported_claim"]


# ---------------------------------------------------------------- tenants and the module

def test_another_tenant_cannot_use_the_gates_on_a_case(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("tcp-a"):
        cid = new_case()
    with tenant.use_tenant("tcp-b"):
        assert P.admit_claim(cid, "Intrusion.", ["E1"]) == {"ok": False, "error": "not_found"}
        assert P.admit_verdict(cid, "cannot decide") == {"ok": False, "error": "not_found"}
        assert P.audit_case(cid) == {"ok": False, "error": "not_found"}


def test_the_module_is_plain_code_and_goes_through_the_ledger():
    src = inspect.getsource(P)
    for token in ("INSERT", "UPDATE", "DELETE", "SELECT", "psycopg2", "socket", "requests", "subprocess", "open(", "ev" + "al(", "ex" + "ec(", "import re\n"):
        assert token not in src, token
    assert "ledger.add_claim" in src and "ledger.record_verdict" in src and "forensics.check_numbers" in src and "tokens.bench_state" in src
