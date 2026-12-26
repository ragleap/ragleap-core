#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
CHART="$ROOT/packages/ragleap-app-chart/helm/ragleap-app-chart"
HELM_BIN=${HELM:-helm}
TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT

cat >"$TMP_DIR/placement.yaml" <<'YAML'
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
                  values:
                    - arm64
YAML

render=$("$HELM_BIN" template placement-test "$CHART" -f "$TMP_DIR/placement.yaml")
grep -Fq 'nodeSelector:' <<<"$render"
grep -Fq 'workload: batch' <<<"$render"
grep -Fq 'tolerations:' <<<"$render"
grep -Fq 'effect: NoSchedule' <<<"$render"
grep -Fq 'affinity:' <<<"$render"
grep -Fq 'kubernetes.io/arch' <<<"$render"

default_render=$("$HELM_BIN" template placement-test "$CHART")
if grep -Eq '^[[:space:]]+(nodeSelector|tolerations|affinity):' <<<"$default_render"; then
  echo "Default services should not render empty placement settings." >&2
  exit 1
fi

echo "Configured placement settings render in the pod spec; omitted settings stay absent."
