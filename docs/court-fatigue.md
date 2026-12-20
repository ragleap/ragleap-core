# AI court checks: stress, fatigue life and Miner damage

Status: **library only, nothing calls it yet** (part of issue #1985, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/fatigue.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Structures and machines: the load and stress arithmetic behind a claim about a part, and fatigue-life estimates from an S-N curve the caller supplies with its source. A reader can check that a stated stress follows from a stated force and area, that a stated life follows from a stated curve, or what a Palmgren-Miner damage sum comes to for a stated load history.

## What it does not do

It holds no material table: every strength, endurance limit and S-N curve comes from the caller with its source. It does not do fracture mechanics or crack growth, mean-stress corrections (Goodman, Gerber, Soderberg), stress concentration or notch factors, rainflow counting of a load history, strain-life (low-cycle) fatigue, multiaxial stress, buckling or remaining-life sums. It does not convert between SI and US customary units. A result says what the calculation gives under the listed assumptions. It does not say that a part failed, why it failed or that fatigue caused anything, and it names no person; a qualified human expert signs anything that does (#1996).

## Inputs

Every number is an exact whole number, fraction or decimal written as text, or a Python whole number; a float is refused because it is not exact. A number longer than 256 bits is refused. A force, area, moment or section modulus is `{"value", "unit", "ref"}`, where `ref` is the evidence item that records it (E1, E2, ... as the ledger writes it). A stress, strength or endurance limit is `{"value", "unit", "source"}`. A load block is `{"name", "stress", "unit", "cycles", "ref"}` with an opaque `name` (letters, digits and `_ . : -` only).

## Units

Two systems, never mixed in one call: a call that mixes them is refused with `mixed_unit_systems`. SI: N and mm^2 give MPa (N/mm^2), N*mm and mm^3 give MPa. US customary: lbf and in^2 give psi, lbf*in and in^3 give psi. The accepted names and their exact scales are the table `UNITS` (name `court-fatigue-units`, version 1):

- force: `N`, `kN`, `MN`, `lbf`, `kip`
- area: `mm^2`, `cm^2`, `m^2`, `in^2`
- moment: `N*mm`, `N*m`, `kN*m`, `lbf*in`, `kip*in`, `lbf*ft`, `kip*ft`
- section modulus: `mm^3`, `cm^3`, `m^3`, `in^3`
- stress: `Pa`, `kPa`, `MPa`, `N/mm^2`, `GPa`, `psi`, `ksi`

Source: NIST Guide to the SI (SP 811), Appendix B.9 (https://www.nist.gov/pml/special-publication-811/nist-guide-si-appendix-b-conversion-factors/nist-guide-si-appendix-b9, page created 2016-02-01, updated 2025-08-18, read 2026-12-20): 1 kip = 1000 lbf, ksi is kip per square inch, the foot is 0.3048 m and the inch 0.0254 m, so 1 ft = 12 in. The SI prefixes (k, M and G for 10^3, 10^6 and 10^9) and 1 MPa = 1 N/mm^2 are SI definitions, not rows of that page.

## Exact and approximate results

Stresses, safety factors and endurance ratios are exact fractions, each shown with an exact form and a decimal with 12 places. A fatigue life is exact when the curve's power is a whole number. Otherwise it is irrational in general: it is computed with 60 significant digits through Decimal ln and exp, widened by a relative slack and rounded outward, so the printed range contains the exact life on each curve. Lives are shown as whole cycles rounded outward and as decimals with 12 places rounded outward. Each block's damage bounds are rounded outward to 40 decimal places before they are added up, and the sum is shown with 12 places rounded outward.

## Functions

## axial_stress

`axial_stress(force, area)` gives the normal stress sigma = F / A, exact, in MPa or psi. A negative force gives a negative stress (compression); the area must be above zero. It assumes the force acts through the centroid, the area is the net area at that section, and no stress concentration factor applies.

## bending_stress

`bending_stress(moment, section_modulus)` gives the bending stress at the outer fibre sigma = M / Z, exact, where Z = I / c is the elastic section modulus about the bending axis. It assumes a straight, linear elastic beam and adds no axial or shear stress.

## safety_factor

`safety_factor(stress, strength)` gives n = strength / |stress|, exact, and `stress_above_strength`. The strength must match the stress (yield or ultimate, static or fatigue) as its source says. A factor above 1 does not show that a part is safe: a required factor comes from a code or standard with its own source.

## basquin_life

`basquin_life(stress_amplitude, sn)` gives the cycles to failure on an S-N curve as a range over the curve's scatter band. `sn` is `{"form", "unit", "source", "curve", "band"}` and may hold `"valid_cycles": [low, high]`. The forms:

- `basquin`: S = A * N^b, with `curve` `{"coefficient": A, "exponent": b}`, b below 0 and |1/b| at most 100. The life is N = (S / A)^(1 / b).
- `power`: N = C * S^(-m), with `curve` `{"coefficient": C, "exponent": m}` and m above 0, at most 100.

The band is `{"life_factor": F}` with F from 1 to 1000 (lives from N / F to N * F), or `{"lower": curve, "upper": curve}` in the same form (the range spans all three curves, in whichever order they fall). A life factor of 1 holds only the rounding, not the scatter of real parts, and the result says so. The amplitude is scaled to the curve's unit within one system. `within_valid_cycles` is `True` or `False` when the caller gives a range, and `None` otherwise; outside it the curve is extrapolated. A life outside 10^-40 to 10^40 cycles is refused with `life_out_of_range`.

## miner_damage

`miner_damage(blocks, sn)` gives the Palmgren-Miner cumulative damage D = sum(n_i / N_i) over the load blocks, as a range over the S-N band: each block's damage runs from n_i over its longest life on the band to n_i over its shortest. `against_one` is `below_one`, `spans_one` or `above_one`. D = 1 is the rule's conventional value for the end of life, not a measured threshold. A sum near or above 1 does not show that a part cracked or failed, and one below 1 does not show that it did not.

Known limits of the rule, from Hectors, K. and De Waele, W. (2021), "Cumulative Damage and Life Prediction Models for High-Cycle Fatigue of Metals: A Review", Metals 11(2), 204, https://doi.org/10.3390/met11020204 (read 2026-12-20): the review reports large differences between test lives and the rule's predictions (for random load spectra, test lives shorter than predicted by factors of 10 and more were not uncommon) and lists the rule's independence from load level, from load sequence and from load interaction as its main shortcomings, although the order of high and low loads changes the life in tests. Blacha (2021), "Non-Linear Probabilistic Modification of Miner's Rule for Damage Accumulation", Materials 14(23), 7335, https://doi.org/10.3390/ma14237335 (read 2026-12-20), says the scatter of the critical damage value has been raised as an issue, and that linear rules can give a scatter band of three or more under some conditions (load sequence effects, notches, unusual environments). Neither gives a single range for D at failure, so this module states none.

## endurance_check

`endurance_check(stress, endurance_limit)` says where a stress amplitude lies against an endurance limit: `below_limit`, `at_limit` or `above_limit`, with the exact ratio. Many materials, for example aluminium alloys, show no true endurance limit, and corrosion can remove it; a stress below a stated limit does not show an unlimited life.

## Published example in the tests

S. Sengupta, MET 301 "Design for Cyclic Loading", "Design for finite life" handout, NJIT (https://web.njit.edu/~sengupta/met%20301/cyclic_loading%20finite.pdf, read 2026-12-20). Example 2-5 fits Basquin's equation through 0.9 x 90,000 psi at 1000 cycles and 40,000 psi at 10^6 cycles and gives 315,646 cycles at 45,000 psi. Example 2-6 gives 799,839, 92,279 and 160,648 cycles at 40,923, 51,023 and 48,214 psi and a Miner sum printed as 0.4 + 0.2015. The handout prints B = -0.10214, but its lives come from the unrounded B = log10(40,000 / 81,000) / 3; with -0.10214 exactly the lives come out about 0.02 percent longer. The tests pass a 13-place B and check that every printed life falls in the computed range. All other tests are synthetic.

## Limits

At most 500 load blocks, numbers of at most 256 bits, curve powers of at most 100, life factors of 1 to 1000, lives from 10^-40 to 10^40 cycles, sources of at most 500 characters and names of at most 60 characters. Lives with a fractional power use 60 significant digits.

## Error codes

`bad_force`, `bad_area`, `bad_moment`, `bad_section_modulus`, `bad_stress`, `bad_strength`, `bad_endurance_limit`, `bad_unit`, `mixed_unit_systems`, `bad_sn`, `bad_form`, `bad_curve`, `bad_band`, `bad_life_factor`, `bad_valid_cycles`, `life_out_of_range`, `bad_entries`, `bad_entry`, `unknown_field`, `missing_field`, `bad_name`, `bad_ref` and `bad_cycles`.
