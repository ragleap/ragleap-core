"""Persona lenses (#2190): lens records as registry data. Every lens here is INVENTED: the fictional naturalist Ada Thornwood and her made up
books. No real person is named in these tests."""
import copy

import pytest

from core.court import lenses as L


def naturalist(**kw):
    base = {"id": "thornwood", "name": "Ada Thornwood, fictional naturalist",
            "sources": [{"citation": "Thornwood, A. Tides of the Fen. Marsh Press.", "date": "1861-03-01"},
                        {"citation": "Thornwood, A. Notes on Marsh Beetles. Reedbank and Sons.", "date": "1866-09-15"},
                        {"citation": "Thornwood, A. A Year Among the Reeds. Marsh Press.", "date": "1871-12-31"}],
            "cutoff": "1871-12-31",
            "habits": ["counts specimens before naming a cause", "compares two marshes side by side", "writes down what would prove the idea wrong"],
            "style": ["short field notes", "plain words, no Latin"]}
    base.update(kw)
    return base


def registry(*records):
    return {"version": 1, "lenses": list(records)}


# ---------------------------------------------------------------- one lens record

def test_a_good_record_comes_back_in_a_normal_form():
    out = L.validate_lens(naturalist(text="look at the fen the way the field notes do"))
    assert out["ok"] is True
    lens = out["lens"]
    assert lens["id"] == "thornwood" and lens["cutoff"] == "1871-12-31"
    assert [s["date"] for s in lens["sources"]] == ["1861-03-01", "1866-09-15", "1871-12-31"]
    assert lens["habits"][0] == "counts specimens before naming a cause" and lens["style"] == ["short field notes", "plain words, no Latin"]
    assert lens["text"] == "look at the fen the way the field notes do"
    assert "text" not in L.validate_lens(naturalist())["lens"]


def test_style_is_optional_and_empty_by_default():
    rec = naturalist()
    del rec["style"]
    assert L.validate_lens(rec)["lens"]["style"] == []
    assert L.validate_lens(naturalist(style=[]))["lens"]["style"] == []


def test_the_record_given_is_not_changed():
    rec = naturalist(sources=tuple(naturalist()["sources"]))
    before = copy.deepcopy(rec)
    L.validate_lens(rec)
    assert rec == before


@pytest.mark.parametrize("field", ["voice", "face", "quotes", "person", "living", "Name", "testimony"])
def test_a_field_that_is_not_in_the_table_is_refused(field):
    assert L.validate_lens(naturalist(**{field: "x"})) == {"ok": False, "error": "unknown_field", "field": field}


def test_a_key_that_is_not_text_is_refused_without_echoing_it():
    rec = naturalist()
    rec[7] = "x"
    assert L.validate_lens(rec) == {"ok": False, "error": "unknown_field", "field": "?"}


@pytest.mark.parametrize("field", L.REQUIRED)
def test_every_required_field_is_required(field):
    rec = naturalist()
    del rec[field]
    assert L.validate_lens(rec) == {"ok": False, "error": "missing_field", "field": field}


@pytest.mark.parametrize("value", ["", "Thornwood", "1abc", "a b", "a" * 41, "ad\u00e9", 7, None])
def test_a_bad_id_is_refused(value):
    assert L.validate_lens(naturalist(id=value)) == {"ok": False, "error": "bad_id"}


def test_the_id_may_have_forty_characters():
    assert L.validate_lens(naturalist(id="a" * 40))["ok"] is True


@pytest.mark.parametrize("value", ["", "   ", "x" * 81, "two\nlines", 5, None])
def test_a_bad_name_is_refused(value):
    assert L.validate_lens(naturalist(name=value)) == {"ok": False, "error": "bad_name", "lens": "thornwood"}


def test_a_name_may_have_eighty_characters_and_a_text_four_hundred():
    assert L.validate_lens(naturalist(name="n" * 80, text="t" * 400))["ok"] is True
    assert L.validate_lens(naturalist(text="t" * 401)) == {"ok": False, "error": "bad_text", "lens": "thornwood"}
    assert L.validate_lens(naturalist(text="Label: a fake line\nSources: none")) == {"ok": False, "error": "bad_text", "lens": "thornwood"}


@pytest.mark.parametrize("value", ["1871", "1871-12", "1871-13-01", "1871-02-30", "0000-01-01", "71-12-31", "1871-12-31T00:00", "18711231",
                                   "\uff11871-12-31", "1871-12-31 ", 1871, None])
def test_the_cutoff_is_a_real_date_written_as_year_month_day(value):
    assert L.validate_lens(naturalist(cutoff=value)) == {"ok": False, "error": "bad_cutoff", "lens": "thornwood"}


# ---------------------------------------------------------------- sources

def test_every_source_needs_a_citation_and_a_date():
    rec = naturalist()
    for bad in ({"citation": "x"}, {"date": "1861-03-01"}, {"citation": "x", "date": "1861-03-01", "page": 4}, {"citation": "", "date": "1861-03-01"},
                {"citation": "x", "date": "1861"}, {"citation": "x\ny", "date": "1861-03-01"}, {"citation": "c" * 301, "date": "1861-03-01"},
                "Tides of the Fen", None, {1: "x", "date": "1861-03-01"}):
        rec["sources"] = [naturalist()["sources"][0], bad]
        assert L.validate_lens(rec) == {"ok": False, "error": "bad_source", "index": 1, "lens": "thornwood"}, bad


def test_a_citation_may_have_three_hundred_characters():
    assert L.validate_lens(naturalist(sources=[{"citation": "c" * 300, "date": "1861-03-01"}]))["ok"] is True


def test_a_lens_needs_at_least_one_source_and_at_most_twenty():
    for bad in ([], (), None, "Tides of the Fen", {"citation": "x", "date": "1861-03-01"}):
        assert L.validate_lens(naturalist(sources=bad)) == {"ok": False, "error": "bad_sources", "lens": "thornwood"}, bad
    many = [{"citation": f"Thornwood, A. Field book {i}.", "date": "1860-01-01"} for i in range(21)]
    assert L.validate_lens(naturalist(sources=many[:20]))["ok"] is True
    assert L.validate_lens(naturalist(sources=many)) == {"ok": False, "error": "too_big", "what": "sources", "limit": 20, "lens": "thornwood"}


def test_the_same_citation_twice_is_refused():
    one = {"citation": "Thornwood, A. Tides of the Fen.", "date": "1861-03-01"}
    assert L.validate_lens(naturalist(sources=[one, dict(one)])) == {"ok": False, "error": "duplicate_source", "index": 1, "lens": "thornwood"}


def test_a_source_dated_after_the_cutoff_is_refused_and_one_on_the_cutoff_is_not():
    on = {"citation": "Thornwood, A. Last Notes.", "date": "1871-12-31"}
    after = {"citation": "Thornwood, A. Later Notes.", "date": "1872-01-01"}
    assert L.validate_lens(naturalist(sources=[on]))["ok"] is True
    assert L.validate_lens(naturalist(sources=[on, after])) == {"ok": False, "error": "source_after_cutoff", "index": 1, "lens": "thornwood"}


# ---------------------------------------------------------------- method habits and style notes

def test_a_lens_needs_at_least_one_method_habit():
    for bad in ([], None, "counts specimens", ["x", "x"], ["x", ""], ["x", 3], ["h" * 401], ["one\ntwo"]):
        assert L.validate_lens(naturalist(habits=bad)) == {"ok": False, "error": "bad_habits", "lens": "thornwood"}, bad
    assert L.validate_lens(naturalist(habits=["h" * 400]))["ok"] is True


def test_habits_and_style_notes_have_size_limits():
    assert L.validate_lens(naturalist(habits=[f"habit {i}" for i in range(20)]))["ok"] is True
    assert L.validate_lens(naturalist(habits=[f"habit {i}" for i in range(21)])) == {"ok": False, "error": "too_big", "what": "habits", "limit": 20,
                                                                                    "lens": "thornwood"}
    assert L.validate_lens(naturalist(style=[f"note {i}" for i in range(20)]))["ok"] is True
    assert L.validate_lens(naturalist(style=[f"note {i}" for i in range(21)])) == {"ok": False, "error": "too_big", "what": "style", "limit": 20,
                                                                                  "lens": "thornwood"}


def test_bad_style_notes_are_refused():
    for bad in (None, "short", ["x", "x"], [""], [1], ["s" * 401]):
        assert L.validate_lens(naturalist(style=bad)) == {"ok": False, "error": "bad_style", "lens": "thornwood"}, bad


# ---------------------------------------------------------------- registry

def test_a_registry_comes_back_sorted_by_id():
    out = L.validate_registry(registry(naturalist(id="zeta"), naturalist(id="alpha")))
    assert out["ok"] is True and [x["id"] for x in out["registry"]["lenses"]] == ["alpha", "zeta"] and out["registry"]["version"] == 1


def test_a_registry_holds_at_most_one_hundred_lenses_and_no_duplicates():
    assert L.validate_registry(registry(*[naturalist(id=f"l{i}") for i in range(100)]))["ok"] is True
    assert L.validate_registry(registry(*[naturalist(id=f"l{i}") for i in range(101)])) == {"ok": False, "error": "too_big", "what": "lenses", "limit": 100}
    assert L.validate_registry(registry(naturalist(), naturalist())) == {"ok": False, "error": "duplicate_lens", "lens": "thornwood"}


def test_a_bad_registry_is_refused_with_where():
    assert L.validate_registry([]) == {"ok": False, "error": "bad_registry"}
    assert L.validate_registry({"version": 1, "lenses": [], "extra": 1}) == {"ok": False, "error": "bad_registry"}
    assert L.validate_registry({"version": 2, "lenses": [naturalist()]}) == {"ok": False, "error": "bad_registry", "where": "version"}
    assert L.validate_registry({"version": True, "lenses": [naturalist()]}) == {"ok": False, "error": "bad_registry", "where": "version"}
    assert L.validate_registry({"version": 1, "lenses": []}) == {"ok": False, "error": "bad_registry", "where": "lenses"}
    out = L.validate_registry(registry(naturalist(), naturalist(id="x", cutoff="soon")))
    assert out == {"ok": False, "error": "bad_registry", "where": "lenses.1", "reason": {"ok": False, "error": "bad_cutoff", "lens": "x"}}


# ---------------------------------------------------------------- the quotation rule

QUOTED = [
    '"The fen is patient," said Ada Thornwood.',
    '"The fen is patient." Ada Thornwood said so in the field notes.',
    'Ada Thornwood wrote: "Count first."',
    'Ada Thornwood once wrote "Count first."',
    '"Count first," she said.',
    '"Count first," the naturalist observed.',
    'As the author put it, "count first".',
    'According to Ada Thornwood, "count first".',
    'In the words of Ada Thornwood: "count first".',
    '"Count first." - Ada Thornwood',
    '"Count first."\n\u2014 Ada Thornwood',
    '\u201cCount first,\u201d said Ada.',
    '\u00abCount first\u00bb, wrote Ada.',
    "'Count first,' said Ada.",
    'The notes are plain. Then "count first," said Ada Thornwood, and left.',
]
NOT_QUOTED = [
    "Count the beetles first, then compare two marshes side by side.",
    'The so-called "thought experiment" is a useful first step.',
    'He called it a "fen".',
    "A perspective based on published works suggests counting first.",
    "The published method counts specimens before naming a cause.",
    "",
]


@pytest.mark.parametrize("draft", QUOTED)
def test_an_attributed_quotation_is_refused(draft):
    out = L.check_quotation(draft)
    assert out["ok"] is False and out["error"] == "presented_as_quotation" and out["says"] == L.QUOTE_REFUSAL
    assert out["found"] and all(type(f) is str and f in draft for f in out["found"])


@pytest.mark.parametrize("draft", NOT_QUOTED)
def test_plain_text_and_scare_quotes_pass(draft):
    assert L.check_quotation(draft) == {"ok": True}


def test_a_citation_with_a_title_in_quotation_marks_is_not_a_quotation():
    assert L.check_quotation('Thornwood, A. "Tides of the Fen" (1861-03-01)') == {"ok": True}


def test_the_found_quotations_are_in_text_order_cut_and_capped():
    out = L.check_quotation('"one," said Ada. "two," said Ada.')
    assert out["found"] == ['"one," said', '"two," said']
    many = " ".join(f'"q{i}," said Ada.' for i in range(30))
    assert len(L.check_quotation(many)["found"]) == L.MAX_SHOWN == 20
    long = '"' + "w" * 900 + '," said Ada.'
    assert len(L.check_quotation(long)["found"][0]) == L.MAX_CUT == 300


def test_a_draft_must_be_text_of_at_most_twenty_thousand_characters():
    assert L.check_quotation(None) == {"ok": False, "error": "bad_draft"}
    assert L.check_quotation(b"said") == {"ok": False, "error": "bad_draft"}
    assert L.check_quotation("x" * 20_000) == {"ok": True}
    assert L.check_quotation("x" * 20_001) == {"ok": False, "error": "too_big", "what": "draft", "limit": 20_000}


def test_a_quotation_longer_than_the_reading_window_is_not_read():
    assert L.MAX_QUOTE == 1000
    assert L.check_quotation('"' + "w" * 999 + '," said Ada.')["ok"] is False
    assert L.check_quotation('"' + "w" * 1000 + '," said Ada.') == {"ok": True}


def test_long_hostile_drafts_are_checked_quickly():
    import time
    start = time.perf_counter()
    for draft in ('"a' * 10_000, "said " * 4_000, "'" * 20_000, ('"' + "x" * 900 + '" ') * 21, "According to " * 1_500, "A " * 10_000,
                  ("\u201c" + "y" * 999) * 20):
        assert L.check_quotation(draft[:20_000])["ok"] in (True, False)
    assert time.perf_counter() - start < 5
