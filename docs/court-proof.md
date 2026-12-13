# Court proof gates

The three proof rules of the AI court (see ai-court.md), enforced in code in `core/court/proof.py`:

> No assumption as proof. No calculation without verification. No conclusion without evidence.

These are the doors a claim or a verdict goes through before it reaches the ledger (court-ledger.md). They are plain code: the forensic checkers (court-forensics.md), the bench rule (court-tokens.md) and the ledger. Nothing calls them yet; the court that will (stage C4) is not built. A claim or verdict that breaks a rule is not stored. It comes back as `{"ok": false, "error": "blocked", "violations": [...]}` so the proof log can record what was refused and why. Every function returns a dict and never raises.

## admit_claim

`admit_claim(case_id, text, evidence_refs=(), calculations=(), quotes=(), agent="", role="", assumption=False)`.

- **No calculation without verification.** `calculations` is a list of `{"expression": "1200 * 3.5", "claimed": "4200"}`. Each is computed exactly. A wrong one blocks the claim (`calculation_wrong`, with the computed value), an impossible one too (`calculation_invalid`).
- **Every figure must have a source.** Each figure written in the claim must be in the evidence the claim cites, or be the claimed result of a calculation that checked out. Any other figure blocks the claim (`unverified_number`), even a claim with no evidence at all. Evidence the claim does not cite does not count. A claim with no figure skips this comparison. If the cited evidence is too big to compare (more than 5 million characters together) the claim with figures is blocked (`evidence_too_big_to_check`).
- **Quotes.** `quotes` is a list of `{"ref": "E1", "quote": "..."}`. The quote must be in that evidence item and the claim must cite the item (`quote_not_found`, `quote_ref_not_cited`).
- **No assumption as proof.** With `assumption=True` the claim is stored as an assumption without these checks; it can never be the basis of a verdict. Only a real `True` or `False` is accepted (`bad_assumption`).
- An unknown evidence id is refused first (`unknown_evidence`), as in the ledger. At most 20 calculations and 20 quotes (`bad_calculations`, `bad_quotes`).
- On success the ledger's answer is returned with `checks`: what was verified (each calculation, each quote with its position, how many figures were compared).

## admit_verdict

`admit_verdict(case_id, verdict, summary="", votes=None, bench_size=None, basis=())`.

- **A bench decides.** `proven` and `likely` need `votes` from a bench of at least 3 judges. The bench must have decided (`bench_not_decided`) and decided the same verdict (`verdict_contradicts_votes`). The dissenting judges are recorded from the votes. Without votes: `votes_required`; a smaller bench: `bench_too_small`; a bench size that is not a whole number of at least 1: `bad_bench_size`.
- **A basis made of supported claims.** `proven` and `likely` need `basis`, the claims the verdict rests on (`basis_required`). An unknown claim is `unknown_claim`; an assumption is `assumption_as_proof`; a claim without evidence is `claim_without_evidence`. The evidence recorded with the verdict is the evidence those claims cite, not what the caller says.
- **Changed evidence stops everything but "cannot decide".** If any evidence no longer matches its fingerprint, every other verdict is blocked (`evidence_changed`).
- `not proven` and `cannot decide` need no bench or basis; if votes are given they must agree with the verdict. A verdict is final: the case is then frozen.
- On success the result carries `dissent` and `basis`.

## audit_case

`audit_case(case_id)` looks at a whole case for things that should never be there: evidence changed since it was added (`evidence_changed`), and a `proven` or `likely` verdict with no supported claim or no evidence (`verdict_without_supported_claim`, `verdict_without_evidence`). It also counts claims by status. An empty list of problems means only that none of these were found.

## What the gates do not do

They do not judge whether a claim is true. They make sure that a claim shows its evidence, that its figures and quotes are checked, that a verdict comes from a bench and rests on claims that have evidence, and that every refusal can be logged. A figure that is in the evidence can still be used wrongly, and dates are checked only through a timeline check the court runs separately.
