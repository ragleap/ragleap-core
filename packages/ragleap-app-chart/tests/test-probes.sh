#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
CHART="$ROOT/packages/ragleap-app-chart/helm/ragleap-app-chart"
HELM_BIN=${HELM:-helm}
TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT

cat >"$TMP_DIR/probes.yaml" <<'YAML'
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
YAML

render=$("$HELM_BIN" template probe-test "$CHART" -f "$TMP_DIR/probes.yaml")
grep -Fq 'startupProbe:' <<<"$render"
grep -Fq 'readinessProbe:' <<<"$render"
grep -Fq 'livenessProbe:' <<<"$render"
grep -Fq 'path: /ready' <<<"$render"
grep -Fq 'command:' <<<"$render"

default_render=$("$HELM_BIN" template probe-test "$CHART")
if grep -Eq '^[[:space:]]+(startupProbe|readinessProbe|livenessProbe):' <<<"$default_render"; then
  echo "Default services should not render empty health probes." >&2
  exit 1
fi

echo "Configured probes render; omitted probes stay absent."
