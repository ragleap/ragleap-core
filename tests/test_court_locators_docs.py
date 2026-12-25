"""Keep the published locator examples executable."""
import doctest
from pathlib import Path


DOC = Path(__file__).resolve().parents[1] / "docs" / "court-locators.md"


def test_documented_examples():
    text = DOC.read_text(encoding="utf-8")
    example = text.split("```py\n", 1)[1].split("```", 1)[0]
    runner = doctest.DocTestRunner()
    result = runner.run(doctest.DocTestParser().get_doctest(example, {}, DOC.name, str(DOC), 0))
    assert result.attempted == 6
    assert result.failed == 0
