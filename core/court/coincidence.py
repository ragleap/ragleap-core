"""Offline coincidence baseline for one explicitly specified uniform model."""
from fractions import Fraction
from math import perm


def _collision(draws, categories):
    if draws > categories:
        return Fraction(1)
    return 1 - Fraction(perm(categories, draws), categories**draws)


def uniform_collision(draws, categories, *, draws_source, categories_source):
    """Return the exact chance of any repeat in independent uniform draws.

    Source labels are caller-supplied references, not evidence validation.
    This model does not estimate the probability of a real-world match.
    """
    if type(draws) is not int or type(categories) is not int:
        return {"ok": False, "error": "invalid_counts"}
    if not (0 <= draws <= 512 and 1 <= categories <= 1_000_000):
        return {"ok": False, "error": "invalid_counts"}
    for source in (draws_source, categories_source):
        if not isinstance(source, str) or len(source) > 500 or not source.strip():
            return {"ok": False, "error": "missing_source"}
    return {
        "ok": True,
        "exact": str(_collision(draws, categories)),
        "formula": "1 - falling_factorial(categories, draws) / categories**draws",
        "assumptions": [
            "Draws are independent and all categories are equally likely.",
            "The event is any repeated category among the specified draws.",
        ],
        "inputs": {
            "draws": {"value": draws, "source": draws_source},
            "categories": {"value": categories, "source": categories_source},
        },
        "sensitivity": {
            "draws_plus_one_exact": str(_collision(draws + 1, categories)),
        },
    }
