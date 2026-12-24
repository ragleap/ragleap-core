# AI court: unverified new-hypothesis proposals

Status: **library only, not a model run**. Initial groundwork for issue #2290;
the orchestrator run loop (#2277) does not yet exist.

The strategy ladder selects reviewed strategies and the competing-hypotheses
matrix compares supplied marks. Neither invents new explanations. This
library validates the shape of proposed explanations and methods separately
from those operations.

## validate_proposals

`validate_proposals(proposals, known_texts)` takes two lists. The latter is
caller-supplied text of previously listed ideas (at most 200 strings).
Each proposal has exactly four fields:

- `kind`: `explanation` or `method`.
- `text`: the idea being proposed.
- `test`: how it could be tested.
- `refuted_if`: which observation would count against it.

All text is non-blank and printable, at most 500 characters per string.
There may be at most 10 proposals. Empty proposals mean no idea was proposed.
A duplicate of listed text, or a duplicate in the batch, is rejected after
Unicode NFC normalization, case folding and whitespace folding. This is
only a lexical duplicate check; it cannot decide whether two differently
worded ideas mean the same thing.

A successful response preserves order and returns copies of the records,
each labelled `status: hypothesis`. The caller cannot supply that label,
a claim, verdict, tool identifier, command, permission or budget field.
The library neither executes the test nor accepts proof. All text remains
untrusted data and must never be interpreted as an action or permission.

An invalid batch returns only `{"ok": false, "error": code}`, with
`bad_known_texts`, `bad_proposals`, `bad_proposal`, `bad_kind`,
`bad_text`, `already_listed` or `duplicate_proposal`.

## Integration and measurement still needed

A later reviewed loop would ask a passed-in role for proposals using the
current case and listed alternatives, then use this validator. A proposal
is only an idea: it must not be registered as a new strategy, treated as
evidence, or change the control rods, grants or approval process. The loop
must resolve authorized checks, record the decisions within proof-log
limits, and leave all claim admission and verdicts to existing proof gates.
No text here constitutes permission to contact anyone or run a tool.

Run the synthetic contract tests:

```
python -m pytest -q tests/test_court_hypothesis_proposals.py
```

These tests measure input validation, not falsifiability, correctness,
semantic novelty or model capability. The actual #2290 success rate requires
the known-answer experiment in #2292 / #2282; for each held-out case, count
correct explanations not originally listed, misses and invalid proposals.
Report the model, version, case set and all failures. A scripted proposal
does not count as a model finding.
