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

## Stage 2 and 3: how it is built (decision 2026-12-04: the core colleague builds it, in small steps; each step is off by default)

The design keeps most existing SQL unchanged:

1. **Schema (done in the first step).** A `tenants` table (with the `default` tenant), a SQL function `ragleap_tenant()` that returns the tenant of the current database connection (`default` when nothing is set), and a required `tenant_id` column on every table, whose default is `ragleap_tenant()`. Every new row is stamped by the database, so existing INSERTs need no change; every existing row becomes `default`; adding the column does not rewrite a table.
2. **Connection.** One place opens an application database connection and sets the tenant for it (`SELECT set_config('app.tenant', ...)`), only when `MULTI_TENANT_ENABLED` is on. There are six such places today.
3. **Row-level security (opt-in, a separate SQL file).** Policies that show a connection only the rows of its own tenant, with `FORCE ROW LEVEL SECURITY` because the app owns its tables. Kept out of `db/schema.sql` on purpose: `pg_dump` fails on a table with a policy unless row security is allowed, so the operator changes the backup command when switching it on. Built: `db/tenant_rls.sql` and `db/tenant_rls_off.sql`, described in `tenant-rls.md`; still off.
4. **Login sets the tenant.** The tenant comes from the user (a personal key or a single sign-on session), never from a request body. The shared key stays the `default` tenant.
5. **Threads and jobs.** Background threads, the scheduler and the queue start with `default`, so each place that starts one must carry the tenant over. Until that is done, multi-tenant must not be switched on.
6. **Unique keys** listed in the inventory become per tenant.

Nothing in these steps is a claim that the product is multi-tenant. That wording waits for the isolation tests of stage 5.

## Conditions before multi-tenant may be switched on (senior session review, 2026-12-04)

1. **Fail closed.** With `MULTI_TENANT_ENABLED` on, `core/db.py` sets `app.tenant` on every connection, also for the default tenant. With `MULTI_TENANT_STRICT` on it also tells the database to refuse any row that has no tenant (`ragleap_tenant()` raises instead of answering `default`). Threads, the scheduler and the queue must carry the tenant over (a test for each is part of that step); until then a new thread works for `default`.
2. **Row-level security needs the right role.** The table owner skips it unless the tables use `FORCE ROW LEVEL SECURITY`, and superusers and `BYPASSRLS` roles skip it always. The standard Postgres image makes the configured user a superuser, so the app must connect as a separate role that is not a superuser, does not own the tables and does not have `BYPASSRLS`. The isolation test runs as that role, against real PostgreSQL, with two tenants.
3. **Backups.** `pg_dump` fails on tables with policies. The backup role and both backup commands (cron and the deploy scripts) change in the same pull request that adds the policies.
4. **Login.** Tests that a tenant in the body, the query or a header is ignored, that a key of tenant A cannot read tenant B, and that single sign-on never takes the tenant from an unverified claim.
5. **Other stores** need their own scoping before any claim: Neo4j, Redis, document folders, audit and metrics, the Telegram poller.
6. Nothing is called multi-tenant, ready or secure before step 5 of stage 3 and the senior session's review.

## Unique keys (step 4)

A key that is unique today must include the tenant, or two tenants cannot use the same name, and a clash with an invisible row of another tenant is also a small leak (a silently skipped insert tells a tenant that another tenant has that text). `scripts/tenant_inventory.py` lists them:

- **Per tenant (9):** the data source name, the role name, the memory text hash, the approval code, the last reply per chat, the channel to role setting, the setting name, the folder approval name, and the person's name (lower case).
- **Global on purpose:** keys that find the tenant before it is known, or that are random. A channel sender and a single sign-on identity find the user, and so the tenant, of an incoming message; a login state, a key hash and a session hash are random secrets; run and spawn ids are random UUIDs. One identity belongs to one tenant.

**Two steps, so a release never breaks.** Step 4a (now): `db/schema.sql` gets the new per-tenant unique indexes next to the old global keys, and the eight `ON CONFLICT` statements name the new keys. The schema block is applied before the deploy, and the old code keeps working with it because the old keys are still there. Step 4b (later, after the release that uses the new keys is live): the old keys are dropped and the strict expected-failure test in `tests/test_tenant_rls.py` is removed. `tests/test_tenant_keys.py` already runs the state of 4b in a scratch database, through the real modules, as the restricted role with row-level security on.

## Login sets the tenant (step 5)

With `MULTI_TENANT_ENABLED` on:

- A personal key is looked up by one function, `ragleap_auth_key()` (`db/schema.sql`), because at that moment no tenant is known and row-level security would hide the user. It returns only what login needs (the person, the role, the key id and the tenant). With `db/tenant_rls.sql` applied, a role that skips row-level security (`ragleap_auth`, no login, read only on `users` and `user_keys`) owns it, and the application role may only execute it. The tenant is the tenant stored on the user row. With the flag off, the old query runs unchanged.
- The middleware runs the whole request, and its audit record (also a refusal), inside that tenant. Nothing in the request can set it: a header, the query, the body and a cookie are ignored (tested).
- The shared key and an open API (no key set) are the **default** tenant: the shared key is the operator's key, not a tenant's.
- **Single sign-on is switched off** while the flag is on: it has no identity provider per tenant yet, and a tenant must never be guessed from a login. Sessions are refused too. It comes back with per-tenant identity provider settings (stage 4).
- A tenant that cannot be used is refused (401), never replaced by the default.

Still pre-tenant, and not done here: a message that arrives in a channel (the sender finds the user and so the tenant), background threads, the scheduler and the queue.

## Threads, jobs and the queue (step 6)

A new thread, a `ThreadPoolExecutor` and `loop.run_in_executor` start with the `default` tenant; `asyncio.to_thread` and asyncio tasks keep the tenant. With `MULTI_TENANT_ENABLED` on:

- `tenant.bind(fn)` runs `fn` in a copy of the caller's context, tenant included. It is used where the code hands work to another thread: a background agent run (`core/agent_loop.py`), the time-limited model call (`core/employees/actions.py`; it writes the usage row, so without it the cost was booked to the default tenant) and the office file builder (`core/office_files.py`). `tests/test_tenant_threads.py` fails if any other module in `core/` or `channels/` starts a thread or a pool without it, unless it is listed with a reason (the Telegram poller and the voice socket belong to the default tenant).
- Scheduled jobs (background sync, proactive triggers, folder ingest, audit retention, sweep of stale runs) run once for every **active** tenant, each inside its own tenant (`tenant.each_tenant`, `tenant.active_tenants`); a failure in one tenant is logged by type only and does not stop the others. Without the flag they run once, as before. One process per database still runs them (the leader lock).
- A queued sync carries its tenant: the job is `core.queue.run_sync(tenant, data_source_id)` and the worker runs it inside that tenant; an invalid tenant fails the job. With the flag off the old job is queued unchanged.
- Without this, under row-level security a scheduled job would see only the default tenant's rows (shown in `tests/test_tenant_jobs_rls.py`).

Still open: the Telegram bot is the instance's default tenant's (per-tenant bots and the sender-to-tenant lookup belong to stage 4), the voice socket has no login, and the stores outside the database (Neo4j, Redis keys, folders).

## Office files (outside store 1)

With `MULTI_TENANT_ENABLED` on, a tenant other than `default` keeps its office files in its own sub-folder of the office files folder. The save, the size cap, the 7-day cleanup and the download all use that folder, so another tenant asking for the same file name gets 404. The `default` tenant keeps the old folder, and with the flag off nothing changes. The size cap now counts per tenant. `tests/test_office_files_tenant.py` covers it.

## Folder grants and folder ingest (outside store 2)

With `MULTI_TENANT_ENABLED` on, a folder grant belongs to the tenant named in front of the first `__` in its name: `acme__reports` is Acme's, and a grant with no `__` (such as `reports`) is the `default` tenant's. A tenant id never contains `_`, so the split is always clear. Folder ingest lists, reads, approves and shows the status of only the current tenant's grants; asking for another tenant's grant gives 404 (approve) or nothing (read). The last-result list shown by `GET /folder-ingest` is kept per tenant. With the flag off nothing changes.

Limits: a grant name is at most 32 characters including the tenant part. The grant is created on the host (`ragleap files add --name acme__reports`), so the operator must use the prefix. The agent file tools (`list_files`, `read_file`, `write_file`, `core/file_access.py`) and `GET /file-grants` now show and accept only the current tenant's grants, with the same rule (see below). `tests/test_folder_ingest_tenant.py` covers the rest.

## Redis and the queue (outside store 3)

The only module that talks to Redis is `core/queue.py`; `tests/test_tenant_redis.py` fails if any other file in `core/` or `channels/` imports `redis` or `rq`, so a new use has to be reviewed for tenants first (a key goes through `tenant.scoped_key`). The sync queue stays **one shared queue** on purpose: the job carries its tenant (`run_sync(tenant, source)`), so the worker command and the autoscaler example do not change, and Redis holds only ids. New in this step: the worker refuses a job whose tenant is not active (suspended or removed since it was queued), with a fixed error text. Limit: one tenant can fill the shared queue and slow the others. Separate queues per tenant (fairness) belong to the tenant lifecycle stage, because every worker would have to list the queue names.

## Knowledge graph (outside store 4)

Neo4j Community has one database, so with `MULTI_TENANT_ENABLED` on a tenant other than `default` gets its own node labels: `Document__acme` and `Entity__acme` instead of `Document` and `Entity`. Every Cypher text in `core/graph.py` is written with the tokens `__DOC__` and `__ENT__`, and `GraphService._run` puts in the current tenant's labels, so a query of one tenant cannot match a node of another. Relationships are only made between nodes of one tenant. The `default` tenant, and a deployment with the flag off, keep the plain labels: existing graph data needs no migration and its queries are unchanged. The tenant id is checked (a-z, 0-9, dash) before it is put into a label, because a label cannot be a query parameter. `tests/test_tenant_graph.py` fails if a literal label is written into a query.

The stand-in driver tests check Cypher text; `tests/test_tenant_graph_real.py` adds opt-in Neo4j 5 integration coverage of writes, lookup, traversal, document deletion and tenant erasure. Run it against a **disposable test graph**, never a live graph. Set `RAGLEAP_TEST_NEO4J_URI` (for example `bolt://localhost:7687`), `RAGLEAP_TEST_NEO4J_USER` (defaults to `neo4j`) and `RAGLEAP_TEST_NEO4J_PASSWORD` in the test environment, then run `python -m pytest tests/test_tenant_graph_real.py -v`. With no test URI it skips; a configured connection failure fails the test. To exercise the complete tenant erase path, also configure `DATABASE_URL` for a disposable PostgreSQL database with `db/schema.sql` applied (name ending in `_test` outside CI). One Neo4j server is still shared (one password, one memory pool); passing these tests does not establish server-level isolation.

## Audit and metrics (outside store 5)

With `MULTI_TENANT_ENABLED` on:
- Every audit **log line** (`AUDIT {...}` on the `ragleap.audit` logger) has a `tenant` field, so one shared log shipper can tell whose line it is. Flag off: no field, lines unchanged.
- `GET /audit` and `audit.list_events` show only the caller's tenant (a `tenant_id` filter in the query; row-level security does the same when it is applied, and the filter stays so an audit export is one tenant's even without it). The rows already carried `tenant_id`.
- `/metrics` series carry a `tenant` label (`ragleap_http_requests_total`, the duration histogram). The **default tenant** (the shared key, so the operator) sees every tenant's series; any other tenant sees only its own, and not the instance-wide numbers (requests in flight, dropped). Requests refused before a person was known are counted under the label `(none)`, which is not a valid tenant id. The tenant series have their own cap (`MAX_TENANT_SERIES`, 5000, all tenants together). Flag off: the series are as before, with no label.

Limits: the counters live in the memory of each process, as before. If the default tenant is also an ordinary customer, it sees the other tenants' request counts (routes and statuses only, no content); give customers their own tenant and keep `default` for the operator. Per-tenant audit retention and per-tenant metric budgets are not done. `tests/test_tenant_audit_metrics.py` covers it.

## Chat senders and Telegram (outside store 6)

A chat message arrives before any tenant is known. With `MULTI_TENANT_ENABLED` on, `core/channel_tenant.py` finds it out: the tenant is the tenant of the **active person whose chat is linked** (`link_channel`, `user_channels`), found by the database function `ragleap_channel_sender()` (the same idea as `ragleap_auth_key()`: it works before a tenant is set, and with `db/tenant_rls.sql` applied it is owned by `ragleap_auth`, which may now also read `user_channels`). The tenant is never read from the message. A chat linked to nobody belongs to the `default` tenant, as before. If the lookup fails, the message is **ignored**, never given to the default tenant. The Telegram webhook and the poller both handle each update inside that tenant, so the owner check (`is_owner_sender`), approvals, documents through Telegram and the answer all use that tenant's settings and data. Flag off: nothing is looked up and nothing changes.

Schema block needed before the flag is switched on: "step 5b" at the end of `db/schema.sql` (the function). If `db/tenant_rls.sql` is already applied, apply it again after the schema block (it is safe to run twice).

Limits: **one shared bot** (one `TELEGRAM_BOT_TOKEN`, one webhook secret); a bot per tenant needs per-tenant secrets (the settings stage) and is not done. A tenant's owner must link their own Telegram chat to their user, or their messages go to the `default` tenant. A chat can be linked once, so it belongs to one tenant; if it is also the `default` owner's chat, the link wins. WhatsApp and Discord now use the same helper (see below); the voice socket is not changed. `tests/test_channel_tenant.py` and `tests/test_channel_tenant_rls.py` cover it.

## Settings, secrets and budgets (outside store 7)

Dashboard settings (`core/settings.py`, `PUT /settings`) are stored per tenant in `app_settings`, API keys included (encrypted, write-only). With `MULTI_TENANT_ENABLED` on, each tenant reads, writes and clears only its own rows, and has its own cache: before this step the 5-second cache was **one list for the whole process**, so a tenant could be handed another tenant's values and keys inside that window, and clearing a setting removed it for every tenant. Both are fixed, with explicit `tenant_id` filters (row-level security does the same when it is applied; the filter stays because these rows hold API keys). The token caps (`core/budget.py`) now count the tenant's own usage (`llm_usage` rows already carried `tenant_id`).

Limits, in plain words:
- **A tenant that sets nothing uses the operator's environment values**, including the operator's LLM keys from `.env`, and the usage is the tenant's but the bill is the operator's. A mode that forbids inheriting environment secrets is not built.
- The cap numbers themselves (`BUDGET_*`) are still environment variables, so every tenant gets the same cap; per-tenant cap numbers are not built. Feature flags are environment variables too, so a flag is on for all tenants or none.
- One encryption key (`ADDON_ENCRYPTION_KEY`) protects every tenant's secrets.
- Until step 4b drops the old `app_settings` key, two tenants cannot hold the same setting name (a strict expected-failure test, `test_each_tenant_has_its_own_value_for_the_same_name`, says so; step 4b removes the marker).
- The dashboard overview counts (`core/office.py`) and the failed-login throttle (`core/auth_throttle.py`, per client address, in memory) are not scoped here.
`tests/test_tenant_settings.py` and `tests/test_tenant_budget.py` cover it.

## Fail closed: row-level security must be in force (stage 3, step 7)

Most queries have no tenant filter of their own; they rely on row-level security (`db/tenant_rls.sql`) to show a connection only its tenant's rows. That holds only when the application connects as the restricted role `ragleap_app` (a superuser, or a role with `BYPASSRLS`, skips it completely, and the standard Postgres image makes the configured user a superuser) and every table that has a `tenant_id` column has the `ragleap_tenant_isolation` policy with `FORCE`. Before this step nothing checked it while the program ran. Now, with `MULTI_TENANT_ENABLED` on, `core/tenant_guard.py` checks it (an answer is kept for 30 seconds) and **a tenant other than `default` is refused until it passes**:
- a request as that tenant gets HTTP 503 ("This server is not set up for more than one tenant yet.");
- a scheduled job skips that tenant (logged), a queued sync for it fails, a chat message of its people is ignored;
- the `default` tenant (the shared key, the single-tenant install) is never refused.

`GET /tenant/rls` (owner) shows the answer: `ok`, the `problems` (`role_is_superuser`, `role_bypasses_rls`, `tables_without_policy`, `check_failed`) and the tables that lack the policy. `MULTI_TENANT_REQUIRE_RLS=off` switches the refusal off (for a trial on a database that is not set up yet; the operator must know that nothing then keeps one tenant out of another's rows except the filters already in the code). It does not check that the role has no other way round (for example that it cannot change its own `app.tenant` setting): see the limit in `docs/tenant-rls.md`.

Also in this step: `has_live_owner` (the switch that refuses the shared key once an owner has a personal key) now counts only the **default** tenant's owners, because the shared key is the default tenant's key; an owner of another tenant used to switch the shared key off for the operator.

## Tenant lifecycle: create, suspend, first owner (stage 3, step 8)

With `MULTI_TENANT_ENABLED` on, the **operator** (the owner of the `default` tenant; the shared key counts) manages tenants through the API. Everyone else gets 403 ("Only the operator can manage tenants."); with the flag off the routes answer 404 "Not enabled.".

| Route | What it does |
|---|---|
| `GET /tenants` | every tenant: id, name, status, created |
| `POST /tenants` `{id, name}` | makes a tenant (id: a-z, 0-9 and dashes, 1 to 63, not a reserved word, not `default`); 409 if it exists |
| `POST /tenants/{id}/owner` `{name}` | makes the tenant's **first owner** and shows that owner's key once; 409 if the tenant already has an active owner. The owner makes more people and keys with the normal `/users` routes |
| `POST /tenants/{id}/suspend` and `/resume` | a suspended tenant is refused at login (403 "This tenant is not active."), its scheduled jobs are skipped, its queued syncs fail and its chat messages are ignored; nothing is deleted. The answer is kept 15 seconds |

The application role may not write the `tenants` table, so create and suspend go through two small database functions (`ragleap_tenant_create`, `ragleap_tenant_set_status`, schema block "step 8") that do that and nothing else; `ragleap_app` may only execute them (`db/tenant_rls.sql`). The `default` tenant cannot be suspended.

Order for a new tenant: `POST /tenants`, then `POST /tenants/{id}/owner`, hand the key to the customer, and only then (once row-level security is in force, see above) are they served.

Limits: **export and erase of a tenant do not exist yet.** Until step 4b drops the old global name key, two tenants cannot have a person with the same name. A tenant is not yet given its own settings, bot or documents folder at creation (they appear when it uses them). `tests/test_tenants_admin.py` and `tests/test_tenants_admin_rls.py` cover it.

## Tenant lifecycle: export and erase (stage 3, step 9)

Operator only (the owner of the `default` tenant), like the other `/tenants` routes.
- `GET /tenants/{id}/export` returns every row of the tenant as JSON, per table, with the row counts and a `sha256` of the data. Left out: secret hashes (key, session and login-state hashes), embeddings (derived data) and the value of secret settings. Over 25 MB the answer is 413: use `pg_dump` as `ragleap_backup` for a big tenant.
- `POST /tenants/{id}/erase` `{"confirm": "erase <id>"}` erases a **suspended** tenant for good: all its database rows (children before parents), its office files folder, its Neo4j labels, and last its row in `tenants` (database function `ragleap_tenant_delete`, schema block "step 9": only a suspended tenant that is not `default`). The delete is one transaction; if any row is left behind it is rolled back. The answer is a **proof**: rows before and deleted per table, the status of each step, what was kept, and what is left for the operator. If a step other than the database fails, the tenant row stays and the same request can be sent again.
- **The list of tables comes from the database** (every table with a `tenant_id` column), so a new table is covered without a code change. `tests/test_tenant_data.py` ties that list to `scripts/tenant_inventory.py`.
- **What is kept, on purpose:** a table with an "append-only" delete trigger (the signed agent run starts) refuses every delete, so its rows stay and the proof says so (`retained`). They hold ids, a role name, a depth and signatures, no content.
- **What the operator must still do:** remove the host folder grants named `<tenant>__*` and their staged files; backups taken earlier still hold the data until they expire; queued sync jobs for the tenant fail by themselves.

Limits: the real Neo4j integration test is opt-in (see Knowledge graph above); one request erases everything, there is no dry run (export first, and the confirm phrase is the guard); the proof is returned once and the audit log gets one `tenant.erased` line with the number of rows (the request itself is in the operator's audit trail). `tests/test_tenant_data.py` and `tests/test_tenant_data_rls.py` (the restricted `ragleap_app` role) cover it.

## WhatsApp and Discord (outside store 6, second part)

WhatsApp and Discord messages go through the same `channel_tenant.for_sender` as Telegram. The tenant is the tenant of the active person whose number (WhatsApp, any spelling the provider sends: with or without the plus) or channel id (Discord) is linked with `POST /users/{id}/channels`; an unlinked sender stays with the `default` tenant; a failed lookup, a suspended tenant or an unsafe database means the message is **ignored** (no answer; the webhook still answers its provider normally). Flag off: nothing is looked up. Limits: still one WhatsApp account and one Discord bot for the install (per-tenant provider settings are not built), and a Discord link is per channel, not per person. `tests/test_channel_tenant_more.py` covers both.

## Isolation sweep: evidence, not a claim (stage 3, step 10)

`tests/test_tenant_route_isolation.py` attacks every route in the route table, generated from `app.routes`, so a new route is swept without anyone remembering to add it. It runs on a scratch database set up the way a multi-tenant deployment must be: `db/schema.sql` and `db/tenant_rls.sql` applied, the application connected as the restricted role `ragleap_app`, `MULTI_TENANT_STRICT` on, the row-level security guard on, all feature flags on, and no network (Python sockets refuse to connect or to look up a name; the model, the embeddings, the page fetch and the Telegram send are stand-ins at the provider edge, and the code behind the routes is the real one).
1. Tenant A gets **one row in every tenant table**, made by a generic seeder that reads the database catalog (columns, types, foreign keys, CHECK constraints), every text column holding a canary string `CANARY-iso-a|table|column`. A table the seeder cannot fill fails the test, so a new table cannot hide.
2. A normal owner of tenant B calls **every route and method** (120 calls, 64 of them write calls), each path parameter filled with A's real ids. A write route that takes input is sent a body its handler accepts (the table `BODIES`), and every reference in it (an id, a role, a name) is A's. The 17 routes whose body carries a reference are called again with B's own ids in the path, so that a path that is not found does not hide the body. A new route that takes input and has no body in the table fails a test.
3. No response may contain any of A's canaries or ids (excluded: a value the caller itself sent in that call, and the name of something it has just created). A's rows must be exactly as before (count and md5 of every table), and no row of B may name an id or a folder grant of A.
4. States a seeded row cannot stand for have their own test: A has three real actions waiting for approval (signed by the application's own code), a running agent run with a child, and a run that waits for an action. B lists, reads, approves, rejects and cancels them by their real ids and gets 404 or its own data; A's rows are unchanged and nothing is sent. Then A's owner lists, approves, rejects and cancels them, and it works.
5. Controls keep the sweep honest:
   - tenant B asking with its own ids sees its own canaries in 43 responses, its chat answers among them, so retrieval from `chunks` is covered;
   - in that same run 45 of the 64 write calls succeed and change one of B's tables. The other 19 are listed in the test, each with its outcome and the reason (10 refusals, such as the operator-only routes; 8 that store nothing; 1 that gets no further than validation, `POST /auth/logout`). A write call that stops doing something, and a listed one that starts to, both fail the test;
   - the same attack with the application connected as a **superuser** (row-level security out of play) sees A's data in 41 responses and changes 20 of A's tables (so the test reseeds before each sweep), and the state test then finds and changes A's runs and actions;
   - switching row-level security off on one table at a time (`users`, `employee_memory`, `data_sources`, `chunks`) is found by the sweep, and so is a folder grant of A approved by B when the owner check of grants is switched off.

What it does **not** prove: the sweep judges the contents of answers and the stored rows, not status codes. It has one row per table and one body per route, so something that needs a second row or another field value is not seen. Not every tenant table can be reached through a route; for the others the evidence is `tests/test_tenant_rls.py`, which checks that every tenant table has the policy and that it is forced. The three provider webhooks and the Telegram, WhatsApp and Discord handlers behind them are not called here and have their own tests. Real model, embedding, page fetch, sending and connector calls are not made (stand-ins and the CSV connector take their place). A live agent thread is not run (rows stand in for a running run). The operator's own calls and the single sign-on routes (off in multi-tenant mode) are not covered, and neither are background threads, Neo4j, files and Redis, which have their own tests. It says that with this data and these routes nothing leaked through this configuration. It is the input an outside review should start from, not a replacement for one.

## File grants for the agent file tools (outside store 2, second part)

`core/file_access.py` (a senior-session file; a small flag-guarded edit, said so in the PR) now filters the runner's grants with `tenant.owns_grant`: the agent tools, the preview and write checks and `GET /file-grants` see only the current tenant's grants (`acme__reports` is Acme's, `reports` is the default tenant's). The runner's list is cached once for everyone and filtered on the way out, never before it is kept. With the flag on, up to 200 grants are read from the runner (20 when off, as before). The access-request text tells the owner to create the grant as `ragleap files add ... --name <tenant>__<name>`, because a grant without the prefix would be invisible to that tenant (and refuses a name that is too long once the prefix is added). Flag off: nothing changes. The runner itself is not tenant-aware: the host operator creates the grants and must use the prefix. `tests/test_tenant_file_grants.py` covers it.

## The Tenants page of the dashboard (stage 3, step 11)

On a server in multi-tenant mode the operator (the owner of the `default` tenant) gets a **Tenants** tab in the AI Office page; nobody else sees it (`GET /me` now also says `multi_tenant` and `tenant`, only when the flag is on; the page needs both). It uses only the routes above: a card for the protection check (`GET /tenant/rls`, with the problems in plain words), a form to make a tenant, and per tenant: make the first owner (the key is shown once and kept nowhere), Suspend (a second click confirms), Resume, Export (the counts, the sha256 and a download of the JSON) and, for a suspended tenant only, Erase for good (the typed phrase `erase <id>` plus a second click; the proof is shown: rows deleted, each step, what was kept, what is left for the operator). The default tenant has no buttons. Texts go in as text nodes only. `tests/test_office_tenants_tab.py` reads the page source (every call is a real owner-only route; the confirmation rules; the tab is hidden from everyone else); the author also ran the page in jsdom with a stand-in server.

## Usage caps per tenant (stage 3, step 12)

With `MULTI_TENANT_ENABLED` on, the six usage caps (`BUDGET_DAILY_TOKENS`, `BUDGET_MONTHLY_TOKENS`, `BUDGET_ROLE_DAILY_TOKENS`, `BUDGET_ROLE_MONTHLY_TOKENS`, `BUDGET_ROLE_DAILY_OVERRIDES`, `BUDGET_ROLE_MONTHLY_OVERRIDES`) can be set for each tenant. `core/budget.py` reads the tenant's own value first and the environment second, so the environment stays the operator's default for every tenant that has no cap of its own. With the flag off nothing changes: the caps come from the environment only, with no database access, and the six names are not dashboard settings.

Only the operator changes a tenant's caps: `GET` and `PUT /tenants/{id}/caps` (the same operator-only rules as the other `/tenants` routes; the body is `{"values": {"BUDGET_DAILY_TOKENS": "100000"}}`, a blank value removes the tenant's own cap). A tenant's own admin gets 403 "Only the operator can change usage caps." from `PUT /settings` for these names, so a tenant cannot raise its own cap. Values are whole numbers of tokens (0 = no cap, at most 10^12) and `role=number` lists. Until step 4b a second tenant cannot hold the same setting name as the first (the old key on `app_settings`); the caps behave like every other setting here.

## Feature switches per tenant (stage 3, step 13)

With `MULTI_TENANT_ENABLED` on, eight product switches can differ per tenant: `OFFICE_FILES_ENABLED`, `SPELLCHECK_ENABLED`, `REPORT_TEMPLATES_ENABLED`, `RESEARCH_ENABLED`, `SALES_ANALYSIS_ENABLED`, `AD_DRAFTS_ENABLED`, `MEMORY_ADMIN_ENABLED` and `CHANNEL_DOCUMENTS_ENABLED`. Each module asks `settings.flag(name)`: the tenant's own value (`true` or `false`) if the operator set one, otherwise the environment, which stays the operator's default. The operator may turn a feature on for one tenant while it is off for the rest, or off for one tenant while it is on for the rest. With the flag off the environment alone decides, with no database access, exactly as before, and the eight names are not dashboard settings.

Like the caps, only the operator sets them for a tenant: `GET` and `PUT /tenants/{id}/flags` (body `{"values": {"OFFICE_FILES_ENABLED": "true"}}`; a blank value removes the tenant's own value). A tenant's own admin gets 403 from `PUT /settings` for these names. The switches that decide what the agent may run or touch (`CODE_EXEC_ENABLED`, `SHELL_EXEC_ENABLED`, the file tools, `AGENT_LOOP_ENABLED`, `SUBAGENTS_ENABLED`) are deliberately **not** per tenant: they stay one setting for the whole install and the route refuses them. The same step 4b limit applies as for the caps.

The caps and the switches are also on the Tenants tab of the dashboard: the "Caps and switches" button of a tenant (the operator's own tenant too) shows the six caps and the eight switches and whether each value is the tenant's own or the server's default. A cap is saved only if it changed, a blank cap removes the tenant's own value, and each switch can be set on, off or back to the default.

## No environment secrets for tenants (stage 3, step 14)

By default a tenant that stores no API key of its own runs on the key in the server's environment, and the bill is the operator's. With `MULTI_TENANT_NO_ENV_SECRETS=true` (off by default; only in multi-tenant mode) a tenant other than `default` never uses an environment value of a **secret** setting (the LLM and embedding API keys): `settings.get` answers with the caller's default, `settings.source` says `default`, and the Settings page shows the key as not set. The tenant's own stored key works as before. Settings that are not secrets (model names, URLs) are still inherited, and the `default` tenant, which is the operator's, always uses the environment. Switching it on means each tenant must store its own key before its AI employees can answer; turning it on is the operator's decision.

## Operator rollout preflight (issue #1798)

This is a record for operator decisions, not a rollout procedure or an
authorization to make changes. For each installation, the operator records
the release/commit, environment label, confirmation date, responsible person
and an evidence reference. Keep evidence in the operator's restricted
records; do not put credentials, connection strings, tenant identifiers,
backup contents or customer data in this document or in public issues.

Each item starts **Not yet**. Only the operator may record **Operator-confirmed**
when there is evidence for that installation. A merge, a release tag or a
scratch test result alone is not evidence that a deployment has happened.
If confirmation is missing or stale, leave the item as Not yet.

| Gate or decision | Evidence the operator records | Status |
| --- | --- | --- |
| Schema prerequisite | Confirmation of the applicable schema blocks and the release that depends on them. | Not yet |
| Step 4b compatibility ([#1796](https://github.com/ragleap/ragleap-core/issues/1796)) | Maintainer confirmation that the release containing [#1691](https://github.com/ragleap/ragleap-core/pull/1691) is live across all production writers, plus the operator's deployment record. Until that gate is confirmed, step 4b remains pending. | Not yet |
| Application database role | Operator's evidence of row-level security status and the `ragleap_app` role for app, worker and voice, consistent with [tenant-rls.md](tenant-rls.md). | Not yet |
| Backup role and recoverability | Operator's record of the `ragleap_backup` role for nightly and pre-deploy backups, a restore verification record and ownership of the recovery plan. | Not yet |
| Rollback decision | Reference to an approved rollback plan for the applicable version, responsible operator and criteria for stopping or deferring the rollout. | Not yet |
| Mode and secret-inheritance decisions | Operator's recorded decisions for `MULTI_TENANT_ENABLED`, `MULTI_TENANT_STRICT` and `MULTI_TENANT_NO_ENV_SECRETS`; this checklist does not set values. | Not yet |
| Tenant setup decisions | Operator's recorded decisions on tenancy, usage caps and feature switches; no tenant is created or modified by this checklist. | Not yet |
| Independent review ([#1799](https://github.com/ragleap/ragleap-core/issues/1799)) | Maintainer's reviewer and budget decision, written review of the applicable version, and the operator's acknowledgement of its scope and outstanding findings. | Not yet |

The conditions above and the order in
[#1798](https://github.com/ragleap/ragleap-core/issues/1798) remain in force.
The independent review is a separate gate for public wording, not something
that this checklist or the existing test evidence can replace. Completion of
the checklist does not itself authorize a deployment or change the status
of the project.

## Rules for new code now

- Keep data access for a feature in one module, so a tenant filter can be added in one place.
- Do not hard-code "the one owner" or one approval channel.
- Put a name that is shared (a folder, a queue key) behind a helper.
- Say in the pull request body if the change adds a table, a global setting or a shared file.
- No "multi-tenant", "secure" or "enterprise-grade" wording in the docs or the README without evidence.
