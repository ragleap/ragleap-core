"""docs/nth-principles.md: the principles, and the code it says exists."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOC = (ROOT / "docs" / "nth-principles.md").read_text()

MOTTO = "No assumption as proof. No calculation without verification. No conclusion without evidence."
SEVEN = ("No raw-data sharing.", "Opt-in participation.", "Independent verification.", "Poisoning protection.", "Human approval.", "Rollback.", "Local validation.")


def test_no_jekyll_tags_and_an_honest_status_line():
    assert "{{" not in DOC and "{%" not in DOC
    assert "principles and design, not a claim about what exists today" in DOC
    assert "library code that nothing calls yet" in DOC and "Nothing is shared between instances today." in DOC


def test_the_motto_and_the_seven_safety_principles_are_there_in_order():
    assert ("**%s**" % MOTTO) in DOC
    at = [DOC.index("%d. **%s**" % (i + 1, name)) for i, name in enumerate(SEVEN)]
    assert at == sorted(at)
    for text in ("a lesson is data; it is never code and never authority", "NTH does not silently rewrite its own safety rules, permissions or core execution logic",
                 "Sharing a generalised strategy is not the same as sharing an experience", "is never on by default"):
        assert text.lower() in DOC.lower(), text


def test_every_module_the_page_names_exists_and_every_issue_it_names_is_a_court_issue():
    modules = re.findall(r"`(core/court/[a-z_]+\.py)`", DOC)
    assert sorted(set(modules)) == sorted(["core/court/proof.py", "core/court/prooflog.py", "core/court/crossexam.py", "core/court/closure.py", "core/court/package_flow.py",
                                           "core/court/rods.py", "core/court/registry.py", "core/court/strategies.py"])
    for path in set(modules):
        assert (ROOT / path).exists(), path
    assert sorted(set(re.findall(r"#(\d+)", DOC))) == sorted(["2000", "2058", "2079", "2085", "2157", "2197", "2198"])


def test_the_page_makes_no_claim_beyond_the_code():
    low = DOC.lower()
    for word in ("guilty", "certified", "production-ready", "proves that", "fbi", "secure by"):
        assert word not in low, word
    for text in ("accuracy on a real case cannot be measured", "nothing here is financial, medical or legal advice", "a research aid and not a finding of fact", "cannot decide"):
        assert text.lower() in low, text
