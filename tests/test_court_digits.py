"""AI court: figures and ids written with unusual digits never raise, and no figure can be hidden in other digits.

str.isdigit() is true for superscripts, subscripts and circled digits, but int() and Fraction() raise on them, so text such as
"50 m" followed by a superscript two used to make numbers_in() and check_numbers() (and so admit_claim) raise. The same held for ids.
"""
import random
import uuid

import pytest

from core import document_store
from core.court import forensics as F
from core.court import ledger as L
from core.court import proof as P

SQ = "\u00b2"          # superscript two
PFX = "pytest-courtdigits-"


def vals(text):
    return [(float(v), text[s:e]) for v, s, e in F.numbers_in(text)]


def test_a_unit_or_exponent_written_with_a_superscript_is_not_a_figure_and_does_not_raise():
    assert vals("The room is 50 m" + SQ + " and costs 1200") == [(50.0, "50"), (1200.0, "1200")]
    assert vals("10" + SQ + " is 100") == [(10.0, "10"), (100.0, "100")]
    assert vals("x" + SQ + " and S12" + SQ) == []
    assert vals("5" + SQ + SQ) == [(5.0, "5")]


def test_digit_runs_stop_where_the_kind_of_digit_changes():
    assert vals("x \u00b25") == [(2.0, "\u00b2"), (5.0, "5")]
    assert vals("1,234" + SQ) == [(1234.0, "1,234")]
    assert vals("5." + SQ) == [(5.0, "5"), (2.0, SQ)]      # the point is not part of the figure; a standing superscript after it is its own figure
    assert vals("5.2" + SQ) == [(5.2, "5.2")]
    assert vals("5.25") == [(5.25, "5.25")] and vals("1,234.5") == [(1234.5, "1,234.5")]


def test_a_figure_cannot_be_hidden_in_other_digits():
    assert vals("\u0663\u0664 users") == [(34.0, "\u0663\u0664")]                    # Arabic-Indic
    assert vals("cost \uff15\uff10\uff10\uff10") == [(5000.0, "\uff15\uff10\uff10\uff10")]  # full-width
    assert vals("\u2075\u2070\u2070\u2070 users") == [(5000.0, "\u2075\u2070\u2070\u2070")]  # superscript, standing alone
    assert vals("see \u2460") == [(1.0, "\u2460")]                                       # circled one
    assert vals("loss -\u2075") == [(-5.0, "\u2075")]
    r = F.check_numbers("We saw \uff15\uff10\uff10\uff10 users", ["We saw 3 users"], [])
    assert r["ok"] is False and r["findings"][0]["code"] == "unsupported_number"
    assert F.check_numbers("We saw \uff15\uff10\uff10\uff10 users", ["We saw 5000 users"], [])["ok"] is True


def test_check_numbers_on_text_with_square_metres_passes_when_the_figures_are_in_the_evidence():
    r = F.check_numbers("It is 50 m" + SQ + ".", ["The flat is 50 m" + SQ + " in size."], [])
    assert r == {"ok": True, "checked": 1, "findings": []}


@pytest.mark.parametrize("text", ["1e+-5", "1e--5", "1e-+5", "1e" + SQ, "1e+", "1e", "1e-", "e5", "1e\u00b3", "1e5.5", "1e 5"])
def test_bad_exponents_are_none_not_an_error(text):
    assert F.parse_number(text) is None


def test_good_exponents_still_work_in_every_digit_script():
    assert F.parse_number("1e5") == 100000 and F.parse_number("1E+3") == 1000 and F.parse_number("5e-1") == F.parse_number("0.5")
    assert F.parse_number("1e\u0663") == 1000        # an Arabic-Indic exponent is a real exponent
    assert F.parse_number("1e31") is None and F.parse_number("1e-31") is None and F.parse_number("1e30") is not None


@pytest.mark.parametrize("ref", ["E" + SQ, "E1" + SQ, "E\u0663", "E\uff11", "E\u2460", "E0", "E01", "E", "e1", "C1", "E-1", "E 1", "E1" + "0" * 11, "\u00b2", "", None, 5])
def test_ledger_ids_are_ascii_and_never_raise(ref):
    assert L._ref_ok(ref, "E") is False


def test_ledger_ids_that_are_fine():
    assert all(L._ref_ok(r, "E") for r in ("E1", "E9", "E10", "E123456789012"[:12]))
    assert not L._ref_ok("E1234567890123", "E")


def test_random_text_never_raises_in_the_figure_checks():
    rng = random.Random(11)
    pool = list("0123456789") + list("\u00b2\u00b3\u00b9\u2070\u2075\u2080\u2467\u2460\u0663\u0664\u06f5\uff11\uff15\u0967") + list("+-.,/*()[]eE _xm\n\u00e9") + ["1e", "**", "E1"]
    for _ in range(4000):
        a = "".join(rng.choice(pool) for _ in range(rng.randint(0, 16)))
        b = "".join(rng.choice(pool) for _ in range(rng.randint(0, 16)))
        F.numbers_in(a)
        F.check_numbers(a, [b], [b])
        F.parse_number(a)
        F.calculate(a)
        F.check_equation(a, b)
        F.describe([a, b])
        F.convert(a, "m", "km")
        L._ref_ok(a, "E")


def _sql(sql, args=()):
    conn = document_store._connect()
    try:
        cur = conn.cursor()
        cur.execute(sql, args)
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def case():
    _sql("DELETE FROM court_cases WHERE title LIKE %s", (PFX + "%",))
    cid = L.create_case(PFX + str(uuid.uuid4())[:8], "How big is the flat?")["case"]["id"]
    assert L.add_evidence(cid, "The flat is 50 m" + SQ + " and costs 1200 a month.")["ref"] == "E1"
    yield cid
    _sql("DELETE FROM court_cases WHERE title LIKE %s", (PFX + "%",))


def test_a_claim_about_a_flat_in_square_metres_is_admitted(case):
    r = P.admit_claim(case, "The flat is 50 m" + SQ + " and costs 1200.", ["E1"])
    assert r["ok"] is True, r


def test_a_claim_with_a_bad_evidence_id_is_refused_not_raised(case):
    for ref in ("E" + SQ, "E\u0663", "E01"):
        r = P.admit_claim(case, "The flat is 50 m" + SQ + ".", [ref])
        assert r["ok"] is False and "error" in r, ref
    assert L.record_verdict(case, "likely", "x", evidence_refs=["E" + SQ])["ok"] is False


def test_the_forensics_page_says_which_digits_are_read():
    import pathlib
    page = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-forensics.md").read_text()
    assert "Digits of any script are read" in page and "stands alone is read as a figure" in page
