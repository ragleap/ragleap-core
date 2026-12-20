"""Known-answer tests for direct standardization in core/court/epidemiology.py.

Published (each number below was recomputed here from the printed inputs):
- Curtin LR, Klein RJ. Direct standardization (age-adjusted death rates). Healthy People 2000 Statistical Notes, No. 6 Revised, National
  Center for Health Statistics, March 1995, https://www.cdc.gov/nchs/data/statnt/statnt06rv.pdf, read 2026-12-20. Table A and table B
  (hypothetical communities A and B, three age bands, standard 3,000, 3,000 and 4,000): age-adjusted rates 42 and 52 per 1,000. Appendix
  table II: the 1940 US standard million. Appendix table III (stroke in a hypothetical state, populations printed in thousands, band rates
  printed to one decimal): age-adjusted rates 33.0 (males) and 27.8 (females) per 100,000. The text on page 8 gives the female rate as 27.9;
  table III and the exact computation give 27.8. The source's own intervals use the normal approximation, a different method, and are not
  checked here.
- Fay MP, Feuer EJ. Confidence intervals for directly standardized rates: a method based on the gamma distribution. Statistics in Medicine
  1997; 16: 791-801 (PMID 9131766), PDF at https://wonder.cdc.gov/controller/pdf/FayFeuerConfidenceIntervals.pdf, read 2026-12-20. Table I:
  Down syndrome ("mongoloid" in the paper) births per 100,000 live births in Michigan, 1950 to 1964, by birth order, standardized to the
  maternal age distribution of all births, with 95 percent gamma intervals. Table II prints the counts and births for birth order 5+ and for all
  birth orders. The counts and births for birth orders 1 to 4 (Fleiss 1981, page 249) are as listed in the example of the R package epitools,
  ageadjust.direct, https://search.r-project.org/CRAN/refmans/epitools/html/ageadjust.direct.html (version 0.5-10.1), read 2026-12-20;
  their column sums equal the "all birth orders" column of table II.
Tests marked "synthetic" use hand-made inputs with closed-form answers.
"""
from fractions import Fraction

from core.court import epidemiology as E

# ---------------------------------------------------------------- the gamma quantile (synthetic)

def test_gamma_quantile_with_a_whole_shape_is_the_exact_poisson_limit_synthetic():
    # A gamma(k, 1) quantile is the Garwood limit for a count: the lower limit for k uses shape k, the upper limit uses shape k + 1.
    for k in (1, 2, 6, 30, 1000):
        for alpha in E.CONFIDENCE.values():
            low = E._gamma_quantile(Fraction(k), alpha / 2, False)
            high = E._gamma_quantile(Fraction(k + 1), 1 - alpha / 2, True)
            assert (low, high) == E._poisson_limits(k, alpha), (k, alpha)


def test_gamma_quantile_with_shape_one_is_a_closed_form_synthetic():
    # Shape 1 is the exponential distribution: the p quantile is -ln(1 - p). -ln(0.025) = 3.68887945411393..., -ln(0.975) = 0.02531780798428...
    assert E._gamma_quantile(Fraction(1), Fraction(39, 40), True) == Fraction("3.6888794542")
    assert E._gamma_quantile(Fraction(1), Fraction(1, 40), False) == Fraction("0.0253178079")


def test_gamma_quantile_rounds_outward_synthetic():
    # A cross-check, not a published value: R 4 qgamma(0.975, 9.978) prints 17.0559097881821.
    shape = Fraction(9978, 1000)
    low = E._gamma_quantile(shape, Fraction(39, 40), False)
    high = E._gamma_quantile(shape, Fraction(39, 40), True)
    assert high - low == Fraction(1, 10 ** 10)
    assert low == Fraction("17.0559097881")
