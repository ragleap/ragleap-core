"""docs/synthetic-voice-and-likeness.md is a proposal: it must keep its rules, stay a review page and stay safe for Jekyll."""
import pathlib
import re

PATH = pathlib.Path(__file__).resolve().parent.parent / "docs" / "synthetic-voice-and-likeness.md"
DOC = PATH.read_text(encoding="utf-8")


def section(title):
    parts = re.split(r"^## ", DOC, flags=re.MULTILINE)
    for part in parts[1:]:
        head, _, body = part.partition("\n")
        if head.strip() == title:
            return body
    raise AssertionError(f"missing section: {title}")


def test_the_page_exists():
    assert PATH.is_file() and DOC.strip()


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_no_em_or_en_dashes():
    assert "—" not in DOC and "–" not in DOC


def test_status_line_says_review_and_no_code():
    status = next(line for line in DOC.splitlines() if line.startswith("Status:"))
    assert "voice lead" in status and "security reviewer" in status
    assert "Not legal advice" in status
    assert "No code until the voice lead and the security reviewer agree" in status
    assert "Antony" in status


def test_the_rules_are_numbered_and_cover_the_issue():
    rules = section("Rules")
    numbered = re.findall(r"^\d+\. ", rules, re.MULTILINE)
    assert len(numbered) >= 9
    for text in ("person themself", "revocable", "living or dead", "documented right", "labelled", "as evidence in a court case",
                 "real person said or did something", "never identifies or matches a person by face or voice", "to deceive",
                 "proof log"):
        assert text in rules, text


def test_public_figures_stay_refused():
    assert "A public figure is refused, with or without a consent claim" in section("Rules")


def test_decisions_that_belong_to_antony():
    decisions = section("Decisions for Antony")
    assert "Whether the feature is built at all" in decisions and "public claim" in decisions
