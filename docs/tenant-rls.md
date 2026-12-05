# Row-level security for tenants (opt-in)

This is step 3 of `multi-tenant.md`. It is **off**: nothing applies it by itself, and it is not part of `db/schema.sql`. It adds a second lock under the tenant column: the database itself shows a connection only the rows of its own tenant. It protects against code that forgets a tenant filter. It does not protect against someone who can run any SQL as the application role (that role can change its own `app.tenant` setting).

**Do not apply it to a production install until all of these are in place:** the application connects as `ragleap_app` (below); login finds the user and the tenant without a tenant being set (a later step: until then no one can log in under strict mode); backups use `ragleap_backup`; threads, the scheduler and the queue carry the tenant (a later step); and the unique keys in `scripts/tenant_inventory.py` are widened (a later step: until then a second tenant that imports a text another tenant already has is silently skipped, which tells it the text exists; `tests/test_tenant_rls.py` keeps a strict expected-failure test for this).

## Files

- `db/tenant_rls.sql`: run it as the table owner after `db/schema.sql`, and again after every schema update that adds a table (a test fails if its table list and `scripts/tenant_inventory.py` differ). Safe to run twice.
- `db/tenant_rls_off.sql`: undoes it (policies, forced security, the strict setting of the role). The roles stay.

## What it does

1. Creates two roles with no login: `ragleap_app` (no superuser, no `BYPASSRLS`, cannot create anything; read and write on the tables, read only on `tenants`) and `ragleap_backup` (`BYPASSRLS`, read only). Give them a login yourself: `ALTER ROLE ragleap_app LOGIN PASSWORD '...'` (type the password into the terminal; it is not in any file).
1b. Creates a third role, `ragleap_auth` (no login, `BYPASSRLS`, read only on `users` and `user_keys`) that owns the login lookup function `ragleap_auth_key()`; `ragleap_app` may only execute it (see `multi-tenant.md`, login).
2. `ALTER ROLE ragleap_app SET app.tenant_strict = 'on'`: every session of that role refuses rows that have no tenant, even a connection that skips `core/db.py`.
3. On each of the 29 tenant tables: row-level security on and **forced**, with one policy: a row is visible and writable only when its `tenant_id` is the tenant of the connection (`ragleap_tenant()`).

## Why a separate application role

The table owner skips row-level security unless the tables use `FORCE`, and superusers and roles with `BYPASSRLS` skip it always. The standard Postgres image makes `POSTGRES_USER` a superuser, so an application that connects as that user is not protected at all (`tests/test_tenant_rls.py` shows a superuser seeing every tenant). The application must connect as `ragleap_app`: change `DATABASE_URL` of the app, worker and voice services (in `docker-compose.yml`, which this change does not touch).

## Backups

`pg_dump` fails on a table with a policy for any role that does not bypass it (tested for `ragleap_app`). Use `ragleap_backup` for the nightly backup and for every pre-deploy dump, in the cron job and in every deploy script, for example:

    PGPASSWORD=... pg_dump -h db -U ragleap_backup -d ragleap_core -Fc > backup.dump

(tested: a dump made as `ragleap_backup` contains the rows of every tenant). Restore as the owner.

## Limits

- Embedding size changes (`core/vector_dims.py` runs `ALTER TABLE` and `CREATE INDEX`) need the owner role, not `ragleap_app`.
- The policies add a filter on every query. There is no index on `tenant_id` yet; add indexes (with `CREATE INDEX CONCURRENTLY`, by hand) before a table gets large.
- Other stores (Neo4j, Redis, document folders, audit export, metrics, the Telegram poller) are not covered by this.
- Not a claim that core is multi-tenant, ready or secure.
