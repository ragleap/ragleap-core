"""Multi-tenant: office files are kept in one folder per tenant, and a tenant cannot download another tenant's file."""
import json
import os

import pytest
from fastapi.testclient import TestClient

from core import office_files as of
from core import tenant


@pytest.fixture(autouse=True)
def _on(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_FILES_ENABLED", "true")
    monkeypatch.setenv("OFFICE_FILES_DIR", str(tmp_path / "out"))
    monkeypatch.delenv("RAGLEAP_API_KEY", raising=False)
    return tmp_path / "out"


def _spec():
    return json.dumps({"kind": "docx", "title": "T", "blocks": [{"type": "paragraph", "text": "hello"}]})


def _make():
    return of.create_office_file(_spec()).split("created: ")[1].split(" ")[0]


def test_flag_off_keeps_one_folder_even_if_a_tenant_is_set(_on, monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED", raising=False)
    with tenant.use_tenant("acme"):
        name = _make()
    assert os.path.isfile(_on / name)


def test_default_tenant_keeps_the_old_folder(_on, monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    name = _make()
    assert os.path.isfile(_on / name)


def test_a_tenant_file_goes_to_its_own_folder(_on, monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("acme"):
        name = _make()
    assert os.path.isfile(_on / "acme" / name)
    assert not os.path.isfile(_on / name)


def test_another_tenant_cannot_resolve_the_file(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("acme"):
        name = _make()
        assert of.resolve(name) is not None
    with tenant.use_tenant("globex"):
        assert of.resolve(name) is None
    assert of.resolve(name) is None  # the default tenant too


def test_the_download_route_refuses_another_tenants_file(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    import core.api as api_module
    with tenant.use_tenant("acme"):
        name = _make()
    client = TestClient(api_module.app)
    assert client.get("/office-files/" + name).status_code == 404  # an open API is the default tenant
    # Same tenant: the route finds it (run the handler inside that tenant).
    with tenant.use_tenant("acme"):
        assert api_module.office_download(name).status_code == 200


def test_the_size_cap_and_cleanup_count_only_this_tenants_files(_on, monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("acme"):
        _make()
        assert of._folder_bytes() > 0
    with tenant.use_tenant("globex"):
        assert of._folder_bytes() == 0
        assert of.cleanup(now=10 ** 12) == 0
    assert of._folder_bytes() == 0
    with tenant.use_tenant("acme"):
        assert of.cleanup(now=10 ** 12) == 1
