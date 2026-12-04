# Multi-tenant and enterprise plan

**Status:** groundwork only. RagLeap core is single-tenant today (see the README). Nothing here is switched on, and nothing here is a claim that core is multi-tenant or enterprise-grade. Evidence comes before any such wording.

**Decision (2026-12-03, Antony):** serve several customers first with **one deployment per tenant (model A)**, and build **one shared install with a tenant id in every table and row-level security (model B)** as the long-term design.

## The models

| Model | What it means | Good | Cost |
|---|---|---|---|
| A. One deployment per tenant | Own containers and database for each customer. | Strongest isolation. Works with today's code. | More servers; upgrades and backups run per tenant. |
| B. One install, `tenant_id` in every row | Postgres row-level security as a second lock. | Cheapest at scale. | Largest code change; one missed query leaks data. |
| C. One database per tenant | The app picks the connection per request. | Strong isolation, one app. | Many connections; schema changes run per tenant. |

## What the repo has now

- `core/tenant.py`: the tenant context. `current_tenant()` is `default` until something sets it, so today's behaviour is unchanged. `use_tenant()` sets it for a block and always restores it. `scoped_key()` and `folder_name()` are the one place a shared name (a queue key, a folder) gets its tenant part later. Nothing calls it yet. The tenant must come from the login, never from a request body; wiring that belongs to the auth code.
- `scripts/tenant_inventory.py`: every one of the tables in `db/schema.sql` classified as `tenant`, `mixed` (`app_settings`) or `transient` (`sso_logins`), with the keys that are unique today and would have to include the tenant. `tests/test_tenant_inventory.py` fails when a table is added without a line there. **If your change adds a table, add one line to the inventory.**
- `scripts/tenant_stack.py` and `docs/tenant-stack.md`: model A. Prepares one deployment per tenant (its own checkout, project name, ports and secrets) and prints the commands. It runs nothing.
- Also listed there: data outside the tables that needs a tenant part too (the job queue, the knowledge graph, office files, the environment flags and keys, the bot tokens and the approval channel).
- `users.org_id` exists in the schema and nothing in the code uses it. Whether it becomes the tenant id is a decision for stage 2.

## Stages for model B

Each stage is its own set of pull requests. A single `default` tenant keeps behaviour identical.

1. **Decide and write the threat model.** Which data is per tenant and which is global. Owner: senior session with Antony.
2. **Tenant context.** Users belong to a tenant; each request carries one tenant id taken from the login. A nullable `tenant_id` (default `default`) on every table in the inventory, added twice-safely. Owner: senior session (auth, permissions, schema).
3. **Enforce.** Every query filters by tenant, in one data-access place per module; row-level security as a second lock; a test generated from the route table that every route is tenant scoped. Product tables by the product colleague; the vector store filter by the package colleague.
4. **Per-tenant settings and secrets.** Flags, keys, the autonomy mode, the approval channel, bot tokens, budgets and rate limits, audit export.
5. **Isolation tests and an outside review.** Cross-tenant attack tests for every route, channel, background job, file and cache. Antony decides the budget and the reviewer.
6. **Tenant lifecycle.** Create, suspend, export and erase one tenant with proof; backups and restores per tenant.

## Rules for new code now

- Keep data access for a feature in one module, so a tenant filter can be added in one place.
- Do not hard-code "the one owner" or one approval channel.
- Put a name that is shared (a folder, a queue key) behind a helper.
- Say in the pull request body if the change adds a table, a global setting or a shared file.
- No "multi-tenant", "secure" or "enterprise-grade" wording in the docs or the README without evidence.
