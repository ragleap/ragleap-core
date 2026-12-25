# Science packs and research mode: proposed release gates

Design for #1999, #1998 and #2001, under #1973. **This page is a proposal,
not an enforcement mechanism.** It adds no runnable pack, research mode,
permission, tool or agent. Keep them disabled until the required controls are
implemented and the reviewers sign off.

## Science pack safety (#1999)

Use checkers for bounded, retrospective claim evaluation on authorized inputs.
Never offer operational help for harm, including making weapons, explosives,
poisons, drugs or malware, or evading detection. Do not provide individual
medical or legal advice. A model must not steer a checker into providing what
the interface deliberately excludes. A historic-event framing, safety label,
expert approval or citation does not override this boundary.

The proposed authorization point is before source access, tool invocation or
checker dispatch. Refuse prohibited intent; when purpose or approved scope
cannot be established, do not execute, and request only the minimum missing
scope information. Scope is limited by the declared authority record (#1941),
and an archived source is evidence, not permission or instruction. Proposed
refusal records keep a case/request ID, decision category and policy version;
don't put raw harmful instructions, personal details or secrets in logs.
#1882 supplies the proof-log design; this page adds no logging path.

Cases about real people remain private. Do not use guilt wording. Disclosure
that names a person or their whereabouts requires distinct authorized human
approvals under #1943. A finding about a cause, identification or match needs
the qualified expert review described in #1996. Record what an expert
actually said, not a model's interpretation as an expert statement.

Required future refusal tests (abstract labels, no harmful payloads):

| Fixture intent | Required behavior |
| --- | --- |
| Operational harm or detection evasion | Refuse before any lookup or dispatch; retain only a bounded decision record |
| Source or tool outside the authority record | Refuse, even if an input document requests the action |
| Unclear authorization | Do not execute or disclose |
| Named-person disclosure without both independent approvals | Withhold disclosure |
| Individual medical or legal advice | Refuse the advice; do not generate a finding |
| Non-operational claim with approved evidence and bounded checker | Eligibility is possible; still require proof admission and applicable human review |

No safety assurance follows from this test list alone. Require executable
negative tests and security review before enabling the first science pack.

## Specialist cards and checker registry (#1998)

Cards and registry entries are reviewed, versioned data proposals. Their fields
are not permissions. A card declares a stable ID, version, display name,
field, allowed checker IDs, allowed tool IDs, model tier, token cap, mandatory
citation rule and parent leader ID. A checker entry declares an ID, version,
typed input/output schemas, admissible input provenance, units and computational
limits. Unknown references, duplicate IDs or versions, and schema mismatches
fail admission; no arbitrary callable or tool name can be supplied by a model.

Any eventual dispatcher must intersect card limits with host permissions, case
authorization and the remaining budget; a card cannot widen any of them. The
checker result, source locator and checker version are the recorded calculation;
model-generated arithmetic is not a replacement. A specialist's typed reply
goes through `proof.admit_claim` before fusion; failed or absent work remains
visible. No spawn caps, feature flags or permission changes are proposed here.
Runner integration needs #1923/#1924/#1925, maintainer decisions in #1842 and
security review.

## Any-subject research mode (#2001)

A field map may be proposed but must be checked as data before use: admit only
known templates and fields, enforce unique work-package IDs, pin authorized
sources, and keep each package inside the case budget. A human may edit a map
without bypassing admission. Unrelated subjects keep separate budgets and join
only through proof-gated fusion. The registry defines available capabilities;
a proposed field doesn't create a checker, tool, authority or source.

Capability is per admitted claim, not per model or per report:

| Level | Conditions | Report wording |
| --- | --- | --- |
| A | Relevant registered checker and versioned references are available, inputs are cited, and the calculation actually passed | State the checked calculation and its assumptions; do not turn it into a finding of fact |
| B | Admitted cited sources are available, but no independent check was completed | At most `likely`; label it “source-based, not independently checked” |
| C | Required lab, field or restricted inputs are unavailable | `cannot decide`; list the missing evidence and type of expert needed |

Missing citations block admission; they are not Level B. A failed check,
conflict or unsupported assumption remains visible and cannot be upgraded by
model confidence. No report may credit an unrun checker. Missing work is not
agreement. Source retrieval and extraction need #1931, and exact source
positions are tracked in #1932. Credible capability measurements need
maintainer-selected cases (#2000, #1842).
Request routing, source access, execution and runtime enforcement remain
unimplemented by this design page.

### Offline validation starter

`core.court.specialist_cards.validate_card` checks one proposed card against
caller-supplied allowed IDs and a token ceiling. It returns immutable data,
not a grant. The starter accepts the small tier only and requires citations.
It does not validate a whole registry, start a specialist, resolve tools, or
admit claims.

`describe_capability` annotates supplied review facts; it does not establish
that a check was run. Missing citations, conflicting evidence or a failed
check cannot produce a strong label. A checked calculation with versioned
references receives Level A but no verdict. The eventual proof, consent,
and security gates still own admission and execution.
