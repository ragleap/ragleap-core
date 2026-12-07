"""Is this database safe to serve a tenant other than the default one? (multi-tenant mode)

Most queries in the application have no tenant filter of their own: they rely on row-level security (db/tenant_rls.sql) to show a
connection only its tenant's rows. That works only if the application really connects as the restricted role (a superuser or a role with
BYPASSRLS skips it completely, and the standard Postgres image makes the configured user a superuser) and every tenant table has the policy.
Nothing checked that while the program ran. This does, and fails closed:

  * with MULTI_TENANT_ENABLED on, a tenant other than `default` is refused (HTTP 503, a scheduled job skipped, a queued job failed, a chat
    message ignored) unless the check below passes. The default tenant is never refused: it is the single-tenant install.
  * MULTI_TENANT_REQUIRE_RLS=off turns the refusal off (for a test or a trial on a database that is not set up yet; say so to the operator).
  * `status()` is what GET /tenant/rls shows the owner: ok, the problems, and the tables that lack the policy.
The answer is kept for 30 seconds; a database error counts as not safe.
"""
import logging
import os
import threading
import time

from core import tenant

logger = logging.getLogger(__name__)

CACHE_SECONDS = 30.0
POLICY = "ragleap_tenant_isolation"
_lock = threading.Lock()
_cache = {"until": 0.0, "value": None}
_warned = []


class Unsafe(Exception):
    """A tenant other than the default one was asked for, but row-level security is not in force on this database."""


def required() -> bool:
    """Is the refusal on? Only in multi-tenant mode, and not when MULTI_TENANT_REQUIRE_RLS is off."""
    return tenant.enabled() and os.environ.get("MULTI_TENANT_REQUIRE_RLS", "").strip().lower() not in ("0", "off", "false", "no")


def _check() -> dict:
    problems, tables = [], []
    try:
        from core import db
        conn = db.connect(os.environ.get("DATABASE_URL", "postgresql://ragleap:ragleap@localhost:5432/ragleap_core"))
        try:
            cur = conn.cursor()
            cur.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            row = cur.fetchone()
            if row is None or row[0]:
                problems.append("role_is_superuser")
            if row is None or row[1]:
                problems.append("role_bypasses_rls")
            cur.execute(
                "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relkind = 'r' "
                "AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'tenant_id' "
                "            AND a.attnum > 0 AND NOT a.attisdropped) "
                "AND NOT (c.relrowsecurity AND c.relforcerowsecurity AND EXISTS "
                "         (SELECT 1 FROM pg_policy p WHERE p.polrelid = c.oid AND p.polname = %s)) ORDER BY 1", (POLICY,))
            tables = [r[0] for r in cur.fetchall()]
            if tables:
                problems.append("tables_without_policy")
        finally:
            conn.close()
    except Exception as e:
        logger.warning("The row-level security check failed (%s); treating the database as not safe.", type(e).__name__)
        problems, tables = ["check_failed"], []
    return {"ok": not problems, "problems": problems, "tables_without_policy": tables}


def status(force: bool = False) -> dict:
    now = time.monotonic()
    with _lock:
        if not force and _cache["value"] is not None and _cache["until"] > now:
            return dict(_cache["value"])
    value = _check()
    with _lock:
        _cache["value"], _cache["until"] = value, now + CACHE_SECONDS
    return dict(value)


def reset() -> None:
    with _lock:
        _cache["value"], _cache["until"] = None, 0.0
    _warned.clear()


def check(tenant_id) -> None:
    """Raise Unsafe when `tenant_id` may not be served now. Cheap when the answer is cached; never raises for the default tenant."""
    if not required() or tenant_id == tenant.DEFAULT_TENANT:
        return
    s = status()
    if not s["ok"]:
        if not _warned:
            _warned.append(True)
            logger.error("A tenant other than the default one was refused: row-level security is not in force (%s). "
                         "Apply db/tenant_rls.sql and connect as ragleap_app (docs/tenant-rls.md), or see GET /tenant/rls.",
                         ", ".join(s["problems"]))
        raise Unsafe()
