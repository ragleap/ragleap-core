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

Still on `requests` and not yet moved: the webhook sender and the MCP client in `core/action_senders.py` and `core/mcp_client.py` (they already refuse non-public destinations, with a second DNS lookup between the check and the connection), the Slack, Notion, Airtable, Razorpay and WooCommerce connectors, `core/workflows.py`. A header named `Host`, `Connection`, `Content-Length`, `Accept-Encoding`, `Transfer-Encoding` or `Proxy-Authorization` in a connector's configured headers is now refused.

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
