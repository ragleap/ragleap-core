"""Verify the public coincidence reference against the offline API."""
import doctest
import inspect
import re
from pathlib import Path

from core.court import coincidence, probability


DOC = Path(__file__).resolve().parents[1] / "docs" / "court-coincidence.md"


def test_documented_api_and_example():
    text = DOC.read_text(encoding="utf-8")
    fn = coincidence.uniform_collision
    assert f"{fn.__name__}{inspect.signature(fn)}" in text
    example = text.split("\x60\x60\x60pycon\n", 1)[1].split("\x60\x60\x60", 1)[0]
    runner = doctest.DocTestRunner()
    result = runner.run(doctest.DocTestParser().get_doctest(example, {}, DOC.name, str(DOC), 0))
    assert result.attempted == 4
    assert not result.failed


def test_documented_limits_outputs_and_companion_api():
    text = DOC.read_text(encoding="utf-8")
    draw_min, draw_max, category_min, category_max, source_min, source_max = map(
        int, re.search(
            r"\| \x60draws\x60 \| (\d+) \| (\d+) \|\n"
            r"\| \x60categories\x60 \| (\d+) \| (\d+) \|\n"
            r"\| Each source length \| (\d+) \| (\d+) \|",
            text,
        ).groups(),
    )

    def run(draws, categories, source="synthetic model"):
        return coincidence.uniform_collision(
            draws, categories, draws_source=source, categories_source=source
        )

    for draws, categories in (
        (draw_min, category_min), (draw_max, category_min), (2, category_max)
    ):
        assert run(draws, categories)["ok"]
    assert run(2, 4, "s" * source_min)["ok"]
    assert run(2, 4, "s" * source_max)["ok"]
    for draws, categories in (
        (draw_min - 1, 4), (draw_max + 1, 4),
        (2, category_min - 1), (2, category_max + 1),
        (True, 4), (2.0, 4), (2, "4"),
    ):
        refusal = run(draws, categories)
        assert refusal == {"ok": False, "error": "invalid_counts"}
        assert f"\x60{refusal['error']}\x60" in text
    for source in ("s" * (source_min - 1), "s" * (source_max + 1), " ", None):
        refusal = run(2, 4, source)
        assert refusal == {"ok": False, "error": "missing_source"}
        assert f"\x60{refusal['error']}\x60" in text

    assert run(5, 4)["exact"] == "1"
    assert "court-probability.md#birthday" in text
    for draws, categories in ((1, 1), (2, 4), (3, 4), (5, 4)):
        observed = run(draws, categories)
        assert all(f"\x60{key}\x60" in text for key in observed)
        assert f"\x60{observed['formula']}\x60" in text
        companion = probability.birthday(draws, categories)
        assert companion["ok"]
        assert observed["exact"] == companion["chance_of_a_shared_value"]["exact"]
