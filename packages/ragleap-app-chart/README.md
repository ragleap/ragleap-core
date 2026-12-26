# ragleap-app-chart

A generic, reusable Helm chart for deploying arbitrary services to
Kubernetes — built by RagLeap, but not specific to RagLeap.

Unlike `ragleap-ops` (which is hardcoded to RagLeap Core's own 4
services), this chart takes an arbitrary `services:` list in
`values.yaml` and renders resources for each service via range loops.
Point it at your own app; it doesn't know or care what RagLeap is.

<img src="https://mermaid.ink/svg/Zmxvd2NoYXJ0IFRECiAgICBjbGFzc0RlZiBzb3VyY2UgZmlsbDojMWUzYTVmLHN0cm9rZTojNGE5MGQ5LGNvbG9yOiNmZmYKICAgIGNsYXNzRGVmIG1hbmlmZXN0IGZpbGw6IzRkMzMxOSxzdHJva2U6I2Y1OWUwYixjb2xvcjojZmZmCiAgICBjbGFzc0RlZiBjaGFydCBmaWxsOiMzZDI2NDUsc3Ryb2tlOiNhODU1ZjcsY29sb3I6I2ZmZgogICAgY2xhc3NEZWYgY2x1c3RlciBmaWxsOiMxYTRkM2Esc3Ryb2tlOiMyMmM1NWUsY29sb3I6I2ZmZgoKICAgIFZhbHVlc1sidmFsdWVzLnlhbWw8YnIvPmFyYml0cmFyeSBzZXJ2aWNlczogbGlzdDxici8+bm90IGhhcmRjb2RlZCB0byBSYWdMZWFwIl06Ojpzb3VyY2UgLS0+IFJhbmdlWyJIZWxtIHJhbmdlIGxvb3BzPGJyLz5wZXItc2VydmljZSByZW5kZXJpbmciXTo6OmNoYXJ0CgogICAgUmFuZ2UgLS0+IERlcGxveVsiRGVwbG95bWVudCArIFNlcnZpY2U8YnIvPnBlciBzZXJ2aWNlIl06OjptYW5pZmVzdAogICAgUmFuZ2UgLS0+IFBWQ1siUFZDPGJyLz5pZiBwZXJzaXN0ZW50OiB0cnVlIl06OjptYW5pZmVzdAogICAgUmFuZ2UgLS0+IE5ldFBvbFsiTmV0d29ya1BvbGljeTxici8+ZGVueS1ieS1kZWZhdWx0LCBkZXJpdmVkIGZyb20gZGVwZW5kc09uIl06OjptYW5pZmVzdAogICAgUmFuZ2UgLS0+IEluZ3Jlc3NbIkluZ3Jlc3MgKyBUTFM8YnIvPmlmIGV4cG9zZTogdHJ1ZSJdOjo6bWFuaWZlc3QKCiAgICBEZXBsb3kgLS0+IEtpbmRUZXN0WyJMaXZlIGtpbmQgY2x1c3RlciB0ZXN0PGJyLz53ZWIgKyBwb3N0Z3JlcyBleGFtcGxlIl06OjpjbHVzdGVyCiAgICBQVkMgLS0+IEtpbmRUZXN0CiAgICBOZXRQb2wgLS0+IEtpbmRUZXN0CiAgICBJbmdyZXNzIC0tPiBLaW5kVGVzdAoKICAgIEtpbmRUZXN0IC0tPiBWZXJpZnlbInBvc3RncmVzIHJlYWNoZWQgMS8xIFJ1bm5pbmc8YnIvPjAgcmVzdGFydHMsIGRhdGEgdmVyaWZpZWQgcGVyc2lzdGVkPGJyLz50byAvZGF0YS9wZ2RhdGEgdmlhIFNIT1cgZGF0YV9kaXJlY3RvcnkiXTo6OmNsdXN0ZXIK" alt="ragleap-app-chart generic services rendering and verification flow" width="100%">

## Status

v0.2.0 published on PyPI. Generic `services:` schema and range-loop
Helm templates are live-tested end-to-end on a real kind cluster (not
just `helm lint`/`helm template`) -- see CHANGELOG.md for the real
bugs found and fixed via live testing. See
`GENERIC-K8S-CHART-PROPOSAL.md` at the repo root for the full design
rationale.

## Design principles (from the proposal doc)

- Arbitrary service list via `range` loops — not hardcoded names
- Secure-by-default: NetworkPolicy, SecurityContext, and resource
  limits apply automatically unless explicitly overridden
- Proven against a non-RagLeap toy app before calling any feature done
  — genericity is only real once demonstrated against something that
  isn't RagLeap itself

## Worked example (non-RagLeap app)

See `EXAMPLE.md` for a full walkthrough deploying a genuinely
different stack (Redis + a small HTTP service) end-to-end on a real
cluster -- including a real structural bug this chart had (no
command/args override support at all) that was found and fixed while
building it.

## Multi-environment values

`values-dev.yaml`, `values-staging.yaml`, and `values-prod.yaml` are
available, ported from the same pattern proven in `ragleap-ops`:

```bash
helm install my-release ./ragleap-app-chart -f values-dev.yaml
```

**This works differently from `ragleap-ops`'s version.** `ragleap-ops`
overrides simple scalar fields (`app.replicaCount: 3`), which Helm
deep-merges cleanly. This chart's `services:` field is a *list*, and
Helm does not merge list entries by key — an environment file that
redefines `services:` **replaces the entire list**, not just the
fields that differ. Each `values-{env}.yaml` here is therefore a full
override of the example `services:` list, not a partial one. If you
add or change services in your own `values.yaml`, you'll need to keep
your own `values-{env}.yaml` files' `services:` lists in sync manually
— this chart does not (yet) merge list entries automatically.

## Ingress and network policy

Every service is closed by NetworkPolicy. For a service with `expose: true`, set the
namespace of your ingress controller, or requests through the Ingress are blocked:

```bash
helm upgrade --install app ./ragleap-app-chart \
  --set ingress.controllerNamespace=traefik
```

This admits every pod in that namespace, on the service port only.

## Persistent volume mount paths

Persistent services mount their PVC at `/data` by default. Set `mountPath`
when an image expects its data directory elsewhere; the chart uses the same
path for the service and its optional `initChown` container:

```yaml
services:
  - name: database
    persistent: true
    mountPath: /var/lib/postgresql/data
    initChown: true
    securityContext:
      runAsUser: 999
```

The example Postgres service uses `/var/lib/postgresql/data` and sets
`PGDATA` below that mounted directory.

For persistent-volume provisioning, set `storageClassName` and `accessModes`
on a service. If omitted, the chart keeps the `ReadWriteOnce` default and lets
the cluster choose its default storage class. An explicit empty class name is
preserved for clusters where the claim must not use the default class:

```yaml
services:
  - name: shared-files
    persistent: true
    storageClassName: network-files
    accessModes:
      - ReadWriteMany
```

The selected storage class must support the requested access modes.

## Workload placement

Set pod placement controls per service when a workload needs a particular
node pool or must tolerate node taints. The chart passes these Kubernetes
pod-spec fields through as configured:

```yaml
services:
  - name: batch
    image: example/batch:1
    port: 8080
    nodeSelector:
      workload: batch
    tolerations:
      - key: workload
        operator: Equal
        value: batch
        effect: NoSchedule
    affinity:
      nodeAffinity:
        requiredDuringSchedulingIgnoredDuringExecution:
          nodeSelectorTerms:
            - matchExpressions:
                - key: kubernetes.io/arch
                  operator: In
                  values: ["arm64"]
```

## Container health probes

Each service can set Kubernetes-native startup, readiness, and liveness
probes. The chart passes the probe fields through to the container; omit a
probe to leave it unset:

```yaml
services:
  - name: api
    image: example/api:1
    port: 8080
    startupProbe:
      tcpSocket:
        port: 8080
      periodSeconds: 5
      failureThreshold: 12
    readinessProbe:
      httpGet:
        path: /ready
        port: 8080
      periodSeconds: 5
    livenessProbe:
      exec:
        command: ["test", "-f", "/tmp/healthy"]
      periodSeconds: 10
```

## Autoscaling and disruption budgets

Each service can optionally enable a HorizontalPodAutoscaler and a PodDisruptionBudget. Both are off by default.

```yaml
services:
  - name: web
    image: myorg/myapp:latest
    port: 3000
    resources:
      requests: { cpu: 100m, memory: 128Mi }   # required for CPU-percentage autoscaling
    autoscaling:
      enabled: true
      minReplicas: 2            # default 1
      maxReplicas: 6            # required
      targetCPUUtilizationPercentage: 70   # default 80
    pdb:
      enabled: true
      minAvailable: 1           # default 1
```

Notes:

- When autoscaling is enabled the Deployment omits `replicas`, so `helm upgrade` does not reset the autoscaler's count.
- Autoscaling needs metrics-server in the cluster.
- CPU autoscaling requires a CPU request in the service or chart defaults. Persistent services cannot enable HPA because the chart uses one `ReadWriteOnce` claim per service.
- A PDB with `minAvailable: 1` on a single-replica service blocks voluntary node drains.
- Scale-up was verified on `kind`. Scale-down and PDB behaviour during a real drain were not tested.
