"""scripts/tenant_stack.py (model A, one deployment per tenant): it prepares files and prints commands, runs nothing, prints no secret."""
import json
import os
import pathlib
import re
import stat
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import tenant_stack as ts  # noqa: E402

from core import tenant  # noqa: E402


@pytest.fixture(autouse=True)
def free_ports(monkeypatch):
    monkeypatch.setattr(ts, "_port_free", lambda port: True)


def _env(root, name):
    return dict(l.split("=", 1) for l in (root / name / "tenant.env").read_text().splitlines() if l and not l.startswith("#"))


def test_names_follow_the_same_rule_as_the_tenant_module():
    for v in ["acme", "acme-2", "a", "x" * 63, "x" * 64, "Acme", "a_b", "-a", "a-", "all", "root", "", None, 5, "../x", "a b"]:
        assert ts.valid_name(v) == tenant.valid_id(v), v


def test_create_writes_one_private_settings_file_and_a_registry(tmp_path):
    r = ts.create("acme", str(tmp_path))
    env = _env(tmp_path, "acme")
    assert env["COMPOSE_PROJECT_NAME"] == "ragleap-acme" and env["APP_BIND"] == "127.0.0.1"
    assert r["env_file"] == str(tmp_path / "acme" / "tenant.env") and r["ports"]["APP_PORT"] == 20000
    assert stat.S_IMODE(os.stat(tmp_path / "acme" / "tenant.env").st_mode) == 0o600
    assert stat.S_IMODE(os.stat(tmp_path / "acme").st_mode) == 0o700
    reg = json.loads((tmp_path / "registry.json").read_text())
    assert reg["acme"]["block"] == 0 and reg["acme"]["ports"] == r["ports"]


def test_the_secrets_are_strong_url_safe_and_different_for_every_tenant(tmp_path):
    ts.create("acme", str(tmp_path))
    ts.create("beta", str(tmp_path))
    a, b = _env(tmp_path, "acme"), _env(tmp_path, "beta")
    for key in ("POSTGRES_PASSWORD", "NEO4J_PASSWORD", "VOICE_WS_TOKEN", "RAGLEAP_API_KEY"):
        assert len(a[key]) >= 32 and a[key] != b[key], key
    assert re.fullmatch(r"[0-9a-f]{48}", a["POSTGRES_PASSWORD"]) and re.fullmatch(r"[0-9a-f]{48}", a["NEO4J_PASSWORD"])   # letters and digits only
    assert len({a["POSTGRES_PASSWORD"], a["NEO4J_PASSWORD"], a["VOICE_WS_TOKEN"], a["RAGLEAP_API_KEY"]}) == 4


def test_every_tenant_gets_its_own_block_of_ports(tmp_path):
    seen = set()
    for n in ("acme", "beta", "gamma"):
        ports = set(ts.create(n, str(tmp_path))["ports"].values())
        assert len(ports) == 6 and not (ports & seen)
        seen |= ports
    assert ts.create("delta", str(tmp_path))["ports"]["APP_PORT"] == 20030


def test_ports_in_use_are_skipped_and_a_full_range_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(ts, "_port_free", lambda port: port != 20003)          # one port of the first block is busy
    assert ts.create("acme", str(tmp_path))["ports"]["APP_PORT"] == 20010
    monkeypatch.setattr(ts, "_port_free", lambda port: False)
    with pytest.raises(ts.StackError, match="No free block"):
        ts.create("beta", str(tmp_path))
    assert not (tmp_path / "beta").exists()                                    # nothing half made


def test_it_refuses_bad_or_duplicate_names_and_changes_nothing(tmp_path):
    ts.create("acme", str(tmp_path))
    before = (tmp_path / "acme" / "tenant.env").read_text()
    for bad in ("Acme", "a_b", "", "root", "../x", "x" * 64):
        with pytest.raises(ts.StackError, match="1 to 63"):
            ts.create(bad, str(tmp_path))
    with pytest.raises(ts.StackError, match="already exists"):
        ts.create("acme", str(tmp_path))
    assert (tmp_path / "acme" / "tenant.env").read_text() == before            # the secrets of a running tenant are never replaced
    (tmp_path / "other").mkdir()
    with pytest.raises(ts.StackError, match="already exists"):
        ts.create("other", str(tmp_path))


def test_a_damaged_registry_is_a_fixed_message(tmp_path):
    for bad in ("not json", "[]", json.dumps({"a": 1}), json.dumps({"a": {"block": "x"}})):
        (tmp_path / "registry.json").write_text(bad)
        with pytest.raises(ts.StackError, match="registry is damaged"):
            ts.create("acme", str(tmp_path))
        with pytest.raises(ts.StackError, match="registry is damaged"):
            ts.listing(str(tmp_path))


def test_the_commands_use_the_tenants_own_project_checkout_and_quote_everything(tmp_path):
    ts.create("acme", str(tmp_path))
    text = "\n".join(ts.commands("acme", str(tmp_path), ts.DEFAULT_REPO, "v1.2.3"))
    assert "docker compose -p ragleap-acme up -d --build" in text and "git clone --branch 'v1.2.3'" in text
    assert "down -v" in text and "REMOVE it for good" in text and "pg_dump -U ragleap ragleap_core" in text
    assert str(tmp_path / "acme" / "app") in text and "chmod 600" in text
    evil = "x'; rm -rf /; echo '"
    out = "\n".join(ts.commands("acme", str(tmp_path), "https://example.org/r.git", evil))
    assert "git clone --branch 'x'\\''; rm -rf /; echo '\\''' " in out + " "     # the quote is closed and reopened, so it stays one word
    with pytest.raises(ts.StackError, match="not in the registry"):
        ts.commands("nobody", str(tmp_path))
    with pytest.raises(ts.StackError, match="1 to 63"):
        ts.commands("../x", str(tmp_path))


def test_no_secret_is_ever_printed(tmp_path, capsys):
    assert ts.main(["create", "acme", "--root", str(tmp_path)]) == 0
    assert ts.main(["commands", "acme", "--root", str(tmp_path)]) == 0
    assert ts.main(["list", "--root", str(tmp_path)]) == 0
    shown = capsys.readouterr()
    for value in _env(tmp_path, "acme").values():
        if len(value) >= 24:
            assert value not in shown.out + shown.err
    assert "acme  APP_PORT=20000" in shown.out and "Nothing was started" in shown.out


def test_errors_exit_with_one_and_show_a_fixed_text(tmp_path, capsys):
    assert ts.main(["create", "Bad Name", "--root", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert err.startswith("Error: A tenant name is") and "Traceback" not in err
    assert ts.main(["list", "--root", str(tmp_path / "none")]) == 0
    assert "No tenants yet." in capsys.readouterr().out


def test_the_script_runs_nothing():
    text = (ROOT / "scripts" / "tenant_stack.py").read_text()
    code = text.split('"""', 2)[2]
    for bad in ("sub" + "process", "os." + "system", "os." + "popen", "os." + "exec", "Po" + "pen", "import requests", "urllib", "http.client", "ev" + "al(", "ex" + "ec("):
        assert bad not in code, bad


def test_the_port_and_secret_names_are_the_ones_the_compose_file_and_env_example_read():
    compose = (ROOT / "docker-compose.yml").read_text()
    assert {v for v in re.findall(r"\$\{(\w+_PORT)", compose)} == {var for var, _ in ts.PORT_VARS}
    for name in ("POSTGRES_PASSWORD", "NEO4J_PASSWORD", "APP_BIND"):
        assert "${" + name in compose
    example = (ROOT / ".env.example").read_text()
    for name in ("VOICE_WS_TOKEN", "RAGLEAP_API_KEY"):
        assert name in example
    assert "env_file:" in compose and "./grants:/grants:ro" in compose          # why every tenant needs its own checkout


def test_the_ports_block_does_not_overlap_and_stays_in_range():
    assert max(off for _, off in ts.PORT_VARS) < ts.BLOCK and len({off for _, off in ts.PORT_VARS}) == len(ts.PORT_VARS)
    assert ts._ports(0)["APP_PORT"] == 20000 and all(1024 < p < 65536 for b in (0, 100, 4000) for p in ts._ports(b).values())
