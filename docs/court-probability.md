# AI court mathematics: probability and the usual errors

Status: **library only, nothing calls it yet** (issue #1974, part of the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/probability.py`. It is plain code: standard library only, no network, no database, no files and no model. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

A court that says "likely" has to say how it got there. This module carries a prior and the strength of the evidence to a posterior with exact fractions, and it shows the errors people make with probability: swapping P(E|H) and P(H|E), calling a rare match a unique one, multiplying evidence that is not independent, and judging a coincidence without counting the chances.

## What it does not do

The prior and the likelihoods are inputs. They come from the evidence ledger or a sourced table; this code does not find them. A posterior is never "the probability of guilt", and no function here names a person. Every result carries a note saying that the result is only as good as its inputs.

## Numbers

Numbers are given as whole numbers, fractions or decimals written as text: `3/4`, `0.01`, `1e-6`. A float is refused because it is not exact. Every number in a result has an exact form (`10/109`) and a decimal form with 12 places. A fraction with more than 12000 bits in its numerator or denominator is too long to print; its exact form is then shown as `too large to show` and only the decimal is given.

## Functions

## bayes

`bayes(prior, likelihood_ratio)` gives the posterior by odds. The ratio is P(E|H) divided by P(E|not H) and is at least 0. A prior of exactly 0 or 1 cannot be moved by evidence.

## bayes_from_probabilities

`bayes_from_probabilities(prior, p_e_given_h, p_e_given_not_h)` gives the posterior and the likelihood ratio (`infinite` when the second probability is 0). If the evidence is impossible either way the answer is `undefined`.

## chain

`chain(prior, ratios, independent)` carries the prior through up to 50 likelihood ratios and returns every step. `independent` must be `True`: the caller states that the items are independent given the hypothesis, and the statement is returned with the result. The same witness, the same lab, copies of one report and a shared cause are not independent. Without the statement the call is refused with `independence_not_stated`.

## natural_frequencies

`natural_frequencies(prevalence, sensitivity, false_positive_rate, population)` does the same arithmetic as counts of people: how many have the condition, how many test positive, and what share of the positives really have it.

## posterior_table

`posterior_table(p_e_given_h, p_e_given_not_h, priors)` shows how the posterior moves with the prior, for up to 50 priors: the answer to "what if the prior is wrong?".

## check_claimed_posterior

`check_claimed_posterior(prior, p_e_given_h, p_e_given_not_h, claimed, tolerance)` checks a claim "P(H|E) is this" against the posterior the numbers give (the tolerance is 1/1000 unless given). It reports `transposed` when the claim equals one minus P(E|not H), or P(E|H): the two conditionals were swapped.

## match_probability

`match_probability(random_match_probability, population)` gives the expected number of other matches and the chance that at least one other person matches. A rare match is not a unique one, and a match shows that a person cannot be ruled out, not that the person is the source.

## coincidence

`coincidence(probability_each, chances)` gives the chance that an event happens at least once in that many independent chances. Judge "what a coincidence" by this number, not by the chance of one event.

## birthday

`birthday(people, days)` gives the exact chance that at least two of the people share one of the equally likely values (365 days unless given). Pairs grow much faster than people.

## Error codes

`bad_prior`, `bad_likelihood_ratio`, `bad_p_e_given_h`, `bad_p_e_given_not_h`, `undefined`, `independence_not_stated`, `bad_ratios`, `bad_prevalence`, `bad_sensitivity`, `bad_false_positive_rate`, `bad_population`, `bad_priors`, `bad_claimed`, `bad_tolerance`, `bad_probability`, `bad_chances`, `bad_people` and `bad_days`.

## Limits

At most 50 items in a list, a population or number of chances of at most 1000000000000000, 400 people in the birthday problem, 1000000 values in it, and a probability for a match or coincidence of 1e-80 or more (or exactly 0). The chance of at least one match is computed with 200 digits and shown with 30 significant digits.
