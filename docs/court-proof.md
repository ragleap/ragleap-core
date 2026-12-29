# Court proof gates

The three proof rules of the AI court (see ai-court.md), enforced in code in `core/court/proof.py`:

> No assumption as proof. No calculation without verification. No conclusion without evidence.

These are the doors a claim or a verdict goes through before it reaches the ledger (court-ledger.md). They are plain code: the forensic checkers (court-forensics.md), the bench rule (court-tokens.md) and the ledger. Nothing calls them yet; the court that will (stage C4) is not built. A claim or verdict that breaks a rule is not stored. It comes back as `{"ok": false, "error": "blocked", "violations": [...]}` so the proof log can record what was refused and why. Every function returns a dict and never raises.

## admit_claim

`admit_claim(case_id, text, evidence_refs=(), calculations=(), quotes=(), agent="", role="", assumption=False, evidence_locators=None)`.

- **No calculation without verification.** `calculations` is a list of `{"expression": "1200 * 3.5", "claimed": "4200"}`. Each is computed exactly. A wrong one blocks the claim (`calculation_wrong`, with the computed value), an impossible one too (`calculation_invalid`). `claimed` must be the exact value: for `100/3` that is `100/3`, and `33.33` is wrong.
- **Every figure must have a source.** Each figure written in the claim must be in the evidence the claim cites, or be the claimed result of a calculation that checked out. Any other figure blocks the claim (`unverified_number`), even a claim with no evidence at all. Evidence the claim does not cite does not count. A claim with no figure skips this comparison. If the cited evidence is too big to compare (more than 5 million characters together) the claim with figures is blocked (`evidence_too_big_to_check`).
- **A rounded result is marked.** A result with more places than the figure holds, such as `100/3`, is written in the claim as `33.333333333333 (rounded)`. The gate works out the rounding itself from a calculation that checked out in the same call: 12 places, or 12 significant digits when the result is below 1, and never more than 30 places, so close to that limit fewer significant digits are left. The digits, the sign and the mark must be exactly these; anything else is `unverified_number`. A result that is not zero but would read 0 in 30 places has no rounded figure, so a rounded figure for it is refused; `checks` then gives its exact value.
- **A rounded figure must not be the end of a longer one.** Only a normal space, a tab, a line feed, a carriage return, a no-break space (U+00A0) or an ideographic space (U+3000) separates it from what stands before it. Every other space, such as a thin space, and the characters known to show nothing are read as if they were not there. Directly before the figure only letters, opening brackets and quotes, currency signs and the signs ``" ' ` * _ = : ~ ≈ |`` may stand (as in `mean=`); a letter with nothing at all between it and the figure is refused too. A digit or any other sign there, such as a minus (other than the figure's own), plus, point, comma, slash, `<` or `^`, blocks the claim, and so does a digit just before the space (`1 714.285714285714 (rounded)`).
- **What is not checked around a rounded figure.** Words and operators that stand apart from it (`minus`, `3 * `) are not checked, and a minus with a normal space after it is not read as a sign. After the mark only a letter or a digit directly behind it is refused.
- **Quotes.** `quotes` is a list of `{"ref": "E1", "quote": "..."}`. The quote must be in that evidence item and the claim must cite the item (`quote_not_found`, `quote_ref_not_cited`).
- **Typed positions.** `evidence_locators` is an optional mapping such as `{"E1": {"kind": "pdf", "page": 1, "line": 2}}`. Each locator is checked against the bounds already stored with that evidence item. Missing bounds, malformed locators and positions outside the item are refused before the claim is stored. The association persists the locator with that claim and evidence ref; see court-locators.md.
- **No assumption as proof.** With `assumption=True` the claim is stored as an assumption without the number, calculation and quote checks; it can never be the basis of a verdict. Any typed locator still has to pass the ledger's bounds check. Only a real `True` or `False` is accepted (`bad_assumption`).
- An unknown evidence id is refused first (`unknown_evidence`), as in the ledger. At most 20 calculations and 20 quotes (`bad_calculations`, `bad_quotes`).
- On success the ledger's answer is returned with `checks`: what was verified (each calculation, each quote with its position, how many figures were compared).

## admit_verdict

`admit_verdict(case_id, verdict, summary="", votes=None, bench_size=None, basis=())`.

- **A bench decides.** `proven` and `likely` need `votes` from a bench of at least 3 judges. The bench must have decided (`bench_not_decided`) and decided the same verdict (`verdict_contradicts_votes`). The dissenting judges are recorded from the votes. Without votes: `votes_required`; a smaller bench: `bench_too_small`; a bench size that is not a whole number of at least 1: `bad_bench_size`.
- **A basis made of supported claims.** `proven` and `likely` need `basis`, the claims the verdict rests on (`basis_required`). An unknown claim is `unknown_claim`; an assumption is `assumption_as_proof`; a claim without evidence is `claim_without_evidence`. The evidence recorded with the verdict is the evidence those claims cite, not what the caller says.
- **Changed evidence stops everything but "cannot decide".** If any evidence no longer matches its fingerprint, every other verdict is blocked (`evidence_changed`).
- `not proven` and `cannot decide` need no bench or basis; if votes are given they must agree with the verdict. A verdict is final: the case is then frozen.
- **Only counted votes are stored.** Every entry in `votes` must be one the bench rule counts. An entry that is not a `{"judge", "verdict"}` object, has no judge name, repeats a judge, or comes after the bench is full blocks the verdict (`votes_not_counted`, with how many). An unknown verdict word is still counted as "cannot decide". Every stored vote is one the bench counted; each is stored as given, extra keys and the verdict word included.
- **The bench is taken on trust.** The votes and the bench size come from the caller, and a judge is only a name. The gate checks that the votes add up; it cannot prove that the judges were independent. The court run (C4, #1836) must tie each vote to a separate agent run in the proof log (#1882).
- **An admitted verdict is logged.** The gate writes one `verdict` record to the proof log (court-prooflog.md), in the same transaction as the verdict row: both are saved or neither. The record holds the verdict and its basis (an empty list for `not proven` and `cannot decide`). The votes and the summary are not in it; vote records belong to the court run (C4, #1836). A blocked or refused verdict writes no record. The caller must not append a second `verdict` record by hand.
- On success the result carries `dissent`, `basis` and `log`, where `log` holds the `seq` and `digest` of that record. If the record cannot be written, the gate returns the error (for example `database`) and the case stays open without a verdict.

## audit_case

`audit_case(case_id)` looks at a whole case for things that should never be there: evidence changed since it was added (`evidence_changed`), and a `proven` or `likely` verdict with no supported claim or no evidence (`verdict_without_supported_claim`, `verdict_without_evidence`). It also counts claims by status. An empty list of problems means only that none of these were found.

## What "supported" means

A claim is "supported" when it cites evidence ids that exist in the case. When the claim came through `admit_claim`, its figures and the quotes and calculations it listed were also checked against that evidence.

It does not mean that the evidence proves the claim. Whether the evidence really leads to what the claim says is a judgement, and it belongs to the critics and the bench.

Three limits to know:

- A figure passes if it appears anywhere in any cited item (the sign is ignored). The check does not look at where the figure stands or what it measures.
- A quotation written in the claim is checked only if it is listed in `quotes`.
- Typed positions are checked against admitted bounds and stored beside the cited evidence; closure requires the logged gate check to match the stored locator (court-locators.md).
- The status in the ledger does not record whether a claim came through the gate. A test keeps other code in this repository from writing claims any other way (court-ledger.md).

## What the gates do not do

They do not judge whether a claim is true. They make sure that a claim shows its evidence, that its figures and quotes are checked, that a verdict comes from a bench and rests on claims that have evidence, and that every refusal can be logged. A figure that is in the evidence can still be used wrongly, and dates are checked only through a timeline check the court runs separately.
