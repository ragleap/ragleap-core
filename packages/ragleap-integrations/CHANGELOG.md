# Changelog

All notable changes to `ragleap-integrations` are documented here. Format
loosely follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Fixed

- `McpClient` now takes its own copy of the configuration (servers, tokens,
  allowlist, policy and limits) at construction (pull request 2576, by AmDeep).
  Behaviour change: editing the original config or policy afterwards, for
  example removing a `pre_approved` entry, no longer affects an existing client.
- MCP JSON replies nested more than 256 levels are handled as bad responses on
  every Python version, and tool schemas nested more than 64 levels are skipped
  (pull request 2578, by AmDeep; the fixed reply limit was added on merge).
- The HTTPS transport now refuses invalid timeouts and response-size limits
  before DNS resolution (pull request 2616, by AmDeep).
- `RateLimit` now refuses a `per_seconds` that is NaN, infinite or too large for
  a float, with `McpConfigError` (pull request 2488, by AmDeep).
- `McpConfig` now checks limits by type (pull request 2489, by AmDeep):
  `max_result_chars`, `max_description_chars`, `max_schema_chars` and
  `max_response_bytes` must be positive integers, and `total_timeout` and
  `op_timeout` must be finite positive numbers. Behaviour change: a whole-number
  float such as `4000.0` was accepted for the four size limits before and is
  now refused.

## [0.5.1] - 2026-12-10

### Changed

- Documentation correction (2026-11-14): the README "Known limitations" of
  0.4.0 and 0.5.0 says that `Tool.call` in ragleap-tools 0.4.0 cannot take an
  argument literally named `self`. That is true of ragleap-tools 0.4.0 only.
  ragleap-tools 0.4.1 made `self` positional-only (its changelog, Fixed), and
  this package requires ragleap-tools>=0.5.1. Observed on 2026-11-14 with the
  published wheels: 0.4.0 raised `TypeError` for such an argument ("got
  multiple values for argument 'self'") and 0.5.1 passed it to the handler.
  The README is corrected here; the published 0.4.0 and 0.5.0 files cannot be
  edited.

- Correction of the entry above (2026-11-15): as first merged, it said the
  fix came in ragleap-tools 0.5.0. That was wrong: the ragleap-tools changelog
  lists it under 0.4.1 (2026-10-10). Observed on 2026-11-15 with the published
  0.4.1 and 0.5.0 wheels (Python 3.10.12 and 3.12.3): both passed an argument
  named `self` to the handler.

- Package metadata: the classifiers now list Python 3.13, 3.14 and 3.15. CI has
  run this package on Python 3.10 to 3.15 since 2026-11-27, and every run on the
  merge of pull request 1767 succeeded (observed 2026-12-09).

### Fixed

- The public-address check (`resolve_public`) accepted some IPv6 forms that
  carry an IPv4 address. Before this change it accepted NAT64 addresses
  (`64:ff9b::/96`) that wrap a private, loopback or link-local IPv4 address
  (for example `64:ff9b::7f00:1`) and the deprecated IPv4-compatible range
  `::/96` (for example `::127.0.0.1`). A NAT64 address is now judged as the
  IPv4 address it wraps, and `::/96` is refused. Observed with the check
  itself on Python 3.10, 3.12 and 3.13. No attack was demonstrated, and the
  change was not tested on a real NAT64 network; it matters only if a name an
  attacker controls answers with such an address and the host network routes
  NAT64. The fix was contributed by jay23606 (pull request 1734) for issue
  1545.

- Two behaviour changes that go with it. A 6to4 address (`2002::/16`) that
  wraps a PUBLIC IPv4 address was refused before and is accepted now, because
  it is judged as the IPv4 address it wraps (a 6to4 address that wraps a
  private or loopback IPv4 address stays refused). The deprecated site-local
  range `fec0::/10` was accepted before and is refused now, which matches the
  address rule of ragleap-security.

- Tests for the accepting directions of the same rule (NAT64 and 6to4
  wrapping a public IPv4 address) and for the 6to4 and site-local refusals,
  which the first change did not pin.

### Verified

- On 2026-12-09, on the merge of pull request 1767: all 67 check runs
  succeeded, including this package's tests on Python 3.10, 3.11, 3.12, 3.13,
  3.14 and 3.15. The full suite gave 635 passed and 4 skipped without
  `ragleap-security` and 639 passed with ragleap-security 0.4.0 (Python
  3.10.12). Deliberate breaks of the address rule: 9 of 11 caught; the other 2
  are equivalent (details in the pull request).

### Not verified

- The address rule on a real NAT64 network.
- Everything listed as not verified for 0.5.0 still applies: no tool call has
  been verified against a real UTCP server.

## [0.5.0] - 2026-11-11

### Added

- `allowed_query` on `UtcpServerConfig` and `connect_utcp`: the owner lists the
  static query parameter names a tool's URL may carry (at most 8 names, each
  1-32 of letters, digits, `_`, `.`, `-`, all distinct; a string, a set or bad
  names raise `UtcpConfigError`). Default empty: exactly the 0.4.0 behavior.
  Each pair in the URL must be `name=value` with a value of 1-64 of letters,
  digits, `_`, `.`, `-`; a repeated name, a name that is also an input property
  and any placeholder are refused. `UtcpToolSpec.static_query` keeps the pairs;
  they are sent first, then the arguments. An argument with the same name as a
  static parameter is refused at call time (`bad_arguments`, nothing sent).
- One accepted `auth` shape: `auth_type` "api_key", `location` "header",
  `var_name` "Authorization", `api_key` exactly `Bearer ${NAME}` and no other
  key. It is accepted only because it describes what this client already does
  (the owner's `token` as `Authorization: Bearer <token>` to approved origins).
  `NAME` is never looked up, in the environment or anywhere. Without a `token`
  the tool is skipped ("the template declares auth but no token is configured",
  hint "pass token"). Any other auth block, and `auth_tools`, are skipped as in
  0.4.0. A query parameter the owner did not allow has the hint "list the name
  in allowed_query".
- 81 tests (`tests/test_utcp_auth.py`), including a fixture of the shape observed
  on every tool of a real public manual on 2026-11-08 and 2026-11-09.

### Fixed

- A tool URL ending in a bare `?` was accepted by 0.4.0 and a call went out as
  `.../o??x=1`. It is now skipped ("url has a query string or a fragment").

### Verified

- 626 tests pass in the development sandbox (the 545 of 0.4.0 unchanged plus 81 new).
- 48 of 52 deliberate breaks of the new code are caught by the tests. The other
  4 are equivalent mutants: another check on the same path gives the identical
  outcome (empty query value; fragment after a query, which the URL check also
  refuses; a missing `=`, which the empty-value check also refuses; a string
  `allowed_query`, which the list/tuple check also refuses).
- A first round found one real test gap (a call argument named like a static
  parameter was only stopped by the toolkit's schema check, not by the client);
  it is closed.

### Verified (after 0.4.0, recorded here because published files cannot change)

- 2026-11-07 15:39 UTC: the public manual at https://api.unified.to/utcp was read
  (HTTP 200, 33 tools, all `http`); 0.4.0 offered none of the 20 tried, every
  one skipped because the template declares auth. 2026-11-08 13:05 UTC: 35 tools,
  one uniform shape (POST, the auth block above, a `?format=...` query,
  `body_field` `arguments`). 2026-11-09 03:19 UTC: 37 tools, each input schema one
  required object property `arguments`. Counts and shapes only; no credential and
  no tool call.
- Correction: the 0.4.0 statement that no manual in the current format was found
  was wrong after 2026-11-07; one was found.

### Not verified

- Any tool call against a real UTCP server. Discovery only was observed.
- The normative text of the UTCP specification (not read).
- Whether a vendor returns the same manual when a bearer token is sent.

### Known limitations

- Not supported: other auth types (basic, OAuth2, other `api_key` shapes),
  `header_fields`, OpenAPI conversion, variable substitution, a multi-tenant
  UTCP hub. Tools whose input schema exceeds `max_schema_chars` are still skipped.
- `scripts/utcp_live.py` makes two GET requests (its 0.4.0 docstring said one).

## [0.4.0] - 2026-11-04

### Added

- `connect_utcp(url, *, allow, name="utcp", token=None, origins=(), approve=None,
  pre_approved=(), on_event=None, transport=None, **limits)`
  (`ragleap_integrations.utcp`): reads one UTCP manual once and returns its
  allowlisted `http` tools as a `Connection` (`.tools`, `.toolkit`, `.skipped`,
  `.report()`, as for `connect()`). Also `UtcpServerConfig`, `UtcpConfig`,
  `UtcpClient`, `UtcpToolSpec`, `make_utcp_tools`, `UtcpConfigError` and
  `UtcpDiscoveryError`.
- Rules: an exact allowlist (no wildcard); approved origins (the manual's own
  plus the owner's `origins`), checked at discovery and on every call; the
  manual is a one-time snapshot; no `${NAME}` or `$NAME` substitution and no
  environment lookups; only the `http` template with GET, POST, PUT, DELETE or
  PATCH; path parameters URL-encoded, `body_field` as a JSON body, the other
  arguments in the query string; the owner's token as a bearer token to
  approved origins only; every tool flagged `requires_approval` unless
  pre-approved; the same `approve` hook, audit events (with `"protocol":
  "utcp"`) and constant error texts as the MCP client.
- Skipped with a stated reason: other call template types, `header_fields`, a
  template with an `auth` block, placeholders, a template field this version
  does not understand (such as `query_params`), non-JSON request bodies, a
  query string or fragment in the URL, URLs that are not https on a public
  host, URLs outside the approved origins, forbidden or placeholder static
  headers, and oversized schemas. A document that is not a UTCP manual
  (including an OpenAPI document) is refused.
- `_net.https_request(method, url, headers, body, ...)`: the bounded transport
  for GET, POST, PUT, DELETE and PATCH, with every protection of the POST
  path (public-address check, pinned IP, verified TLS, no redirects, size cap,
  deadline). Any other method is refused before DNS.
- `scripts/utcp_live.py`, a read-only discovery check (repository only, not in
  the wheel). Design doc `docs/design/utcp.md` updated.

### Changed

- `https_post` is now a thin wrapper over `https_request`; its signature and
  behavior are unchanged, and code that does not use `connect_utcp` behaves as
  in 0.3.0: the 331 earlier tests pass unchanged.
- `Connection.report()` also reads the metadata of UTCP tools and gives hints
  for the new skip reasons.

### Verified (0.4.0)

- 545 tests (the 331 earlier ones plus 184 for the UTCP client and 30 for the
  transport methods, the latter against a real local TLS server with a
  throwaway certificate: the request line, headers and body of each method,
  redirects not followed, the size cap, hostname and address checks, and the
  methods refused before DNS) on Python 3.10 and 3.12; 541 passed and 4
  skipped without `ragleap-security`. 127 of 127 deliberate breaks of the new
  code caught (one equivalent mutant is not counted: a manual header named
  `Authorization` could override the token, but that header is already
  forbidden, so the override is unreachable).

### Not verified (0.4.0)

- Any call against a real UTCP server. No public server with a current-format
  manual was found for the check; the tests use a recording fake transport and
  the transport tests use a local TLS server.
- The normative text of the UTCP specification, its auth types, and whether the
  reference clients restrict hosts or substitute placeholders from a manual:
  only the project's documentation and reference clients were read.

### Known limitations

- Only `http` templates of UTCP manuals; no auth blocks, `header_fields`, OAuth,
  OpenAPI conversion or multi-tenant hub (`UtcpHub`) yet.
- The result is the response body text, capped at `max_result_chars`; it is not
  parsed or validated against the manual's output schema.
- A server's description, schema and reply text is untrusted and not screened
  for prompt injection.
- Not safe to share one `UtcpClient` between threads while calls are running.

### Verified (after 0.3.0)

- Live-checked on 2026-10-27 with the published 0.3.0 wheel on Python 3.10.12
  against the same third party's mock MCP auth server, with the same script
  (`scripts/tenant_live.py`) and the same six checks, all passing: two tenants'
  requests carried only their own token, a made-up token got HTTP 401 while
  the real tenants kept working, a changed token affected only its tenant, and
  `RateLimit(2, 60)` denied the third call locally. The limit is unchanged: the
  mock server cannot tell tenants apart, so separation is shown from the
  requests that were sent. The published wheel (hash starting 2b828b015267) and
  sdist (191341205d85) matched the TestPyPI files, the installed files were
  byte-identical to main, and `pip check` was clean with and without the extra.

### Not verified (after 0.3.0)

- `approve_scoped`, `allow_for` and `policy_for` against a real server; a real
  `ragleap_security.AuditLog` fed by a live run; concurrent tenants against a
  real server; a server that really separates tenants' data (unchanged).

## [0.3.0] - 2026-10-27

### Added

- `McpHub` (`ragleap_integrations.tenancy`): multi-tenant use. One owner-level
  `McpConfig`, one `Connection` per `Scope` (`hub.connect(scope)`), cached
  (`max_scopes`, least recently used dropped; `scopes`, `forget(scope)` and
  `forget(tenant=...)`). Each scope has its own client, protocol-era cache,
  tool snapshot and lock; the scope is closed over by the tool handlers and is
  never a tool argument.
- `token_provider(scope, server)`: called for every request, never cached; a
  `str`, a wrapper with `.reveal()` (such as `ragleap_security.SecretStr`) or
  `None` (no token; the static token is not used then). A failing or unusable
  provider gives the constant text "MCP token is unavailable".
- `allow_for(scope)` (can only narrow the owner's allowlist), `policy_for(scope)`
  (a per-tenant `McpPolicy`), `McpPolicy.approve_scoped(scope, server, tool,
  arguments)` (wins over `approve`; without a scope it denies), `RateLimit(calls,
  per_seconds)` (per tenant, checked before approval and the network; denial text
  "MCP call limit reached") and `audit` (anything with `append(event, data,
  scope)`, such as `ragleap_security.AuditLog`).
- Events from scoped clients carry `tenant` and `scope` (the scope key);
  arguments and results are still never in an event.
- `Scope`, `ScopeError`, `require_scope`, `HAS_SECURITY`. When `ragleap-security`
  is installed (`pip install "ragleap-integrations[security]"`) its `Scope` is
  used and only that exact class is accepted; otherwise a built-in `Scope` with
  the same fields, validation and key format.
- `McpClient` keyword-only `token_for`, `scope`, `guard` and `lock`;
  `connect_config(..., client=...)`.
- `scripts/tenant_live.py`, the two-tenant live check (repository only, not in
  the wheel). Design doc `docs/design/multi-tenant.md`.

### Changed

- Code that does not use `McpHub` behaves as in 0.2.0: the 275 earlier tests
  pass unchanged and a static `McpServerConfig.token` still works.
- The `test` extra now includes `ragleap-security`.

### Verified (0.3.0)

- 331 tests (the 275 earlier ones plus 56 new: scopes, token isolation,
  allowlists, policies, limits, events, audit, threads) on Python 3.10 and 3.12;
  327 passed and 4 skipped without `ragleap-security`. 40 of 40 deliberate
  breaks of the new code caught (one equivalent mutant is not counted:
  removing the empty-allowlist check still raises the same error type from
  `McpConfig`).
- Live-checked on 2026-10-26 with the repository source of the 0.3.0 branch on Python
  3.10.12 against a third party's public mock MCP auth server
  (mcpplaygroundonline.com; its own description is not independently
  verified), using `scripts/tenant_live.py`, read-only: two tokens were minted
  and differ; two tenants each discovered and called `get_user` with their own
  token, and all four recorded requests carried only that tenant's token
  (compared by hash; the tokens were not printed); a made-up token was refused
  with HTTP 401 while the real tenants kept working; after one tenant's token
  was changed that tenant got HTTP 401 and the other was unaffected (so the token
  is resolved per request); `RateLimit(2, 60)` allowed two calls and denied the
  third locally, and exactly two `tools/call` requests reached the server; nine
  events all carried a tenant and none a token. **The limit of this check:** the
  mock server cannot tell tenants apart (both tokens map to the same demo user),
  so separation is shown from the requests that were sent, not from the server
  separating data.

### Not verified (0.3.0)

- `approve_scoped`, `allow_for` and `policy_for` against a real server; a real
  `ragleap_security.AuditLog` fed by a live run; concurrent tenants against a
  real server; a server that really separates tenants' data.
- The published wheel (the live check above ran on the branch source; it is
  repeated with the wheel after release, as for 0.2.0).

### Known limitations

- This package does not decide who the caller is: isolation is only as strong as
  the `Scope` the caller passes and the token the provider returns for it.
- A rate window is kept for every tenant seen until `forget(tenant=...)`; the
  scope cache is bounded, the windows are not. The limit is per process.
- `allow_for` and `policy_for` are called once per scope, when it is connected.
- One `tools/list` request per scope. A scope's requests are serialized by a
  lock held across the network request (up to the total timeout).
- `approve_scoped` may block; the deadlines do not cover it.

### Verified (after 0.2.0)

- Live-checked on 2026-10-25 with the published 0.2.0 wheel on Python 3.10.12
  against Google Cloud's Pub/Sub MCP endpoint (`https://pubsub.googleapis.com/mcp`,
  modern path, `tools/list` only, no credentials, no `tools/call`), using
  `scripts/connect_live.py` (repository only, not in the wheel). All 15 tools
  carry the four boolean hints (plus a `title`, which is dropped).
  `connect()` with the default limits registered 11 tools and skipped the four
  whose input schemas exceed `max_schema_chars` (`create_topic`,
  `update_topic`, `create_subscription`, `update_subscription`), with the
  stated reason. With `trust_annotations=False` all 11 are flagged
  `requires_approval`. With `trust_annotations=True` exactly six are not (the
  `get_` and `list_` tools for topics, subscriptions and snapshots, which
  declare `readOnlyHint: true` and `destructiveHint: false`); `publish`,
  `create_snapshot` and every `delete_` tool stay flagged. In both runs the
  flags and the stored hints equal an independent calculation from the raw
  hints, and each `connect()` produced one `discover` event (11 ready, 4
  skipped, 95 to 111 ms) and no `call` event.

### Not verified (after 0.2.0)

- The `approve` hook, its denial text and the per-call audit events against a
  real server: they need a real `tools/call`, and this server requires
  credentials. `connect(token=...)` against a real authorization server.

## [0.2.0] - 2026-10-24

### Added

- `connect(url, allow=[...])`: one call from a URL to ready tools. Returns a
  `Connection` with `.tools`, `.toolkit` (a `ragleap_tools.Toolkit`, so a model
  call is validated against the server's schema and dispatched without
  raising), `.skipped` and `.report()` (what is ready, what was skipped and
  why, with the setting that controls it). `allow` is an exact list, no
  wildcard. `connect_config(config, specs=None)` does the same for any
  `McpConfig`, including several servers.
- Governance. Discovery keeps only the four boolean MCP tool hints
  (untrusted per the specification) as `McpToolSpec.annotations`. Every tool
  carries `Tool.metadata["mcp"]` with `server`, `tool`, `annotations` and
  `requires_approval`. A tool is flagged unless the owner lists it in
  `McpPolicy.pre_approved`, or sets `McpServerConfig.trust_annotations` and the
  tool declares `readOnlyHint: true` without `destructiveHint: true`.
- `McpPolicy.approve(server, tool, arguments)`: when set, a call to a flagged
  tool runs only if it returns exactly `True`; otherwise the server is not
  contacted and the result is "MCP call was not approved".
- `McpConfig.on_event`: one small event per discovery and per call (server,
  tool, ok, error, approval, duration). Arguments and results are never in
  an event, and a failing hook cannot break a call.
- See `docs/design/mcp-governance.md`.

### Changed

- Requires `ragleap-tools>=0.5.1` (for `Tool.metadata` and `Toolkit`). With no
  policy and no hook, calls behave exactly as in 0.1.1; the only visible
  difference is the new `Tool.metadata`.
- The project links in the package metadata point at the ragleap
  organization repository.

### Verified

- 67 new tests (275 in total) on Python 3.10 and 3.12. Mutation-tested: 53
  deliberate breaks of the new code, all caught.

### Not verified

- `connect()`, the annotation handling and the events against a real MCP
  server (the new tests use fake servers).

### Verified (after 0.1.1)

- Live check on 2026-10-16 of the published 0.1.1 wheel (clean virtual
  environment, Python 3.10.12) against pubsub.googleapis.com/mcp, read-only:
  tools/list only, no credentials, no tools/call, no limit overrides. The
  359,293-byte list of the 15-tool server is accepted with the 1 MiB default
  (0.1.0 refused it at 256 KiB) and the client recorded the modern era.
- Live check on 2026-10-17 against a third party's public test servers
  (mcpplaygroundonline.com mock servers; their own description of each
  server is not independently verified), repository source at commit 912d100
  (0.1.1), Python 3.10.12, `scripts/live_check_mock.py`: a modern-path
  tools/call succeeded (pinned to 2026-07-28 and unpinned); bearer
  authentication worked (no token: HTTP 401 and refused; fresh token: call
  succeeded); against the same server pinned to the legacy revision the
  client fell back to the legacy handshake and a tool call succeeded.

### Observed

- Four of that server's 15 tools have an inputSchema above max_schema_chars
  (10,000): update_subscription 33,502 characters, create_subscription
  32,989, update_topic 23,537 and create_topic 22,835; the other eleven are
  2,631 or smaller. With the first three tools allowlisted, discovery
  registered one and skipped create_topic and update_topic, as designed. As
  an experiment only, max_schema_chars=40000 (an override; the default is
  unchanged) registered all 15 tools.
- A raw legacy initialize sent to the modern-only mock server (not through
  this client) got HTTP 400 and -32022 with the supported versions in
  error.data.supported, which is where the client looks for them and where
  the specification's versioning page puts them.
- A tool-level error (isError) came back as success=False with the server's
  own message in ToolResult.error, capped at max_result_chars like a result;
  nothing raised. None of the four tools on the complex-schema mock carries
  x-mcp-header.

### Not verified

- x-mcp-header mirroring (none of the four tools checked carries the
  annotation), pagination (no server checked paginated), and the client's
  own handling of a live -32022 reply (it never received one; only the shape
  was observed with a raw request).
- That schemas of this size are usable by a model.

## [0.1.1] - 2026-10-15

### Changed

- The default `max_response_bytes` is now 1 MiB (it was 256 KiB). A real 15-tool
  server (Google Cloud Pub/Sub's MCP endpoint) answered `tools/list` with 359,293
  bytes, which the old default refused, so discovery failed out of the box.
- The "response too large" error now names the setting ("response too large;
  raise max_response_bytes"). The text stays constant: no server text in errors.

### Verified

- 208 tests (the existing 201 unchanged plus 7 new: the default value, a reply
  the size of the real Pub/Sub list, exactly 1 MiB passes and 1 MiB plus one
  byte is refused, an explicit smaller cap still applies, and the message in
  discovery and tool-call errors), passing on Python 3.10.12 and 3.12.3.
  Mutation-tested: 8 deliberate breaks of this change, all caught.

### Verified (after 0.1.0)

- Live check of the MODERN 2026-07-28 path on 2026-10-12, using the published
  0.1.0 wheel in a clean virtual environment (Python 3.10.12) against two
  public Google Cloud MCP endpoints (developerknowledge.googleapis.com/mcp and
  pubsub.googleapis.com/mcp). Read-only: tools/list only, no credentials, no
  tools/call. The server accepted the modern request (MCP-Protocol-Version,
  Mcp-Method and per-request _meta), the client recorded the modern era, the
  reply was plain application/json (non-stream), and the client discovered 3
  tools with their input schemas from one server.

### Observed

- A 15-tool server sent a 359,293-byte tools/list reply, above the default
  max_response_bytes (256 KiB): discovery failed with "response too large";
  with the limit raised to 8 MiB it succeeded on the modern path, and two tools
  were skipped with a stated reason (inputSchema larger than max_schema_chars,
  10,000 characters), as designed.
- Both servers answered an unsupported protocol version with HTTP 400 and
  JSON-RPC -32600 "Unsupported protocol version" and no supported-version list,
  and neither implements server/discover (-32601). This client never calls
  server/discover. A 400 whose JSON-RPC code is outside the recognized modern
  set is still read as a legacy server (behaviour unchanged).

### Not verified

- Modern-path tools/call, x-mcp-header mirroring, bearer-token authentication,
  pagination (neither server paginated), and where a -32022 error carries its
  supported-version list (not observed; the live servers returned -32600).

## [0.1.0] - 2026-10-06

Correction: the copy of this file inside the published 0.1.0 wheel and sdist says 2026-10-05. The files reached PyPI on 2026-10-06 (UTC), which is the real release date. PyPI files cannot be edited, so this entry is the correction. The live check described below really was on 2026-10-05.

### Added

- An MCP client over Streamable HTTP that returns `ragleap_tools.Tool`
  objects (`McpConfig`, `McpServerConfig`, `McpToolSpec`, `McpClient`,
  `make_mcp_tools`). Owner-configured servers and an exact `server.tool`
  allowlist; nothing is read from the environment; tools are discovered once
  (a snapshot) or supplied by the owner as specs, in which case nothing is
  sent over the network at setup.
- Modern (2026-07-28) requests with `Mcp-Method`, `Mcp-Name` and
  `Mcp-Param-*` headers (Base64 sentinel encoding where required) and
  `params._meta`; detection of legacy servers per the specification's
  backward-compatibility rules, with a legacy `initialize` fallback for
  2025-06-18 only.
- A bounded HTTPS transport using only the standard library: public-address
  check with the connection pinned to the resolved IP, TLS verified against the
  hostname, no redirects, a response-size cap, constant error messages, and a
  wall-clock deadline enforced by a watchdog (see
  `docs/design/mcp-client.md` for the slow-drip experiment behind it).

### Fixed

- Found by the live check, before release: a legacy server that rejects the
  modern request with its own JSON-RPC error (DeepWiki answered HTTP 400 and
  `-32600`) was reported as an error instead of triggering the legacy
  fallback. Only `-32020`, `-32021` and `-32022` are treated as recognized
  modern errors now, and a failed fallback still reports the first reply's
  code.

### Verified

- 201 tests, including the real-TLS transport tests described in the README.
- Live-checked on 2026-10-05 against DeepWiki's public MCP server (legacy path;
  see the README's Verification status for exactly what that covers).

### Not verified

- The modern 2026-07-28 path against a real server, `x-mcp-header`
  mirroring, the location of a `-32022` error's supported-version list,
  bearer-token authentication, plain JSON responses and pagination.

### Known limitations

- On a legacy server every call performs a full `initialize` handshake and
  never closes the session. `HeaderMismatch` is not retried. Only text
  content is returned. Server-supplied text (descriptions, schemas, results)
  is untrusted and not screened for prompt injection.
