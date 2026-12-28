# Redacted diagnostic bundle

The `GET /diagnostics` endpoint exports a small support bundle for self-hosted
deployments. It is disabled unless `DIAGNOSTICS_ENABLED=true` is set and the
server has API-key authentication configured. Calls require an administrator
role.

The response contains the core and installed RagLeap package versions, process
liveness, setup-check identifiers and status categories, and aggregate HTTP
client counter totals. It does not include setup details, environment values,
API keys, HTTP hosts, URLs, request paths, headers, file contents, or host
paths. The setup section reports liveness and configuration checks only; it is
not a database readiness probe.

The endpoint is read-only. Disable it by removing `DIAGNOSTICS_ENABLED` or
setting it to any value other than `true`.
