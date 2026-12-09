"""Multi-tenant: the agent file tools and GET /file-grants (core/file_access.py) show and accept only the current tenant's folder grants.
A grant named "<tenant>__<name>" is that tenant's; a grant with no "__" is the default tenant's (core/tenant.py owns_grant)."""
import pytest

from core import file_access, tenant


class Resp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


GRANTS = [{"name": "docs", "mode": "read", "purpose": "use"}, {"name": "acme__reports", "mode": "write", "purpose": "knowledge"},
          {"name": "globex__x", "mode": "read"}]


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("FILE_TOOLS_ENABLED", "true")
    monkeypatch.setenv("FILE_WRITE_ENABLED", "true")
    monkeypatch.setenv("SANDBOX_TOKEN", "tok")
    file_access._cache.update({"at": 0.0, "names": [], "modes": {}})
    state = {"grants": GRANTS, "gets": 0, "posts": []}

    def fake_get(url, **kw):
        state["gets"] += 1
        return Resp(200, {"enabled": True, "grants": state["grants"]})

    def fake_post(url, json=None, **kw):
        state["posts"].append(json)
        return Resp(200, {"ok": True, "result": {"entries": [], "truncated": False}})
    monkeypatch.setattr(file_access.requests, "get", fake_get)
    monkeypatch.setattr(file_access.requests, "post", fake_post)
    yield state
    file_access._cache.update({"at": 0.0, "names": [], "modes": {}})


def test_each_tenant_sees_only_its_own_grants_from_one_runner_call(runner):
    assert file_access.grant_names() == ["docs"]                                    # the default tenant
    with tenant.use_tenant("acme"):
        assert file_access.grant_names() == ["acme__reports"]
    with tenant.use_tenant("globex"):
        assert file_access.grant_names() == ["globex__x"]
    with tenant.use_tenant("initech"):
        assert file_access.grant_names() == []
    assert runner["gets"] == 1                                                     # the cache holds the whole list, filtered on the way out


def test_flag_off_every_grant_is_visible_as_before(runner, monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    assert file_access.grant_names() == ["docs", "acme__reports", "globex__x"]


def test_write_grants_follow_the_tenant(runner):
    with tenant.use_tenant("acme"):
        assert file_access.write_grant_names() == ["acme__reports"]
    assert file_access.write_grant_names() == []
    with tenant.use_tenant("globex"):
        assert file_access.write_grant_names() == []


def test_another_tenants_grant_is_refused_without_asking_the_runner(runner):
    with tenant.use_tenant("globex"):
        assert file_access.list_files("acme__reports", "") == "File list: refused (unknown grant)"
        assert file_access.read_file("acme__reports", "a.txt") == "File read: refused (unknown grant)"
        assert file_access.write_file("acme__reports", "a.txt\nhello") .startswith("File write: refused")
        assert file_access.preview_raw("acme__reports", "a.txt", "x")[0] is None
    assert runner["posts"] == []
    with tenant.use_tenant("acme"):
        assert file_access.list_files("acme__reports", "").startswith("File list: 0 entries")
    assert [p["grant"] for p in runner["posts"]] == ["acme__reports"]


def test_the_files_tab_overview_lists_only_this_tenants_grants(runner):
    names = lambda: [g["name"] for g in file_access.overview()["grants"]]           # noqa: E731
    assert names() == ["docs"]
    with tenant.use_tenant("acme"):
        out = file_access.overview()
        assert [(g["name"], g["mode"], g["purpose"]) for g in out["grants"]] == [("acme__reports", "write", "knowledge")]
        assert out["runner"] == "ok"
    with tenant.use_tenant("initech"):
        assert names() == []


def test_many_tenants_grants_do_not_hide_one_tenants_grants(runner, monkeypatch):
    runner["grants"] = [{"name": "t%d__g" % i, "mode": "read"} for i in range(60)] + [{"name": "late__g", "mode": "read"}]
    with tenant.use_tenant("late"):
        assert file_access.grant_names() == ["late__g"]
        assert [g["name"] for g in file_access.overview()["grants"]] == ["late__g"]
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    file_access._cache.update({"at": 0.0, "names": [], "modes": {}})
    assert len(file_access.grant_names()) == 20                                   # the old cap, flag off


def test_the_access_request_names_the_grant_with_the_tenant(runner, monkeypatch):
    assert file_access.access_request_text("reports").endswith("--name reports --mode read")
    with tenant.use_tenant("acme"):
        assert file_access.access_request_text("reports").endswith("--name acme__reports --mode read")
        assert file_access.access_request_text("x" * 30).startswith("Access request: refused (the grant name is too long")
        assert file_access.access_request_text("Bad Name") == "Access request: refused (bad grant name)"
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    with tenant.use_tenant("acme"):
        assert file_access.access_request_text("reports").endswith("--name reports --mode read")


def test_the_overview_still_shows_at_most_50_grants(runner):
    runner["grants"] = [{"name": "g%d" % i, "mode": "read"} for i in range(70)]
    assert len(file_access.overview()["grants"]) == 50
