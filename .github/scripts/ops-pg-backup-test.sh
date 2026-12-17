#!/usr/bin/env bash
# Test of the PostgreSQL backup cronjob on a throwaway kind cluster, with the real manifests
# including the database NetworkPolicy. A good backup is restored into a fresh database on the
# same server; a failing dump must leave no file. Not covered: multi-node, the schedule itself.
set -euo pipefail
CL=ops-pg-backup-test
NS=ragleap-core
CJ=ragleap-db-backup
EXPECTED=13
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
K8S=$ROOT/packages/ragleap-ops/k8s
WORK=$(mktemp -d)
PASSES=0
FAILS=0
RESULTS=()
stop() { echo "STOP: $*"; exit 1; }
ok() { PASSES=$((PASSES + 1)); RESULTS+=("PASS  $1"); echo "PASS  $1"; }
bad() { FAILS=$((FAILS + 1)); RESULTS+=("FAIL  $1"); echo "FAIL  $1"; }
check() { local name=$1; shift; if "$@"; then ok "$name"; else bad "$name"; fi; }
[ "${GITHUB_ACTIONS:-}" = "true" ] || [ "${FORCE:-}" = "1" ] || stop "not on a GitHub runner"
[ -n "${KIND_NODE_IMAGE:-}" ] || stop "KIND_NODE_IMAGE is not set"
cleanup() { kind delete cluster --name "$CL" >/dev/null 2>&1 || true; rm -rf "$WORK"; }
trap cleanup EXIT
if ! command -v kind >/dev/null; then
  curl -fsSLo /tmp/kind https://github.com/kubernetes-sigs/kind/releases/download/v0.33.0/kind-linux-amd64
  chmod +x /tmp/kind
  export PATH=/tmp:$PATH
fi
kind version
kind create cluster --name "$CL" --image "$KIND_NODE_IMAGE" --wait 180s
k() { kubectl -n "$NS" "$@"; }
for f in namespace serviceaccounts db-secret db-pvc db-schema-configmap db-deployment db-service db-networkpolicy backup-pvc; do
  kubectl apply -f "$K8S/$f.yaml"
done
if k rollout status deploy/ragleap-db --timeout=420s; then ok "database ready"; else k describe pods | tail -30; stop "no database"; fi

echo "== is the NetworkPolicy enforced?"
k run probe-app --image=pgvector/pgvector:pg16 --restart=Never --labels=app=ragleap-app --command -- sleep 900
k run probe-other --image=pgvector/pgvector:pg16 --restart=Never --labels=app=probe-other --command -- sleep 900
k wait --for=condition=Ready pod/probe-app pod/probe-other --timeout=240s
reach() { k exec "$1" -- pg_isready -h ragleap-db -U ragleap -t 5 >/dev/null 2>&1; }
allowed() { local i; for i in $(seq 1 12); do reach probe-app && return 0; sleep 5; done; return 1; }
blocked() { local i; for i in $(seq 1 12); do reach probe-other || return 0; sleep 5; done; return 1; }
check "a pod labelled ragleap-app can reach the database" allowed
check "a pod with another label is blocked" blocked

sql() { k exec deploy/ragleap-db -c db -- psql -tA -v ON_ERROR_STOP=1 -U ragleap -d "$1" -c "$2"; }
sql ragleap_core "CREATE TABLE backup_marker (v text); INSERT INTO backup_marker VALUES ('pg-backup-test')" >/dev/null
marker_written() { [ "$(sql ragleap_core "SELECT v FROM backup_marker")" = "pg-backup-test" ]; }
check "marker row written" marker_written

k apply -f - <<'YAML'
apiVersion: v1
kind: Pod
metadata:
  name: backup-reader
  namespace: ragleap-core
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  containers:
    - name: c
      image: busybox:1.36
      command: ["sleep", "1800"]
      volumeMounts:
        - name: b
          mountPath: /backups
  volumes:
    - name: b
      persistentVolumeClaim:
        claimName: ragleap-backup-data
YAML

echo "== leg 1: good backup"
kubectl apply -f "$K8S/db-backup-cronjob.yaml"
k create job bk-ok --from=cronjob/"$CJ"
if k wait --for=condition=complete job/bk-ok --timeout=240s; then ok "backup job completed"; else bad "backup job did not complete"; fi
k logs -l job-name=bk-ok --tail=20 --pod-running-timeout=10s || true
k wait --for=condition=Ready pod/backup-reader --timeout=180s
files() { k exec backup-reader -- sh -c 'ls -A /backups'; }
DUMP=$(files | grep -E '^db-.*\.sql$' | head -1 || true)
one_file() { [ -n "$DUMP" ] && [ "$(files | wc -l | tr -d ' ')" = 1 ] && k exec backup-reader -- test -s "/backups/$DUMP"; }
check "exactly one non-empty dump and no temporary file" one_file
mode_600() { [ -n "$DUMP" ] && [ "$(k exec backup-reader -- stat -c %a "/backups/$DUMP")" = 600 ]; }
check "dump file mode is 600" mode_600
sql postgres "CREATE DATABASE restored" >/dev/null
empty_before() { [ -z "$(sql restored "SELECT to_regclass('public.backup_marker')")" ]; }
check "fresh database has no marker before the restore" empty_before
restore() {
  [ -n "$DUMP" ] || return 1
  k exec backup-reader -- cat "/backups/$DUMP" > "$WORK/dump.sql" || return 1
  k exec -i deploy/ragleap-db -c db -- psql -q -v ON_ERROR_STOP=1 -U ragleap -d restored < "$WORK/dump.sql" >/dev/null
}
check "dump loaded into the fresh database" restore
marker_restored() { [ "$(sql restored "SELECT v FROM backup_marker" 2>/dev/null)" = "pg-backup-test" ]; }
check "marker row present after the restore" marker_restored

echo "== leg 2: the dump fails on purpose"
BEFORE=$(files | sort)
k delete job bk-ok --wait=true
FAILCRON=$WORK/fail.yaml
sed -e 's/"\$POSTGRES_DB" > "\$temp"/doesnotexist > "$temp"/' -e 's/restartPolicy: OnFailure/restartPolicy: Never/' \
  "$K8S/db-backup-cronjob.yaml" | awk '{ print } $0 == "  jobTemplate:" { getline; print; print "      backoffLimit: 0" }' > "$FAILCRON"
[ "$(grep -c 'doesnotexist > "\$temp"' "$FAILCRON")" = 1 ] || stop "failing variant: dump line not replaced"
[ "$(grep -c 'backoffLimit: 0' "$FAILCRON")" = 1 ] || stop "failing variant: backoffLimit not set"
kubectl apply -f "$FAILCRON"
k create job bk-fail --from=cronjob/"$CJ"
check "job with a failing dump is marked Failed" k wait --for=condition=failed job/bk-fail --timeout=240s
LOG=$(k logs -l job-name=bk-fail --tail=20 --pod-running-timeout=10s 2>&1 || true)
printf '%s\n' "$LOG"
reason() { grep -q 'doesnotexist' <<< "$LOG"; }
check "the dump failed for the intended reason" reason
no_new_file() { [ "$(files | sort)" = "$BEFORE" ]; }
check "the failed dump left no file behind" no_new_file

echo "== summary"
printf '%s\n' "${RESULTS[@]}"
echo "checks passed: $PASSES of $EXPECTED, failed: $FAILS"
[ "$FAILS" = 0 ] && [ "$PASSES" = "$EXPECTED" ] || { echo "VERDICT: FAIL"; exit 1; }
echo "VERDICT: PASS"
