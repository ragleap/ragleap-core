# Expert statement proposal (#1996)

This synthetic-only record prototype retains supplied text alongside a case
and exact checker-result digest. It is not a persistent registry, access
control, credential check, signature verifier, disclosure approval, or an
expert finding. Never pass real names or statements to this prototype.

Before integration, agree on the private per-case storage and authorized
write/read roles with the maintainer. Bind to the canonical, admitted checker
result digest and preserve revisions as separate records, not overwrites.
Reporting must distinguish operator declarations from checker output. Do not
infer a credential, a signed opinion or a conclusion from the existence of
an output digest. For public disclosure, the independent roles and distinct
approvers in #1943 still apply; this prototype cannot satisfy that gate.

`CaseExpertStatements` groups synthetic declarations in an immutable,
in-memory snapshot, capped at 1,000 statements. Adding a declaration returns a new snapshot, leaves
earlier statements intact, and rejects another case's record. The exact
case/result lookup returns matching declarations in insertion order or
nothing on a mismatch, with the original text and its unverified provenance.
It is not a report integration or a decision about disclosure.
