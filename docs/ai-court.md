# AI court (design)

Status: **design, plus stages C1, C2 and C3, the proof gates, the typed messages and the proof log (the case file and ledger, the forensic checkers, the token budget, the three proof rules, the message format and the proof log, see court-ledger.md, court-forensics.md, court-tokens.md, court-proof.md, court-messages.md and court-prooflog.md), and C6, the experiment kit (court-experiments.md)**. The review panel and the sub-agent runner it extends are built too. More of the court is built as libraries, most of them with a page of their own; for the n-agent method, the table of what is built and what is not is in the section "The n-agent method". The ledger, the checkers, the budget code, the gates, the message format and the proof log are plain functions that call each other but that nothing else calls yet. The rest, when built, is off by default (`COURT_ENABLED`), built in small stages, and each stage is a reviewed pull request. This page is not a security, legal or compliance claim, and it does not say the court solves cases.

## What it is for

A court of agents that works a hard question the way a careful investigation does, shows its evidence and its doubts, and can be measured. People who may use it: investigators, police, journalists, advocates, researchers. It extends the review panel (researcher, critic, judge, panel chair; see review-panel.md) with competing sides, evidence checks written as plain code, a bench of judges, token budgets and a full trace.

## Target levels

The target is intelligence-grade analysis. It is a target, not a claim. A level is claimed only after its backtest on known-answer cases passes and the results are published, failures included.

| Level | Adds | Issue |
|---|---|---|
| L1 | documents (text, PDFs, tables): cross-checks, timelines, exact mathematics | C2 #1834 (built, court-forensics.md) |
| L2 | internet research with archived sources and a credibility rating | C10 #1845 |
| L3 | audio, image and video evidence, with manipulation checks | C9 #1844, C13 #1848 |
| L4 | location and timeline reasoning that returns regions with probabilities | C12 #1847 |
| L5 | asks for the missing evidence and says what would change the verdict | C11 #1846 |

## The case file

A case file holds: the question; the rules of proof (what counts as established); the evidence items; the token budget; the owner and the tenant. An evidence item keeps its source, a content hash, a reliability tag (primary record, official report, reputable report, forum, unknown), who added it and when. Original files are never changed; every copy and every change is recorded (chain of custody, C13).

## The evidence ledger

- Append-only. Every claim made by any agent cites evidence ids.
- A claim with no evidence is stored as **unsupported** and cannot be used for a verdict. A claim citing an id that does not exist is refused.
- A claim made only from a web page or a document is marked as coming from untrusted content (taint rules of the sub-agent runner apply).
- A figure in a claim must appear in the evidence or be computed by a checker.
- "Supported" means the claim cites evidence that exists; it does not mean the evidence proves the claim (see court-proof.md).

## Roles

| Role | Job | Model or code |
|---|---|---|
| Clerk | splits the case into issues, sets budgets, decides how many agents to start | model, with code limits |
| Advocates | argue competing hypotheses; there are always at least two sides | model |
| Investigators | field check: search the given documents, archive web sources, ask for missing evidence | model plus tools, every action through the approval gate |
| Forensic checkers | exact arithmetic and units, statistics, timelines, quote and number checks | **plain code, no model** |
| Critics | attack each hypothesis: contradictions, unsupported steps, alternative explanations | model |
| Bench of judges | an odd number (3 or more) of independent judges; evidence only; majority with a recorded dissent | model, independent prompts or models |
| Chief judge | writes the verdict from the bench's votes and the ledger | model, checked by code |

## How a case runs

1. The clerk reads the case file and writes the issues to decide, with a token budget for each.
2. Advocates state their hypotheses and the evidence each relies on.
3. Investigators fill gaps; the forensic checkers verify every number, date and quote.
4. Critics attack; advocates may answer once.
5. The bench judges from the ledger only.
6. If the bench cannot decide, the court writes the list of missing evidence (what would change the verdict, why, where it might be obtained), stops, and waits for the user.
7. The chief judge writes the verdict. The trace is stored.

## The n-agent method

How many agents work on one case, and when they stop (#2058). The rules below are the design; the table says which parts exist in code.

1. **Fission.** The orchestrator splits the question into small work packages, each with one job for one specialist or worker. A small calculation is a job of its own, so that it is not skipped inside a bigger step.
2. **Three sides.** The advocates, the critics and the bench of judges each split and join their own work. The critics and the bench are outside the tree of the advocates, so no leader of the advocates can steer them.
3. **Cross-examination.** Critics ask typed questions about claims, and advocates must answer each one (see below).
4. **Fusion.** Results are joined, first within a side and then all together, only through the proof gates. Verdicts are not averaged; disagreement and dissent are kept.
5. **When splitting stops.** A package is split until it is closed, that is, until its work is checked and cited (see below).

| State | Parts |
|---|---|
| Built as libraries that no court run calls yet: | plans (`orchestrator.py`, `registry.py`), work packages (`packages.py`), the control rods (`rods.py`), cross-examination (`crossexam.py`), the closure criteria (`closure.py`), the strategy ladder (`strategies.py`), the proof gates (`proof.py`) and the proof log (`prooflog.py`), replication (`replication.py`) |
| Not built: | fusion (#1925), the court run (#1836), any model call |

Some of these libraries use each other, and `replication.py` has a command line of its own. A first slice of the run loop, `run.py` (court-run.md), calls the ledger, the proof gates, the proof log, `package_flow.py`, `registry.py`, `rods.py`, `crossexam.py`, `critic_proposals.py`, `strategies.py` `hypothesis_proposals.py` and `packages.py`; nothing calls it yet. `court_executor.py` (court-executor.md) runs the court on benchmark cases. `roles.py` (court-roles.md) builds the callbacks of a run from any listed models; nothing calls it either. `agreement.py` (court-agreement.md) asks several solvers and returns a value only when all agree; nothing calls it either.

**Cross-examination** (court-crossexam.md). A question names one claim and one of nine words such as `why` or `where`. The answer is exactly one of a citation with a locator, a calculation that checks out, or an admission. A question that is still open at the end makes its claim count as unsupported. "Advocates may answer once" means one answer for each question; the number of rounds is limited.

**Closed** (court-closure.md). A package is closed only when these five conditions hold. `closure.evaluate` reads them from the case file and the proof log, and gives every reason why a package is open:

| Condition | What it asks | The record that shows it |
|---|---|---|
| `figures` | every figure is in cited evidence or was computed | a `numbers` check of the proof gate with the count of the claim text |
| `citations` | every claim cites evidence with a locator | for each cited item a `quote` check, or a citation answer of the cross-examination |
| `questions` | no question of a critic is open | the question and answer records |
| `claims` | the conclusion follows from claims that passed the gates | the claim row is `supported` and no record downgrades it or asks for missing evidence |
| `replication` | an independent replication agrees, where the case requires one | the report of `replication.agreement`, passed by the caller; it is not in the log |

**Stop, split and join.** `closure.evaluate` only answers whether a package is closed. What follows from the answer is up to the caller:

- A closed package is never split further. A package of one checker call or one citation is never split further either. `package_flow.may_split` answers both questions; no code enforces the answer.
- A package that cannot close within its budget stops with "cannot decide" and the exact list of what is missing. Two functions return a record of this stop, and the caller writes it to the proof log. `packages.result` returns a result with the outcome `no_result` and the reason `budget`, without the list of what is missing. `package_flow.decide` returns the payload of a note with the list, at most 50 lines. Neither writes to the log. `resume.run_package` keeps a state `stopped` of its own, for a package whose step failed too often, which is another rule. A stop by a person is a `human` record that `rods.py` reads.
- Fusion of a side starts when all its packages are closed or stopped. No code enforces that yet (#1925).
- Fusion of the whole court starts when all three sides are done. No code enforces that either (#1925).

**Not accuracy.** On a real case nobody knows the true answer. Verification coverage and replication agreement are not accuracy. Accuracy is measured only on known-answer cases (#1838).

The word "closed" has several meanings in the code:

| Where | What "closed" means there |
|---|---|
| `closure.evaluate` | the five conditions hold for the log as read |
| `resume.run_package` | every step of the package ran and was saved; it is announced as `package.closed` |
| `observe.py` | nothing of its own: `Bus.resume_listener` passes `package.closed` on as a checkpoint event |
| `reuse.measures` | the event `package.closed` was seen, so this is not a count of verified packages |
| `orchestrator.next_step` | says `done`, not closed: a `check` or `message` record names each package |
| `crossexam.state` | the cross-examination ended |
| `ledger.close_case` | the case was closed without a verdict |
| `evidence_stop.py` | the search for missing evidence ended: all of it was admitted, the caller ended it, or a limit or an error did |

## Verdicts

**Proven**, **likely**, **not proven**, **cannot decide**. Wording is about the evidence ("supported", "not supported"), never "guilty" about a named real person. Confidence is not what the model says about itself: it is the measured accuracy of the same kind of verdict in the backtests (C6, #1838). A verdict always lists its evidence, its unsupported claims and the dissent.

## Mathematics and other checks in code

A model does not do arithmetic that matters. It proposes; code checks. The checkers use exact numbers (integers, fractions, decimals), a safe expression evaluator (never `eval`), basic statistics, a timeline checker (order, overlaps, impossible gaps), a quote checker (is this text really in that document) and a number checker. Each returns a result a judge can cite. Geospatial work (C12) is the same: the model proposes a method, code computes distances, bearings and error ranges on data that is in the ledger.

## Tokens

Token cost is a design goal, not a late fix:
- A budget per case, per role and per agent. A hard stop returns "cannot decide" instead of spending past the cap.
- Agents receive digests and **cited evidence ids**, not whole documents.
- Small models do routine work (extract, retrieve, compare). Only disagreement, low support or the final judgement escalates to a stronger model (C3, #1835).
- Early stop when the bench agrees; cache repeated sub-questions.
- The cost of every step is in the trace.

## How many agents

The sub-agent runner has hard limits today (see sub-agents.md): a child cannot start a child (depth 1); `SUBAGENT_MAX_CHILDREN` defaults to 3 and is at most 5 per run; `SUBAGENT_MAX_PARALLEL` defaults to 2 and is at most 4; `SUBAGENT_TREE_TOKENS` defaults to 30000 and `SUBAGENT_CHILD_TOKENS` to 8000; a parent waits for one child at a time. Two ways to build a court on that:
- **A. Children of one run** (ready today): the clerk's run starts up to 5 children. Good for a small court (two advocates, a critic, two judges).
- **B. A court controller in plain code** that starts several independent runs, each with its own children, and shares state only through the ledger. This allows "n agents" without changing the runner's limits, but needs a check by the security side of how runs are started (C4, #1836) and maintainer decisions on the limits (#1842).

No change to the runner is made without that review.

## Observability

Every step is a trace row: case, agent, role, tool or checker called, tokens in and out, cost, duration, result and the evidence ids it cited. Secrets are never stored in a trace. A finished case can be **replayed** from its trace without calling a model. Metrics: tokens per case, agents per case, verdict mix, disagreement rate, unsupported-claim rate. Later a view in the Agent runs tab and a Court tab (C5 #1837, C8 #1840).

## Threats and answers

| Threat | Answer |
|---|---|
| Instructions hidden in an evidence document or web page | evidence is untrusted text; taint rules; checkers never run content; every outbound action needs the gate |
| An agent invents a citation | the ledger rejects an id that does not exist; the quote checker confirms the text |
| A number that is wrong or made up | the number checker; exact arithmetic in code |
| One persuasive agent decides alone | independent bench, recorded dissent, "cannot decide" is a valid result |
| Cost grows without limit | budgets and a hard stop, early stop, small models first |
| A verdict that harms a real person | wording rules, human sign-off for any output that names a person or a place of a person, private by default (#1841, #1849) |
| Altered media or documents | chain of custody and manipulation checks that report scores and limits, never "fake" or "real" (C13) |

## Responsible use

Tools like this can expose victims or enable surveillance. The following is a
proposed release checklist for #1849, extending #1841. It does not describe
enforced controls. Do not enable public use while any item is unresolved.

- **Permitted material.** Require the operator to document the permitted
  purpose and authority to use the evidence. Public availability alone is not
  authorization. Prohibit covert tracking of private individuals and mass
  surveillance.
- **Private by default.** Keep sensitive cases and their exports private by
  default. Limit access to authorized case participants; redact unnecessary
  identifying details, especially for victims, witnesses and minors.
- **Human sign-off before disclosure.** Withhold any output that identifies a
  person or reveals their whereabouts until an authorized human reviews the
  evidence, redactions and intended audience. No approval means no disclosure.
  Sign-off does not override prohibited uses. Never label a named person guilty.
- **Accountability without a second evidence store.** Use access-controlled audit
  records for who requested what, when, and who approved or denied disclosure.
  Record restricted case and request references rather than copying raw evidence
  or sensitive prompts into general logs.
- **Retention and deletion.** Require a documented retention and deletion
  schedule per customer, covering evidence, derived data, exports, audit records
  and backups. Document legal holds and when expired data is removed.
- **Output notice and release review.** Put a plain notice on every output:
  "Research aid, not a finding of fact." Require qualified legal review for each
  country of use and verification of the controls before public release.

Proposed science-pack release gates, specialist cards and capability levels are
tracked in [Science packs and research mode](court-science-release-gates.md).
They are not implemented by that design.

## Not promised

Solving cases; replacing investigators, courts or experts; access to real forensic or field data; a guarantee against wrong verdicts; results on a real case before the backtests exist. For a long-unsolved case the honest output may be "cannot decide, here are the ranked possibilities and the data that would settle it".

## Stages

Epic #1831. C0 design (this page) #1832; C1 case file and ledger #1833 (built); C2 forensic checkers #1834 (built); C3 token budget and escalation #1835 (built); C4 court run on the runner #1836; C5 observability #1837; C6 experiment kit #1838 (built, court-experiments.md); C7 real small-model runs #1839; C8 dashboard Court tab #1840; C9 audio, image and video #1844; C10 web research #1845; C11 missing evidence #1846; C12 location and timeline #1847; C13 chain of custody #1848. The three proof rules #1883 (built). Typed messages #1880 (built, court-messages.md). Proof log #1882 (built, court-prooflog.md). The n-agent method #2058 (cross-examination and closure criteria built, court-crossexam.md and court-closure.md). Safety rules #1841 and #1849; decisions for the maintainers #1842; target #1843.
