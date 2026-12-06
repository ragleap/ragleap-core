"""Multi-tenant: a folder grant named "<tenant>__<name>" belongs to that tenant; the default tenant owns grants with no "__".
A tenant never lists, reads, approves or sees the status of another tenant's grant."""
import hashlib
import json
import time

import pytest

from core import folder_ingest as fi
from core import tenant


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLDER_INGEST_ENABLED", "true")
    monkeypatch.setenv("SANDBOX_TOKEN", "tok")
    monkeypatch.setenv("FOLDER_INGEST_STAGING_DIR", str(tmp_path))
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    done, approved = [], set()
    monkeypatch.setattr(fi, "_schema_ready", lambda: True)
    monkeypatch.setattr(fi, "_ingested", lambda g: {})
    monkeypatch.setattr(fi, "_approved", lambda g: g in approved)
    monkeypatch.setattr(fi, "_approve", lambda g, n: approved.add(g))
    monkeypatch.setattr(fi, "_ingest_file", lambda g, rel, e, old: done.append((tenant.current_tenant(), g, rel)))
    monkeypatch.setattr(fi, "_delete_docs", lambda ids: None)
    monkeypatch.setattr(fi, "_supported", lambda rel: True)
    monkeypatch.setattr(fi, "request_stage", lambda: {"ok": True})
    fi._failures.clear()
    fi._by_tenant.clear()
    fi._status.update(last_run=None, runner=None, schema_ready=None, grants=[])
    return tmp_path, done, approved


def put(root, grant, files):
    entries = []
    for rel, data in files.items():
        p = root / grant / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        entries.append({"path": rel, "size": len(data), "mtime": 1, "sha256": hashlib.sha256(data).hexdigest()})
    (root / ".manifests").mkdir(exist_ok=True)
    doc = {"grant": grant, "generated_at": int(time.time()), "files": entries, "skipped": {"unreadable": 0},
           "pending": 0, "truncated": False}
    (root / ".manifests" / (grant + ".json")).write_text(json.dumps(doc))


def test_who_owns_a_grant():
    assert tenant.grant_owner("docs") == "default"
    assert tenant.grant_owner("acme__docs") == "acme"
    assert tenant.grant_owner("my-co__a__b") == "my-co"          # the first "__" is the split
    assert tenant.grant_owner("a_b") == "default"               # one underscore is part of a name


def test_flag_off_every_grant_is_visible(env, monkeypatch):
    root, _, _ = env
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    put(root, "docs", {"a.txt": b"1"})
    put(root, "acme__docs", {"a.txt": b"1"})
    assert fi.list_manifest_grants() == ["acme__docs", "docs"]


def test_each_tenant_lists_only_its_grants(env):
    root, _, _ = env
    put(root, "docs", {"a.txt": b"1"})
    put(root, "acme__docs", {"a.txt": b"1"})
    put(root, "globex__docs", {"a.txt": b"1"})
    assert fi.list_manifest_grants() == ["docs"]                  # the default tenant
    with tenant.use_tenant("acme"):
        assert fi.list_manifest_grants() == ["acme__docs"]
    with tenant.use_tenant("globex"):
        assert fi.list_manifest_grants() == ["globex__docs"]


def test_a_tenant_cannot_load_read_or_approve_another_tenants_grant(env):
    root, _, approved = env
    put(root, "acme__docs", {"a.txt": b"secret"})
    with tenant.use_tenant("globex"):
        assert fi.load_manifest("acme__docs") is None
        assert fi.approve_grant("acme__docs")[0] == 404
        assert fi.read_staged("acme__docs", "a.txt", {"size": 6, "sha256": hashlib.sha256(b"secret").hexdigest()}) is None
    with tenant.use_tenant("acme"):
        m = fi.load_manifest("acme__docs")
        assert m is not None
        assert fi.read_staged("acme__docs", "a.txt", m["files"]["a.txt"]) == b"secret"
        assert fi.approve_grant("acme__docs")[0] == 200
    assert approved == {"acme__docs"}


def test_a_cycle_ingests_only_the_current_tenants_grants(env):
    root, done, approved = env
    put(root, "docs", {"d.txt": b"1"})
    put(root, "acme__docs", {"a.txt": b"1"})
    put(root, "globex__docs", {"g.txt": b"1"})
    approved.update({"docs", "acme__docs", "globex__docs"})
    for t in ("default", "acme", "globex"):
        with tenant.use_tenant(t):
            fi.run_cycle()
    assert sorted(done) == [("acme", "acme__docs", "a.txt"), ("default", "docs", "d.txt"), ("globex", "globex__docs", "g.txt")]


def test_status_shows_only_this_tenants_grants(env):
    root, _, _ = env
    put(root, "docs", {"a.txt": b"1"})
    put(root, "acme__docs", {"a.txt": b"1"})
    for t in ("default", "acme"):
        with tenant.use_tenant(t):
            fi.run_cycle()
    assert [g["grant"] for g in fi.status()["grants"]] == ["docs"]
    with tenant.use_tenant("acme"):
        assert [g["grant"] for g in fi.status()["grants"]] == ["acme__docs"]
        assert [g["grant"] for g in fi.run_cycle()["grants"]] == ["acme__docs"]
    with tenant.use_tenant("globex"):
        assert fi.status()["grants"] == []
