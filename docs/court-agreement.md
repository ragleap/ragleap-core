# AI court: answer first, then verify by agreement

Status: **library only, nothing calls it** (issue #2460). `agreement.decide(problem, evidence, solvers)`:

1. Each solver (2 to 5) answers alone and sees no other answer. It replies with `formula` or `answer`.
2. An answer of `cannot decide` stands, even when a formula was filled in beside it. Otherwise code works out a formula of numbers with `+ - * /` and brackets (`forensics.calculate`); the model does no arithmetic.
3. All solvers must give the same value (equal numbers, or the same words). Then the state is `agreed`.
4. Anything else is `cannot decide`: a different value, no answer, a formula that cannot be worked out, a solver that fails, or all saying `cannot decide`.

With `revisers`, one review round follows when the first answers differ: each solver sees the others' formula and answer, without names, and replies again. A match is then `agreed after review`. It is weaker than `agreed`, because the solvers can copy each other's mistake, and it has not been measured with real models.

With `case_id` the outcome and each solver's value are noted in the proof log.

## Why

In small tests (court-first-real-model-runs.md) the loop that splits a problem into parts did worse than one model with a calculator, and requiring two models to agree gave no wrong answer on 18 cases but 11 `cannot decide`.

## Limits

Two solvers agreed on a wrong value in a later test, so more than two is better, and three can still be wrong together. Agreement is not proof. Solvers can share a mistake, and nothing shows that they are independent: two names can point to the same model. It checks no quote and no source. Those tests were small and were not run with this function.
