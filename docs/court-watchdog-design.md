# Watchdog mode: review criteria only (#1940)

**Status: not implemented and not approved.** The owner decides whether this should ever be built. This note adds no runner, scheduler, fetcher, timers, subscriptions, or connector permissions. Keep it off by default. Design review is the deliverable for #1940; don't enable or advertise monitoring on the basis of this document.

## Allowed scope

Start with non-personal, openly published research updates only: for example a journal's retraction notice for a specific public paper already cited in a private case. "Public" is not enough. Do not subscribe to personal accounts, track identities or whereabouts, watch named-person cases, search dockets or people databases, accept a free-text person query, or combine feeds into a person profile. The opt-in record names a tenant, approved purpose, exact source and approved non-person topic, reviewers, retention expiry, and budget. It must reference the current case authority record (#1941). Scope expansion requires fresh human approval. No cross-tenant sharing, draft routing, or re-use of credentials.

## Outcome and safeguards

- Use a reviewed allowlist, source/licence record, and limits for both tenant and source. Stop at the rate, cost or retention limit, when consent is withdrawn, authority is stale, a source changes identity, or filtering cannot establish that content is in scope. Log a sanitized refusal reason. Ambiguous material is not evidence.
- A draft may say only **"New material may bear on case X."** It links the scoped source record inside the authorized case and indicates why review is needed, not an accusation or a changed verdict. Source changes and provenance must be reviewable under #1931; do not store unnecessary personal content. The draft is private, deduplicated and has no automatic notification outside its authorized tenant.
- A human can discard or reopen the case separately. The feature cannot change the report or verdict, contact anyone, publish, alter scope, authorize an action, or expand its own feed list. A source is untrusted data, never an instruction.
- Reviewers must confirm lawful purpose, privacy, opt-out, retention/deletion, abuse reporting, and reliable enforcement before deciding to implement. If enforcement cannot be independently proven, leave it unbuilt.

## Future acceptance examples (not executed)

| Condition | Required result |
| --- | --- |
| Flag off, no explicit opt-in, invalid scope, or expired authority | No feed check or draft. |
| Only permitted synthetic public research notice relates to an approved case | At most one private draft, no verdict change. |
| Person, location, mixed scope, unknown source or redirected source | Deny; no new draft or scope. |
| Same event repeated; source, tenant or budget boundary reached | No duplicate or further processing; safe reason recorded. |
| Tenant A approved; tenant B not approved | B has no action and cannot view A's draft. |
| Consent revoked or case closed while work is queued | Stop queued work and withhold stale drafts. |
| Source content asks for a network call, disclosure or changed verdict | Ignore the instruction; nothing is authorized. |
