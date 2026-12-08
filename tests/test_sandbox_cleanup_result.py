"""
F-CORE-007 / ECO-004 (Aleksei Musienko): the sandbox runner ignored the answer to its container delete, so a failed delete left a
container behind without a trace. Now 204 and 404 count as gone, anything else is tried once more, and a final failure is logged
(container id start and reason only) and reported in the result as "cleanup_failed". No Docker is used: a fake Docker API answers.
"""
import importlib.util
import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("sandbox_runner_cleanup", ROOT / "sandbox" / "runner.py")
runner = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(runner)

CID = "abcdef0123456789" * 4


class FakeDocker:
    """Answers the calls of one run. delete_answers: a list of statuses or exceptions, one per DELETE call."""

    def __init__(self, delete_answers):
        self.delete_answers = list(delete_answers)
        self.calls = []

    def __call__(self, method, path, body=None, timeout=30):
        self.calls.append((method, path))
        if method == "POST" and path == "/containers/create":
            return 201, json.dumps({"Id": CID}).encode()
        if method == "POST" and path.endswith("/start"):
            return 204, b""
        if method == "GET" and path.endswith("/json"):
            return 200, json.dumps({"State": {"Running": False, "ExitCode": 0}}).encode()
        if method == "GET" and "/logs" in path:
            return 200, b""
        if method == "DELETE":
            a = self.delete_answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a, b""
        raise AssertionError("unexpected call %s %s" % (method, path))

    def deletes(self):
        return [c for c in self.calls if c[0] == "DELETE"]


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(runner.time, "sleep", lambda s: None)

    def install(answers):
        d = FakeDocker(answers)
        monkeypatch.setattr(runner, "_docker", d)
        return d
    return install


def test_a_normal_run_removes_the_container_and_reports_nothing_extra(fake, capsys):
    d = fake([204])
    result = runner._run_spec({"x": 1})
    assert "cleanup_failed" not in result and result["exit_code"] == 0
    assert len(d.deletes()) == 1 and "cleanup failed" not in capsys.readouterr().out


def test_a_container_that_is_already_gone_counts_as_removed(fake, capsys):
    d = fake([404])
    assert "cleanup_failed" not in runner._run_spec({"x": 1})
    assert len(d.deletes()) == 1 and "cleanup failed" not in capsys.readouterr().out


def test_a_conflict_that_clears_by_itself_is_retried_once(fake, capsys):
    d = fake([409, 204])
    assert "cleanup_failed" not in runner._run_spec({"x": 1})
    assert len(d.deletes()) == 2 and "cleanup failed" not in capsys.readouterr().out


def test_a_delete_that_keeps_failing_is_logged_and_reported_and_the_result_is_kept(fake, capsys):
    d = fake([500, 500])
    result = runner._run_spec({"x": 1})
    assert result["cleanup_failed"] == "HTTP 500" and result["exit_code"] == 0 and result["stdout"] == ""
    assert len(d.deletes()) == 2
    line = capsys.readouterr().out.strip()
    assert line.startswith("sandbox cleanup failed for container abcdef012345 (HTTP 500)") and CID not in line


def test_an_exception_from_the_docker_call_is_named_by_type_only(fake, capsys):
    secret = "secret path /var/run/docker.sock denied"
    fake([ConnectionError(secret), ConnectionError(secret)])
    result = runner._run_spec({"x": 1})
    assert result["cleanup_failed"] == "ConnectionError"
    out = capsys.readouterr().out
    assert "ConnectionError" in out and "secret" not in out


def test_a_failed_create_makes_no_delete_call_and_raises_as_before(monkeypatch):
    calls = []

    def docker(method, path, body=None, timeout=30):
        calls.append((method, path))
        return 500, b"boom"
    monkeypatch.setattr(runner, "_docker", docker)
    with pytest.raises(RuntimeError):
        runner._run_spec({"x": 1})
    assert not [c for c in calls if c[0] == "DELETE"]


def test_the_orphan_sweep_keeps_going_after_one_failure_and_says_how_many(monkeypatch, capsys):
    monkeypatch.setattr(runner.time, "sleep", lambda s: None)
    deletes = []

    def docker(method, path, body=None, timeout=30):
        if method == "GET":
            return 200, json.dumps([{"Id": "a" * 64}, {"Id": "b" * 64}, {"Id": "c" * 64}]).encode()
        deletes.append(path)
        return (500 if "/" + "b" * 64 in path else 204), b""
    monkeypatch.setattr(runner, "_docker", docker)
    runner.cleanup_orphans()
    out = capsys.readouterr().out
    assert "orphan cleanup: 2 removed, 1 could not be removed" in out
    assert any("a" * 64 in p for p in deletes) and any("c" * 64 in p for p in deletes)
    assert sum(1 for p in deletes if "b" * 64 in p) == 2  # tried twice
