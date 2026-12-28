#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
CHART="$ROOT/packages/ragleap-app-chart/helm/ragleap-app-chart"
HELM_BIN=${HELM:-helm}
TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT

cat >"$TMP_DIR/valid.yaml" <<'YAML'
services:
  - name: api
    image: example/api:1
    port: 8080
    dependsOn:
      - cache
  - name: cache
    image: redis:7
    port: 6379
    persistent: false
    pdb:
      enabled: true
      minAvailable: "50%"
YAML
"$HELM_BIN" template validation-test "$CHART" -f "$TMP_DIR/valid.yaml" >/dev/null

expect_failure() {
  local name=$1 expected=$2
  shift 2
  if "$HELM_BIN" template validation-test "$CHART" "$@" >"$TMP_DIR/out" 2>&1; then
    echo "Expected invalid values to fail: $name" >&2
    exit 1
  fi
  if ! grep -Fq "$expected" "$TMP_DIR/out"; then
    cat "$TMP_DIR/out" >&2
    echo "Failure for $name did not explain the invalid setting." >&2
    exit 1
  fi
}

cat >"$TMP_DIR/duplicate.yaml" <<'YAML'
services:
  - name: api
    image: example/api:1
    port: 8080
  - name: api
    image: example/worker:1
    port: 8081
YAML
expect_failure duplicate "duplicates service" -f "$TMP_DIR/duplicate.yaml"

cat >"$TMP_DIR/colliding-resource-names.yaml" <<'YAML'
services:
  - name: abcdefghij-one
    image: example/api:1
    port: 8080
  - name: abcdefghij-two
    image: example/worker:1
    port: 8081
YAML
long_release=$(printf '%052d' 0 | tr '0' 'r')
if "$HELM_BIN" template "$long_release" "$CHART" -f "$TMP_DIR/colliding-resource-names.yaml" >"$TMP_DIR/out" 2>&1; then
  echo "Expected colliding generated resource names to fail." >&2
  exit 1
fi
grep -Fq "generates the same Kubernetes resource name" "$TMP_DIR/out"

cat >"$TMP_DIR/invalid-name.yaml" <<'YAML'
services:
  - name: Bad_Name
    image: example/api:1
    port: 8080
YAML
expect_failure invalid-name "does not match pattern" -f "$TMP_DIR/invalid-name.yaml"

cat >"$TMP_DIR/unknown-dependency.yaml" <<'YAML'
services:
  - name: api
    image: example/api:1
    port: 8080
    dependsOn:
      - missing
YAML
expect_failure dependency "dependsOn unknown service" -f "$TMP_DIR/unknown-dependency.yaml"

cat >"$TMP_DIR/init-chown.yaml" <<'YAML'
services:
  - name: data
    image: example/data:1
    port: 8080
    persistent: true
    initChown: true
YAML
expect_failure initChown "needs securityContext.runAsUser" -f "$TMP_DIR/init-chown.yaml"

cat >"$TMP_DIR/init-chown-nonnumeric.yaml" <<'YAML'
services:
  - name: data
    image: example/data:1
    port: 8080
    persistent: true
    initChown: true
    securityContext:
      runAsUser: app
YAML
expect_failure initChown-nonnumeric "does not match pattern" -f "$TMP_DIR/init-chown-nonnumeric.yaml"

cat >"$TMP_DIR/hpa-bounds.yaml" <<'YAML'
services:
  - name: api
    image: example/api:1
    port: 8080
    resources:
      requests:
        cpu: 100m
    autoscaling:
      enabled: true
      minReplicas: 4
      maxReplicas: 2
YAML
expect_failure hpa-bounds "minReplicas must not exceed" -f "$TMP_DIR/hpa-bounds.yaml"

cat >"$TMP_DIR/hpa-missing-max.yaml" <<'YAML'
services:
  - name: api
    image: example/api:1
    port: 8080
    autoscaling:
      enabled: true
YAML
expect_failure hpa-missing-max "maxReplicas is required when autoscaling is enabled" -f "$TMP_DIR/hpa-missing-max.yaml"

cat >"$TMP_DIR/persistent-hpa.yaml" <<'YAML'
services:
  - name: data
    image: example/data:1
    port: 8080
    persistent: true
    resources:
      requests:
        cpu: 100m
    autoscaling:
      enabled: true
      maxReplicas: 2
YAML
expect_failure persistent-hpa "cannot enable autoscaling while using a persistent" -f "$TMP_DIR/persistent-hpa.yaml"

cat >"$TMP_DIR/cpu-request.yaml" <<'YAML'
services:
  - name: api
    image: example/api:1
    port: 8080
    resources:
      requests: {}
    autoscaling:
      enabled: true
      maxReplicas: 3
YAML
expect_failure cpu-request "has no CPU request" -f "$TMP_DIR/cpu-request.yaml"

echo "Valid service values render; invalid names, dependencies, permissions, and autoscaling settings fail early."
