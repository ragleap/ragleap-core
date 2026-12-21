"""docs/court-lenses.md says what core/court/lenses.py does: functions, fields, the label, the cut-off, the quotation rule, limits and error
codes."""
import inspect
import pathlib
import re

from core.court import lenses as L

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-lenses.md").read_text()
SRC = inspect.getsource(L)
PUBLIC = sorted(n for n, f in inspect.getmembers(L, inspect.isfunction) if not n.startswith("_") and f.__module__ == L.__name__)


def test_no_jekyll_tags_no_long_dashes_and_plain_ascii():
    assert "{{" not in DOC and "{%" not in DOC
    assert chr(0x2014) not in DOC and chr(0x2013) not in DOC and " -- " not in DOC
    assert DOC.isascii()


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["build_instructions", "check_quotation", "label_output", "validate_lens", "validate_registry"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name
    for section in ("What a lens is", "What a lens is not", "The label", "The cut-off", "The quotation rule", "Sign-off for public use", "Not built"):
        assert section in headings, section


def test_every_error_code_in_the_code_is_in_the_page_and_no_other():
    codes = set(re.findall(r'_fail\("([a-z_]+)"', SRC))
    part = DOC.split("## Error codes")[1].split("## Not built")[0]
    listed = {c for line in part.splitlines() if line.startswith("- ") for c in re.findall(r"`([a-z_]+)`", line.split(":")[0])}
    assert codes == listed, (codes - listed, listed - codes)


def test_the_record_table_is_the_fields_in_the_code():
    rows = re.findall(r"^\| `([a-z_]+)` \| (yes|no) \|", DOC, re.MULTILINE)
    assert [r[0] for r in rows] == list(L.FIELDS)
    assert sorted(r[0] for r in rows if r[1] == "yes") == sorted(L.REQUIRED)
    for word in L.SOURCE_FIELDS + L.FACT_FIELDS:
        assert f'"{word}"' in DOC or f"`{word}`" in DOC, word


def test_the_label_is_in_the_page_word_for_word():
    assert L.LABEL == "a perspective based on published works, not the person"
    assert f'"{L.LABEL}"' in DOC


def test_the_limits_table_is_the_constants_in_the_code():
    rows = dict(re.findall(r"^\| `([A-Z_]+)` \| (\d+) \|", DOC, re.MULTILINE))
    names = sorted(n for n in dir(L) if n.startswith("MAX_"))
    assert sorted(rows) == names
    for name, value in rows.items():
        assert int(value) == getattr(L, name), name


def test_the_numbers_in_the_text_are_the_numbers_in_the_code():
    assert (L.MAX_SOURCES, L.MAX_HABITS, L.MAX_STYLE, L.MAX_NAME, L.MAX_TEXT, L.MAX_CITATION) == (20, 20, 20, 80, 400, 300)
    assert (L.MAX_QUESTION, L.MAX_FACTS, L.MAX_DRAFT, L.MAX_QUOTE, L.MAX_SHOWN, L.MAX_CUT) == (4000, 50, 20000, 1000, 20, 300)
    for text in ("1 to 40 characters", "at most 80 characters", "at most 400 characters", "1 to 20 sources", "at most 300 characters",
                 "1 to 20 distinct texts", "up to 20 distinct texts", "at most 50, each text at most 400 characters", "at most 4000 characters",
                 "at most 20000 characters", "at most 1000 characters", "at most 20, each cut to 300 characters", "at most 60 characters of each citation or fact"):
        assert text in DOC, text


def test_the_refusal_sentence_in_the_page_is_the_one_in_the_code():
    lens = {"id": "fen", "name": "an invented field method", "sources": [{"citation": "Field Book One.", "date": "1860-01-01"}],
            "cutoff": "1870-01-01", "habits": ["counts first"]}
    answer = L.build_instructions(lens, "What came later?", "1880-01-01")["answer"]
    assert answer.startswith("This lens knows nothing after its cut-off of 1870-01-01. The question needs knowledge from 1880-01-01, so this lens "
                             "cannot answer it.")
    assert ('"This lens knows nothing after its cut-off of ... The question needs knowledge from ..., so this lens cannot answer it."'
            in " ".join(DOC.split()))


def test_the_page_makes_no_claim_beyond_the_code():
    low = DOC.lower()
    for word in ("certified", "production-ready", "proves that", "secure", "robust", "comprehensive", "seamless", "leverage", "clone of",
                 "thinks like a"):
        assert word not in low, word
    assert "library only, nothing calls it yet" in DOC and "(issue #2190" in DOC and "issue #2000" in DOC
    assert "issues #1841 and #1943" in DOC and "no result is claimed" in DOC
