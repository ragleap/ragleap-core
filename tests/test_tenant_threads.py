"""Threads, pools, queued jobs and scheduled jobs carry the tenant (multi-tenant). Needs the test database for two tests."""
import asyncio
import concurrent.futures
import pathlib
import re
import threading

import pytest

from core import tenant

ROOT = pathlib.Path(__file__).resolve().parent.parent


# ---- bind ----

def test_a_plain_thread_or_pool_does_not_inherit_the_tenant_and_a_bound_one_does():
    with tenant.use_tenant("acme"):
        seen = {}
        t = threading.Thread(target=lambda: seen.update(plain=tenant.current_tenant()))
        t.start(); t.join()
        t = threading.Thread(target=tenant.bind(lambda: seen.update(bound=tenant.current_tenant())))
        t.start(); t.join()
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            plain = pool.submit(tenant.current_tenant).result()
            bound = pool.submit(tenant.bind(tenant.current_tenant)).result()
    assert seen == {"plain": "default", "bound": "acme"}                 # why bind exists
    assert (plain, bound) == ("default", "acme")


def test_bind_also_works_for_run_in_executor():
    async def go():
        loop = asyncio.get_running_loop()
        with tenant.use_tenant("acme"):
            bound = tenant.bind(tenant.current_tenant)
        return await loop.run_in_executor(None, tenant.current_tenant), await loop.run_in_executor(None, bound)
    assert asyncio.run(go()) == ("default", "acme")


def test_the_tenant_is_captured_when_bind_is_called_and_does_not_leak_back():
    with tenant.use_tenant("acme"):
        bound = tenant.bind(tenant.current_tenant)
    with tenant.use_tenant("beta"):
        assert bound() == "acme"                                          # captured at bind time, not at run time
    inner = []

    def work():
        with tenant.use_tenant("gamma"):
            inner.append(tenant.current_tenant())
        return tenant.current_tenant()
    with tenant.use_tenant("acme"):
        bound2 = tenant.bind(work)
    assert bound2() == "acme" and inner == ["gamma"] and tenant.current_tenant() == "default"


def test_bind_keeps_the_name_the_result_and_the_errors():
    def named(a, b=2):
        """doc"""
        return a + b
    b = tenant.bind(named)
    assert b.__name__ == "named" and b.__doc__ == "doc" and b(1, b=5) == 6

    def boom():
        raise RuntimeError("x")
    with pytest.raises(RuntimeError):
        tenant.bind(boom)()


# ---- each_tenant and active_tenants ----

def test_with_the_flag_off_a_scheduled_job_runs_once_and_touches_no_database(monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED", raising=False)
    monkeypatch.setattr(tenant, "active_tenants", lambda: (_ for _ in ()).throw(AssertionError("no database")), raising=True)
    assert tenant.each_tenant(lambda x: (tenant.current_tenant(), x), 7) == [("default", 7)]
    with pytest.raises(ValueError):
        tenant.each_tenant(lambda: (_ for _ in ()).throw(ValueError("as before")))      # an error is raised exactly as before


def test_the_flag_off_list_of_tenants_is_just_the_default(monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED", raising=False)
    assert tenant.active_tenants() == ["default"]


def test_with_the_flag_on_every_tenant_runs_in_its_own_tenant_and_one_failure_does_not_stop_the_rest(monkeypatch, caplog):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setattr(tenant, "active_tenants", lambda: ["acme", "beta", "gamma"])
    seen = []

    def job():
        seen.append(tenant.current_tenant())
        if tenant.current_tenant() == "beta":
            raise RuntimeError("password=hunter2")
        return tenant.current_tenant().upper()
    with caplog.at_level("ERROR"):
        out = tenant.each_tenant(job)
    assert seen == ["acme", "beta", "gamma"] and out == ["ACME", None, "GAMMA"] and tenant.current_tenant() == "default"
    assert "RuntimeError" in caplog.text and "hunter2" not in caplog.text          # the type only, never the text


def test_active_tenants_lists_only_active_valid_tenants_from_the_database(monkeypatch):
    from core.employees._db import get_connection
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO tenants (id, status) VALUES ('t-active', 'active'), ('t-suspended', 'suspended') ON CONFLICT DO NOTHING")
        conn.commit()
        found = tenant.active_tenants()
        assert "default" in found and "t-active" in found and "t-suspended" not in found and found == sorted(found)
    finally:
        cur = conn.cursor()
        cur.execute("DELETE FROM tenants WHERE id IN ('t-active', 't-suspended')")
        conn.commit()
        conn.close()


def test_a_reserved_or_unusable_tenant_id_in_the_table_is_never_run(monkeypatch):
    """The table only checks the shape of an id, so a reserved word such as "all" could be stored; the list must drop it."""
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")

    class Cur:
        def execute(self, sql): pass
        def fetchall(self): return [("acme",), ("all",), ("Bad Tenant",), ("root",), ("beta",)]

    class Conn:
        def cursor(self): return Cur()
        def rollback(self): pass
        def close(self): pass
    import core.employees._db as employees_db
    monkeypatch.setattr(employees_db, "get_connection", lambda: Conn())
    assert tenant.active_tenants() == ["acme", "beta"]


# ---- the places that start work ----

def test_a_started_agent_run_works_for_the_tenant_that_started_it():
    from core import agent_loop
    done = threading.Event()
    seen = []

    def run():
        seen.append(tenant.current_tenant())
        done.set()
    with tenant.use_tenant("acme"):
        agent_loop._spawn(run)
    assert done.wait(5) and seen == ["acme"]


def test_a_provider_call_in_a_pool_thread_is_billed_to_the_tenant_that_asked(monkeypatch):
    """The call writes its usage row; without bind it was stamped with the default tenant."""
    from core.employees import actions
    from core.employees._db import get_connection
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setattr(actions, "_provider_timeout", lambda: 5.0)

    class Service:
        def _call_provider(self, config, prompt, temperature, max_tokens):
            conn = get_connection()                                    # the way budget.record_usage writes
            try:
                cur = conn.cursor()
                cur.execute("INSERT INTO llm_usage (role) VALUES ('t_threads') RETURNING tenant_id")
                row = cur.fetchone()[0]
                conn.commit()
                return row
            finally:
                conn.close()
    try:
        with tenant.use_tenant("acme"):
            assert actions._call_limited(Service(), {}, "p", 10) == "acme"
        assert actions._call_limited(Service(), {}, "p", 10) == "default"
    finally:
        conn = get_connection()
        try:
            conn.cursor().execute("DELETE FROM llm_usage WHERE role = 't_threads'")
            conn.commit()
        finally:
            conn.close()


def test_a_queued_sync_carries_the_tenant_and_the_old_job_is_unchanged_with_the_flag_off(monkeypatch):
    from core import queue
    from core.integrations import service
    sent = []

    class Queue:
        def enqueue(self, fn, *args):
            sent.append((fn, args))
            return type("Job", (), {"id": "j1"})()
    monkeypatch.setattr(queue, "_get_queue", lambda: Queue())
    monkeypatch.delenv("MULTI_TENANT_ENABLED", raising=False)
    queue.enqueue_sync("src-1")
    assert sent == [(service.sync_data_source, ("src-1",))]                # exactly as before
    sent.clear()
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("acme"):
        assert queue.enqueue_sync("src-1") == {"status": "enqueued", "job_id": "j1"}
    assert sent == [(queue.run_sync, ("acme", "src-1"))]


def test_the_worker_runs_the_job_inside_its_tenant_and_refuses_a_bad_tenant(monkeypatch):
    from core import queue
    from core.integrations import service
    seen = []
    monkeypatch.setattr(service, "sync_data_source", lambda sid: seen.append((sid, tenant.current_tenant())) or {"ok": True})
    monkeypatch.setattr(tenant, "active_tenants", lambda: ["acme", "default"])
    assert queue.run_sync("acme", "src-9") == {"ok": True} and seen == [("src-9", "acme")] and tenant.current_tenant() == "default"
    for bad in ("Bad Tenant", "", None, "all"):
        with pytest.raises(ValueError):
            queue.run_sync(bad, "src-9")
    assert seen == [("src-9", "acme")]                                     # nothing ran for a bad tenant


def test_the_queue_inline_path_runs_in_the_callers_tenant(monkeypatch):
    from core import queue
    from core.integrations import service
    seen = []
    monkeypatch.setattr(queue, "_get_queue", lambda: None)
    monkeypatch.setattr(service, "sync_data_source", lambda sid: seen.append(tenant.current_tenant()) or {})
    with tenant.use_tenant("acme"):
        queue.enqueue_sync("s")
    assert seen == ["acme"]


# ---- the scheduler jobs ----

@pytest.fixture()
def jobs(monkeypatch):
    from core import api
    return api


def _record(monkeypatch, target, name, value=None):
    seen = []
    monkeypatch.setattr(target, name, lambda *a, **k: seen.append(tenant.current_tenant()) or value)
    return seen


def test_every_scheduled_job_runs_once_per_tenant_with_the_flag_on_and_once_with_it_off(jobs, monkeypatch):
    from core import agent_loop, folder_ingest, retention
    from core.integrations import service
    trig = _record(monkeypatch, jobs.core_triggers, "run_due_triggers")
    fold = _record(monkeypatch, folder_ingest, "run_cycle")
    ret = _record(monkeypatch, retention, "purge")
    swp = _record(monkeypatch, agent_loop, "sweep_stale_runs", 2)
    syn = _record(monkeypatch, service, "list_data_sources", [])
    run_all = lambda: [asyncio.run(j()) for j in (jobs._run_due_triggers_job, jobs._folder_ingest_job, jobs._retention_job, jobs._sweep_stale_runs_job, jobs._sync_job)]
    monkeypatch.delenv("MULTI_TENANT_ENABLED", raising=False)
    run_all()
    assert (trig, fold, ret, swp, syn) == ([ "default"], ["default"], ["default"], ["default"], ["default"])
    for lst in (trig, fold, ret, swp, syn):
        lst.clear()
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setattr(tenant, "active_tenants", lambda: ["acme", "beta"])
    run_all()
    assert (trig, fold, ret, swp, syn) == tuple(["acme", "beta"] for _ in range(5))


def test_a_sync_job_that_cannot_list_the_tenants_stops_cleanly(jobs, monkeypatch, caplog):
    from core.integrations import service
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setattr(tenant, "active_tenants", lambda: (_ for _ in ()).throw(RuntimeError("password=hunter2")))
    ran = _record(monkeypatch, service, "list_data_sources", [])
    with caplog.at_level("ERROR"):
        asyncio.run(jobs._sync_job())
    assert ran == [] and "hunter2" not in caplog.text and "could not be listed" in caplog.text


# ---- a guard for future code ----

EXEMPT = {
    "channels/telegram/poller.py": "the instance's one Telegram bot: each update sets its own tenant from the linked person (core/channel_tenant.py); the thread itself starts as the default tenant",
    "core/readiness.py": "the database check behind GET /ready: it is public, all callers share one check, and it reads no table, so it runs as the default tenant",
    "channels/voice/router.py": "the voice socket has no login and runs for the default tenant; its executor calls only text to speech and speech to text",
}
PRIMITIVES = re.compile(r"ThreadPoolExecutor\(|threading\.Thread\(|\.run_in_executor\(|\bTimer\(")


def test_every_place_that_starts_a_thread_or_pool_carries_the_tenant_or_says_why_not():
    found = {}
    for folder in ("core", "channels"):
        for p in (ROOT / folder).rglob("*.py"):
            text = p.read_text(encoding="utf-8", errors="ignore")
            hits = PRIMITIVES.findall(text)
            if hits:
                found[str(p.relative_to(ROOT))] = ("tenant.bind(" in text, len(hits))
    missing = sorted(f for f, (bound, _n) in found.items() if not bound and f not in EXEMPT)
    assert missing == [], "These start work on another thread without tenant.bind(...): %s. Bind it, or add it to EXEMPT with the reason." % missing
    assert all(len(r) > 30 for r in EXEMPT.values())
    assert set(EXEMPT) <= set(found), "An EXEMPT entry no longer starts a thread: remove it."
    assert {"core/agent_loop.py", "core/employees/actions.py", "core/office_files.py"} <= set(found)


def test_every_scheduler_job_in_the_api_goes_through_the_tenant_runner():
    text = (ROOT / "core" / "api.py").read_text()
    for call in ("tenant_context.each_tenant, core_triggers.run_due_triggers", "tenant_context.each_tenant, folder_ingest.run_cycle",
                 "tenant_context.each_tenant, retention.purge", "tenant_context.each_tenant, agent_loop.sweep_stale_runs",
                 "tenant_context.active_tenants"):
        assert call in text, call
    assert "to_thread(core_triggers.run_due_triggers)" not in text and "to_thread(retention.purge)" not in text
