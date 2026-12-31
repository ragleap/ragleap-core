# Court sender

Status: **library only, nothing calls it yet** (#1836, #2080). `core/court_sender.py` makes the model calls for [court roles](court-roles.md). It sends through `core/http_client`: no redirects, time and size limits.

`load(path)` reads a JSON file written by the operator: the [router](court-model-router.md) configuration under `router`, and under `endpoints` one entry per provider with `base_url`, `local` and `keys`. It returns `config`, `tenant` and `send` for `roles.build`. No API, dashboard or agent writes this file.

- The file holds no key value. Each key name points to an environment variable starting with `COURT_KEY_`, and one variable serves one address.
- `http` is allowed only for `localhost` or a written-out private address.
- An endpoint marked `local` must be `localhost` or a written-out private address. The mark is also the operator's declaration that the server does not forward to a cloud model; the code cannot check that.
- The address is trusted as `owner`, so `HTTP_PRIVATE_POLICY` applies to a written-out private address. A host name that resolves to a private address is refused unless `HTTP_PRIVATE_ALLOW` lists it.
- Failures return only a router error class: no key, address or exception text.

## Limits

One request format (`/chat/completions`). Not tested with a real model.
