#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
CHART="$ROOT/packages/ragleap-app-chart/helm/ragleap-app-chart"
HELM_BIN=${HELM:-helm}
TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT

cat >"$TMP_DIR/default.yaml" <<'YAML'
services:
  - name: storage
    image: busybox:1.36
    port: 8080
    persistent: true
    initChown: true
    securityContext:
      runAsUser: 1000
YAML

default_render=$("$HELM_BIN" template mount-path-test "$CHART" -f "$TMP_DIR/default.yaml")
default_mounts=$(grep -Fo 'mountPath: "/data"' <<<"$default_render" | wc -l | tr -d ' ')
test "$default_mounts" = "2"
grep -Fq '["chown", "-R", "1000:1000", "/data"]' <<<"$default_render"

sed '/    initChown: true/a\    mountPath: /var/lib/postgresql/data' \
  "$TMP_DIR/default.yaml" >"$TMP_DIR/custom.yaml"
custom_render=$("$HELM_BIN" template mount-path-test "$CHART" -f "$TMP_DIR/custom.yaml")
custom_mounts=$(grep -Fo 'mountPath: "/var/lib/postgresql/data"' <<<"$custom_render" | wc -l | tr -d ' ')
test "$custom_mounts" = "2"
grep -Fq '["chown", "-R", "1000:1000", "/var/lib/postgresql/data"]' <<<"$custom_render"

echo "Persistent mount path renders consistently for application and init containers."
