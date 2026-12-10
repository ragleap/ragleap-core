"""Multi-tenant: MULTI_TENANT_NO_ENV_SECRETS stops a tenant from running on the operator's environment keys.
Off by default. Real database; test rows are removed afterwards."""
import pytest
from cryptography.fernet import Fernet

from core import document_store, settings, tenant

KEYS = "('OPENAI_API_KEY', 'OLLAMA_MODEL')"


def _sql(sql, args=()):
    conn = document_store._connect()
    try:
        cur = conn.cursor()
        cur.execute(sql, args)
        conn.commit()
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("ADDON_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("OPENAI_API_KEY", "sk-operator-env")
    monkeypatch.setenv("GEMINI_API_KEY", "gm-operator-env")
    monkeypatch.setenv("OLLAMA_MODEL", "operator-model")
    monkeypatch.delenv("MULTI_TENANT_NO_ENV_SECRETS", raising=False)
    _sql("DELETE FROM app_settings WHERE tenant_id IN ('acme', 'beta') AND key IN " + KEYS)
    settings.invalidate()
    yield
    _sql("DELETE FROM app_settings WHERE tenant_id IN ('acme', 'beta') AND key IN " + KEYS)
    settings.invalidate()


def _on(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_NO_ENV_SECRETS", "true")


def test_off_by_default_a_tenant_inherits_the_environment_key():
    with tenant.use_tenant("acme"):
        assert settings.get("OPENAI_API_KEY") == "sk-operator-env"
        assert settings.source("OPENAI_API_KEY") == "env"


def test_on_a_tenant_gets_no_environment_secret(monkeypatch):
    _on(monkeypatch)
    with tenant.use_tenant("acme"):
        assert settings.get("OPENAI_API_KEY") == "" and settings.get("GEMINI_API_KEY") == ""
        assert settings.get("OPENAI_API_KEY", "fallback") == "fallback"
        assert settings.source("OPENAI_API_KEY") == "default"
        d = {x["name"]: x for x in settings.describe()}
        assert d["OPENAI_API_KEY"]["is_set"] is False and d["OPENAI_API_KEY"]["source"] == "default"


def test_on_the_operators_own_tenant_still_uses_the_environment(monkeypatch):
    _on(monkeypatch)
    assert settings.get("OPENAI_API_KEY") == "sk-operator-env" and settings.source("OPENAI_API_KEY") == "env"
    with tenant.use_tenant("default"):
        assert settings.get("GEMINI_API_KEY") == "gm-operator-env"


def test_on_a_tenants_own_stored_key_still_works_and_is_not_shared(monkeypatch):
    _on(monkeypatch)
    with tenant.use_tenant("acme"):
        settings.set_many({"OPENAI_API_KEY": "sk-acme-own"})
        assert settings.get("OPENAI_API_KEY") == "sk-acme-own" and settings.source("OPENAI_API_KEY") == "dashboard"
    with tenant.use_tenant("beta"):
        assert settings.get("OPENAI_API_KEY") == ""


def test_on_settings_that_are_not_secrets_are_still_inherited(monkeypatch):
    _on(monkeypatch)
    with tenant.use_tenant("acme"):
        assert settings.get("OLLAMA_MODEL") == "operator-model" and settings.source("OLLAMA_MODEL") == "env"


def test_on_a_stored_key_that_cannot_be_read_does_not_fall_back_to_the_environment(monkeypatch):
    with tenant.use_tenant("acme"):
        settings.set_many({"OPENAI_API_KEY": "sk-acme-own"})
    monkeypatch.setenv("ADDON_ENCRYPTION_KEY", Fernet.generate_key().decode())          # the key changed: the stored one is unreadable
    settings.invalidate()
    with tenant.use_tenant("acme"):
        assert settings.get("OPENAI_API_KEY") == "sk-operator-env"                         # off: the environment answers
        _on(monkeypatch)
        assert settings.get("OPENAI_API_KEY") == ""                                        # on: nothing


@pytest.mark.parametrize("value", ["1", "true", "TRUE", " yes ", "on"])
def test_the_switch_accepts_the_usual_spellings(monkeypatch, value):
    monkeypatch.setenv("MULTI_TENANT_NO_ENV_SECRETS", value)
    assert tenant.no_env_secrets() is True


@pytest.mark.parametrize("value", ["", "0", "false", "off", "no", "maybe"])
def test_the_switch_is_off_for_everything_else(monkeypatch, value):
    monkeypatch.setenv("MULTI_TENANT_NO_ENV_SECRETS", value)
    assert tenant.no_env_secrets() is False


def test_without_multi_tenant_mode_the_switch_does_nothing(monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    _on(monkeypatch)
    with tenant.use_tenant("acme"):
        assert settings.get("OPENAI_API_KEY") == "sk-operator-env" and settings.source("OPENAI_API_KEY") == "env"


def test_every_secret_setting_is_covered(monkeypatch):
    _on(monkeypatch)
    secrets = [n for n, is_secret in settings._spec().items() if is_secret]
    assert len(secrets) > 5
    for name in secrets:
        monkeypatch.setenv(name, "from-env")
    with tenant.use_tenant("acme"):
        assert [n for n in secrets if settings.get(n)] == []
