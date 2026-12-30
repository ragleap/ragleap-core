"""docs/court-agreement.md keeps its limits and matches the code."""
import pathlib

from core.court import agreement

PAGE = (pathlib.Path(__file__).resolve().parents[1] / "docs" / "court-agreement.md").read_text(encoding="utf-8")


def test_the_page_matches_the_code():
    assert "Each solver (%d to %d)" % (agreement.MIN_SOLVERS, agreement.MAX_SOLVERS) in PAGE and callable(agreement.decide)
    for limit in ("nothing calls it", "Agreement is not proof", "nothing shows that they are independent"):
        assert limit in PAGE


def test_the_page_says_how_numbers_are_compared():
    assert "Numbers are compared exactly, without rounding" in PAGE
