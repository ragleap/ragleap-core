#!/usr/bin/env bash
# Real ingress routing test on a disposable kind cluster (#2236).
# The two backends are public, credential-free HTTP fixtures, not the private RagLeap image.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
OPS="$ROOT/packages/ragleap-ops/helm/ragleap-ops"
APP="$ROOT/packages/ragleap-app-chart/helm/ragleap-app-chart"
NODE_IMAGE=kindest/node:v1.35.8@sha256:07b2536e30b803ed61d1677a79df6115f798ce64c80f9e22f6ed45afd09323c0
TRAEFIK_VERSION=43.3.1
CERT_MANAGER_VERSION=v1.22.0
ECHO_IMAGE=hashicorp/http-echo:1.0.0
ISSUER=ingress-ci-ca
ROOT_SECRET=ingress-ci-root
PORT=18443

stop() { echo "FAIL: $*" >&2; exit 1; }
if [[ ${GITHUB_ACTIONS:-} != true && ${FORCE:-} != 1 ]]; then
  stop 'Run on a GitHub runner or set FORCE=1 for a disposable local kind cluster.'
fi
for cmd in docker kind kubectl helm curl openssl base64 timeout python3; do
  command -v "$cmd" >/dev/null || stop "$cmd not found"
done
work=$(mktemp -d)
CL="ingress-tls-${RANDOM}-${RANDOM}"
export KUBECONFIG="$work/kubeconfig"
created=0
pf=''
cleanup() {
  result=$?
  trap - EXIT
  if [[ -n "$pf" ]]; then kill "$pf" 2>/dev/null || true; wait "$pf" 2>/dev/null || true; fi
  if [[ "$created" == 1 ]]; then
    if (( result != 0 )); then
      kubectl get pods,ingress,certificate -A -o wide || true
      kubectl get events -A --sort-by=.lastTimestamp | tail -50 || true
      kubectl -n traefik logs deployment/traefik --tail=60 || true
      cat "$work/port-forward.log" 2>/dev/null || true
    fi
    kind delete cluster --name "$CL" || true
  fi
  rm -rf -- "$work"
  exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# No inherited kubeconfig, cluster context or credentials. Never touch an existing cluster.
if kind get clusters | grep -qx "$CL"; then stop "cluster $CL already exists"; fi
created=1
kind create cluster --name "$CL" --image "$NODE_IMAGE" --kubeconfig "$KUBECONFIG" --wait 180s
kubectl version
helm version --short
kind version

helm upgrade --install cert-manager cert-manager --repo https://charts.jetstack.io \
  --version "$CERT_MANAGER_VERSION" --namespace cert-manager --create-namespace \
  --set crds.enabled=true --wait --timeout 300s
helm upgrade --install traefik traefik \
  --repo https://traefik.github.io/charts --version "$TRAEFIK_VERSION" \
  --namespace traefik --create-namespace --set service.spec.type=ClusterIP \
  --set ingressClass.name=traefik --set ingressClass.isDefaultClass=false \
  --set providers.kubernetesCRD.enabled=false --set providers.kubernetesIngress.enabled=true \
  --set providers.kubernetesIngress.ingressClass=traefik --wait --timeout 300s
kubectl get ingressclass traefik
# Bootstrap a real private test CA with a non-empty subject/issuer DN. The first
# hosted run produced BadConfig warnings for empty issuer DNs on self-signed
# leaves. A CA-signed leaf keeps the strict TLS probe realistic and portable.
kubectl apply -f - <<YAML
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata:
  name: ingress-ci-bootstrap
spec:
  selfSigned: {}
---
apiVersion: cert-manager.io/v1
kind: Certificate
metadata:
  name: $ROOT_SECRET
  namespace: cert-manager
spec:
  isCA: true
  commonName: RagLeap Ingress CI Root
  secretName: $ROOT_SECRET
  issuerRef:
    name: ingress-ci-bootstrap
    kind: ClusterIssuer
    group: cert-manager.io
YAML
kubectl -n cert-manager wait --for=condition=Ready "certificate/$ROOT_SECRET" --timeout=180s
kubectl -n cert-manager get secret "$ROOT_SECRET" -o 'jsonpath={.data.tls\.crt}' | base64 -d > "$work/root-ca.pem"
openssl x509 -in "$work/root-ca.pem" -noout -subject -issuer
kubectl apply -f - <<YAML
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata:
  name: $ISSUER
spec:
  ca:
    secretName: $ROOT_SECRET
YAML
kubectl wait --for=condition=Ready "clusterissuer/$ISSUER" --timeout=120s

kubectl create namespace ops-test
git -C "$ROOT" fetch -q --depth 1 origin refs/tags/ragleap-ops-v0.6.4:refs/tags/ragleap-ops-v0.6.4
mkdir "$work/oldsrc"
git -C "$ROOT" archive ragleap-ops-v0.6.4 packages/ragleap-ops/helm/ragleap-ops | tar -x -C "$work/oldsrc"
mini() { # full chart, small chart with only the Ingress, Certificate and Service
  mkdir -p "$2/templates"
  cp "$1/Chart.yaml" "$1/values.yaml" "$2/"
  cp "$1/templates/ingress.yaml" "$1/templates/app-service.yaml" "$2/templates/"
  find "$1/templates" -name '*.tpl' -exec cp {} "$2/templates/" \;
}
mini "$work/oldsrc/packages/ragleap-ops/helm/ragleap-ops" "$work/old"
mini "$OPS" "$work/new"
vals=(--set ingress.enabled=true --set ingress.hostname=ops.test.invalid
      --set ingress.ingressClassName=traefik --set "ingress.clusterIssuer=$ISSUER")
helm install ops "$work/old" -n ops-test "${vals[@]}"
kubectl apply -n ops-test -f - <<YAML
apiVersion: apps/v1
kind: Deployment
metadata:
  name: ops-echo
spec:
  replicas: 1
  selector:
    matchLabels:
      app: ragleap-app
  template:
    metadata:
      labels:
        app: ragleap-app
    spec:
      automountServiceAccountToken: false
      containers:
        - name: echo
          image: $ECHO_IMAGE
          args: ["-listen=:8000", "-text=ops-ingress-ok"]
          ports:
            - containerPort: 8000
YAML
kubectl -n ops-test rollout status deployment/ops-echo --timeout=180s
owners() {
  kubectl -n ops-test get certificates -o json | python3 -c 'import json,sys; print(",".join(sorted(i["metadata"]["name"] for i in json.load(sys.stdin)["items"])))'
}
state() {
  kubectl -n ops-test get certificates --no-headers \
    -o 'custom-columns=N:.metadata.name,S:.spec.secretName,R:.status.conditions[?(@.type=="Ready")].status' \
    | sed "s/^/STATE $1: /"
}
for _ in {1..60}; do
  [[ $(owners) == ragleap-app-tls,ragleap-app-tls-secret ]] && break
  sleep 2
done
[[ $(owners) == ragleap-app-tls,ragleap-app-tls-secret ]] || stop "0.6.4 did not create two certificates: $(owners)"
sleep 30
state before
helm upgrade ops "$work/new" -n ops-test "${vals[@]}"
sleep 90
state after
# Port-forward only the controller, never either backend. SNI + host routing and
# certificate validation are exercised through a loopback TLS connection.
kubectl -n traefik port-forward --address 127.0.0.1 service/traefik "$PORT:443" > "$work/port-forward.log" 2>&1 &
pf=$!
for _ in {1..30}; do
  kill -0 "$pf" 2>/dev/null || stop 'controller port-forward exited'
  grep -q 'Forwarding from 127.0.0.1:' "$work/port-forward.log" && break
  sleep 1
done
grep -q 'Forwarding from 127.0.0.1:' "$work/port-forward.log" || stop 'controller port-forward never started'

certificate() { # namespace, secret, hostname, expected cert name
  local ns=$1 secret=$2 host=$3 cert=$4
  # ingress-shim creates the generic chart's Certificate asynchronously.
  for _ in {1..60}; do
    kubectl -n "$ns" get certificate "$cert" >/dev/null 2>&1 && break
    sleep 2
  done
  kubectl -n "$ns" wait --for=condition=Ready "certificate/$cert" --timeout=180s
  kubectl -n "$ns" get secret "$secret" -o 'jsonpath={.data.tls\.crt}' | base64 -d > "$work/$host.pem"
  openssl verify -CAfile "$work/root-ca.pem" -verify_hostname "$host" "$work/$host.pem"
  openssl x509 -in "$work/$host.pem" -noout -checkhost "$host" -fingerprint -sha256
  # The first hosted run exposed two Certificates targeting the ops TLS secret.
  # Assert unique ownership for both charts rather than hiding the conflict.
  kubectl -n "$ns" get certificates -o json | python3 -c '
import json, sys
secret, expected = sys.argv[1:]
owners = [item["metadata"]["name"] for item in json.load(sys.stdin)["items"] if item["spec"]["secretName"] == secret]
if owners != [expected]:
    sys.exit(f"FAIL: expected one Certificate {expected} for {secret}, found {owners}")
print(f"PASS: exactly one Certificate owns {secret}: {expected}")
' "$secret" "$cert"
}
request() { # hostname, path; actual trusted TLS, not an insecure curl
  curl --noproxy '*' --silent --show-error --max-time 5 \
    --cacert "$work/root-ca.pem" --resolve "$1:$PORT:127.0.0.1" \
    --output "$work/body" --write-out '%{http_code}' "https://$1:$PORT$2"
}
probe() { # hostname, path, expected marker
  local code
  if ! code=$(request "$1" "$2" 2> "$work/probe-error"); then
    printf '%s%s: TLS/transport request failed\n' "$1" "$2" > "$work/probe-status"
    return 1
  fi
  printf '%s%s: HTTP %s\n' "$1" "$2" "$code" > "$work/probe-status"
  [[ "$code" == 200 ]] && [[ $(cat "$work/body") == "$3" ]]
}
wait_probe() {
  for _ in {1..45}; do
    if probe "$@"; then return 0; fi
    sleep 2
  done
  # Preserve the last real result; silence during retries must not hide the cause.
  cat "$work/probe-status" "$work/probe-error" >&2
  return 1
}
check_fingerprint() {
  local host=$1 expected actual
  expected=$(openssl x509 -in "$work/$host.pem" -noout -fingerprint -sha256)
  actual=$(timeout 15s openssl s_client -connect "127.0.0.1:$PORT" -servername "$host" \
    -verify_hostname "$host" -CAfile "$work/root-ca.pem" -verify_return_error </dev/null 2>/dev/null \
    | openssl x509 -noout -fingerprint -sha256)
  [[ "$actual" == "$expected" ]] || stop "$host presented an unexpected certificate"
}
route_test() { # namespace, ingress, host, marker
  local ns=$1 ingress=$2 host=$3 marker=$4 code
  wait_probe "$host" / "$marker" || stop "$host did not serve its expected HTTPS response"
  check_fingerprint "$host"
  echo "PASS: $host serves the expected response and certificate"
  # Negative proof: move the real chart's path. Ensure the mutated route works,
  # proving the controller is alive and has reconciled, then require a trusted 404
  # at the original route, not a network failure or an unrelated TLS error.
  kubectl -n "$ns" patch ingress "$ingress" --type=json \
    -p='[{"op":"replace","path":"/spec/rules/0/http/paths/0/path","value":"/broken-ci-path"}]'
  # The old Prefix / would also match /broken-ci-path, so seeing that path
  # work alone does NOT prove reconciliation. Poll for both the old route's
  # verified 404 and the replacement route's correct 200, on the same CA.
  local reconciled=0
  for _ in {1..45}; do
    if code=$(request "$host" / 2> "$work/probe-error") && [[ "$code" == 404 ]] && \
       probe "$host" /broken-ci-path "$marker"; then
      reconciled=1
      break
    fi
    sleep 2
  done
  [[ "$reconciled" == 1 ]] || stop "$host failed to reconcile negative control (last original-route HTTP: ${code:-unavailable})"
  check_fingerprint "$host"
  if probe "$host" / "$marker"; then stop "$host positive probe falsely passed with the broken Ingress"; fi
  echo "PASS: $host positive probe rejects deliberately broken Ingress (trusted HTTP 404)"
  kubectl -n "$ns" patch ingress "$ingress" --type=json \
    -p='[{"op":"replace","path":"/spec/rules/0/http/paths/0/path","value":"/"}]'
  wait_probe "$host" / "$marker" || stop "$host did not recover after restoring the Ingress"
  check_fingerprint "$host"
  echo "PASS: $host recovered after restoring Ingress"
}

healthy() {
  kubectl -n ops-test wait --for=condition=Ready certificate/ragleap-app-tls --timeout=120s &&
  kubectl -n ops-test get secret ragleap-app-tls-secret -o 'jsonpath={.data.tls\.crt}' | base64 -d > "$work/ops.test.invalid.pem" &&
  openssl verify -CAfile "$work/root-ca.pem" -verify_hostname ops.test.invalid "$work/ops.test.invalid.pem" &&
  wait_probe ops.test.invalid / ops-ingress-ok &&
  (check_fingerprint ops.test.invalid)
}
left=$(owners)
ok=no
if healthy; then ok=yes; fi
echo "RESULT: after upgrade certificates=$left https-and-certificate-healthy=$ok"
if [[ $left == ragleap-app-tls && $ok == yes ]]; then
  echo 'RESULT: UPGRADE CLEAN'
  exit 0
fi
kubectl -n ops-test delete certificate ragleap-app-tls-secret --ignore-not-found
sleep 30
state after-delete
if healthy && [[ $(owners) == ragleap-app-tls ]]; then
  echo 'RESULT: NOT CLEAN, deleting the old certificate fixes it'
else
  echo 'RESULT: NOT CLEAN, deleting the old certificate did not fix it'
fi
exit 1
