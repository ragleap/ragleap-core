#!/usr/bin/env bash
# mvn_retry: run mvn and retry only when the failure looks like a transient Maven Central download problem
# (rate limit 429, reset connection, timeout). A test or compile failure is never retried.
# Settings: MVN_RETRY_TRIES (default 4), MVN_RETRY_WAIT seconds, multiplied by the attempt number (default 60).
mvn_retry() {
  local tries=${MVN_RETRY_TRIES:-4} wait=${MVN_RETRY_WAIT:-60} i rc log had_e=0
  [[ $- == *e* ]] && had_e=1
  log=$(mktemp)
  for i in $(seq 1 "$tries"); do
    set +e
    mvn "$@" 2>&1 | tee "$log"
    rc=${PIPESTATUS[0]}
    [ "$had_e" = 1 ] && set -e
    if [ "$rc" -eq 0 ]; then rm -f "$log"; return 0; fi
    if [ "$i" -lt "$tries" ] && grep -qE 'status code: 429|status 429|HTTP Status: 429|Could not transfer artifact|Could not find artifact .* in central|Connection reset|Read timed out|Remote host terminated|Premature end of Content-Length' "$log"; then
      echo "mvn_retry: transient download failure (attempt $i of $tries), waiting $((wait * i))s before trying again"
      sleep $((wait * i))
      continue
    fi
    rm -f "$log"
    return "$rc"
  done
}

if [ "${1:-}" = "--self-test" ]; then
  set -euo pipefail
  D=$(mktemp -d); trap 'rm -rf "$D"' EXIT
  printf '%s\n' '#!/usr/bin/env bash' 'n=$(cat "$MVN_STUB_STATE" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "$MVN_STUB_STATE"' 'case "$MVN_STUB_MODE" in' 'flaky) [ "$n" -ge 3 ] && { echo BUILD SUCCESS; exit 0; }; echo "[ERROR] Could not transfer artifact x from/to central: status code: 429"; exit 1;;' 'testfail) echo "[ERROR] Tests run: 3, Failures: 1"; exit 1;;' 'always429) echo "[ERROR] HTTP Status: 429"; exit 1;;' 'esac' > "$D/mvn"
  chmod +x "$D/mvn"; export PATH="$D:$PATH" MVN_RETRY_WAIT=0 MVN_STUB_STATE="$D/n"
  expect() { # name mode wanted_rc wanted_calls
    rm -f "$MVN_STUB_STATE"; export MVN_STUB_MODE=$2
    set +e; mvn_retry -B verify >/dev/null 2>&1; rc=$?; set -e
    calls=$(cat "$MVN_STUB_STATE")
    if [ "$rc" = "$3" ] && [ "$calls" = "$4" ]; then echo "PASS  $1 (exit $rc, $calls call(s))"; else echo "FAIL  $1 (exit $rc, $calls call(s); wanted exit $3, $4 call(s))"; FAILED=1; fi
  }
  FAILED=0
  expect "two 429 failures then success" flaky 0 3
  expect "a test failure is not retried" testfail 1 1
  expect "persistent 429 gives up after 4 tries" always429 1 4
  [ "$FAILED" = 0 ] && echo "SELF-TEST PASSED" || { echo "SELF-TEST FAILED"; exit 1; }
fi
