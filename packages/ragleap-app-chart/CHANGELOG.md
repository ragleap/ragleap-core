# Changelog

All notable changes to `ragleap-app-chart` are documented here. Format loosely
follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.3.4] - 2026-12-29

### Changed

- Updated the README status to match the current chart version and added a regression test for the published version.

### Upgrading

- The default Postgres service now mounts its volume at `/var/lib/postgresql/data`, with `PGDATA` moved to match. CI upgrades from 0.3.3 and checks that a row written before the upgrade is still there.
- `replicaCount: 0` is now rejected. Earlier versions ran one replica for that value.

### Added

- Per-service `nodeSelector`, `tolerations`, and `affinity` pod placement settings.
- Persistent services can choose `storageClassName` and `accessModes`; the default remains `ReadWriteOnce`.
- Per-service `startupProbe`, `readinessProbe`, and `livenessProbe` values pass through to the container when supplied.

### Fixed

- Helm now rejects duplicate or invalid service names, unknown and self dependencies, incomplete `initChown` settings, and autoscaling configurations that cannot work with the chart's single persistent claim or resource requests.
- Added a values schema for service and scaling field types and bounds.

### Added

- Persistent services can set `mountPath` to mount their PVC where the image expects its data. The default remains `/data`; the optional permission initializer uses the same path.

## [0.3.3] - 2026-12-24

### Fixed

- An exposed service could not be reached through its Ingress where NetworkPolicy is enforced. Set `ingress.controllerNamespace` to the namespace of your ingress controller to admit it. The default is empty, so existing installs do not change.

## [0.3.2] - 2026-10-19

### Changed

- The project URLs on the package page (Source, Changelog, Issues) now point to github.com/ragleap/ragleap-core, where the repository moved from antonyrag/ragleap-core. No code or chart changes.

## [0.3.1] - 2026-10-17

### Fixed

- The wheel now includes the Helm chart. Earlier releases (including 0.3.0) shipped only the Python module, because the build table was misnamed and no files were included. `pip install` now gives you `helm/ragleap-app-chart`.



## [0.3.0] - 2026-10-08

### Added

- Optional per-service `autoscaling` (HorizontalPodAutoscaler): `enabled`, `minReplicas` (default 1), `maxReplicas` (required), `targetCPUUtilizationPercentage` (default 80). Off by default.
- Optional per-service `pdb` (PodDisruptionBudget): `enabled`, `minAvailable` (default 1). Off by default.
- The Deployment omits `replicas` when autoscaling is enabled, so a Helm upgrade does not reset the HPA's replica count.

### Verified (live on kind)

- Defaults render no HPA and no PDB; a missing `maxReplicas` fails with a clear message.
- Scale-up from 1 to 4 replicas under CPU load, with all new pods Running.
- PDB `ALLOWED DISRUPTIONS` went from 0 (1 replica) to 3 (4 replicas).

### Known limitations

- Scale-down was not observed; the test was cleaned up before the 5-minute stabilization window ended.
- PDB behaviour during a real node drain is untested.
- A PDB with `minAvailable: 1` on a single replica blocks voluntary drains.
- CPU-percentage autoscaling needs a CPU `requests` value on the service and metrics-server in the cluster.

## [0.2.1] - 2026-10-03

### Changed

- Package metadata only, no chart or code changes: added PyPI `keywords`, fuller trove classifiers (audience, MIT license, topic) and `[project.urls]` (Documentation, Source, Changelog, Issues) so the package is discoverable on PyPI.

## [0.2.0]

### Added

- `command`/`args` support per service in `deployment.yaml` -- a real, structural gap found while building the worked example below (not previously supported at all, for any reason, on any service). Discovered live: a worked example using `hashicorp/http-echo` set its message via `env:`, deployed successfully, but returned the image's baked-in default text instead -- because `http-echo` is configured via a command-line flag (`-text=...`), not an environment variable, and the chart had no way to override the container's command/args at all. Fixed by mirroring the exact pattern already used in `ragleap-ops` (`command: {{ .Values.voice.command | toJson }}`). Re-deployed live against the same real kind cluster after the fix and confirmed the correct response (`hello from ragleap-app-chart`) via a live port-forward and curl -- not just `helm template` output.
- Worked example (`values-example.yaml`, `EXAMPLE.md`) -- a genuinely different, non-RagLeap stack (`redis` + a small HTTP service) deployed live end-to-end on a real kind cluster. Chosen specifically to prove a different case than the existing default `web`+`postgres` example: Redis's official image already defaults its data directory to `/data`, so this proves a persistent service that needs zero mount-path overrides, in contrast to postgres needing an explicit `PGDATA` override. See EXAMPLE.md for the full walkthrough.

### Added (prior)

- Multi-environment values pattern (`values-dev.yaml`, `values-staging.yaml`, `values-prod.yaml`), porting the proven approach from `ragleap-ops` into this generic chart. Because this chart's `services:` field is a list (not a scalar), and Helm does not merge list entries by key, each environment file is a full override, not a partial one -- a genuine structural difference from `ragleap-ops`'s scalar-field overrides, documented inline in each file. Verified via `helm lint` (clean) and `helm template -f values-{env}.yaml` for all three environments: dev renders 1 replica + ingress disabled, staging renders 1 replica + ingress enabled with a staging hostname, prod renders 3 replicas for the stateless example service and correctly keeps the stateful example service at 1 replica, matching the same stateful-service-does-not-scale-via-replicaCount principle already established in `ragleap-ops`.

### Fixed

- First live cluster deploy (helm install against a real kind cluster) found 2 real bugs in the default example config, neither previously caught by helm lint/helm template alone:
  1. `defaultSecurityContext`'s `runAsNonRoot: true` had no accompanying `runAsUser` -- rejected postgres:16 outright, same class of bug found and fixed in ragleap-ops earlier the same day (confirmed via `docker run --rm postgres:16 id postgres` -- UID 999, not assumed). Fixed generically: added an opt-in per-service `initChown` flag in deployment.yaml that renders a one-time root `fix-permissions` init container using the service's own declared `securityContext.runAsUser` -- not hardcoded to any specific UID, since this chart is not RagLeap-specific and different services will need different UIDs.
  2. The chart hardcodes `/data` as the mount path for any `persistent: true` service. postgres's official image defaults to `/var/lib/postgresql/data`, not `/data` -- without an explicit `PGDATA` override, postgres would have initialized on the container's ephemeral filesystem, silently NOT persisting to the actual PVC. This is a real, generic risk for any persistent service whose image doesn't default to `/data` specifically -- documented here as a known gap; the chart does not currently warn or validate this automatically.

### Verified

- Full `helm install` against a real local kind cluster (Docker Desktop, Windows) using the chart's own default example `services:` list (web + postgres) -- the genericity proof the design proposal explicitly requires ("proven against a non-RagLeap toy app"). After the above fixes: `postgres` reached `1/1 Running`, 0 restarts sustained. Verified data genuinely persists to the mounted volume, not just that the pod is green: `SHOW data_directory;` confirmed `/data/pgdata`, matching the PGDATA override, not the container's ephemeral root filesystem.
- `web`'s `ImagePullBackOff` is expected (default example uses a placeholder `myorg/myapp:latest` image that doesn't exist on any registry) and doesn't reflect on chart correctness.
- Confirmed the existing NetworkPolicy/PVC/resources/securityContext override logic (previously only template-verified via helm template) now also proven against real deployed resources, not just rendered YAML.

### Known limitations

- The volume mount path defaults to `/data`; services whose image expects another directory should set `mountPath`.
- `initChown` without a numeric `securityContext.runAsUser` is now rejected while rendering instead of producing a malformed permission command.


### Added

- Generic `services:` schema in `values.yaml` — arbitrary list of services, each rendering its own Deployment, Service, and (conditionally) PVC, NetworkPolicy, and Ingress via Helm `range` loops. Not hardcoded to any specific app.
- Deny-by-default NetworkPolicy per service, with ingress rules derived automatically from other services' `dependsOn` entries — same design philosophy as `ragleap-ops`'s NetworkPolicies, generalized to arbitrary service names.
- Per-service `resources` and `securityContext` overrides, falling back to chart-level `defaultResources`/`defaultSecurityContext` when omitted — secure-by-default per the design proposal's stated principles.
- Optional per-service Ingress + cert-manager TLS via `expose: true` + `hostname`.

### Verified

- `helm lint` passes clean against the base `values.yaml` example (two services: stateless+exposed `web`, stateful+internal `postgres`).
- `helm template` output confirmed correct for: per-service resource/securityContext override vs. chart-default fallback, persistent-vs-non-persistent volume mounting, `dependsOn`-derived NetworkPolicy ingress rules (verified both the deny-all case and the allow-from case), and `expose`-gated Ingress generation (exactly one Ingress rendered, for the exposed service only).

### Known limitations

- **No live cluster deploy performed yet.** All verification above is template-rendering level (`helm lint`/`helm template`) only — held back due to sustained high CPU steal time on the test VPS during this session. Live `kind` cluster testing (pods actually reaching `Running`, NetworkPolicy enforcement actually tested under Calico, Ingress+TLS chain actually proven) remains outstanding before this chart can be called genuinely proven, matching the standard every other feature in this repo has been held to.
- No CI-based chart testing (`ct`/`helm unittest`) yet — verification so far is manual, not automated.
- StatefulSet support, multi-container pods, and path-based Ingress routing are explicitly out of scope for v1, per `GENERIC-K8S-CHART-PROPOSAL.md`.
