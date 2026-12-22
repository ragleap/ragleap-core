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
    '\u201eCount first,\u201c wrote Ada.',
    'Ada wrote: \u201cCount first.\u201d',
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


# ---------------------------------------------------------------- instructions for an agent

QUESTION = "Why did the beetles leave the north marsh?"


def build(**kw):
    return L.build_instructions(naturalist(), QUESTION, **kw)


def test_the_instructions_carry_the_label_the_sources_the_habits_and_the_question():
    out = build()
    assert out["ok"] is True and out["lens"] == "thornwood" and out["kind"] == "hypothesis" and out["label"] == L.LABEL
    text = out["instructions"]
    assert text.splitlines()[0] == "Label: a perspective based on published works, not the person."
    for source in naturalist()["sources"]:
        assert f"- {source['citation']} ({source['date']})" in text
    for habit in naturalist()["habits"]:
        assert f"- {habit}" in text
    assert "Style notes:\n- short field notes\n- plain words, no Latin" in text
    assert text.endswith("Question:\n" + QUESTION)
    assert all(rule in text for rule in L.RULES)
    assert "You know nothing published or found after 1871-12-31." in text
    assert out["sources"] == naturalist()["sources"] and out["cutoff"] == "1871-12-31" and out["declared"] is False


def test_the_label_and_sources_are_attached_for_every_lens():
    for rec in (naturalist(style=[]), naturalist(sources=[{"citation": "Thornwood, A. One Leaf.", "date": "1850-01-01"}], text="field notes only")):
        out = L.build_instructions(rec, QUESTION)
        assert out["ok"] is True and out["instructions"].startswith(f"Label: {L.LABEL}.")
        assert "Sources:\n" + "\n".join(f"- {s['citation']} ({s['date']})" for s in rec["sources"]) in out["instructions"]
    assert "Style notes" not in L.build_instructions(naturalist(style=[]), QUESTION)["instructions"]
    assert "field notes only" in L.build_instructions(naturalist(text="field notes only"), QUESTION)["instructions"]


def test_the_answer_of_validate_lens_may_be_given_and_a_bad_lens_is_refused():
    assert L.build_instructions(L.validate_lens(naturalist()), QUESTION) == build()
    assert L.build_instructions(naturalist(cutoff="later"), QUESTION) == {"ok": False, "error": "bad_cutoff", "lens": "thornwood"}
    assert L.build_instructions({"ok": True, "lens": naturalist(voice="x")}, QUESTION)["error"] == "unknown_field"


def test_the_note_for_the_log_names_the_lens_label_and_sources():
    note = build()["entries"][0]
    assert note["kind"] == "note" and note["agent"] == "" and note["tokens"] == 0
    assert note["payload"] == {"lens": "built", "id": "thornwood", "label": L.LABEL, "cutoff": "1871-12-31",
                               "sources": [s["citation"] for s in naturalist()["sources"]], "declared": False}


def test_the_question_is_text_of_at_most_four_thousand_characters():
    assert L.build_instructions(naturalist(), "q" * 4000)["ok"] is True
    assert L.build_instructions(naturalist(), "q" * 4001) == {"ok": False, "error": "too_big", "what": "question", "limit": 4000}
    assert L.build_instructions(naturalist(), "first line\n\tsecond line")["ok"] is True
    for bad in ("", "  \n", None, 5, b"q", "a\x00b", "a\rb", ["q"]):
        assert L.build_instructions(naturalist(), bad) == {"ok": False, "error": "bad_question"}, bad


# ---------------------------------------------------------------- the cut-off

def test_a_knowledge_date_after_the_cutoff_is_refused_and_the_answer_says_so():
    out = build(knowledge_date="1872-01-01")
    assert out["ok"] is False and out["error"] == "after_cutoff" and out["cutoff"] == "1871-12-31" and out["needs"] == "1872-01-01"
    assert out["answer"].startswith("This lens knows nothing after its cut-off of 1871-12-31. The question needs knowledge from 1872-01-01")
    assert out["label"] == L.LABEL and out["sources"] == naturalist()["sources"] and "instructions" not in out
    assert out["entries"][0]["payload"] == {"lens": "refused", "id": "thornwood", "refusal": "after_cutoff", "cutoff": "1871-12-31",
                                            "needs": "1872-01-01", "later": []}


def test_a_knowledge_date_on_or_before_the_cutoff_is_answered():
    for day in ("1871-12-31", "1850-06-01"):
        out = build(knowledge_date=day)
        assert out["ok"] is True and out["declared"] is True and out["entries"][0]["payload"]["declared"] is True


def test_a_dated_fact_after_the_cutoff_is_refused_and_named():
    facts = [{"text": "the drainage of the north marsh", "date": "1869-05-01"}, {"text": "a beetle survey by airship", "date": "1903-07-04"},
             {"text": "a second survey", "date": "1880-01-01"}]
    out = build(facts=facts)
    assert out["error"] == "after_cutoff" and out["needs"] == "1903-07-04" and out["later"] == ["a beetle survey by airship", "a second survey"]
    assert "knowledge from 1903-07-04" in out["answer"]
    out = build(facts=facts[:1], knowledge_date="1871-12-31")
    assert out["ok"] is True and out["declared"] is True
    assert build(facts=[{"text": "on the day", "date": "1871-12-31"}])["ok"] is True
    assert build(facts=[{"text": "one day later", "date": "1872-01-01"}])["later"] == ["one day later"]


def test_the_latest_needed_date_is_named_when_both_are_declared():
    out = build(knowledge_date="1890-01-01", facts=[{"text": "a later fact", "date": "1880-01-01"}])
    assert out["needs"] == "1890-01-01" and out["later"] == ["a later fact"]
    out = build(knowledge_date="1860-01-01", facts=[{"text": "a later fact", "date": "1880-01-01"}])
    assert out["needs"] == "1880-01-01"


def test_later_facts_are_cut_and_capped_in_the_refusal():
    facts = [{"text": f"fact {i} " + "x" * 390, "date": "1900-01-01"} for i in range(25)]
    out = build(facts=facts)
    assert len(out["later"]) == 20 and all(len(t) == 300 for t in out["later"])
    assert out["entries"][0]["payload"]["later"] == [t[:60] for t in out["later"]] and L.MAX_NOTE_CUT == 60


def test_bad_dates_and_facts_are_refused():
    for bad in ("1900", "soon", 1900, "1900-02-30", ""):
        assert build(knowledge_date=bad) == {"ok": False, "error": "bad_knowledge_date"}, bad
    for bad in ("x", {"text": "x", "date": "1860-01-01"}, 5):
        assert build(facts=bad) == {"ok": False, "error": "bad_facts"}, bad
    for bad in ({"text": "x"}, {"text": "x", "date": "1860"}, {"text": "", "date": "1860-01-01"}, {"text": "x", "date": "1860-01-01", "y": 1},
                {"text": "t" * 401, "date": "1860-01-01"}, "x", None, {1: "x", "date": "1860-01-01"}):
        assert build(facts=[{"text": "ok", "date": "1860-01-01"}, bad]) == {"ok": False, "error": "bad_fact", "index": 1}, bad
    assert build(facts=[{"text": f"f{i}", "date": "1860-01-01"} for i in range(50)])["ok"] is True
    assert build(facts=[{"text": f"f{i}", "date": "1860-01-01"} for i in range(51)]) == {"ok": False, "error": "too_big", "what": "facts", "limit": 50}
    assert build(facts=[])["ok"] is True and build(facts=[])["declared"] is False


@pytest.mark.parametrize("char", ["x", '"', "\\", "\u00e9", "\u4e2d", "\U0001f41e"])
def test_every_note_fits_the_proof_log_whatever_the_characters(char):
    from core.court import prooflog
    big = naturalist(sources=[{"citation": f"c{i:02d} " + char * 296, "date": "1860-01-01"} for i in range(20)])
    facts = [{"text": f"f{i:02d} " + char * 396, "date": "1900-01-01"} for i in range(50)]
    for out in (L.build_instructions(big, QUESTION), L.build_instructions(big, QUESTION, facts=facts)):
        for entry in out["entries"]:
            prepared, err = prooflog._prepare(entry["kind"], entry["agent"], entry["payload"], entry["tokens"])
            assert err is None and prepared is not None, char
    assert prooflog.MAX_PAYLOAD == 20_000


def test_a_note_cuts_each_citation_to_sixty_characters_and_the_answer_does_not():
    rec = naturalist(sources=[{"citation": "c" * 300, "date": "1860-01-01"}])
    out = L.build_instructions(rec, QUESTION)
    assert out["entries"][0]["payload"]["sources"] == ["c" * 60] and out["sources"][0]["citation"] == "c" * 300
    assert "- " + "c" * 300 + " (1860-01-01)" in out["instructions"]


# ---------------------------------------------------------------- every output carries the label and the sources

DRAFT = "Count the beetles in both marshes first. The drained north marsh may have lost the reeds they feed on."


def test_an_output_carries_the_label_and_the_sources_at_the_end():
    out = L.label_output(naturalist(), DRAFT + "\n\n")
    assert out["ok"] is True and out["lens"] == "thornwood" and out["kind"] == "hypothesis" and out["label"] == L.LABEL
    assert out["sources"] == naturalist()["sources"]
    assert out["text"] == (DRAFT + "\n\nLabel: a perspective based on published works, not the person.\nLens: Ada Thornwood, fictional naturalist.\n"
                           "Sources:\n" + "\n".join(f"- {s['citation']} ({s['date']})" for s in naturalist()["sources"]))


def test_an_output_that_presents_a_quotation_is_refused_before_labelling():
    out = L.label_output(naturalist(), '"The beetles follow the reeds," said Ada Thornwood.')
    assert out["ok"] is False and out["error"] == "presented_as_quotation" and out["lens"] == "thornwood" and "text" not in out
    assert out["says"] == L.QUOTE_REFUSAL


def test_the_sources_attached_are_not_read_as_a_quotation():
    rec = naturalist(sources=[{"citation": 'Thornwood, A. "Tides of the Fen," said the publisher. Marsh Press.', "date": "1861-03-01"}])
    assert L.label_output(rec, DRAFT)["ok"] is True


def test_a_bad_lens_or_draft_is_refused():
    assert L.label_output(naturalist(cutoff="soon"), DRAFT) == {"ok": False, "error": "bad_cutoff", "lens": "thornwood"}
    for bad in ("", "  \n ", None, 5, b"x"):
        out = L.label_output(naturalist(), bad)
        assert out["error"] == "bad_draft" and "text" not in out, bad
    assert L.label_output(naturalist(), "x" * 20_001) == {"ok": False, "error": "too_big", "what": "draft", "limit": 20_000, "lens": "thornwood"}
    assert L.label_output(L.validate_lens(naturalist()), DRAFT) == L.label_output(naturalist(), DRAFT)
