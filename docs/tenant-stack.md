# One deployment per tenant (model A)

This is the first way to serve several customers (see `multi-tenant.md`): each customer gets its own copy of RagLeap with its own database. It gives the strongest separation and needs no change to the data model. `scripts/tenant_stack.py` prepares a tenant and prints the commands. **It never runs Docker or git, and it never prints a secret.** It has not been run against Docker by its author; try it on a spare machine first.

## Why each tenant has its own checkout

The compose file builds from its own folder, reads the `.env` next to it and mounts `./grants` relative to that folder. A separate checkout therefore gives a tenant its own settings and its own file grants. A unique compose project name (`-p ragleap-NAME`) gives it its own containers, network and volumes. The six host ports (app, database, voice, graph web, graph bolt, Redis) come from the environment, so the script gives each tenant a block of ten ports from 20000 and skips ports that are in use.

## Prepare a tenant

    python3 scripts/tenant_stack.py create acme

This writes `~/ragleap-tenants/acme/tenant.env` (mode 0600) with the project name, the ports and new secrets (database password, graph password, voice token, API key), records the tenant in `registry.json`, and prints the commands:

1. `git clone` the code into `~/ragleap-tenants/acme/app` (choose a tag with `--ref`).
2. Copy `tenant.env` to `app/.env`, then **type the model provider key into that file yourself** (do not paste it into a chat).
3. `docker compose -p ragleap-acme up -d --build`.

`python3 scripts/tenant_stack.py list` shows the tenants and ports; `commands acme` prints the commands again, including a database backup, an upgrade, stop, and the delete-everything command (marked, with a reminder to back up first).

## Rules the script keeps

- A tenant name is 1 to 63 lower-case letters, digits or dashes (the same rule as `core/tenant.py`).
- It refuses a name that exists and never replaces the secrets of a tenant that is running.
- The files are private: the folder is mode 0700 and the settings file 0600.
- Shell words in the printed commands are quoted.

## Limits

- Each tenant is a full copy of the stack: more disk, more memory, and upgrades and backups run once per tenant. Check free disk first (a start needs more than 3 GB).
- Nothing here wires the tenants together; there is no shared login, no shared dashboard and no billing.
- The model provider key and the channel bot tokens are per tenant and are added by the operator.
- No claim about security or enterprise use follows from this script. Isolation between tenants is the isolation Docker and the operator's machine give.
