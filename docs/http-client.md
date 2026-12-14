# Shared outbound HTTP client

`core/http_client.py` is the one place that decides where an outbound request may go. This is **step 1** of the shared HTTP client (Boardy Phase 1; Aleksei CS-008, F-CON-001, CS-014, F-207). It has **no callers yet**: nothing in the product uses it, so it changes no behaviour. Callers move over in later, separate, reviewed pull requests.

## What it does

- Checks the URL, resolves the name **once**, classifies every returned address, then connects to one of those exact addresses. TLS is verified against the host name. A second DNS answer cannot redirect the connection (DNS rebinding).
- Redirects are off unless the caller asks. When on, every hop is checked again, https to http is refused, and a redirect to another origin drops the caller's headers (except a short safe list) and is refused if the request has a body.
- Never reads proxy settings, keeps no cookies, does not decompress, caps the size and the total time.

## Address classes

| Class | Examples | Rule |
|---|---|---|
| blocked | cloud metadata (169.254.169.254, fd00:ec2::254, 100.100.100.200, 168.63.129.16), link-local (169.254.0.0/16, fe80::/10), unspecified, multicast, reserved | always refused, whatever the settings. Own reason for each cause. |
| private | loopback, 10/8, 172.16/12, 192.168/16, 100.64/10, fc00::/7 | follows `HTTP_PRIVATE_POLICY` |
| public | everything else | allowed |

An IPv4 address hidden in an IPv6 address (`::ffff:a.b.c.d`, `64:ff9b::/96`, 6to4) is judged as that IPv4 address.

## Settings (both optional)

- `HTTP_PRIVATE_POLICY`: unset or `warn` (default) allows private destinations, counts them and writes an `http_private_destination` audit line (rate limited). `enforce`, **or any other value**, refuses them (`private_refused`) unless listed. A typo never opens anything.
- `HTTP_PRIVATE_ALLOW`: comma separated host names, IP addresses and CIDR ranges. A host name entry matches that name. An IP or CIDR entry must cover every private address the name resolves to. It never lifts the blocked class.

**Warn is only safe for URLs an owner configured.** Every call names how far its URL can be trusted with `trust=`. The default is `untrusted`, so a caller that forgets the argument fails closed:

| `trust` | Meaning | Private destination |
|---|---|---|
| `owner` | the whole URL was configured by an owner or admin | follows `HTTP_PRIVATE_POLICY` (warn by default) |
| `user_influenced` | the host is the owner's, but a path or query value comes from a user or an inbound payload | needs `HTTP_PRIVATE_ALLOW` whatever the policy says |
| `untrusted` (default) | the host itself can be shaped by model output, a fetched page or an inbound payload | needs `HTTP_PRIVATE_ALLOW` whatever the policy says |

Metadata and link-local stay blocked at every level. `user_influenced` and `untrusted` are enforced the same way today; the level is kept in the counters and the audit lines so they can be told apart and a later rule can differ. A value that is not one of the three is refused (`trust`). Every call also names its caller with `purpose` (required).

Rollout: warn first (many small businesses run servers on a private network), read the audit lines, then enforce with an allow list.

## Counters

Every private destination and every refusal is counted per **tenant**, caller (`purpose`), host, reason and trust level, with first and last time, in the table `http_destination_counters`. The counters are **durable** (they survive a restart and a crash) and tenant-keyed: `GET /http-client/counters` (admin or owner, read only, no URLs, paths or headers) shows only the caller's own tenant. The counters are not rate limited (the log lines are). A counter write that fails never stops a request (one warning per process); if the table is missing the counters stay empty. At most 500 distinct rows per tenant; the rest is counted under the host `(other)`, so a host name shaped by an attacker cannot grow the table.

Audit: two event names, `http_private_destination` and `http_destination_blocked`, each with a `reason` field and a `trust` field. Reasons are one enum: the refusal codes in `REASONS`, plus `private_warn` (allowed because the policy is warn) and `private_allowed` (on the allow list). A new cause is a new reason value, never a new event name.

## Redirects

Off. A caller that really needs them opts in with `max_redirects`, and says why in its own PR. Every hop is checked again when on.

## Callers

Each caller PR decides per call site, and says who can shape the URL. Each caller names its `trust` level.

| Caller (`purpose`) | Who shapes the URL | `trust` | Other settings |
|---|---|---|---|
| `core/integrations/rest_api.py` `rest_api:test`, `rest_api:fetch` | the endpoint was configured by an owner or admin (the integrations routes need the admin role) | `owner` | http allowed as before; redirects off; 20 MiB cap |
| `core/integrations/rest_api.py` `rest_api:fetch_user` | the endpoint template is owner-configured, but a user identifier from outside is placed into it (encoded to one value) | `user_influenced` (`untrusted` if the placeholder sits in the host part) | http allowed as before; redirects off; 20 MiB cap |
| `core/action_senders.py` `webhook:<name>` | the URL is owner-configured in `WEBHOOK_TARGETS`; the model only picks the NAME from that list | `owner` with `enforce=True` | https only, redirects off, status only (answer capped at 1 MiB); a private address is refused whatever `HTTP_PRIVATE_POLICY` says unless it is in `HTTP_PRIVATE_ALLOW` (the sender was public-only before, so it is no looser) |
| `core/mcp_client.py` `mcp:<server>` | the URL is owner-configured in `MCP_SERVERS`; the model only picks an allow-listed `server.tool` and supplies JSON arguments (a test pins that the URL has no other source) | `owner` with `enforce=True` | https only, redirects off, answer capped at 256 KiB (event streams are read to the end, then parsed); a private address is refused whatever `HTTP_PRIVATE_POLICY` says unless it is in `HTTP_PRIVATE_ALLOW` (the client was public-only before, so it is no looser); the three requests of one call share a 60 s budget and each gets at most 30 s and never more than what is left; a request that would get less than 1 s does not start and the call ends with its own text (`failed (call time budget used up)`), without a DNS lookup or a socket |
| `core/http_adapter.py` `<connector>` (a `requests` adapter, see below; used by the Salesforce connector) | a vendor library that accepts a `requests.Session` builds the URL: the operator's connector chooses the vendor, and the vendor may hand back a host (a Salesforce instance URL) | `owner` with `enforce=True`, both written literally in the one call | https only, redirects handed back and followed by `requests` so every hop is checked, answer capped at 20 MiB, timeouts up to 60 s; a private address needs `HTTP_PRIVATE_ALLOW`, the blocked classes are always refused |
| `core/page_fetch.py` `page_fetch` | the URL is named by the MODEL (the `fetch_page` tool), inside the owner's `BROWSER_ALLOWED_DOMAINS` | `untrusted` (`enforce=True` stated; untrusted is always enforced) | https only, port 443, no IP literal or credentials; the hostname allow list runs in page_fetch before every hop, the address class in the client, with different refusal wording; redirects are followed by page_fetch itself (`return_redirects=True`) so the allow list sees every hop; one deadline (`BROWSER_FETCH_SECONDS`, default 30) and one byte budget (1 MiB) for the whole fetch; redirect cap `BROWSER_MAX_REDIRECTS` (default 3, 0 to 10); a private address needs `HTTP_PRIVATE_ALLOW`; a `*.` entry in the allow list needs `BROWSER_ALLOW_WILDCARDS=true` and is refused on shared-hosting suffixes |

Still on `requests` and not yet moved: the webhook sender and the MCP client in `core/action_senders.py` and `core/mcp_client.py` (they already refuse non-public destinations, with a second DNS lookup between the check and the connection), the Slack, Notion, Airtable, Razorpay and WooCommerce connectors, `core/workflows.py`. A header named `Host`, `Connection`, `Content-Length`, `Accept-Encoding`, `Transfer-Encoding` or `Proxy-Authorization` in a connector's configured headers is now refused.

## The REST connector: placeholders, paging, limits (PR 1d)

- **Placeholders.** An endpoint template may contain only `{{user_id}}` and `{{user_identifier}}`. A refusal names the POSITION, because the trust level depends on it: `placeholder_unknown_host|path_or_query` (any other `{{...}}`), `placeholder_unfilled_host|path_or_query` (a broken or left-over placeholder), `identifier_missing_host|path_or_query` (the template needs a user identifier and none, or an empty one, was given: an empty value would turn `/users/{id}` into `/users/`). A placeholder in the host part makes the call `untrusted`; in the path or query, `user_influenced`; none, `owner`. `test_connection` sends the endpoint as stored. No caller passes a user identifier today; `tests/test_rest_api_placeholders.py` pins that, and a new caller must add itself there on purpose and name its trust level.
- **Host header.** A caller with trust `owner` may set `Host` (a name or an address with an optional port, nothing else). The other two levels are refused with `header`. A Host override never changes the destination: the address that is classified and connected to is always the URL's host, and for https with an IP in the URL the certificate must name that IP.
- **Paging.** The connector reads ONE answer. It fails with the message "the API says there is more data; pagination is not supported; mark the data source single page if this is intended" when the root JSON object has a true `next`, `next_page`, `next_page_url`, `nextPageToken`, `has_more` or `hasMore`, or when a `Link` header has `rel="next"`. A null, false, empty or zero value is fine. The check is by truth, not by type: a string is read as "no more" only when it is empty or one of false, 0, null, none, no (any case); any other string, including a token or a URL, counts as "more". **Numeric 0 is its own case**: for the cursor-type markers (`next`, `next_page`, `next_page_url`, `nextPageToken`) the number 0 and the string "0" are NOT read as "no more", because cursor and page-index APIs commonly start at 0 and the page after it would be dropped silently. The sync fails with its own message naming the marker, because the two fixes are opposite: if the API has no more data (0 is its "none"), mark the source single page; if it has more pages, this connector cannot read them. For the boolean-type markers (`has_more`, `hasMore`) 0 means false. A real continuation token that is literally "false" would be read as "no more". Only the root object is read (never a nested field or a record), so an API that signals paging in another way is NOT detected. The owner can declare a data source single page (`single_page` on `POST /integrations`, stored in `data_sources.single_page`, default false): the check is then skipped.
- **Limits** are settings read at each call: `REST_FETCH_MAX_MB` (default 20, bounds 1 to 200) and `REST_FETCH_SECONDS` (default 120, bounds 10 to 900); a value outside the bounds is moved to the nearest bound, text that is not a number is the default. A capped or timed-out sync stores nothing and records `failed` with the client's fixed reason text.
- **Counters.** Rows are reserved per (caller, reason, trust): at most 100 distinct hosts each, then `(other)` for that key; cloud metadata rows have their own reservation of 50 per caller; 2000 rows per tenant is a backstop. One flood cannot crowd out another key. The `(other)` row keeps a count and first/last times; in addition the first 20 distinct hosts per key that overflow a reservation are written to the log, one line each with the process id (host shortened to 100 printable ASCII characters), per process, so the novel destination is visible before the row collapses it.

## The requests adapter (`core/http_adapter.py`)

`mount(session, purpose)` makes a `requests.Session` send every request through the shared client: both URL prefixes get `SharedClientAdapter`, no default adapter is left, and the environment (proxy variables, netrc, CA variables) is not consulted. It exists for the vendor libraries that accept a session (simple-salesforce, gspread with google-auth); a connector uses it only in its own reviewed PR; **Salesforce is the first** (its session is built with `new_session("salesforce", default_seconds=60)`: the login, the token refresh and every query go through the client, every request gets at most 60 s because the library sets none, and a refusal of the client is re-raised by the connector instead of being turned into the old "requires username+password" message). Behaviour changes to look for after a release: a Salesforce host that resolves to a private address needs `HTTP_PRIVATE_ALLOW`; the environment's proxy variables are no longer used; one request may not take longer than 60 s or answer with more than 20 MiB; a wrong password still shows the old message (unchanged). Callers are recorded under `through_adapter` in the baseline file. **The adapter refuses what the client cannot honour and never ignores it**, with `AdapterUnsupported` naming the feature before anything is sent: `stream=True`, a non-empty `proxies` map, `verify` other than `True`, a client certificate, a timeout beyond 60 s or an invalid one, a streamed or chunked request body. What it does: `trust="owner"` and `enforce=True`; https only; redirects are handed back by the client and followed by `requests`, so every hop is checked; Refused and Failed of the client propagate unchanged (never translated into a `requests` error that a library might retry); the headers Content-Length, Connection and Accept-Encoding are dropped because the client sets its own; the answer is read into memory up to 20 MiB. Limits, stated: the Response has no `raw` and no cookie handling (a test walks the vendor sources at the pinned versions for any attribute the Response lacks); it routes only calls that use the session it is mounted on; it does not restrict WHICH vendor host a library is given, only what kind of address it may reach.

## What the egress baseline covers

`tests/data/integration_egress_baseline.json` lists the connectors that call `requests` DIRECTLY. It is a baseline of **direct HTTP callers**, not of every outbound call: connectors built on a vendor library (Shopify, HubSpot, Salesforce, Google Sheets, SQL and data-warehouse drivers and others) make their own network calls inside that library. Those calls are outside the shared HTTP client and outside this baseline. Their destinations are owner-configured (a shop domain, a spreadsheet, a connection string). Whether such a library can be routed through the shared client (an injectable session or transport) is being checked per library; until it is shown for one, none of them is claimed to be covered. Containing the rest is the isolated-host phase.

### Connectors outside the shared client, made visible

The same file has the key `outside_shared_client`: one entry per connector TYPE whose library dials by itself (Shopify, HubSpot, Google Sheets, Stripe, BigQuery, Gmail, Snowflake) or is a database driver (MySQL, PostgreSQL, MongoDB), with the library, the version pinned in `requirements.lock` (or `null` when the library is optional and not in the lock) and the route status. Shopify has no supported seam (the only one is `pyactiveresource`'s `_urlopen`, which is not a hook), so it stays outside on purpose; HubSpot and Google Sheets have a planned route through an adapter (Salesforce already moved: key `through_adapter`); Stripe, BigQuery, Gmail and Snowflake are not assessed yet; the database drivers are not HTTP and wait for the isolated host. `on_shared_client` and `no_network` classify the rest, so every type in `CONNECTOR_MAP` has exactly one place. Tests pin that: a library update (ShopifyAPI, pyactiveresource and the others) forces a conscious look at the entry, a new vendor import under `core/integrations` fails until it is classified, and a new connector type fails until it is placed. At startup the app logs, for the types that are actually configured, the type name and the count only (never a name, endpoint or connection string), and one warning that those data sources are not covered by the client's address checks; the count is what the startup connection can read, and a listed type says nothing about where it points. Nothing here routes or blocks anything: it makes the hole visible.

## Global lists and tenants (`core/egress_scope.py`)

`BROWSER_ALLOWED_DOMAINS`, `MCP_SERVERS`, `WEBHOOK_TARGETS` and `HTTP_PRIVATE_ALLOW` are read from the process environment: they are global. With tenants in use that would give every tenant's agent one allow list, one server list, one webhook list and one private-address list, so one compromised listed host would be a cross-tenant path even with every hop classified correctly. Until per-tenant lists exist (a step-5 design, not built):

- **Startup.** When `MULTI_TENANT_ENABLED` is on, or the tenants table already has a tenant besides `default`, the app refuses to start while any of the four is populated, and the message names each setting, why, and what to do (unset it, or one deployment per tenant). The tools are then simply off. If the tenants table cannot be read the app starts and logs a warning, and the call-time check below still applies.
- **Call time.** The page fetch, the MCP call and the webhook send refuse for a RESOLVED tenant other than `default` ("not available for this tenant yet"), whether or not `MULTI_TENANT_ENABLED` is set (an unset flag is also what a partly migrated deploy looks like). The shared client gives a resolved non-default tenant neither the warn policy nor `HTTP_PRIVATE_ALLOW`: a private address is refused for it.
- **Limit.** The resolved tenant is only as good as the binding of every thread and job: a thread that did not copy the context resolves as `default`. That is why the startup condition does not look at the resolved tenant, and a test documents the thread case.
- A test lists which modules read the four settings; a new reader has to be added there on purpose.

## `budget_deadline`: the reason when a shared budget runs out

A caller that spends ONE time budget over several requests (the MCP call, the page fetch) passes `budget_deadline`, an absolute `time.monotonic()` value, and `total_timeout` as the time left of that budget. A request that times out at or after the deadline fails with `budget` ("the time budget that the caller shares across several requests ran out") instead of `timeout`; a timeout while budget remains stays `timeout`, the single-request cap. So the operator and the log describe the failure that happened: MCP ends with `failed (call time budget used up)` and page_fetch with `refused (time budget used up)`, and a slow destination is still reported as slow. Only a timeout is relabelled; connect, TLS and refusal failures are never called the budget. The destination counters record refusals by address class, not timeouts, so they are not affected. Tests use the real clock and a real local server that answers too late.

**Numbers in the detail, and the slack as a policy.** When a request that was given a `budget_deadline` times out, the error carries a `detail` made of seconds only: `budget left 12.30 s; this request ran 0.30 s` for a timeout, `over the budget by 0.02 s; this request ran 0.30 s` for the budget. The detail is built inside the client from numbers (a source test refuses any other kind), never from library or server text, and it reaches `str(error)` and so the logs; the fixed `REASONS` text, which is what an operator is shown, does not change. The MCP and page fetch log lines add what was spent so far (MCP: seconds spent of the call budget; page fetch: the hop number and seconds spent of the fetch deadline), so a slow chain of requests can be told from one slow request. `BUDGET_SLACK` (0.05 s) is a policy choice, not a measurement: nobody measured how late a timeout fires after its deadline; it is the margin we accept for calling a timeout "the budget ran out".

## `return_redirects` (page_fetch)

`request(..., return_redirects=True)` with `max_redirects=0` hands a 3xx answer back to the caller (status and headers, so `Location`) instead of failing with `redirect_not_followed`. It is for a caller that follows redirects itself so it can apply its own policy to every hop; the client still resolves and classifies the address of every request it is asked to make. With `max_redirects` above zero the client follows as before. The default is off.

## `enforce` (PR 2b)

`request()` and `check_url()` take `enforce=True`. It is for a caller that was public-only before it moved onto the client: the private classes are refused whatever `HTTP_PRIVATE_POLICY` says, unless `HTTP_PRIVATE_ALLOW` lists the address (the same rule that `user_influenced` and `untrusted` always had). Blocked classes (metadata, link-local, unspecified, multicast, reserved, embedded forms) are refused for every caller as before. `enforce` can only make a call stricter; it never opens anything.

## `truncate`, the caller inventory and the startup listing (after PR 2b)

- **`truncate=True`** is for a caller that has already sent something that must not be sent twice (the webhook). An answer longer than `max_bytes` is cut there and the status stays known (`Response.truncated` is true) instead of failing with `too_large`, so a delivered request is not reported as failed and a model that sees "failed" does not send it a second time. Nothing in the sender or the gate sends twice by itself. The default is off.
- **Caller inventory.** `tests/test_http_client_callers.py` lists every file that sends through the client with the trust level and `enforce` its calls declare. A call without an explicit `trust=` and `purpose=`, or a file that is not in the table, fails the test, so the warn default can only apply to a caller that is listed there on purpose (today only the REST connector).
- **Startup listing.** When `WEBHOOK_TARGETS` is not empty, the app logs one line per target at start: its name, scheme, host only (never the path, query or credentials) and the trust it is sent with, and a warning for a target that is not https. A target that came from somewhere unexpected is therefore seen on the first boot.

- **No pool, so no poisoned socket.** Every request opens its own connection and sends `Connection: close`; the socket of a truncated answer is closed and never reused (a test pins that the next request works). There is no connection pool in the client.
- **`purpose` is a required keyword with no default** on `request()` and `check_url()`: leaving it out is a TypeError at the call. `tests/test_http_client_callers.py` also refuses any import of the client functions under another name, so the call-site table sees every caller.
- **The worker.** The startup listing of webhook targets runs in the app only. The queue worker is a separate container whose environment is not guaranteed to match the app's; it runs one job type (the integration sync). Two tests bound what it can reach: one imports the worker modules and reads `sys.modules` (it sees only imports that run at load time), and one reads the import statements from the source of every module reachable from `core.queue`, function bodies included, and refuses the webhook sender, the gate and the MCP client anywhere in that closure and any `importlib`, `__import__`, `exec`, `eval` or `getattr` on one of our modules inside it. Limits: they bound the static import graph; they do not see behaviour of third-party code, a module handed through a variable under another name, or what the worker's environment contains. If the worker ever gains a second job type, the listing must be added to it. These tests mean the invariants cannot silently regress; they are not a proof of the worker's behaviour.
- **Caller scan.** Besides the call-site table, the scan refuses a client function used as a value (`f = http_client.request`), `getattr`, `setattr`, `vars` or `importlib` on the client module, and any import of it under another name. Limits: a client module object passed through a variable under another name is not followed, and a call made through `importlib` on a computed string is not seen.

## Refusals and failures

`Refused` means a decision and nothing was sent. `Failed` means the call could not be completed. Both carry a short `code` and a fixed `reason` text; library exception text never reaches a result. A blocked destination also writes an `http_destination_blocked` audit line with the reason, the host and the purpose (never the path, query or headers).

## Limits

- Only calls through this module are covered. Code that calls `requests` or `urllib` directly is not, until it is moved.
- A business proxy for outbound traffic is not supported.
- A private certificate authority works only if the operating system trusts it.
- TLS 1.2 is the floor in the client itself. For an https address that is an IP literal, the certificate must name that IP (an IP entry in its subject alternative names); a certificate that only names a DNS name fails with the reason `tls`.
- A proxy is never used. If a proxy variable (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`) is set in the process, ONE warning says so at the first request, because a deployment that must go through a proxy otherwise only sees "could not connect".
- An IPv4 address inside an IPv6 address is detected for the standard forms only: `::ffff:a.b.c.d`, `64:ff9b::/96`, 6to4 and the old `::a.b.c.d`. A NAT64 prefix other than the standard `64:ff9b::/96` cannot be detected in general and is **not covered**.
- A 3xx answer that is not followed (redirects are off unless a caller opts in) is the failure `redirect_not_followed`, never an empty body. Some APIs redirect on a trailing slash: the owner then sets the final address.
- The body is returned as received (the request asks for identity encoding).
- This does not decide whether a tool may be called: that stays with the approval gate and the connector host.

## Tested

Local lab only (a real server on 127.0.0.1, a fake resolver): address classes, one lookup per hop, connection to the checked address, redirect rules, caps, time limit, TLS name check. Not tested: behaviour against the real internet or a real private network.
