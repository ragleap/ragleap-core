"""
Test-suite safety guard: refuse to run against a non-test database.

Several tests create/delete rows and rewrite autonomy settings, so running
the suite against a live database pollutes it (this happened: a test's
escalation row and an autonomy_settings update landed in production).
The database name must end in "_test". The check is skipped in CI (the
CI variable GitHub Actions always sets; its databases are throwaway
service containers) or with RAGLEAP_ALLOW_ANY_DB=1.
"""
import os
from typing import Optional

import pytest


# tests never wait between provider retries
os.environ.setdefault("ACTION_RETRY_DELAY", "0")


def database_guard_error(url: Optional[str], env=None) -> Optional[str]:
    env = os.environ if env is None else env
    if env.get("CI") or env.get("RAGLEAP_ALLOW_ANY_DB") == "1":
        return None
    url = (url or "").strip()
    if not url:
        return None
    name = url.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    if name.endswith("_test"):
        return None
    return (
        f"Refusing to run the test suite against database '{name}': tests create and "
        "delete real rows and rewrite autonomy settings. Point DATABASE_URL at a "
        "database whose name ends in _test (for example ragleap_core_test). "
        "CI and RAGLEAP_ALLOW_ANY_DB=1 skip this check."
    )


def pytest_sessionstart(session):
    msg = database_guard_error(os.environ.get("DATABASE_URL"))
    if msg:
        pytest.exit(msg, returncode=3)


# Opt-in feature flags that a developer may have in .env or the shell. Tests must see the
# documented defaults (everything off); a test that needs a flag sets it with monkeypatch.
_FEATURE_FLAGS = (
    "TELEGRAM_POLLING", "TELEGRAM_POLLING_PUBLIC", "TELEGRAM_POLL_TIMEOUT", "TELEGRAM_POLL_WORKERS",
    "AGENT_LOOP_ENABLED", "AGENT_LOOP_MAX_STEPS", "CODE_EXEC_ENABLED", "SHELL_EXEC_ENABLED",
    "SANDBOX_TOKEN", "SANDBOX_URL", "BROWSER_FETCH_ENABLED", "BROWSER_ALLOWED_DOMAINS", "BROWSER_ALLOW_WILDCARDS", "BROWSER_MAX_REDIRECTS", "BROWSER_FETCH_SECONDS",
    "MCP_SERVERS", "MCP_ALLOWED_TOOLS", "ACTION_TASKS_ENABLED", "APPROVAL_REPLIES",
    "BUDGET_DAILY_TOKENS", "BUDGET_MONTHLY_TOKENS", "BUDGET_ROLE_DAILY_TOKENS",
    "BUDGET_ROLE_MONTHLY_TOKENS", "BUDGET_ROLE_DAILY_OVERRIDES", "BUDGET_ROLE_MONTHLY_OVERRIDES",
    "EMBEDDING_PROVIDER", "EMBEDDING_DIMENSIONS", "EMBEDDING_BATCH_SIZE", "OLLAMA_EMBEDDING_MODEL",
    "OPENAI_EMBEDDING_MODEL", "MISTRAL_EMBEDDING_MODEL", "CUSTOM_EMBEDDING_MODEL",
    "AUTH_THROTTLE", "AUTH_SSO_MAX_PER_MINUTE", "AUTH_MAX_FAILURES", "AUTH_WINDOW_SECONDS", "AUTH_LOCKOUT_SECONDS", "TRUSTED_PROXIES", "LANGUAGE_DETECTION_MODEL",
    "FILE_TOOLS_ENABLED", "FILE_WRITE_ENABLED", "FILE_DELETE_ENABLED", "SUBAGENTS_ENABLED", "SUBAGENT_MAX_CHILDREN", "SUBAGENT_MAX_PARALLEL", "SUBAGENT_TREE_TOKENS",
    "SUBAGENT_CHILD_TOKENS", "SUBAGENT_SECONDS", "SCHEDULER_ENABLED", "AUDIT_LOG_LINES",
    "AUDIT_RETENTION_DAYS", "HTTP_PRIVATE_POLICY", "HTTP_PRIVATE_ALLOW", "ACTION_LOG_RETENTION_DAYS", "AGENT_RUN_RETENTION_DAYS", "LOG_REQUEST_ID",
    "FOLDER_INGEST_ENABLED", "FOLDER_INGEST_INTERVAL_MINUTES", "FOLDER_INGEST_MAX_FILES", "FOLDER_INGEST_DELETE_REMOVED",
    "FOLDER_INGEST_AUTO_APPROVE", "FOLDER_INGEST_STAGING_DIR", "SHARED_KEY_DISABLED", "METRICS_ENABLED",
    "OIDC_ISSUER", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET", "OIDC_REDIRECT_URL", "OIDC_SCOPES", "OIDC_REQUIRE_MFA",
    "OIDC_MFA_ACR_VALUES", "OIDC_EMAIL_CLAIM", "OIDC_REQUIRE_EMAIL_VERIFIED", "OIDC_ALLOW_INSECURE_HTTP",
    "SSO_SESSION_HOURS", "SSO_IDLE_MINUTES", "TAINT_RETRIEVED_DOCUMENTS", "OFFICE_FILES_ENABLED", "OFFICE_FILES_DIR", "SPELLCHECK_ENABLED", "REPORT_TEMPLATES_ENABLED", "RESEARCH_ENABLED", "SALES_ANALYSIS_ENABLED", "SCHEDULED_SALES_REPORTS_ENABLED", "AD_DRAFTS_ENABLED", "MEMORY_ADMIN_ENABLED", "CHANNEL_DOCUMENTS_ENABLED", "MULTI_TENANT_ENABLED", "MULTI_TENANT_STRICT", "MULTI_TENANT_REQUIRE_RLS", "MULTI_TENANT_NO_ENV_SECRETS",
)


@pytest.fixture(autouse=True)
def _feature_flags_off_by_default(monkeypatch):
    for name in _FEATURE_FLAGS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _tenant_rls_check_off_in_tests(_feature_flags_off_by_default, monkeypatch):
    """The test database runs as a superuser, where row-level security can never be in force, so the multi-tenant refusal
    (core/tenant_guard.py) is switched off for every test; tests/test_tenant_guard.py switches it on where it tests it."""
    monkeypatch.setenv("MULTI_TENANT_REQUIRE_RLS", "off")
    from core import tenant_guard
    tenant_guard.reset()
    yield
    tenant_guard.reset()


@pytest.fixture(autouse=True)
def _every_tenant_is_active_in_tests(request, monkeypatch):
    """Many tests log in or send messages as a tenant (acme, beta, ...) that has no row in `tenants`. A real server refuses such a tenant
    (core/tenant.is_active), so the tests treat every tenant as active, except a test module that sets REAL_TENANT_STATUS = True
    (tests/test_tenants_admin.py tests the real check)."""
    if getattr(request.module, "REAL_TENANT_STATUS", False):
        return
    from core import tenant
    monkeypatch.setattr(tenant, "is_active", lambda tenant_id: True)


@pytest.fixture(autouse=True)
def _reset_auth_throttle():
    from core import auth_throttle
    auth_throttle.reset()
    yield
    auth_throttle.reset()


@pytest.fixture(autouse=True)
def _call_limits_counted_in_memory(request, monkeypatch):
    """Tool call limits use the database (core/tool_usage.py). Tests count in memory, so calls do not pile up across the
    suite and tests with a fake database are not refused. tests/test_tool_usage.py covers the real table."""
    from core import gate_budget
    from core.connector_host.usage import MemoryCounterStore
    store = MemoryCounterStore()
    monkeypatch.setattr(gate_budget, "_store", lambda: store)
