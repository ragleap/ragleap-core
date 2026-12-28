# Internal security self-review checklist

**Status: a repeatable preparation checklist, not a completed security
review, independent audit, certification, or legal opinion.** A checklist
item is complete only when the reviewer records the repository commit,
the evidence examined, and any remaining gaps.

Use this before a release or after a material change to authentication,
tenant isolation, file handling, outbound requests, or stored data. Keep
the review scoped to the exact commit and packages examined. Do not publish
security-sensitive reproduction details; follow [`SECURITY.md`](../SECURITY.md)
for private reporting.

## Review record

Record these details with each completed review:

- Review date and repository commit
- Reviewer and packages or services included
- Commands, scanner names, and versions
- Findings with severity, affected path, and evidence
- Follow-up owner and status for each finding
- Areas not reviewed and why

## Dependency inventory

- [ ] Enumerate every dependency manifest and lockfile in the reviewed scope.
- [ ] Run the project's supported dependency audit against each applicable
  lockfile; record the command, scanner version, and result.
- [ ] For each finding, record the affected package and range, severity,
  available fixed version, and whether the fix is compatible with the package.
- [ ] Check that runtime and optional dependencies are both represented.
- [ ] Re-run the relevant package tests after dependency changes.
- [ ] Keep unresolved findings visible; do not treat an unavailable scanner or
  an unscanned lockfile as a clean result.

## Secret handling

- [ ] Identify where credentials enter the application, including environment
  settings, configuration files, CI settings, and user-supplied connection
  values.
- [ ] Trace each credential to the client that uses it and verify that it is
  not written to source-controlled examples, logs, errors, audit records, or
  generated reports.
- [ ] Check that examples use unmistakable placeholders and do not resemble
  working credentials.
- [ ] Review exception handling and request logging for accidental disclosure
  of authorization headers, connection strings, or provider responses.
- [ ] Confirm that rotation and revocation steps are documented for credentials
  that can leave the process.

## Input validation and resource limits

- [ ] List externally reachable entry points and the data each accepts.
- [ ] Verify type, encoding, length, and allowed-value checks before parsing or
  processing.
- [ ] Verify byte, item-count, recursion, and time limits for files, archives,
  network responses, and structured requests where applicable.
- [ ] Check path, URL, host, and redirect handling at every boundary that can
  reach the filesystem or network.
- [ ] Add focused tests for malformed and oversized input, boundary values, and
  fail-closed behavior; confirm each test fails when its guard is deliberately
  removed.

## Authorization and tenant isolation

- [ ] Trace identity and tenant values from authenticated boundaries to every
  read and write.
- [ ] Confirm that authorization checks are not replaced by caller-supplied
  identifiers, hidden UI controls, or logging.
- [ ] Run cross-tenant read, write, and delete tests for changed data paths.
- [ ] Verify that a missing or invalid scope fails without revealing another
  tenant's data.

## Logs, retention, and deletion

- [ ] Inventory persisted records, audit fields, derived data, caches, and
  backups touched by the change.
- [ ] Confirm that logs omit secrets and avoid retaining raw user content unless
  the behavior is explicitly documented.
- [ ] Record which retention and deletion controls exist, which do not, and
  whether deletion covers derived records and backups.
- [ ] Verify the operator documentation matches the tested behavior.

## Close-out

- [ ] Record findings and tested fixes against the reviewed commit.
- [ ] Report exploitable or secret-bearing findings through the private process
  in `SECURITY.md`, not in a public issue or pull request.
- [ ] State plainly that this internal checklist does not replace an
  independent security assessment or a legal review.

This checklist is tracked by issue #176. It does not itself report that any
review has been performed or that the repository has passed one.
