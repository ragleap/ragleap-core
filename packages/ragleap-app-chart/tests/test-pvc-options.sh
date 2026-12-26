#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
CHART="$ROOT/packages/ragleap-app-chart/helm/ragleap-app-chart"
HELM_BIN=${HELM:-helm}
TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT

cat >"$TMP_DIR/default.yaml" <<'YAML'
services:
  - name: data
    image: example/data:1
    port: 8080
    persistent: true
YAML
default_render=$("$HELM_BIN" template pvc-test "$CHART" -f "$TMP_DIR/default.yaml")
grep -Fq '    - ReadWriteOnce' <<<"$default_render"
if grep -Fq 'storageClassName:' <<<"$default_render"; then
  echo "An omitted storage class should defer to the cluster default." >&2
  exit 1
fi

cat >"$TMP_DIR/custom.yaml" <<'YAML'
services:
  - name: data
    image: example/data:1
    port: 8080
    persistent: true
    storageClassName: network-files
    accessModes:
      - ReadWriteMany
YAML
custom_render=$("$HELM_BIN" template pvc-test "$CHART" -f "$TMP_DIR/custom.yaml")
grep -Fq 'storageClassName: "network-files"' <<<"$custom_render"
grep -Fq '    - ReadWriteMany' <<<"$custom_render"

sed '/    persistent: true/a\    storageClassName: ""' \
  "$TMP_DIR/default.yaml" >"$TMP_DIR/empty-class.yaml"
empty_render=$("$HELM_BIN" template pvc-test "$CHART" -f "$TMP_DIR/empty-class.yaml")
grep -Fq 'storageClassName: ""' <<<"$empty_render"

echo "PVC defaults, custom access modes, and an explicit empty storage class render correctly."
