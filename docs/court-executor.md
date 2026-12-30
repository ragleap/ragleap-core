# The court as an experiment executor

Status: **library only, nothing calls it yet** (#1838, #2000). `core/court/court_executor.py` plays each benchmark case of [the experiment kit](court-experiments.md) through [the run loop](court-run.md), so the court itself can be measured, not a separate script.

`make(callbacks, engine_check=True)` returns an executor for `experiments.run_experiment`. `callbacks` are those of [court roles](court-roles.md). Each case is written to the database as a real case: use a test database.

- A closed run with a short answer is reported as `proven` with that answer. Everything else is `cannot decide`.
- The run loop cannot say `likely` or `not proven`, so cases that expect those count as wrong verdicts.
- A run that stops with an error is counted as an error, not as an answer.

## Limits

Not run with a real model yet. A score on these made-up cases does not show accuracy on real problems.
