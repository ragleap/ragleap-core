#!/usr/bin/env bash
# Verify that a dashboard stored by an older Grafana survives an image upgrade
# when both versions use the chart's persistent data volume.
# This tests Grafana's SQLite migration, not migration from a legacy pod-local database.
set -euo pipefail

CL=grafana-upgrade-test
NS=grafana-upgrade-test
REL=obs
PORT=13000
ADMIN_USER=admin
ADMIN_PASSWORD=${ADMIN_PASSWORD:-$(python3 -c 'import secrets; print(secrets.token_hex(24))')}
OLD_IMAGE=${OLD_IMAGE:-grafana/grafana:11.5.0}
HERE=$(cd "$(dirname "$0")" && pwd)
CH=$HERE/../../helm/ragleap-observability
FAILS=0
RESULTS=()
PF_PID=""
BASE_URL="http://127.0.0.1:$PORT"
GRAFANA_ONLY_ARGS=(
  --set prometheus.enabled=false
  --set postgresExporter.enabled=false
  --set neo4jExporter.enabled=false
  --set loki.enabled=false
  --set promtail.enabled=false
  --set alloy.enabled=false
  --set alertmanager.enabled=false
)

stop() { echo "STOP: $*"; exit 1; }
record() { RESULTS+=("$1"); echo "$1"; }
pass() { record "PASS  $1"; }
fail() { FAILS=$((FAILS + 1)); record "FAIL  $1"; }

TARGET_IMAGE=$(awk '/^grafana:$/ {in_grafana=1; next} in_grafana && /^[^[:space:]]/ {exit} in_grafana && /^  image:/ {print $2; exit}' "$CH/values.yaml")
TARGET_VERSION=${TARGET_IMAGE##*:}
OLD_VERSION=${OLD_IMAGE##*:}

if [ "${GITHUB_ACTIONS:-}" != "true" ] && [ "${FORCE:-}" != "1" ]; then
  stop "not on a GitHub runner. A kind cluster needs several GB of disk and memory. Set FORCE=1 to run anyway."
fi

diagnostics() {
  echo "== diagnostics"
  kubectl -n "$NS" get pods,pvc -o wide 2>&1 | tail -25 || true
  kubectl -n "$NS" get events --sort-by=.lastTimestamp 2>&1 | tail -20 || true
  kubectl -n "$NS" logs deploy/ragleap-grafana --tail=60 2>&1 || true
  helm -n "$NS" history "$REL" 2>&1 | tail -5 || true
}

cleanup() {
  local rc=$?
  if [ "$rc" -ne 0 ] || [ "$FAILS" -ne 0 ]; then diagnostics; fi
  if [ -n "$PF_PID" ]; then kill "$PF_PID" 2>/dev/null || true; fi
  kind delete cluster --name "$CL" >/dev/null 2>&1 || true
  echo "cleanup done (kind cluster $CL deleted)"
}
trap cleanup EXIT

echo "== preflight"
for c in kubectl helm curl python3 awk; do command -v "$c" >/dev/null || stop "$c not found"; done
[ -f "$CH/Chart.yaml" ] || stop "chart not found at $CH"
[[ "$TARGET_IMAGE" =~ ^grafana/grafana:[^[:space:]]+$ ]] || stop "could not read the pinned Grafana image from values.yaml"
[ "$OLD_IMAGE" != "$TARGET_IMAGE" ] || stop "old and target Grafana images are identical"
if [ "$(printf '%s\n' "$OLD_VERSION" "$TARGET_VERSION" | sort -V | head -n 1)" != "$OLD_VERSION" ]; then
  stop "OLD_IMAGE ($OLD_IMAGE) must be older than the chart image ($TARGET_IMAGE)"
fi
echo "Grafana upgrade under test: $OLD_IMAGE -> $TARGET_IMAGE"

echo "== default remains non-persistent for compatibility"
DEFAULT_RENDER=$(helm template "$REL" "$CH" "${GRAFANA_ONLY_ARGS[@]}")
if grep -q '^kind: PersistentVolumeClaim$' <<< "$DEFAULT_RENDER"; then
  fail "the default chart unexpectedly creates a Grafana PVC"
else
  pass "the default chart does not mount a new PVC over existing pod-local data"
fi
PERSISTENT_RENDER=$(helm template "$REL" "$CH" "${GRAFANA_ONLY_ARGS[@]}" --set grafana.persistence.enabled=true)
if grep -q '^kind: PersistentVolumeClaim$' <<< "$PERSISTENT_RENDER" &&
   grep -q 'type: Recreate' <<< "$PERSISTENT_RENDER"; then
  pass "enabling persistence renders the PVC and a Recreate deployment strategy"
else
  fail "enabling persistence did not render both the PVC and Recreate strategy"
fi

if ! command -v kind >/dev/null; then
  echo "kind not preinstalled; downloading v0.24.0"
  curl --fail --silent --show-error --location \
    https://github.com/kubernetes-sigs/kind/releases/download/v0.24.0/kind-linux-amd64 \
    --output /tmp/kind
  chmod +x /tmp/kind
  export PATH=/tmp:$PATH
fi
kind version
CLUSTERS=$(kind get clusters 2>&1 || true)
if grep -q -x -e "$CL" <<< "$CLUSTERS"; then stop "kind cluster $CL already exists"; fi

echo "== creating kind cluster $CL"
kind create cluster --name "$CL" --wait 180s
kubectl create namespace "$NS"

echo "== turning persistence on for an existing install"
NS_ON=$NS-enable
kubectl create namespace "$NS_ON"
helm install "$REL" "$CH" -n "$NS_ON" --set "grafana.admin.password=$ADMIN_PASSWORD" \
  "${GRAFANA_ONLY_ARGS[@]}" --wait --timeout 360s
if [[ $(helm version --short) == v4* ]]; then
  if helm upgrade "$REL" "$CH" -n "$NS_ON" --set grafana.persistence.enabled=true \
  --set "grafana.admin.password=$ADMIN_PASSWORD" "${GRAFANA_ONLY_ARGS[@]}" --wait --timeout 360s; then
    stop 'Helm 4 enabled persistence without the documented step'
  fi
  pass 'Helm 4 refuses the strategy change on a live Deployment, as documented'
  kubectl -n "$NS_ON" delete deployment ragleap-grafana --wait
fi
helm upgrade "$REL" "$CH" -n "$NS_ON" --set grafana.persistence.enabled=true \
  --set "grafana.admin.password=$ADMIN_PASSWORD" "${GRAFANA_ONLY_ARGS[@]}" --wait --timeout 360s
[ "$(kubectl -n "$NS_ON" get deploy ragleap-grafana -o jsonpath='{.spec.strategy.type}')" = Recreate ] ||
  stop "strategy did not change to Recreate"
[ "$(kubectl -n "$NS_ON" get pvc ragleap-grafana-data -o jsonpath='{.status.phase}')" = Bound ] ||
  stop "PVC is not Bound"
pass "an existing install can turn persistence on with helm upgrade"
helm uninstall "$REL" -n "$NS_ON" --wait
kubectl delete namespace "$NS_ON" --wait

echo "== installing the chart with Grafana 11.5.0 and a PVC"
helm install "$REL" "$CH" -n "$NS" \
  --set grafana.persistence.enabled=true \
  --set grafana.image="$OLD_IMAGE" \
  --set "grafana.admin.password=$ADMIN_PASSWORD" \
  "${GRAFANA_ONLY_ARGS[@]}" \
  --wait --timeout 360s

kubectl -n "$NS" get pods,pvc
PVC_UID_BEFORE=$(kubectl -n "$NS" get pvc ragleap-grafana-data -o jsonpath='{.metadata.uid}')
[ -n "$PVC_UID_BEFORE" ] || stop "Grafana PVC was not created"
PVC_PHASE=$(kubectl -n "$NS" get pvc ragleap-grafana-data -o jsonpath='{.status.phase}')
[ "$PVC_PHASE" = "Bound" ] || stop "Grafana PVC is not Bound (phase: $PVC_PHASE)"
STRATEGY=$(kubectl -n "$NS" get deploy ragleap-grafana -o jsonpath='{.spec.strategy.type}')
[ "$STRATEGY" = "Recreate" ] || stop "Grafana deployment strategy is '$STRATEGY', expected Recreate"
kubectl -n "$NS" get deploy ragleap-grafana -o json | python3 -c '
import json, sys
deployment = json.load(sys.stdin)
container = next(c for c in deployment["spec"]["template"]["spec"]["containers"] if c["name"] == "grafana")
volume = next(v for v in deployment["spec"]["template"]["spec"]["volumes"] if v["name"] == "grafana-data")
mount = next(m for m in container["volumeMounts"] if m["name"] == "grafana-data")
assert mount["mountPath"] == "/var/lib/grafana", mount
assert volume["persistentVolumeClaim"]["claimName"] == "ragleap-grafana-data", volume
'
pass "the older Grafana release is running with a bound PVC and Recreate strategy"

start_port_forward() {
  if [ -n "$PF_PID" ]; then
    kill "$PF_PID" 2>/dev/null || true
    wait "$PF_PID" 2>/dev/null || true
  fi
  kubectl -n "$NS" port-forward svc/ragleap-grafana "$PORT:3000" >/tmp/grafana-upgrade-port-forward.log 2>&1 &
  PF_PID=$!
  local i
  for i in $(seq 1 60); do
    if curl --fail --silent "$BASE_URL/api/health" >/dev/null; then return 0; fi
    if ! kill -0 "$PF_PID" 2>/dev/null; then
      cat /tmp/grafana-upgrade-port-forward.log >&2 || true
      return 1
    fi
    sleep 2
  done
  return 1
}

echo "== writing a dashboard to the older Grafana database"
start_port_forward || stop "Grafana port-forward or health check failed"
OLD_API_VERSION=$(curl --fail --silent "$BASE_URL/api/health" | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])')
[ "$OLD_API_VERSION" = "$OLD_VERSION" ] || stop "Grafana reports version $OLD_API_VERSION, expected $OLD_VERSION"
PAYLOAD='{"dashboard":{"id":null,"uid":"upgrade-probe","title":"Grafana upgrade probe","tags":["upgrade-test"],"timezone":"browser","schemaVersion":39,"version":0,"panels":[]},"folderId":0,"overwrite":true}'
SAVE_RESPONSE=$(curl --fail --silent --show-error \
  -u "$ADMIN_USER:$ADMIN_PASSWORD" \
  -H 'Content-Type: application/json' \
  --data "$PAYLOAD" \
  "$BASE_URL/api/dashboards/db")
printf '%s' "$SAVE_RESPONSE" | python3 -c 'import json,sys; r=json.load(sys.stdin); assert r.get("status")=="success", r; assert r.get("uid")=="upgrade-probe", r'
pass "Grafana 11.5.0 saved the upgrade-probe dashboard in SQLite"

echo "== upgrading to the image pinned by the chart"
helm upgrade --reuse-values "$REL" "$CH" -n "$NS" \
  --set grafana.persistence.enabled=true \
  --set grafana.image="$TARGET_IMAGE" \
  --set "grafana.admin.password=$ADMIN_PASSWORD" \
  --wait --timeout 360s
kubectl -n "$NS" rollout status deploy/ragleap-grafana --timeout=240s
start_port_forward || stop "Grafana port-forward or health check failed after upgrade"

NEW_API_VERSION=$(curl --fail --silent "$BASE_URL/api/health" | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])')
[ "$NEW_API_VERSION" = "$TARGET_VERSION" ] || stop "Grafana reports version $NEW_API_VERSION, expected $TARGET_VERSION"
PVC_UID_AFTER=$(kubectl -n "$NS" get pvc ragleap-grafana-data -o jsonpath='{.metadata.uid}')
[ "$PVC_UID_AFTER" = "$PVC_UID_BEFORE" ] || stop "Grafana PVC changed during the upgrade"
DASHBOARD=$(curl --fail --silent --show-error \
  -u "$ADMIN_USER:$ADMIN_PASSWORD" \
  "$BASE_URL/api/dashboards/uid/upgrade-probe")
printf '%s' "$DASHBOARD" | python3 -c 'import json,sys; r=json.load(sys.stdin); assert r["dashboard"]["title"]=="Grafana upgrade probe", r'
pass "Grafana $TARGET_VERSION retained the dashboard on the same PVC"

echo
echo "== summary"
for result in "${RESULTS[@]}"; do echo "$result"; done
echo "Not exercised: migration from an existing pod-local database, external Grafana databases, or multi-replica Grafana."
if [ "$FAILS" -eq 0 ]; then echo "ALL CHECKS PASSED"; else echo "$FAILS CHECK(S) FAILED"; exit 1; fi
