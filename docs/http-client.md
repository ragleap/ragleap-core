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

- `HTTP_PRIVATE_POLICY`: unset or `warn` (default) allows private destinations and writes one `http_private_destination` audit line per purpose and host every ten minutes. `enforce`, **or any other value**, refuses them (`private_refused`) unless listed. A typo never opens anything.
- `HTTP_PRIVATE_ALLOW`: comma separated host names, IP addresses and CIDR ranges. A host name entry matches that name. An IP or CIDR entry must cover every private address the name resolves to. It never lifts the blocked class.

Rollout: warn first (many small businesses run servers on a private network), read the audit lines, then enforce with an allow list.

## Refusals and failures

`Refused` means a decision and nothing was sent. `Failed` means the call could not be completed. Both carry a short `code` and a fixed `reason` text; library exception text never reaches a result. A blocked destination also writes an `http_destination_blocked` audit line with the reason, the host and the purpose (never the path, query or headers).

## Limits

- Only calls through this module are covered. Code that calls `requests` or `urllib` directly is not, until it is moved.
- A business proxy for outbound traffic is not supported.
- A private certificate authority works only if the operating system trusts it.
- The body is returned as received (the request asks for identity encoding).
- This does not decide whether a tool may be called: that stays with the approval gate and the connector host.

## Tested

Local lab only (a real server on 127.0.0.1, a fake resolver): address classes, one lookup per hop, connection to the checked address, redirect rules, caps, time limit, TLS name check. Not tested: behaviour against the real internet or a real private network.
