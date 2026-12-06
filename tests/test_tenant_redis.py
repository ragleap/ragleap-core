"""Multi-tenant: Redis is used by one module only (core/queue.py), and a queued job runs only for an active tenant."""
import os
import re

import pytest

from core import tenant

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USES = re.compile(r"^\s*(import\s+(redis|rq)\b|from\s+(redis|rq)\b)|\bredis\.(from_url|Redis|StrictRedis)\b", re.M)


def test_only_the_queue_module_talks_to_redis():
    """A new Redis use must be reviewed for tenants (a key through tenant.scoped_key) before it is added here."""
    found = []
    for folder in ("core", "channels"):
        for dirpath, _, names in os.walk(os.path.join(ROOT, folder)):
            for n in names:
                if n.endswith(".py"):
                    path = os.path.join(dirpath, n)
                    if USES.search(open(path, encoding="utf-8").read()):
                        found.append(os.path.relpath(path, ROOT))
    assert found == [os.path.join("core", "queue.py")]


def test_the_guard_pattern_sees_the_ways_redis_is_used():
    for line in ("import redis", "from rq import Queue", "    import redis", "c = redis.from_url(u)", "r = redis.Redis()"):
        assert USES.search(line), line
    assert not USES.search("# Redis is optional") and not USES.search("redis_url = 1")


@pytest.fixture
def ran(monkeypatch):
    from core.integrations import service
    seen = []
    monkeypatch.setattr(service, "sync_data_source", lambda sid: seen.append((sid, tenant.current_tenant())) or {"ok": True})
    return seen


def test_a_job_for_an_active_tenant_runs(monkeypatch, ran):
    from core import queue
    monkeypatch.setattr(tenant, "active_tenants", lambda: ["acme", "default"])
    assert queue.run_sync("acme", "s1") == {"ok": True}
    assert ran == [("s1", "acme")]


def test_a_job_for_a_suspended_or_unknown_tenant_does_not_run(monkeypatch, ran):
    from core import queue
    monkeypatch.setattr(tenant, "active_tenants", lambda: ["default"])      # acme is suspended or was removed
    with pytest.raises(RuntimeError) as e:
        queue.run_sync("acme", "s1")
    assert str(e.value) == "That tenant is not active."
    assert ran == []


def test_the_check_reads_the_tenants_table(monkeypatch, ran):
    """Not a stand-in: a real `tenants` row decides (the table has the default tenant; acme is added, then suspended)."""
    from core import queue
    from core.employees._db import get_connection
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO tenants (id, name, status) VALUES ('queuetest-a', 'Queue test', 'active') ON CONFLICT (id) DO UPDATE SET status = 'active'")
        conn.commit()
        assert queue.run_sync("queuetest-a", "s1") == {"ok": True}
        cur.execute("UPDATE tenants SET status = 'suspended' WHERE id = 'queuetest-a'")
        conn.commit()
        with pytest.raises(RuntimeError):
            queue.run_sync("queuetest-a", "s2")
        assert [r[0] for r in ran] == ["s1"]
    finally:
        cur = conn.cursor()
        cur.execute("DELETE FROM tenants WHERE id = 'queuetest-a'")
        conn.commit()
        conn.close()
