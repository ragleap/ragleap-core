# Court experiment kit (C6)

Stage C6 of the AI court (issue #1838, see ai-court.md). Plain code in `core/court/experiments.py`: **no network, no database, and no model of its own**. Known-answer cases (`benchmarks/court_cases.json`) are played through an executor the caller passes in, and scored in plain code. The court run (C4, #1836) and real runs (C7, #1839) are not built yet, so until then an executor is a test double or a caller's own wiring — this kit measures whatever is passed to it and does not pretend a fixture is a model. The five bundled cases are examples for running the kit, not a published result and not a claim about any model. Nothing calls it from the product yet; the command below is the way to run it.

## validate_case

`validate_case(case)` checks one benchmark case and returns it normalised, or `{"ok": false, "error": code}`; it never raises and never changes the caller's dict. A case looks like a case file (see court-ledger.md):

```json
{"id": "arithmetic-pencils", "title": "Pens in boxes",
 "question": "12 boxes with 7 pens each: how many pens?",
 "rules_of_proof": "computed from the evidence", "token_budget": 0,
 "evidence": [{"content": "12 boxes, 7 pens in each box.", "kind": "record", "reliability": "primary_record"}],
 "expected": {"verdict": "proven", "answer": "84",
              "answer_policy": {"units": ["pens"], "allow_unitless": true}}, "metadata": {}}
```

Rules: `id` is a stable slug of 1 to 64 characters (letters, digits, `-`, `_`, starting with a letter or digit); `title` and `question` are required; the kit accepts questions up to 5000 characters (including whitespace), but the executor may have a lower limit; `token_budget` is a whole number from 0 to 10000000 as in the ledger. An evidence item needs `content` (up to 50000 characters, never the same twice in one case, as in the ledger) and may say `kind` (a ledger kind) and `reliability` (a ledger tag). A `ref` (`E1`, `E2`, ... as in the ledger) may be given or is assigned the first free number in order; repeats and bad refs are refused. `expected` is required: `verdict` must be one of the court's verdicts and `answer` is an optional string. Unknown fields anywhere are refused, so a misspelled field cannot pass silently.

A case with a plain numeric `expected.answer` may optionally declare `expected.answer_policy` with exactly two fields: `units` (1–16 distinct, case-sensitive literal suffixes, 1–32 characters each, ASCII letters with optional single space, slash or hyphen separators) and `allow_unitless` (a boolean). Invalid policies are refused as `bad_answer_policy`; a text answer or no expected answer cannot have a unit policy. A policy is an explicit assertion by the benchmark author, not an inference by the scorer. The example accepts `84` and `84 pens`; `84 apples`, `84 Pens`, `not 84 pens`, `84pens`, and `84 pens or 85 pens` are wrong. For an hours case with `answer` `"4"` and units `["h", "hours"]`, `4 hours` is right and `240 minutes` is wrong. Set `allow_unitless` to `false` to require the stated unit. No unit conversions, approximate equality, semantic guesses, or extra answer text are accepted.

## validate_cases

`validate_cases(cases)` checks a set: an empty set is refused (`empty_cases`, so an empty suite can never produce a score) and a repeated case id is refused. It returns the cases normalised, in the order given; a run re-sorts them by id.

## load_cases

`load_cases(path)` reads a benchmark file — a JSON list, or `{"cases": [...]}` as in `benchmarks/court_cases.json` — and validates it. Case text is data: it is read as JSON and never run as code. A missing file is `bad_file`, unreadable JSON is `bad_json`.

## cannot_decide_executor

`cannot_decide_executor(case_input, config)` is a deterministic fixture, not a model: it answers `cannot decide` to every case, reports no tokens, and leaves a one-step trace saying no model is configured. It exists so the kit can be run and tested with nothing configured. A run through it scores only the cases whose expected verdict really is `cannot decide` — that is the honest result of not running a model, and the example below shows it rather than hiding it.

## run_experiment

`run_experiment(cases, executor, mode="single_agent", seed=0, config=None)` plays every case in case-id order through `executor(case_input, config)` and returns a machine-readable report (`court_experiment_report`, version 1) with the run configuration recorded. `mode` is `single_agent`, `review_panel` or `full_court`: a label for what the caller's executor stands for, recorded in the report; the kit itself starts no agents. `config` is recorded as given (record `model`, `provider`, `prompt_version` and the like there, so a run by someone else is auditable) except that `mode` and `seed` from the arguments always win.

`case_input` holds the case — id, title, question, rules of proof, token budget and evidence — **without its expected verdict, answer or answer policy**, which are never passed to the executor. The executor also never sees the case's `metadata`: that is benchmark-side bookkeeping (where a case came from, how hard it is meant to be), validated and kept with the case, but not execution input, so nothing benchmark-only can leak into a run. The executor gets its own copy, so it cannot change the case or the report by mutating what it was shown. Comparing the three modes is the caller's loop — one `run_experiment` call per mode with the same cases and seed — until C4 and C7 give the mode labels real executors; `compare_reports` (below) then diffs the saved reports.

The executor returns a dict with at least `verdict` (one of the court's verdicts). It may also report: `answer` (a string), `claims` (a list of `{"text", "evidence_refs"}`), `tokens_in` and `tokens_out` (whole numbers, 0 or more), `model` and `provider` (strings), and `trace` (anything JSON can write, saved into the report). Scoring, in plain code:

- `correct_verdict`: the verdict is the expected verdict. `correct_answer`: when the case expects an answer, the reported answer matches it exactly after folding case and spacing, or exactly as a well-formed number when both sides are numbers (`84` matches `84.0`, `Ana` matches `ana`). Numeric matching uses a whole ASCII scalar (integer, decimal, scientific notation within the existing bound, or plain integer fraction); comma grouping is allowed only for correctly grouped integers or decimals (`1,000` matches `1000`, but `8,4` and `8_4` do not match `84`). Under an explicit unit policy, only a complete scalar with an allowed suffix separated by whitespace (or an explicitly allowed bare scalar) is considered; units keep their case. Uncertainties stay wrong; meaning is not judged. When the case expects no answer, this is `null` and the case is not counted in the answer score.
- `unsupported_claims`: the reported claims citing no evidence. `wrong_citations`: the cited evidence ids — from claims, and `[E1]`-style citations in the answer text (read with the tokens module) — that are not evidence in the case.
- Missing is not zero: tokens or claims an executor did not report stay `null` in its case result, and a run total is `null` unless every scored case reported that field. An empty reported list is a real zero. Scores over an empty denominator are `null`.
- An executor that raises, or answers outside the contract, is an `error` case (`executor_error` / `bad_executor_response`, the exception message is not kept), counted apart and left out of the accuracy denominators; the run goes on. An error is not scored as a wrong answer. An executor can raise the typed `QuestionTooLong` from `core.court.experiment_errors` when it refuses the full question before execution. The real court executor accepts at most 400 characters after stripping surrounding whitespace (see [court executor](court-executor.md)); it refuses longer questions with `error: "question_too_long"` before opening a case, rather than truncating them. `summary.question_too_long` counts those explicit refusals as a subset of `summary.errors`, never within `scored` or the accuracy denominators. Other executors can still accept the full 5000-character case. Previously saved reports may not distinguish this refusal from other executor errors; no old errors are reclassified.

Reproducibility: cases run in case-id order whatever order they were given in; each case gets a `case_seed` in its config, derived from the run `seed` and the case id (SHA-256, first 8 hex digits), so an executor that wants randomness can use `random.Random(config["case_seed"])` without touching global random state. Same cases, same seed and a deterministic executor give the same report except `duration_ms`, which is measured per case and is never part of the reproducible claim. A seed does not make a real model deterministic across providers, versions or hardware; record the configuration (above) instead of trusting the seed.

## compare_reports

`compare_reports(before, after)` diffs two saved reports of the same cases — for example a `single_agent` run against a `full_court` run, or this week's run against last week's — and returns a `court_experiment_comparison`. Both inputs must be version 1 reports over the same case ids with the same expected verdicts, answers, unit policies and `answer_scoring_version`; reports of different suites are refused (`case_mismatch`), as are malformed reports (`bad_report`, naming the side). Scores are recomputed from the per-case results (new answer scores from the actual answer and policy, not stored answer flags), so a summary edited inside a saved file cannot move the comparison, and neither input is changed. New reports record `answer_scoring_version: 2` and `expected_answer_policy` per case (null when no policy applies, including on executor errors). Older reports without the scoring-version field are read as version 1 of the scoring rules, but are not compared to version 2; rerun both sides under the same rules. The outer report format remains version 1.

Per case it reports whether the verdict and answer changed and the outcome: `improved` when the verdict is correct after and was not before (an error becoming correct counts), `worsened` the other way, else `unchanged`. The summary carries those counts, the verdict and answer accuracies of both reports with their deltas (recomputed with the same missing-is-not-zero rules as `run_experiment`, so a delta is `null` when either side has nothing to divide by), the token totals with their delta (`null` unless every scored case in that report reported tokens), and the error counts. Both the per-case comparison flags and the summary counts `question_too_long_before` and `question_too_long_after` are recomputed from explicit refusal codes in the saved rows, not stored summaries. An older report with only generic errors therefore counts zero *explicit* refusals, not proof that all its questions fit. A named refusal that also reports a score, answer, verdict or tokens is rejected as malformed. A comparison is a description of two runs, never a claim that either run was a real model: publishing one still needs the method and the failures behind both reports.

## main

`python -m core.court.experiments benchmarks/court_cases.json --seed 1838 --output report.json` runs the bundled cases through `cannot_decide_executor` and prints the report, or writes it with `--output`. With no file it uses the bundled cases. With `--compare BEFORE AFTER` it diffs two saved report files instead of running. It exits 0 when the run or comparison happened and 2 when the inputs could not be used; a low score is a result, not a failure.

A genuine run of that command on the bundled cases (the measured total duration is left out; it changes every run):

```json
{"correct_answers": 0, "answer_accuracy": 0.0, "answer_total": 4,
 "correct_verdicts": 1, "verdict_accuracy": 0.2,
 "claims_reported_cases": 5, "unsupported_claims": 0, "wrong_citations": 0,
 "tokens_reported_cases": 0, "tokens_in_total": null, "tokens_out_total": null, "tokens_total": null,
 "total": 5, "scored": 5, "errors": 0, "question_too_long": 0}
```

That is 1 of 5 verdicts and 0 of 4 answers for an executor that answers `cannot decide` to everything, with token totals `null` because nothing reported tokens. Failures like these belong in a published result, not filtered out of it.

To measure a real executor, pass it in (for example one built on `tokens.run_ladder`):

```python
from core.court.experiments import load_cases, run_experiment

report = run_experiment(load_cases("benchmarks/court_cases.json")["cases"], my_executor,
                        mode="single_agent", seed=1838, config={"model": "...", "provider": "..."})
```

## Adding a case

Add one object to `benchmarks/court_cases.json` (or your own file): a stable `id` that will not be reused for a different problem, a `question` that can be answered from the `evidence` alone, and an `expected` verdict — plus an exact `answer` only when one string (or one number) is unambiguously right. For numeric answers, explicitly declare allowed unit suffixes and bare-number behavior only if justified by the question. Prefer cases whose answer is verifiable without judging meaning: exact arithmetic, a deduction, an ordering, which document says what, or too little evidence (`cannot decide`). No personal data, no confidential or copyrighted material, and nothing about real people. The expected answer is stored with the case but never shown to the executor.

## What this does not do

It does not run agents, a review panel or a court (C4), call a model (C7), store traces in a database or show a dashboard (C5, C8), or judge whether a supported claim is actually true — `unsupported` here means only that a claim cited no evidence, as in the ledger. It does not compare meanings, detect a correct answer in different words beyond case, spacing, exact numbers and declared unit suffixes, or test statistical significance. Those limits are the point of the early stages: a measured `cannot decide` is worth more than a confident guess.
