# Tenant isolation evidence index for an outside reviewer

**Status (2026-12-27): evidence inventory only.** This is input to
[issue #1799](https://github.com/ragleap/ragleap-core/issues/1799), not a
completed independent review, certification, security claim or decision to
enable a shared installation. The [multi-tenant plan](multi-tenant.md),
[operator rollout issue #1798](https://github.com/ragleap/ragleap-core/issues/1798)
and [internal self-review checklist](security-self-review.md) still apply.
The reviewer, budget, scope, conclusions and rollout decision remain open.

## Exact source and version

| Item | Reference |
| --- | --- |
| Source examined | [`f677a258ec0b3903fc8ba8491bbad28cbeef34bf`](https://github.com/ragleap/ragleap-core/commit/f677a258ec0b3903fc8ba8491bbad28cbeef34bf), main on 2026-12-27 before this document |
| Published application release | [v0.14.8](https://github.com/ragleap/ragleap-core/releases/tag/v0.14.8), commit [`a1698cd7958802c8743d0465f427be7641f7528c`](https://github.com/ragleap/ragleap-core/commit/a1698cd7958802c8743d0465f427be7641f7528c). The release notes say there is no database change in this release. |
| Application API version | 0.14.8 in [`core/api.py`](../core/api.py), on both the release and the examined source |
| Related library manifests at the examined source | [ragleap-security 0.4.0](../packages/ragleap-security/pyproject.toml), [ragleap-vectorstores 0.7.1](../packages/ragleap-vectorstores/pyproject.toml), [ragleap-graph 0.11.0](../packages/ragleap-graph/pyproject.toml) |
| Core CI environment defined at the examined source | Python 3.11, `pgvector/pgvector:pg16`, `neo4j:5`; [CI workflow](../.github/workflows/ci.yml). The service tags and Python minor version are not exact image digests or patch versions. |
| Dependency lock snapshot (not a record of installed CI dependencies) | [`requirements.lock`](../requirements.lock): fastapi 0.143.1, psycopg2-binary 2.9.13, neo4j driver 6.4.0, redis 8.1.0, rq 2.12.0, pytest 9.1.1, pytest-asyncio 1.4.0. The core CI workflow installs `requirements.txt`, not this lock. |

All relative source links below are paths at the examined commit. A reviewer
should use that commit, or record a new exact commit and re-evaluate the
evidence. The release and the later main snapshot are not interchangeable.

## Recorded runs (not fresh results)

- [Merged PR #2053](https://github.com/ragleap/ragleap-core/pull/2053),
  merge commit [`ec12760c57e948b0b51bc142ed61f58a52be2069`](https://github.com/ragleap/ragleap-core/commit/ec12760c57e948b0b51bc142ed61f58a52be2069)
  (2026-12-17), added accepted write bodies, provider stand-ins and
  approval/run-state cases. Its author reported a full core suite on
  PostgreSQL 16 with pgvector: **5327 passed, 21 skipped, 2 expected failures**.
  That is the author's historical result, not a new run for this document.
  [CI on the merge](https://github.com/ragleap/ragleap-core/actions/runs/49950166124)
  also recorded success.
- A [2026-12-21 comment on #1809](https://github.com/ragleap/ragleap-core/issues/1809#issuecomment-7918702792)
  reports 17 passing sweep cases on then-current main, without an exact
  commit or complete local environment. Keep it as a separately attributed
  historical observation. Issue #1809 was still open when this index was made.
- Release commit `a1698cd7958802c8743d0465f427be7641f7528c`:
  [CI](https://github.com/ragleap/ragleap-core/actions/runs/52063851796),
  [core-tests job](https://github.com/ragleap/ragleap-core/actions/runs/52063851796/job/160982836327),
  [CodeQL](https://github.com/ragleap/ragleap-core/actions/runs/52063851832),
  [Plugin Security Scan](https://github.com/ragleap/ragleap-core/actions/runs/52064831181),
  [image publication](https://github.com/ragleap/ragleap-core/actions/runs/52064831140)
  and [ingress TLS test](https://github.com/ragleap/ragleap-core/actions/runs/52064831205).
  The workflow records showed success.
- Examined source `f677a258ec0b3903fc8ba8491bbad28cbeef34bf`:
  [CI](https://github.com/ragleap/ragleap-core/actions/runs/52078608329),
  [core-tests job](https://github.com/ragleap/ragleap-core/actions/runs/52078608329/job/161043843054),
  [CodeQL](https://github.com/ragleap/ragleap-core/actions/runs/52078608402)
  and [Plugin Security Scan](https://github.com/ragleap/ragleap-core/actions/runs/52078608382).
  The workflow records showed success. The separate
  [Translate README run](https://github.com/ragleap/ragleap-core/actions/runs/52078608368)
  failed during the translation-branch preparation step; it is not a
  tenant-isolation test result.

Those records identify workflow outcomes. The core-tests job definition runs
the core pytest suite, a separate Neo4j tenant graph integration test and a
Docker file-grant test in CI. Per-case logs, exact resolved dependency
versions and container digests were not available in the inspected public
job summary; this index does not infer individual pass or skip counts from
workflow success. CodeQL, plugin scan, image publication and TLS checks are
not an independent application assessment.

## Coverage map (source inspection)

These are existing tests to locate and evaluate. The table describes the
test design from source, **not** a fresh verdict on the implementation.

| Area | Existing evidence paths | Boundary of this evidence |
| --- | --- | --- |
| Table inventory, schema, database context and RLS | [Inventory](../tests/test_tenant_inventory.py), [schema](../tests/test_tenant_schema.py), [connection context](../tests/test_db_tenant.py), [RLS](../tests/test_tenant_rls.py), [RLS guard](../tests/test_tenant_guard.py), [guard integration](../tests/test_tenant_guard_rls.py); [role/schema notes](tenant-rls.md) | The inventory and guard tests describe their own configurations. RLS tests depend on the scratch database and role setup; they do not establish the privileges or configuration of an installation. |
| Identity, tenant context and administration | [Login](../tests/test_tenant_login.py), [tenant context](../tests/test_tenant.py), [admin](../tests/test_tenants_admin.py), [admin with RLS](../tests/test_tenants_admin_rls.py) | Personal-key and operator behavior have specific tests. Per-tenant SSO is still a separate design/review decision ([#1797](https://github.com/ragleap/ragleap-core/issues/1797), [design](tenant-sso-design.md)). |
| Route reads/writes, state transitions | [Generated route sweep](../tests/test_tenant_route_isolation.py), [sweep explanation](multi-tenant.md#isolation-sweep-evidence-not-a-claim-stage-3-step-10) | Uses a synthetic two-tenant database, accepted write bodies, response and row checks, controls and provider stand-ins. Some routes and outcomes are explicitly exempt; no live provider calls, live agent thread or broad input/state exploration. |
| Background jobs, queue and Redis | [Threads and jobs](../tests/test_tenant_threads.py), [jobs with RLS](../tests/test_tenant_jobs_rls.py), [Redis/queue](../tests/test_tenant_redis.py) | Includes context propagation and a queue-module inventory. It is not a measurement of long-running mixed workloads or queue fairness. |
| Graph storage | [Stand-in driver](../tests/test_tenant_graph.py), [real Neo4j 5 tests](../tests/test_tenant_graph_real.py), [tracking #1808](https://github.com/ragleap/ragleap-core/issues/1808) | Stand-ins check generated query behavior; the opt-in integration tests use a disposable graph and configured database for the erasure path. They do not establish server-level separation. |
| Office files and file grants | [Office files](../tests/test_office_files_tenant.py), [folder ingest](../tests/test_folder_ingest_tenant.py), [file grants](../tests/test_tenant_file_grants.py), [Docker file-grant tests](../tests/test_sandbox_files_docker.py) | Review filesystem and deployment permissions separately. The [v0.14.8 notes](https://github.com/ragleap/ragleap-core/releases/tag/v0.14.8) describe a separate new-entry file-text retention change, not proof about historic records. |
| Audit and metrics | [Tenant audit/metrics](../tests/test_tenant_audit_metrics.py), [audit retention notes](audit-retention.md) | Operator visibility and resource limits are policy decisions; shared-instance observation is tracked in [#1800](https://github.com/ragleap/ragleap-core/issues/1800). |
| Settings, environment inheritance, budgets and flags | [Settings](../tests/test_tenant_settings.py), [no inherited environment secrets](../tests/test_tenant_no_env_secrets.py), [budget](../tests/test_tenant_budget.py), [caps](../tests/test_tenant_caps.py), [flags](../tests/test_tenant_flags.py), [keys](../tests/test_tenant_keys.py) | Opt-in inheritance and operator defaults matter. The old global keys and rollout sequencing remain an operator/maintainer decision in [#1796](https://github.com/ragleap/ragleap-core/issues/1796). |
| Channel senders | [Sender tests](../tests/test_channel_tenant.py), [additional channels](../tests/test_channel_tenant_more.py), [sender/RLS](../tests/test_channel_tenant_rls.py) | Provider stand-ins and scope checks do not establish live webhook, external account or provider-level separation. |
| Tenant lifecycle | [Data lifecycle](../tests/test_tenant_data.py), [data lifecycle with RLS](../tests/test_tenant_data_rls.py), [tenant admin with RLS](../tests/test_tenants_admin_rls.py) | Review lifecycle, derived stores, backup/restore and retention against a defined deployment independently. |

## Checks actually run for this index

On the examined source, the six existing static schema/inventory tests and
four existing SSO documentation checks were run locally: **10 passed**
(Python 3.12.16, pytest 9.2.0). The safe subset excluded the global test
conftest, plugin autoload and cache; it read the source, schema, inventory and
documentation without a database or network:

```sh
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest --noconftest -p no:cacheprovider -s tests/test_tenant_inventory.py tests/test_sso_docs.py -q
```

The optional asyncio configuration warning was observed because plugin
autoload was disabled. No product code changed. Relative Markdown links were
checked against the examined checkout and whitespace was checked using
`git diff --check`.

## Not run or not established by this index

- No fresh full core suite, generated route sweep, real PostgreSQL/pgvector,
  Redis, Neo4j, Docker runtime, provider or channel tests were run here. The
  records above are historical or hosted workflow metadata, not new results.
- No production or customer records, deployment configuration, live secrets,
  actual provider requests, external assessment or penetration test were
  examined. A successful test in a disposable environment is not evidence
  about a running customer deployment.
- The route sweep's input/state limits, provider stand-ins, non-route stores,
  operator-specific behavior, per-tenant SSO, background concurrency, backup
  recovery, resource isolation and operational rollout all need review against
  the applicable threat model and exact deployment configuration.
- Independent reviewers should record the actual commit, application/package
  versions, test environment and image digests, commands and per-case results
  (including skipped/expected failures), evidence retained, outstanding limits
  and follow-up owners. Use disposable synthetic tenants and authorized
  test services, and record any assumptions separately from observations.
  Keep sensitive findings out of the public issue and follow
  [SECURITY.md](../SECURITY.md).

This index does not close #1799, authorize rollout, or support a public claim
about the security or readiness of a shared deployment.
