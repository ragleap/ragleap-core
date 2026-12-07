"""
The CI smoke step "upload and chat" calls the live Gemini API with the CI key. A slow provider made it fail twice on an unrelated
change (the v0.13.14 bump PR) and pass the third time. The step now tries each call up to three times and prints the app log after
every failed try. These tests pin two things: the retry works as described, and a broken endpoint is NOT hidden (three failures
still fail the job).
"""
import os
import re
import shutil
import stat
import subprocess
import textwrap

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CI = os.path.join(ROOT, ".github", "workflows", "ci.yml")


def _step_script():
    text = open(CI, encoding="utf-8").read()
    m = re.search(r"- name: Smoke test - upload and chat[^\n]*\n(.*?)(?=\n      - name: )", text, re.S)
    assert m, "the smoke step is missing"
    run = re.search(r"        run: \|\n(.*)", m.group(1), re.S)
    assert run, "the smoke step has no run block"
    return textwrap.dedent(run.group(1))


def _run(tmp_path, failures_before_success):
    for name, body in (("docker", "#!/bin/sh\necho app-log-line\n"),
                       ("curl", "#!/bin/sh\nf=%s/count\nn=$(cat $f 2>/dev/null || echo 0); n=$((n+1)); echo $n > $f\n"
                                "[ \"$n\" -le %d ] && exit 28\nexit 0\n" % (tmp_path, failures_before_success))):
        p = tmp_path / name
        p.write_text(body)
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
    script = _step_script().replace("sleep 15", "sleep 0")
    out = subprocess.run(["bash", "-e", "-c", script], env={"PATH": "%s:%s" % (tmp_path, os.environ["PATH"]), "HOME": str(tmp_path)},
                         capture_output=True, text=True, cwd=str(tmp_path))
    calls = int((tmp_path / "count").read_text())
    return out.returncode, calls, out.stdout + out.stderr


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_a_flaky_call_is_retried_and_the_job_passes(tmp_path):
    rc, calls, text = _run(tmp_path, 1)
    assert rc == 0 and calls == 3  # upload twice, chat once
    assert "attempt 1 of 3 failed (exit 28)" in text and "app-log-line" in text


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_two_failures_in_a_row_still_pass_on_the_third_try(tmp_path):
    rc, calls, _ = _run(tmp_path, 2)
    assert rc == 0 and calls == 4


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_three_failures_fail_the_job_with_the_curl_exit_code(tmp_path):
    rc, calls, text = _run(tmp_path, 99)
    assert rc == 28 and calls == 3
    assert "attempt 3 of 3 failed" in text


def test_the_retry_cannot_swallow_a_failure():
    script = _step_script()
    assert "|| true" not in script and "set +e" not in script
    assert script.count("retry curl") == 2
    assert '[ "$n" -ge 3 ] && return "$rc"' in script
