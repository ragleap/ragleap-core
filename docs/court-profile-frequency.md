# AI court genetics: genotype frequency and random match probability

Status: **library only, nothing calls it yet** (part of issue #1984, in the mathematics and science toolkit, issue #1973, see ai-court.md; the probability maths is #1974). This page describes `core/court/profile_frequency.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

A DNA report often says how rare a profile is: "the random match probability is 1 in N". This module redoes that arithmetic from the profile and the allele frequency table, so a reader can check the number and see the assumptions behind it. It works one locus at a time (`genotype_frequency`) and over a whole single-source profile (`profile_rmp`). Every result is an exact fraction with a 12-place decimal, the formula used, the table it came from, the assumptions and a sentence that starts "Under these assumptions the calculation gives".

## What it does not do

It never calls genotypes from raw data: no peaks, no electropherograms, no thresholds. The profile is given, typed by a laboratory, and this code does not check the typing. It handles single-source profiles only; mixtures need an expert and other methods. It does not say that a profile matches anyone, that a person is the source, or how likely anyone is to be guilty. Profile ids are opaque labels and it never names a person. A qualified human expert signs anything that names a person or a match (#1996). Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact.

## The prosecutor's fallacy

The random match probability is the chance that an unrelated person chosen at random from the table's population has this profile. It is not the chance that someone other than the person tested is the source, and 1 minus it is not the chance that the person tested is the source. Reading it either way is the prosecutor's fallacy (the transposed conditional, see court-probability.md). A rare profile is not a unique one: in a large population other people can share it, and a profile found by searching a database needs the number of profiles searched as well. Every `profile_rmp` result carries these notes.

## The allele frequency table

Both functions take the same table, a dictionary with these fields:

- `name` and `version`: what the table is, so the calculation can be replayed.
- `population`: the population the frequencies were measured in.
- `source` and `source_date`: where the frequencies were published and when.
- `loci`: a dictionary from locus name to a dictionary from allele name to frequency, for example `{"D3S1358": {"16": "0.2533", "17": "0.2152"}}`. Locus and allele names are text.
- `minimum_frequency` (optional): `{"value", "rule", "source"}`, a minimum allele frequency such as the 5/2N rule of NRC II. An allele whose frequency is below the value is raised to it, and the result says so. The rule is applied only when the caller supplies it with its source; this module never picks one.

The caller supplies the table from the evidence ledger or a published source. This module holds no allele frequencies of its own. A table whose frequencies at one locus add up to more than 1 plus 1/100 is refused; the 1/100 allows for the rounding in published tables and is this module's own choice. An allele with frequency 0 is refused unless the table has a minimum rule. A genotype frequency above 1 (possible only when a large minimum raises both alleles) is refused.

## Theta

`theta` is the population structure parameter. With theta 0 the module uses the product rule. With theta above 0 it uses the Balding and Nichols formulas, and the caller must give `theta_source`, the text that says where the value comes from. The NIJ course cited below says theta = 0.01 can be used for large populations and 0.03 for small, isolated ones. Theta is accepted from 0 to 1/4; the upper bound is this module's own limit.

## genotype_frequency

`genotype_frequency(locus, allele_a, allele_b, frequencies, theta, theta_source)` gives the genotype frequency at one locus. A homozygote is written as the same allele twice. With p and q the frequencies of the two alleles:

- theta 0, homozygote: `p^2` (NRC II equation 4.1a).
- theta 0, heterozygote: `2pq` (NRC II equation 4.1b).
- theta above 0, homozygote: `[2*theta + (1 - theta)*p] * [3*theta + (1 - theta)*p] / [(1 + theta)*(1 + 2*theta)]` (NRC II equation 4.10a).
- theta above 0, heterozygote: `2 * [theta + (1 - theta)*p] * [theta + (1 - theta)*q] / [(1 + theta)*(1 + 2*theta)]` (NRC II equation 4.10b).

At theta 0 the two theta formulas reduce to the product rule; a test checks this. With theta above 0 the result is a conditional match probability: the chance of seeing the genotype again in an unrelated person of the same subpopulation, given that it has been seen once. For rare alleles it is much larger than the product rule value; for two common alleles a heterozygote can come out slightly below 2pq.

NRC II also gives equations 4.4a and 4.4b (`p^2 + p(1 - p)*theta` and `2pq(1 - theta)`). This module does not compute them.

## profile_rmp

`profile_rmp(profile, frequencies, theta, theta_source)` multiplies the genotype frequencies over the loci of a single-source profile. The profile is `{"profile_id": text, "loci": {locus: [allele, allele]}}`; the loci are worked in the caller's order. `profile_id` is an opaque label (a case or exhibit number, never a name) and is only echoed back. The result gives each locus, the random match probability as an exact fraction, a decimal and a 4-digit scientific form, and "1 in N".

N is 1 divided by the random match probability, rounded down to a whole number, and the short form keeps 3 significant digits, cut down, not rounded. Rounding down makes N smaller, so the profile is never shown as rarer than the arithmetic gives. For the same reason the 4-digit scientific form of the probability is rounded up.

To ask how many other people in a population are expected to share the profile, pass `match_probability_input` to `probability.match_probability(input, population)` (see court-probability.md), with a population size from the case file. That result carries its own notes: relatives and a searched database change the number, and a match shows that a person cannot be ruled out, not that the person is the source. `match_probability_input` is the exact random match probability as text, or None when that function would refuse it as text: text longer than 400 characters, or a probability below its floor of 1e-80. Profiles of about 20 loci or more with theta above 0 can pass 400 characters; `probability.match_probability` also takes a Fraction, so pass `Fraction(result["random_match_probability"]["exact"])` instead. Below 1e-80 it refuses the probability in any form.

The product assumes the loci are independent of each other (linkage equilibrium); the result lists that assumption. A locus missing from the table is refused. A locus with more than two alleles is refused as a mixture (`mixture_refused`, "single-source profiles only; mixtures need an expert and other methods"). A locus with one allele is refused: a single allele can mean an allele dropped out, which needs an expert. A profile that types only some of the table's loci is a partial profile: `partial` is true, `loci_not_typed` lists the missing loci in table order, and a note says the result covers the typed loci only.

## Sources

Each was read on 2026-12-20. The NRC II report itself (National Research Council, The Evaluation of Forensic DNA Evidence, 1996) refused the fetch on the National Academies Press site with HTTP 403, so the formulas are taken from these sources, which quote it.

- Aalbers and Gettings, "Revisiting guidance on population sampling for highly polymorphic STR loci", Forensic Science International: Genetics 80 (2026) 103336, doi 10.1016/j.fsigen.2025.103336, read as open access full text on Europe PMC (PMC12382342). It prints NRC II equations 4.1a, 4.1b, 4.4a, 4.4b, 4.10a and 4.10b, names 4.10a and 4.10b the Balding-Nichols match probabilities (Balding and Nichols, Forensic Sci. Int. 64 (1994) 125-140), and says they estimate the rarity of a genotype after it has been observed once. Its Table 4 gives worked values with theta = 0.01; the tests check them.
- NIJ, "Likelihood Ratio Continued", in the course Population Genetics and Statistics for Forensic Analysts (created 2023-07-17, archived), https://nij.ojp.gov/nij-hosted-online-training-courses/population-genetics-and-statistics-forensic-analysts/statistics/logical-approach/likelihood-ratio-continued. It gives the same 4.10a and 4.10b formulas and the five-event minimum allele frequency.
- NIJ, "Theta Correction" and "Coincidence Approach" in the same course (created 2023-07-17, archived): the theta values 0.01 and 0.03 and worked product rule examples.
- J.M. Butler, NJSP 2006 Training Workshop statistics slides (NIST, 2006-12-05), https://archive.gfjc.fiu.edu/workshops/resources/literature/Stats/Misc/NJSP2006_Statistics.pdf: the D3S1358 example and a 13-locus profile computed as 1 in 837 trillion (PDF page 7), and the 5/2N minimum for N = 302 (PDF page 12).

## Tests and published cases

Published: Aalbers and Gettings Table 4 (equations 4.1 and 4.10 with theta 0.01, and the 0.006 for theta 0.03), Butler's D3S1358 16,17 (0.1090, 1 in 9.17), Butler's 13-locus profile (1 in 837 trillion; exactly 1 in 836576205995208, short form 1 in 8.36 x 10^14), Butler's 5/2N minimum for N = 302 (0.00828), and the NIJ product rule examples. Each published figure was printed from rounded steps, so the tests round the exact result to the printed places. Two printed figures differ from the exact arithmetic and the tests say so: NIJ cuts 0.11616 to 0.1161, and NIJ's "1 in 10,941" comes from its rounded product 0.0000914 (the exact product gives 1 in 10938). Butler's per-locus "1 in" column also differs from the exact values in the second decimal at four loci; the tests check the first locus and the final figure only. Synthetic: the reduction at theta 0, the refusals, and the fuzz tests, which pass bad values in every argument, every table field and every profile field and expect a refusal, never an exception.

## Limits

At most 100 loci in a table or a profile, at most 200 alleles at a locus, labels of at most 100 characters and sources of at most 500. Numbers are limited to 256 bits in their numerator and denominator. Theta is from 0 to 1/4. A "1 in N" with more than 3000 bits is refused as `too_big`.

## Error codes

`bad_table`, `bad_table_label`, `missing_source`, `missing_source_date`, `bad_minimum_frequency`, `bad_loci`, `bad_locus_table`, `bad_frequency`, `frequencies_sum_above_one`, `too_big`, `bad_theta`, `missing_theta_source`, `bad_locus`, `locus_not_in_table`, `bad_allele`, `allele_not_in_table`, `zero_frequency`, `genotype_frequency_above_one`, `bad_profile`, `bad_profile_id`, `bad_profile_loci`, `bad_alleles`, `mixture_refused` and `single_allele_at_locus`.
