#!/usr/bin/env bash
# Runs INSIDE a distribution container (see .github/workflows/distro-smoke.yml). usage: distro-smoke.sh apt|dnf|pacman
FAMILY="${1:-}"
BREAK="${SMOKE_BREAK:-0}"
PKGS="ragleap-observability ragleap-ops ragleap-app-chart ragleap-terraform ragleap-ansible ragleap-trace"
FAILS=0
retry() { for i in 1 2 3; do "$@" && return 0; sleep 10; done; return 1; }
. /etc/os-release 2>/dev/null
echo "SMOKE os: ${PRETTY_NAME:-unknown}"
pyok() { "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; }
case "$FAMILY" in
  apt)
    export DEBIAN_FRONTEND=noninteractive
    retry apt-get update -qq >/dev/null && retry apt-get install -y -qq python3 python3-venv python3-pip ca-certificates >/dev/null || { echo "SMOKE RESULT: FAIL (could not install python3 with apt)"; exit 1; }
    PY=python3 ;;
  dnf)
    retry dnf install -y -q python3 python3-pip >/dev/null 2>&1
    PY=python3
    if ! pyok "$PY"; then
      echo "SMOKE note: the default python3 is $($PY -V 2>&1), older than 3.10; trying a newer Python package"
      for v in 3.13 3.12 3.11; do
        if retry dnf install -y -q "python$v" "python$v-pip" >/dev/null 2>&1 || retry dnf install -y -q "python$v" >/dev/null 2>&1; then PY="python$v"; break; fi
      done
    fi ;;
  pacman)
    retry pacman -Sy --noconfirm --needed python python-pip ca-certificates >/dev/null 2>&1
    PY=python3 ;;
  *) echo "SMOKE RESULT: FAIL (unknown family '$FAMILY')"; exit 1 ;;
esac
command -v "$PY" >/dev/null 2>&1 || { echo "SMOKE RESULT: FAIL (no Python found)"; exit 1; }
echo "SMOKE python: $($PY -V 2>&1) ($PY)"
pyok "$PY" || { echo "SMOKE RESULT: FAIL (Python is older than 3.10, the libraries need 3.10 or newer)"; exit 1; }
# Informational: is a plain pip install refused outside a virtual environment (PEP 668)?
P668=$("$PY" -m pip install --dry-run --quiet ragleap-trace 2>&1 | grep -c 'externally-managed-environment')
echo "SMOKE pep668 (plain pip install refused): $([ "$P668" -gt 0 ] && echo yes || echo no)"
V=/tmp/smoke-venv
"$PY" -m venv "$V" >/dev/null 2>&1 || { echo "SMOKE RESULT: FAIL (python -m venv does not work; the venv package is missing)"; exit 1; }
if [ "$BREAK" = "1" ]; then PKGS="ragleap-observability ragleap-ops==99.0.0 ragleap-app-chart ragleap-terraform ragleap-ansible ragleap-trace"; echo "SMOKE note: break mode, asking for ragleap-ops==99.0.0 on purpose"; fi
retry "$V/bin/python" -m pip install --quiet --disable-pip-version-check $PKGS >/tmp/pip.log 2>&1 || { echo "SMOKE pip install failed:"; tail -4 /tmp/pip.log | cut -c1-200; echo "SMOKE RESULT: FAIL (pip install)"; exit 1; }
"$V/bin/python" - <<'PY' || FAILS=1
import importlib, importlib.metadata as md, json, sys, urllib.request
pkgs = ["ragleap-observability", "ragleap-ops", "ragleap-app-chart", "ragleap-terraform", "ragleap-ansible", "ragleap-trace"]
bad = 0
for p in pkgs:
    mod = importlib.import_module(p.replace("-", "_"))
    inst, attr = md.version(p), getattr(mod, "__version__", "?")
    try:
        latest = json.load(urllib.request.urlopen("https://pypi.org/pypi/%s/json" % p, timeout=30))["info"]["version"]
    except Exception as e:
        latest = "unreadable (%s)" % type(e).__name__
    status = "ok" if inst == attr == latest else "MISMATCH"
    bad += status != "ok"
    print("SMOKE pkg %-22s installed %-7s __version__ %-7s PyPI latest %-7s %s" % (p, inst, attr, latest, status))
sys.exit(1 if bad else 0)
PY
[ "$FAILS" = 0 ] && echo "SMOKE RESULT: PASS" || { echo "SMOKE RESULT: FAIL (version check)"; exit 1; }
