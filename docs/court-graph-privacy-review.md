# AI Court cross-case graph: privacy review proposal

**Issue:** [RagLeap #1936](https://github.com/ragleap/ragleap-core/issues/1936)  
**State:** Design only. No approval, runtime, schema, migration, or data processing is implied.

## Recommendation

Do not build a cross-case index of people. Keep this capability off by default. If a security reviewer approves a prototype, limit it to tenant-internal references to explicitly admitted non-person artifacts, such as a cleared synthetic dataset or an organization-owned document version. A document can contain personal data; its hash and title can also expose associations. Do not assume that public, hashed, or redacted input is cleared for linking. Unsure means excluded.

Prohibit identifying or profiling people, alias resolution, address or IP linking, location inference, scoring people, and cross-tenant matches. Exclude private or mixed-sensitivity records, free-text entity discovery, inferred relationships, and any external connector, continuous monitor, or alert. Do not introduce graph reads or writes until reviewed.

## Authority and data handling

- Tenant opt-in is not permission to share across cases. Require authorization for both cases and each underlying artifact at read time; revoked or ambiguous access denies the read. A single-case viewer must not learn whether other cases or links exist.
- Each artifact association is only a proposed lead, not corroboration or evidence. Show provenance, freshness, and uncertainty to an authorized reviewer. It can enter a case only under that case's existing evidence admission, source grading, and human approval rules. No automatic verdicts, merges, or case updates.
- Use existing tenant retention and deletion policies. Withdraw a lead if a source changes, is revoked, expires, is erased, or is no longer authorized. Deletion must also cover derived links, caches, exports where controllable, and restored copies. Keep exports disabled for a prototype; any future export requires separate approval.
- Require auditable allow/deny and review outcomes. Record only minimal opaque IDs, outcome, and rule version, not artifacts or search text. Any unmet existing proof or custody dependency is a release blocker, not permission to add a workaround.
- Do not ship a prototype behind a default-off flag until the reviewer approves the threat model, controls, and synthetic evidence, and a maintainer explicitly approves the scope.

## Threat model and required reviewer checks

| Risk | Required observable result (synthetic only) |
| --- | --- |
| False association or common title | Similar titles in unrelated synthetic cases produce no link, confidence score, or allegation. |
| Stale source or authorization | Revocation, retention expiry, or a replaced source makes the former lead unavailable, including cached views. |
| Poisoned record | Unapproved, malformed, duplicate, or provenance-free records are not indexed, and cannot be promoted to evidence. |
| Cross-tenant leakage | The same synthetic artifact appearing in separate tenants does not disclose any link, existence signal, or count. |
| Cross-case authorization leakage | An actor allowed only one of two cases sees neither the link nor existence of the second case. |
| Personal or mixed-sensitivity content | Synthetic fixtures representing a name, alias, address, IP, location, or mixed content yield no linked lead. |
| Incomplete deletion or restore | An erased case or revoked source does not reappear through stale caches, exports, retries, or backup restoration. |
| Reviewer overconfidence | A matching synthetic document reference is explicitly marked a lead, never evidence or an attribution. |

## Review decision

Approve only this narrowed scope, ask for changes, or decline it entirely. Document unresolved evidence-admission, tenancy, retention, and audit dependencies before any prototype. Reviewer sign-off is still pending.
