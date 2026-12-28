#!/usr/bin/env bash
# Upgrade the released app chart 0.3.3 to this checkout with default Postgres settings and keep a row.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
C=packages/ragleap-app-chart/helm/ragleap-app-chart
work=$(mktemp -d)
trap 'kind delete cluster --name pgup >/dev/null 2>&1 || true; rm -rf "$work"' EXIT
stop() {
  echo "FAIL: $*"
  kubectl -n t get pods || true
  kubectl -n t logs deploy/app-postgres -c postgres --tail=30 || true
  exit 1
}
kind create cluster --name pgup --image "$KIND_NODE_IMAGE" --wait 180s
git -C "$ROOT" fetch -q --depth 1 origin refs/tags/ragleap-app-chart-v0.3.3:refs/tags/ragleap-app-chart-v0.3.3
mkdir "$work/old"
git -C "$ROOT" archive ragleap-app-chart-v0.3.3 "$C" | tar -x -C "$work/old"
vals() { # only the Postgres service, with the chart's own default settings
  python3 -c 'import sys,yaml
s = yaml.safe_load(open(sys.argv[1]))["services"]
yaml.safe_dump({"services": [x for x in s if x["name"] == "postgres"]}, sys.stdout)' "$1/values.yaml"
}
vals "$work/old/$C" > "$work/old.yaml"
vals "$ROOT/$C" > "$work/new.yaml"
sql() { kubectl -n t exec deploy/app-postgres -c postgres -- psql -U postgres -tAc "$1"; }
ready() {
  kubectl -n t rollout status deploy/app-postgres --timeout=240s || return 1
  for _ in {1..60}; do
    [[ $(kubectl -n t get pods --no-headers | grep -c '^app-postgres-') == 1 ]] &&
      sql 'select 1' >/dev/null 2>&1 && return 0
    sleep 3
  done
  return 1
}
helm install app "$work/old/$C" -n t --create-namespace -f "$work/old.yaml"
ready || stop 'the 0.3.3 database did not start'
sql 'create table marker(v text)'
sql "insert into marker values ('kept')"
sql 'checkpoint'
helm upgrade app "$ROOT/$C" -n t -f "$work/new.yaml"
ready || stop 'the database did not come back after the upgrade'
path=$(kubectl -n t get deploy app-postgres -o 'jsonpath={.spec.template.spec.containers[0].volumeMounts[0].mountPath}')
[[ $path == /var/lib/postgresql/data ]] || stop "unexpected mount path $path"
[[ $(sql 'select v from marker' 2>&1) == kept ]] || stop 'the row written before the upgrade is gone'
echo 'PASS: the row written on 0.3.3 is still there after the upgrade'
