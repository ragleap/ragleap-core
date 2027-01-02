# Proposal: approval-gated ad and social publishing

**Status: proposed for decision and reviewer assignment, not implemented.**
[Issue #1801](https://github.com/ragleap/ragleap-core/issues/1801).
Do not start implementation or enable live posting before maintainers approve
the design. The existing [ad drafts and calendar](ad-drafts.md) remain
text-only; they do not send, store or spend anything externally.

## Proposed boundaries

- Keep drafting and scheduling separate from publishing. A calendar entry
  is never authorization to execute, and a clean draft is not a fact check.
- A future publishing feature would be separately disabled by default and
  enabled only by an authorized operator for an explicit tenant and account.
  Initially review one platform's official API and start with one post at a
  time; no browser automation, unofficial endpoints, or generic webhook
  bypass of this gate. No credentials or platform calls are needed for this
  proposal.
- An adapter may narrow the permitted operations: it receives only an
  immutable approved request and a host-mediated, account-scoped capability.
  It cannot choose arbitrary destinations, increase spend, fetch other
  secrets, or control approvals. Follow the
  [connector restrictions](../CONTRIBUTING.md#adding-a-connector-tool-or-integration);
  all external effects must use the central autonomy gate. In-process trusted
  code is not a sandbox.
- The gate must force a separate owner approval for every publish effect even
  in autonomous mode. A new campaign, edit, boost, recurring schedule, spend
  increase or retry with a different effect is a separate action; exclude
  them from the initial implementation. Assume no credential and no
  authorization unless explicitly recorded for the action.

## Approval and execution

Follow [existing exact-action approval bindings](approval-chats.md), extending
the binding as needed for the target platform/account, immutable draft revision
and content digest, operation, currency, maximum charge, policy/budget version,
expiry, tenant, and unique request identifier. Show the owner the actual
content, destination, maximum possible cost and current budget. A calendar or
an LLM cannot approve. Use the authenticated owner path, reject expired,
revoked, altered, replayed or mismatched requests, and re-read the policy before
dispatch. No platform write may occur if approvals, secrets, audit or the
budget ledger are unavailable. Re-check policy at the dispatch boundary and
serialize revocation/dispatch where practicable; once dispatch has begun its
remote outcome may no longer be reversible.

## Daily spend invariant (proposal)

Review a single explicit accounting scope: tenant + configured currency across
all enabled accounts/platforms, with an authoritative UTC day. Use integer
minor units, no floating point or implicit conversion. Unknown currency, cost,
fees or charge timing means refuse; no paid action unless the official
platform API actually supplies an enforceable, finite bound for the full
external charge (including relevant fees). Never infer safety from an
estimated cost or eventually consistent spend report.

For each day keep durable finalized spend and unresolved reservations. Check
that finalized spend + reserved upper bounds + new maximum charge <= daily
cap, then create a durable reservation atomically under a shared database
transaction/lock before dispatch. Include all workers, retries and account
adapters in that ledger. A duplicate request must not reserve or dispatch
twice. No cap is implied by an absent value; refuse and treat zero as no paid
spend. Cap reductions cannot erase outstanding liability and should block new
paid dispatch whenever the invariant cannot be satisfied. Posting without an
enforceable proof of zero external cost is not a free action.

| Outcome | Reservation/accounting |
| --- | --- |
| Refused before dispatch | Release only when there is durable evidence that no request crossed the boundary. |
| Confirmed completion | Settle to verified charge within the reserved upper bound; retain any unresolved liability. |
| Definitive no-effect result | Release only when confirmed by reliable provider evidence. |
| Timeout, disconnect, crash after dispatch or ambiguous result | Hold the full outstanding bound, mark outcome unknown, reconcile without another publishing write. |

Persist the action, budget reservation, and stable idempotency identifier
before dispatch. Require provider-side idempotency or a trustworthy
provider-side lookup for any automatic reconciliation; do not automatically
retry an uncertain write. A restart must recover the same reservation and
unknown state, not treat it as unspent. At UTC rollover, unresolved liability
must remain reserved against every day it can possibly affect; if charge
timing cannot be bounded, block new paid actions until authoritative
reconciliation. Do not let reset, deletion or retention silently free funds.

This only bounds spend issued through RagLeap, and cannot guarantee total
platform-account spend if other clients or already-running campaigns incur
charges. Unbounded/off-platform charges and continuously spending campaigns
are out of scope. If no adapter can enforce this invariant, keep paid
publishing disabled. Provider guarantees and platform-specific spend semantics
must be reviewed explicitly before enabling any adapter.

## Credentials and evidence

Keep credentials in host-managed secrets, separate per tenant/platform/account,
with the narrowest scope and rotation/revocation support. Never place tokens
in prompts, generated content, metadata, error messages, audit payloads or
repository settings. A credential replacement or policy change requires
revalidation and, where authorization changed, fresh approval.

Use the [audit event conventions](audit-log-lines.md). Proposals, approval
decisions and expiry, reservation/settlement, dispatch attempts, refusals,
unknown outcomes and reconciliation need durable correlation by tenant,
action/request ID, approver, account identifier, content digest, policy
version, currency, charge bounds, timestamps, and redacted provider receipt.
Record no tokens, raw sensitive content or unfiltered responses. Audit and
ledger retention must not eliminate unresolved spend evidence. Existing trust
limits remain; no claim of tamper-proof logs or exactly-once remote effects.

## Acceptance plan before implementation approval

The proposed behavior needs offline, fake-provider tests, then a separate
review of the selected official API's documented capabilities. No live
posting or spending is part of this design proposal.

- Disabled, missing/invalid configuration and unavailable ledger or audit
  storage never dispatch.
- Untrusted prompts, calendar entries, autonomous mode, stale approvals,
  changed content/target/amount/policy, wrong tenant/owner and replay never
  bypass per-post approval.
- Boundary amounts (below, at and above cap), zero cap, invalid currency,
  unknown cost, cap reduction and two workers competing for the last budget
  unit; assert the sum of spend and reservations remains within the cap.
- Idempotency and crash points before reservation, after reservation, during
  dispatch and before settlement; unknown status survives restart and UTC
  rollover, with no blind retries or budget release.
- Account-scoped secret isolation and redacted logs, including provider
  errors, and refusal on non-official API or unavailable hard charge bound.
- Draft/calendar regression: no write, no credentials, no budget reservation,
  even on a schedule date or with publish feature disabled.

## Decisions requested

1. Assign a reviewer and accept/reject the initial official platform and
   whether that platform supports enforceable cost bounds and reconciliation.
2. Confirm tenant/account authority, currency, UTC accounting scope and how to
   reconcile unknown effects; do not ship paid publishing until resolved.
3. Agree the central gate, persistence and audit boundaries, then review an
   implementation plan separately. Keep the feature disabled until the
   tests and provider constraints are demonstrated.
