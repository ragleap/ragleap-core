"""The tenant context (groundwork, nothing calls it yet): default, validation, nesting, isolation between threads and tasks."""
import asyncio
import threading

import pytest

from core import tenant


def test_a_fresh_install_runs_for_the_default_tenant():
    assert tenant.current_tenant() == "default" == tenant.DEFAULT_TENANT
    assert tenant.scoped_key("queue") == "queue" and tenant.folder_name("files") == "files"


def test_it_is_off_by_default_and_only_the_flag_turns_it_on(monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED", raising=False)
    assert tenant.enabled() is False
    for v in ("1", "true", "YES", "on"):
        monkeypatch.setenv("MULTI_TENANT_ENABLED", v)
        assert tenant.enabled() is True
    for v in ("", "0", "false", "no", "off", "maybe"):
        monkeypatch.setenv("MULTI_TENANT_ENABLED", v)
        assert tenant.enabled() is False


@pytest.mark.parametrize("value", ["acme", "acme-2", "a", "0abc", "x" * 63, "tenant-one"])
def test_valid_ids(value):
    assert tenant.valid_id(value) is True


@pytest.mark.parametrize("value", ["", "Acme", "acme_corp", "-acme", "acme-", "a b", "a/b", "a:b", "a.b", "x" * 64, "../x", "ac\nme", "ünï",
                                   "all", "any", "global", "system", "public", "admin", "root", "null", "none", None, 5, ["a"], b"a"])
def test_invalid_ids(value):
    assert tenant.valid_id(value) is False
    with pytest.raises(ValueError) as e:
        with tenant.use_tenant(value):
            pass
    assert str(e.value) == "That is not a valid tenant id."          # a fixed text, never the value
    assert tenant.current_tenant() == "default"


def test_use_tenant_sets_scopes_names_and_always_restores():
    with tenant.use_tenant("acme") as t:
        assert t == "acme" and tenant.current_tenant() == "acme"
        assert tenant.scoped_key("queue") == "acme:queue" and tenant.folder_name("files") == "acme__files"
        with tenant.use_tenant("beta"):
            assert tenant.current_tenant() == "beta" and tenant.scoped_key("q") == "beta:q"
        assert tenant.current_tenant() == "acme"
    assert tenant.current_tenant() == "default"
    with pytest.raises(RuntimeError):
        with tenant.use_tenant("acme"):
            raise RuntimeError("boom")
    assert tenant.current_tenant() == "default"                       # restored after an error


def test_a_new_thread_starts_with_the_default_tenant():
    seen = []
    with tenant.use_tenant("acme"):
        th = threading.Thread(target=lambda: seen.append(tenant.current_tenant()))
        th.start()
        th.join()
        assert tenant.current_tenant() == "acme"
    assert seen == ["default"]


def test_asyncio_tasks_do_not_see_each_others_tenant():
    async def job(name, pause):
        with tenant.use_tenant(name):
            await asyncio.sleep(pause)
            return tenant.current_tenant()

    async def main():
        return await asyncio.gather(job("acme", 0.02), job("beta", 0.0), job("gamma", 0.01))

    assert asyncio.run(main()) == ["acme", "beta", "gamma"]
    assert tenant.current_tenant() == "default"


def test_scoped_names_cannot_collide_between_tenants():
    names = set()
    for t in ("acme", "acme-x", "beta"):
        with tenant.use_tenant(t):
            names.add(tenant.scoped_key("a:b"))
            names.add(tenant.folder_name("a"))
    assert len(names) == 6


def test_strict_is_off_by_default_and_only_the_flag_turns_it_on(monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_STRICT", raising=False)
    assert tenant.strict() is False
    for v in ("1", "true", "YES", "on"):
        monkeypatch.setenv("MULTI_TENANT_STRICT", v)
        assert tenant.strict() is True
    for v in ("", "0", "false", "no", "off", "maybe"):
        monkeypatch.setenv("MULTI_TENANT_STRICT", v)
        assert tenant.strict() is False
