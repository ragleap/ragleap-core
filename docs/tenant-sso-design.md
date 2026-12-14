# Per-tenant SSO: design and acceptance cases

**Proposal for security review.** [#1797](https://github.com/ragleap/ragleap-core/issues/1797) remains undecided. This document does not enable SSO in shared mode, change the schema, or modify `core/sso.py` or `core/oidc.py`. The default is off. The cases below specify future behavior; they have not passed against an implementation.

## Proposed defaults for review

- A single verified OIDC identity, keyed by **issuer and subject**, may be enrolled in exactly one tenant. The same email address is not proof of identity. An existing tenant's identity must never be moved or replaced implicitly.
- A separately named, default-off per-tenant SSO setting is proposed. The reviewer must also confirm deployment prerequisites: strict tenant context, RLS, and a restricted application role. No shared-mode legacy-provider or default-tenant fallback. Existing single-tenant SSO and API-key behavior stay unchanged.
- Tenant settings bind one approved OIDC configuration to that tenant. Provider configuration needs a distinct administrative permission and review; it cannot be derived from request data or token claims. Tenant administrators must not be able to override exact issuer or client validation, weaken verification, or cause discovery of unapproved endpoints.

## Login and callback trust boundaries

1. **Select before reading tenant data.** The login route names a tenant by canonical slug. The slug is a selector, not authentication. Resolve it using a narrowly scoped lookup that returns only the active tenant ID and whether tenant SSO is enabled. This is the only pre-scope metadata lookup; it must not return people, sessions, credentials, or another tenant's settings. Reject unknown, suspended, erased, disabled or ambiguous selectors. Set tenant context before opening tenant-scoped connections or reading provider settings. Do not default a missing selector, and never set tenant context from a header, query parameter, cookie, email domain, or token claim.
2. **Bind the transaction.** Persist a short-lived server-side login record under a random, single-use state. Bind it to the canonical tenant ID, the exact reviewed provider configuration revision, and the existing nonce and PKCE material. The callback obtains tenant context only from this record. For a callback without tenant context, review a narrow pre-auth state lookup/consume interface that cannot read identities or mint sessions. If the route also carries a tenant, require an exact match. Reuse the existing validation requirements for issuer, audience/client, signature, nonce, expiry, PKCE and deployment MFA policy.
3. **Match and issue inside the same tenant.** Require an active user and tenant-scoped identity lookup. If verified-email bootstrap is retained at all, restrict it to a pre-approved, unbound enrollment in this tenant and require a provider-verified email; never auto-create users or link across tenants. Subject binding must respect a database uniqueness constraint for issuer and subject across tenants, including simultaneous attempts. Check lifecycle and provider revision again before issuing a session. Session and user must carry the same canonical tenant, and subsequent requests derive scope from the stored session. Never retry in the default tenant.
4. **Fail closed.** Missing or stale state, scope lookup failure, tenant or provider mismatch, conflicting enrollment, invalid identity, storage failure, or suspend/erase before session issuance returns a generic denial and issues no session. Clear tenant context before a pooled connection is reused. Operational logs may record a safe reason and permitted tenant reference; never log tokens, state, verifiers, secrets or another tenant's existence. Suspension invalidates pending and existing sessions for that tenant. Erasure must remove or revoke them; reviewer must approve the identity-release/re-enrollment policy and retention before rollout.

## Separate option: multi-tenant enrollment

**Not enabled or proposed as part of the default.** If a future decision permits the same issuer and subject in multiple tenants, each enrollment must be intentional and separately verified. Review how to prevent cross-tenant account linking and a tenant admin enrolling another person's identity. Specify which existing sessions and enrollments are invalidated on suspension or erasure, which can survive in other tenants, and how revocation races are fenced. Require separate authorization, privacy and migration reviews; do not silently relax the global uniqueness rule.

## Acceptance cases for a future implementation

Run synthetic cases with two tenants A and B, deterministic trusted mock OIDC clients, and real disposable PostgreSQL with tenant RLS enabled. The application uses a non-owner, non-superuser, non-`BYPASSRLS` role. Use a separate verification connection only to compare fixture state. Assert response and session behavior, and inspect identity and session rows in both tenants. No live provider or real user data.

| ID | Setup and action | Required result |
| --- | --- | --- |
| SSO-01 | Shared mode, unset or off tenant SSO flag. Attempt tenant login. | Reject before provider discovery or tenant writes; existing single-tenant SSO passes its regression suite. |
| SSO-02 | Visit a valid tenant A login with B in incidental request fields. Follow with a valid A identity. | Tenant A chosen by approved slug; A settings read only after scope is set; only an A session is issued. |
| SSO-03 | Try an unknown, disabled, suspended, erased, or ambiguous tenant selector. | Generic denial; no settings, identity or session lookup outside allowed metadata and no provider request. |
| SSO-04 | An A login completes with a token representing a B-only identity. Test both matching and distinct email addresses. | Deny, no session, no creation or linking of a user in either tenant; B state untouched. Repeat symmetrically. |
| SSO-05 | Complete A's pending login using a B callback route or wrong provider/client configuration. | Deny before tenant identity lookup; no session in A or B. |
| SSO-06 | Use malformed, expired, missing, or already consumed state. Retry a previous successful callback. | Generic denial; no new session and no cross-tenant read; at most one session from one pending state. |
| SSO-07 | Exercise invalid signature, issuer, audience, nonce, expiry, PKCE or required MFA. | Existing OIDC checks reject; no identity binding and no session. |
| SSO-08 | Shared verified email across tenants with an unbound enrollment in B only; also test an unverified A email. | A does not read or link the B enrollment. No email bootstrap without a verified email and an authorized unbound enrollment in the selected tenant. |
| SSO-09 | Concurrent authorized enrollment attempts in A and B for the same verified issuer and subject. | At most one tenant owns the identity after both transactions. The loser receives generic denial; no second binding or session. |
| SSO-10 | Suspend/erase A or rotate A provider settings after a pending login exists. | Deny stale callback. Suspension/erasure also prevents reuse of A sessions. B stays unaffected. |
| SSO-11 | Reuse a pooled connection from a permitted A request for a rejected B login and force a tenant-scope or store failure. | No retained A/default scope, no user read without scope, and no session after failure. |
| SSO-12 | With an A session, request a B-owned fixture through normal authenticated authorization. | Session is resolved only to A; the B record is not returned or changed. |

Before enabling the feature, also review provider-configuration permissions, historical duplicate detection without automatic reassignment, session invalidation, upgrade/rollback with the new flag off, and staging results. No security claim or rollout until these cases are implemented and pass and the security reviewer signs off.

Related: [multi-tenant plan](multi-tenant.md) and [tenant row-level security](tenant-rls.md).
