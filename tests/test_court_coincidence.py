from fractions import Fraction
from itertools import product

import pytest

from core.court.coincidence import uniform_collision


MIT_EXAMPLE = (
    "https://ocw.mit.edu/courses/"
    "res-6-011-the-art-of-insight-in-science-and-engineering-mastering-complexity-fall-2014/"
    "3bca850386a3005c22134fa62fb3bad5_MITRES_6-011F14_art_insfin.pdf#page=144"
)


def check(draws, categories):
    return uniform_collision(
        draws, categories, draws_source=MIT_EXAMPLE, categories_source=MIT_EXAMPLE
    )


@pytest.mark.parametrize("draws", range(6))
@pytest.mark.parametrize("categories", range(1, 4))
def test_matches_exhaustive_enumeration(draws, categories):
    hits = sum(
        len(set(seq)) < draws for seq in product(range(categories), repeat=draws)
    )
    assert Fraction(check(draws, categories)["exact"]) == Fraction(
        hits, categories**draws
    )


def test_published_birthday_example_and_sensitivity():
    result = check(23, 365)
    assert round(float(Fraction(result["exact"])), 3) == 0.507
    assert Fraction(check(22, 365)["exact"]) < Fraction(1, 2)
    assert result["inputs"]["categories"] == {"value": 365, "source": MIT_EXAMPLE}
    assert result["inputs"]["draws"] == {"value": 23, "source": MIT_EXAMPLE}
    assert result["sensitivity"]["draws_plus_one_exact"] == check(24, 365)["exact"]


@pytest.mark.parametrize("counts", [(True, 10), (1, False), (-1, 10), (513, 10), (2, 0), (2, 1_000_001)])
def test_rejects_invalid_counts(counts):
    assert check(*counts) == {"ok": False, "error": "invalid_counts"}


@pytest.mark.parametrize("source", [None, "", "  ", "x" * 501])
def test_requires_sources(source):
    assert uniform_collision(2, 3, draws_source=source, categories_source="ref:A") == {
        "ok": False,
        "error": "missing_source",
    }


def test_maximum_input_remains_exact_and_serializable():
    result = check(512, 1_000_000)
    assert 0 < Fraction(result["exact"]) < Fraction(
        result["sensitivity"]["draws_plus_one_exact"]
    ) < 1
