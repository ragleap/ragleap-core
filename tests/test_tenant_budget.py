"""Multi-tenant: a tenant's token caps count that tenant's own usage only. Real database; test rows are removed afterwards."""
import pytest

from core import budget, document_store, tenant

MODEL = "pytest-tbud-model"


def _sql(sql, args=(), fetch=False):
    conn = document_store._connect()
    try:
        cur = conn.cursor()
        cur.execute(sql, args)
        rows = cur.fetchall() if fetch else None
        conn.commit()
        return rows
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.delenv("USAGE_LEDGER", raising=False)
    _sql("DELETE FROM llm_usage WHERE model = %s", (MODEL,))
    yield
    _sql("DELETE FROM llm_usage WHERE model = %s", (MODEL,))


def _use(who, tokens, role="support"):
    with tenant.use_tenant(who):
        budget.set_role(role)
        budget.record_usage("test", MODEL, "p", "t", {"prompt_tokens": tokens, "completion_tokens": 0})


def test_usage_is_stamped_with_the_tenant_that_made_it():
    _use("acme", 100)
    _use("beta", 7)
    assert _sql("SELECT tenant_id, total_tokens FROM llm_usage WHERE model = %s ORDER BY 1", (MODEL,), fetch=True) == [("acme", 100), ("beta", 7)]


def test_a_cap_counts_only_the_tenants_own_usage(monkeypatch):
    monkeypatch.setenv("BUDGET_DAILY_TOKENS", "150")
    _use("acme", 100)
    _use("beta", 100)                                     # together 200: over the cap, but each tenant used only 100
    for who in ("acme", "beta"):
        with tenant.use_tenant(who):
            assert budget.check_budget("support") is None
            assert budget._used(None, "day") >= 100 and budget._used("support", "day") == 100
    _use("acme", 60)
    with tenant.use_tenant("acme"):
        assert budget.check_budget("support")["used"] == 160
    with tenant.use_tenant("beta"):
        assert budget.check_budget("support") is None


def test_a_role_cap_counts_only_the_tenants_own_usage(monkeypatch):
    monkeypatch.setenv("BUDGET_ROLE_DAILY_TOKENS", "150")
    _use("acme", 140)
    _use("beta", 140)
    with tenant.use_tenant("beta"):
        assert budget.check_budget("support") is None and budget.remaining("support") == 10


def test_flag_off_the_cap_counts_everything_as_before(monkeypatch):
    _use("acme", 100)
    _use("beta", 100)
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    assert budget._used("support", "day") == 200
