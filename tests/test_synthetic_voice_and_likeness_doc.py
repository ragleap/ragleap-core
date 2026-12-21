"""docs/synthetic-voice-and-likeness.md is a proposal: it must keep its rules, stay a review page and stay safe for Jekyll."""
import json
import pathlib
import re

PATH = pathlib.Path(__file__).resolve().parent.parent / "docs" / "synthetic-voice-and-likeness.md"
DOC = PATH.read_text(encoding="utf-8")


SECTIONS = ["Why this page exists", "Rules", "Consent record", "Revocation", "Labelling", "Pull request checklist",
            "Open questions for the reviewers", "Decisions for Antony", "References"]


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
    assert "\u2014" not in DOC and "\u2013" not in DOC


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
    assert 'The rule stays "never"' in section("Rules")


def test_the_documented_right_path_stays_closed_until_answered():
    assert "that path stays closed" in section("Rules") and "only `self` may give consent" in section("Rules")


FIELDS = ("subject_id", "consent_given_by", "verification", "samples", "allowed_uses", "valid_from", "valid_until",
          "revocation_method", "revocation_contact", "revoked_at", "notice_version", "record_version", "supersedes", "record_sha256")
QUESTIONS = {"who": "subject_id", "what sample": "samples", "what use": "allowed_uses", "until when": "valid_until",
             "how to revoke": "revocation_method"}


def consent_table():
    return [line for line in section("Consent record").splitlines() if line.startswith("| `")]


def consent_example():
    block = re.search(r"```json\n(.*?)\n```", section("Consent record"), re.DOTALL)
    assert block, "no JSON example"
    return json.loads(block.group(1))


def test_the_consent_table_lists_every_field():
    named = {re.match(r"\| `([a-z_0-9]+)`", line).group(1) for line in consent_table()}
    assert set(FIELDS) <= named


def test_the_consent_table_answers_the_five_questions():
    for question, field in QUESTIONS.items():
        rows = [line for line in consent_table() if line.startswith(f"| `{field}` |")]
        assert rows and f"| {question} |" in rows[0], question


def test_the_json_example_parses_and_has_every_field():
    record = consent_example()
    assert set(FIELDS) <= set(record)
    assert record["consent_given_by"] == "self"
    assert record["revoked_at"] is None and record["record_version"] == 1
    assert record["samples"] and all(len(s["sha256"]) == 64 for s in record["samples"])
    assert record["allowed_uses"] and record["valid_until"] > record["valid_from"]


def test_the_example_says_its_values_are_invented():
    assert "invented values" in section("Consent record") and "placeholders" in section("Consent record")


def test_revocation_keeps_history_and_points_to_the_stop_measurement():
    text = section("Revocation")
    assert "withdrawal-stop-time.md" in text and "History is never rewritten" in text and "fails closed" in text


def test_the_labelling_rule():
    text = section("Labelling")
    assert "AI-generated" in text and "not only for the operator" in text
    assert "machine-readable mark" in text and "C2PA" in text and "trainedAlgorithmicMedia" in text
    assert "a label is never removed as an ordinary option" in text


def test_the_checklist_has_yes_or_no_items():
    items = re.findall(r"^- \[ \] (.+)$", section("Pull request checklist"), re.MULTILINE)
    assert len(items) >= 10
    assert all(item.endswith("?") for item in items)
    joined = " ".join(items)
    for text in ("consent record", "fail closed", "public figures", "labelled", "machine-readable mark", "proof log", "withdrawal"):
        assert text in joined, text


def test_open_questions_are_listed_for_the_reviewers():
    questions = re.findall(r"^\d+\. .+\?", section("Open questions for the reviewers"), re.MULTILINE)
    assert len(questions) >= 5


def test_decisions_that_belong_to_antony():
    decisions = section("Decisions for Antony")
    assert "Whether the feature is built at all" in decisions and "public claim" in decisions


def test_every_section_is_there_in_order():
    assert re.findall(r"^## (.+)$", DOC, re.MULTILINE) == SECTIONS


def test_references_cite_the_sources_and_link_the_repo_docs():
    refs = section("References")
    for text in ("ai-act-service-desk.ec.europa.eu/en/ai-act/article-50", "Art. 50(2)", "Art. 50(4)", "Art. 50(5)",
                 "Article 7(3)", "C2PA", "legal advice"):
        assert text in refs, text


def test_repo_links_point_to_files_that_exist():
    docs = PATH.parent
    links = re.findall(r"\]\(([^)#:]+\.md)\)", DOC)
    assert links
    for link in links:
        assert (docs / link).resolve().is_file(), link
