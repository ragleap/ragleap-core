"""docs/court-tokens.md describes every public part of core/court/tokens.py, in the same terms as the code."""
import inspect
import pathlib

from core.court import tokens as t

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-tokens.md").read_text()
PUBLIC = sorted(n for n, o in inspect.getmembers(t) if not n.startswith("_") and getattr(o, "__module__", None) == t.__name__
                and (inspect.isfunction(o) or inspect.isclass(o)))


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_public_function_and_class_has_a_section_and_nothing_else_does():
    heads = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    named = sorted({n for h in heads for n in h.replace(" and ", " ").split() if n in PUBLIC})
    assert named == PUBLIC, (named, PUBLIC)


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert t.DEFAULT_SHARES == {"clerk": 5, "advocate": 25, "investigator": 25, "critic": 15, "judge": 25, "chief": 5}
    assert "clerk 5, advocate 25, investigator 25, critic 15, judge 25, chief 5" in DOC
    assert (t.MAX_EVENTS, t.MAX_CACHE_TEXT, t.MAX_ID) == (10000, 20000, 40)
    for text in ("at most 10000 events", "over 20000 characters", "at most 40 characters", "longer than 168 characters", "(256 by default)"):
        assert text in DOC, text
    assert inspect.signature(t.AnswerCache).parameters["max_entries"].default == 256
    assert inspect.signature(t.build_context).parameters["per_item_tokens"].default == 300 and inspect.signature(t.build_context).parameters["total_tokens"].default == 2000
    assert "per_item_tokens=300, total_tokens=2000" in DOC
    assert t.cited_ids("[" + ", ".join("E%d" % i for i in range(20)) + "]") and t.cited_ids("[" + ", ".join("E%d" % i for i in range(40)) + "]") == []


def test_the_reasons_and_verdicts_the_page_names_exist_in_the_code():
    src = inspect.getsource(t)
    for word in ("case", "role", "agent", "unknown_role", "bad_amount", "no_citation", "unknown_evidence_id", "no_acceptable_answer", "no_majority_possible"):
        assert ("`%s`" % word) in DOC and ('"%s"' % word) in src, word
    for word in ("budget exhausted", "cannot decide"):
        assert word in DOC and ('"%s"' % word) in src, word
    assert "stopped` to `budget`" in DOC and "`stopped`" in DOC


def test_the_page_says_nothing_calls_it_yet_and_what_it_does_not_do():
    assert "Nothing calls it yet" in DOC and "no network, no files, and no model of its own" in DOC
    assert "They do not decide what is true." in DOC
