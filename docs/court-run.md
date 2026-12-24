# AI court: the run loop (design)

Status: **first slice built, library only, nothing calls it** (issue #2277). `run.run_case` connects steps 3 to 4 and 7 below in part: it lets a thinker write the questions from a problem, has each answer checked by the proof gate, sends refusals back, and closes or says `cannot decide`. Given a registry, the team comes from `registry.plan` and each agent must pass `rods.admit_spawn` before its question is worked on (steps 1 and 2). An agent stays live until its claim passes, so the rods limit how many open questions are worked on; one agent works on each question, so a planned second checker is not used yet. Given `criticise` and `defend`, each checked claim is cross-examined once (`crossexam.next_round`, `critic_proposals.accept_questions`, `crossexam.answer`, `crossexam.expire`), and a question left open keeps the run from closing. A citation answer is refused for now, because the run gives the evidence no bounds; an admission works, and a calculation answers only a `how` or `how much` question, so a `why` question stays open. Checked claims are questioned even when another question stays open, and what stays open is listed as missing in the report. Given `fits`, a claim reaches the proof gate only when `fits` says that it answers its question; that check is one more judgement, which can be wrong. The gates themselves check quotes and figures, **not whether a claim answers its question**: a real-model run has recorded a verdict on claims that were true but did not. Given a registry and a strategy `ladder`, a run that makes no progress asks `strategies.next_strategy`, and the chosen strategy is passed to the thinker and the agents; the signal it mostly sees here is three records from one agent with no gain. Given `imagine`, a run that cannot decide asks for new ideas; `hypothesis_proposals.validate_proposals` checks them and they stay hypotheses. With `report`, `prooflog.report` is returned (it does not list the hypotheses). Given a `bench` of three or more judges, a closed run is put to them, and `proof.admit_verdict` records their majority; an open run is `cannot decide` without asking. Nothing proves that the judges are independent. With `packages=True`, each planned question is defined with `packages.define` and ends with `packages.result`, as its claim or as `no_result`; It does **not** yet use `packages.admit`: the loop asks the rods itself. A question that repeats another is merged into one package and stays open. It has no token budget: it is limited to 10 rounds and 20 questions. Run it once per case.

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
