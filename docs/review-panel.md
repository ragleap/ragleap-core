# Review panel: researcher, critic and judge

A group of roles that checks an important answer before anyone relies on it. A researcher answers, a critic attacks the answer, and a judge decides what survives. It works for research, for a numbers analysis and for a draft.

This helps an operator get a second look on high-stakes work. It does not make an answer correct. A person still reads the sources.

## Set it up

1. Sub-agents must be on (`SUBAGENTS_ENABLED=true`, see sub-agents.md). They are off by default, and until they are on these roles do nothing.
2. A new install has the four roles from the first start. An older install adds them with one call (admin role): `POST /review-panel/install`, or with the "Install the missing roles" button on the Review panel card of the dashboard's Employees tab. It adds only the roles that are missing and never changes a role that exists.

## How it runs

The panel chair is the parent run. It works in exactly three steps, one after another, with the delegate tool:

1. The researcher answers the question and cites its sources as [S1], [S2] (see research.md).
2. The critic receives the question and a digest of that answer. It first checks that every part of the question is answered; a part that is not answered is its first objection. It lists at most five objections, strongest first: a claim without a source, a source that does not support it, out-of-date facts, evidence on the other side, wrong numbers or units, a missing point, a misleading reading. For a draft it also looks for claims that cannot be proven, risky promises and privacy or legal risk. If it finds nothing serious it says so.
3. The judge receives the question, the digest and the objections. It marks each objection upheld, partly upheld or rejected, gives the final answer with the surviving citations, and ends with a confidence (low, medium or high) and the open issues. Confidence can be high only when no open issue remains. It adds no new facts and no new sources.

The chair then gives you the judge's answer, the confidence and the open issues. If a step fails or is refused, it says so and gives only what exists.

Every action of every step still passes the approval gate with that role's own limits, and text that comes back from a step is untrusted data for its parent.

## Limits

- A delegated task is at most 600 characters, so the steps pass a digest and not whole answers. Details can be lost.
- The default is three children per run, which fits the three steps exactly. A rebuttal round (the researcher answers the critic) needs `SUBAGENT_MAX_CHILDREN` of 4 or more (the largest allowed value is 5).
- Steps run one after another, not in parallel. It uses about three to four times the tokens of one answer, so use it for important questions.
- The critic and the judge are the same model as the researcher, so they can share its blind spots.
- Not verified end to end with a real model on real questions. The first run on your data is the test.

## See also

The AI court is a design for a larger court with competing sides, evidence checks in code, a bench of judges, token budgets and a trace: see ai-court.md. It is not built yet.
