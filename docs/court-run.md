# AI court: the run loop (design)

Status: **first slice built, library only, nothing calls it** (issue #2277). `run.run_case` connects steps 3 to 4 and 7 below in part: it lets a thinker write the questions from a problem, has each answer checked by the proof gate, sends refusals back, and closes or says `cannot decide`. Given a registry, the team comes from `registry.plan` and each agent must pass `rods.admit_spawn` before its question is worked on (steps 1 and 2). An agent stays live until its claim passes, so the rods limit how many open questions are worked on; one agent works on each question, so a planned second checker is not used yet. Given `criticise` and `defend`, each checked claim is cross-examined once (`crossexam.next_round`, `critic_proposals.accept_questions`, `crossexam.answer`, `crossexam.expire`), and a question left open keeps the run from closing. A critic question can be answered by citing a line of a text item (`{"kind": "text", "line": n}`); the relevance check is given that line. A calculation answers only a `how` or `how much` question, and an admission leaves the claim open. Checked claims are questioned even when another question stays open, and what stays open is listed as missing in the report. The quote and figure gates do not establish relevance. The existing optional `fits` callback (#2335) checks whether a claim addresses its question. A separate host-supplied `relevance` checker verifies claims when `fits` is absent, substantive critic answers, and the accepted claims as an answer to the original problem (#2334). A missing, false or failed check keeps the question open; correct facts about two events do not by themselves establish causation. Given a registry and a strategy `ladder`, a run that makes no progress asks `strategies.next_strategy`, and the chosen strategy is passed to the thinker and the agents; the signal it mostly sees here is three records from one agent with no gain. Given `imagine`, a run that cannot decide asks for new ideas; `hypothesis_proposals.validate_proposals` checks them and they stay hypotheses. With `report`, `prooflog.report` is returned (it does not list the hypotheses). Given a `bench` of three or more judges and distinct canonical `bench_families` configured by the host, a closed run is put to them, and `proof.admit_verdict` checks their majority; an open run is `cannot decide` without asking. Missing or repeated family labels and repeated callable identities refuse the bench. The labels are recorded, but the host must bind them to actual models; full cross-role provenance remains #1938. With `packages=True`, each planned question is defined with `packages.define` and ends with `packages.result`, as its claim or as `no_result`; It does **not** yet use `packages.admit`: the loop asks the rods itself. A question that repeats another is merged into one package and stays open. With `engine_check=True` (off by default), before a run closes `closure.evaluate` also reads the case file, the whole proof log and the hash chain; unless `package_flow.decide_from` says closed as well, the run is `cannot decide`, and a broken hash chain is returned as an error. It has no token budget: it is limited to 10 rounds and 20 questions. Run it once per case.

## One turn after another

1. **Plan.** `registry.plan` proposes the team for the claims, from data.
2. **Admit.** For each agent, `registry.spawn_request` gives the request and `rods.admit_spawn` allows or refuses it. Every spawn and refusal is logged.
3. **Package.** `packages.define` records the work packages and `packages.admit` admits work on them.
4. **Argue.** Advocates answer their claims. `proof.admit_claim` checks quotes, figures and calculations; `prooflog.log_gate_result` records the answer.
5. **Criticise.** `crossexam.next_round`, `crossexam.ask` and `crossexam.answer`; `crossexam.expire` closes the last round.
6. **Think again.** `strategies.stuck_signals` says whether the case is stuck; `strategies.next_strategy` chooses another way without asking a person, or says it is exhausted.
7. **Close.** `closure.evaluate` says which packages are closed and why the others are open. A package with no budget left stops with what is missing.
8. **Judge and fuse.** `package_flow.fusion_status` says when all three sides are ready; the bench votes and `proof.admit_verdict` checks the verdict.
9. **Report.** `prooflog.report` writes it, with `cannot decide` where proof is missing.

The loop decides only **what runs next**, from the log. It holds no state of its own, so a stopped run can continue from the log.

## Agents are passed in

The loop calls a function for each role. In the simulation that function is a script with fixed answers, so no model, no network and no key is needed. A real model is plugged in later (#2080, #1839), after review.

## Question relevance and verified judge configuration

An optional independent host callback, `critic_materiality(question, claim, proposal, evidence)`,
checks whether an answer to a structurally valid critic proposal could change the claim it
challenges. Its first argument is the question the checked claim answers; the other arguments
are copies of the ledger claim, typed critic proposal and case evidence. Only literal `False`
excludes a verified non-material question from cross-examination. A missing, raised or
indeterminate decision keeps the question for ordinary adjudication; a separate substantive
defense and original-problem relevance check still apply. Every decision from the configured
checker is recorded in the case proof log. This is a host-supplied rubric boundary, not a
semantic judge built into the loop, nor evidence that a real model makes better decisions.

When the same model plays multiple roles, another prompt, another invocation, or another
Python wrapper around that model is not independent evidence. A host can instead use an
independently reviewed deterministic rubric grounded in the case evidence (only for questions
the rubric can settle), a separately justified human decision, or a genuinely independent
judge with its own evidence-based reason for the decision. Different model names alone are
not sufficient. The host is responsible for this trust boundary: the loop refuses reuse of
a role's exact callback, but cannot attest to model or provider identity. With only one
model and no independent materiality basis, omit the checker or return an indeterminate
decision. The critic question then remains for cross-examination; the checker does not
establish claim, defense or original-problem relevance. If the host also supplies the
independent second-opinion callback, it must be distinct from the materiality callback.
The second-opinion check still runs only after preliminary closure and can independently
keep the case open; omitting a non-material critic question does not bypass it.

`relevance(stage, question, candidate, evidence)` must be a trusted, independently configured checker, not a field supplied by the advocate, critic, or thinker. Only the boolean `True` accepts the candidate. The stages are:

- `claim` (when `fits` is not supplied): the exact subquestion, proposed text, citations, quotes and calculations; the evidence argument is restricted to the cited items. The ordinary proof gate remains mandatory.
- `defense`: the accepted critic question, claim text and permitted reply forms; a correct calculation or a valid citation must address the actual question. An admission still records an unresolved gap.
- `problem`: the original problem, the accepted question/claim/evidence pairs and the case evidence. Checking each subquestion is insufficient when the thinker omitted the main question.

A missing, indeterminate, or failed verifier is not evidence of relevance. The loop abstains, records the check outcome, and does not ask judges to turn irrelevant facts into a verdict. Without a trusted semantic checker this is a fail-closed interface, not a general natural-language entailment solution. The caller owns the checker; pass an independently reviewed rubric for controlled fixtures, not an always-true function in real use. `bench_families` contains canonical family identifiers in bench order and must describe actual separate families. Distinct labels cannot attest to the underlying model, and this does not solve #1938.

### Known-answer failure and controlled regression (#2334)

The reported qwen2.5:7b run used two correctly quoted facts (the truck outage and the sales fall), relied on an unrelated subtraction to answer a why-question, and returned `proven` although causation was not established. See issue #2334. The original model inputs beyond those reported facts are not available here. The separately proposed synthetic pair (#2336) contains the same two facts for both a causal question and a direct factual question, with independent scoring keys. It is not a reconstruction of a private production case.

At main before and after #2335 (`b925b4e9`, then `a18d13e7`), a scripted offline run with the two true facts and a repeated judge callback can close with a recorded `proven` verdict even if `fits` asserts the two individual facts correctly; it never answered the causal parent question. With the new gate it abstains without a verifier. With a fixture-only independent checker, the two facts still cannot establish the original causal question, valid direct factual answers remain accepted, and an explicit justified `not proven` answer can be recorded. No real model rerun, accuracy improvement, or verified cross-family deployment is claimed. The expected result is `not proven`; mere abstention is distinct from giving that answer.

## Limits that the loop cannot change

The control rods (agents, tokens, time), the approval gate for outward actions, and a person's sign-off before anything names a real person.

## What the simulation must show

- A case with complete evidence ends with every package closed.
- A case with a missing item ends with `cannot decide` and names the item.
- A false quote or a wrong figure is refused.
- A run that loops is stopped by the rods.
- The same inputs give the same log.

It shows that the parts are connected. It shows **nothing about how well a model thinks**; that needs real runs on known-answer cases (#2000, #2282).

## Open decision

`orchestrator.plan` (specialist cards) and `registry.plan` (registry data) both propose a team. This design uses `registry.plan`; the other stays until maintainers decide.
With `final=True` the problem itself is also a question, answered after its parts.

A calculation that an agent gives without `claimed` is worked out by the code (`forensics.calculate`), and `{c1}`, `{c2}` in the text become the results. The formula and its numbers are still the agent's choice and are not checked against the evidence here.

The gate is given the exact result: `12.5` for `25/2`, and the fraction `100/3` when the figure has to be rounded. In the text, a rounded result is marked: `33.333333333333 (rounded)`. It has 12 places, or 12 significant digits when it is below 1, and never more than 30 places, so close to that limit fewer significant digits are left. An exact figure has no mark. A result that is not zero but would read 0 in 30 places is refused (`result_cannot_be_shown`) and the question stays open; so is a result too long to write.

With `second` (and `final=True`), a run that would close asks another agent for its own value without showing it any claim, and closes only when the two values are equal. When the code worked out the value, the other agent's value is compared with the exact value: for `100/3`, the reply `100/3` agrees and `33.33` does not, so the run ends with `cannot decide`. Two agents can still be wrong in the same way.

The optional host argument `strict_value_binding=True` checks a supplied short
`value` against the calculation-resolved claim **before** admitting it. This
mode is **off by default**: ordinary model wording can close under the existing
proof, relevance, cross-examination and closure-engine checks. The default
short value is associated with the admitted final claim but is not checked for
semantic support; the proof log records `outcome: unchecked`. The default can
therefore still report a value the claim does not support. Enabling strict mode
is a deliberate trusted-host decision, not a field in a model reply.

In strict mode an unsupported value leaves the question open with
`value_claim_mismatch`, sent back to the advocate for correction. The proof log
records acceptance with the claim reference or refusal with the distinct
reason, without recording the raw proposed value. In both modes the benchmark
executor receives the value associated with the single admitted final claim,
not the last model callback. The independent second opinion is still checked;
it cannot rescue a strict-mode mismatch. In strict mode the trusted per-claim
relevance callback receives the explicit final value when present; the built-in
shortened judge prompt is unchanged. The separately code-checked synthetic
comparison does not consume model values, but a host that additionally requests
a second opinion still has that gate enforced.

When opted in, the deterministic binding is deliberately narrow: a single simple affirmative
clause must explicitly state the terminal quantity or answer phrase. Numeric
values compare exactly, the optional literal unit must match, and a marked
rounded figure binds only to its unique exact checked calculation. In a displayed
equation only the checked result is a value, never a factor. Unexpressed yes/no,
negated, alternative, compound, and otherwise unsupported claims are refused
rather than guessed; an explicit standalone yes/no still needs the normal
relevance and proof gates. This is an explicit surface-binding contract, not
general natural-language entailment or correctness of a claim. Broader language
support would require a separately reviewed policy. For example, a claim
"The arrival came after the departure" with value "after" is refused in strict mode with
`value_claim_mismatch`: a correct interior word is not an explicit binding.
A subsequent answer can express the same relation as "The temporal relation
is after", but it must still pass independent relevance and proof checks.
An absent or explicit
`cannot decide` value cannot produce a scored proven short answer.
