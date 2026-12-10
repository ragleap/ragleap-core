"""The tenant context: groundwork for serving several customers (see docs/multi-tenant.md). Nothing calls it yet.

One request or job runs for one tenant. `current_tenant()` says which; it is "default" until something sets it, so a single-tenant install
behaves exactly as before. The value must come from the login (auth, the senior session's files), never from a request body: wiring that
is a later step. `use_tenant()` sets it for a block and always puts the old value back, also on an error. The value is a contextvar, so a
new thread starts with "default" and one asyncio task never sees another task's tenant.

`scoped_key()` and `folder_name()` are the one place a name that is shared today (a Redis key, a folder) gets its tenant part later.
"""
import contextlib
import contextvars
import functools
import logging
import os
import re
import time

logger = logging.getLogger("ragleap-core.tenant")

DEFAULT_TENANT = "default"
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_RESERVED = frozenset({"all", "any", "global", "system", "public", "admin", "root", "null", "none"})
_current = contextvars.ContextVar("ragleap_tenant", default=DEFAULT_TENANT)


def enabled() -> bool:
    """MULTI_TENANT_ENABLED. Off by default. It only says that tenants are in use; it enforces nothing by itself."""
    return os.environ.get("MULTI_TENANT_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")


def strict() -> bool:
    """MULTI_TENANT_STRICT. Off by default. When on, the database refuses to stamp or read a row on a connection that has no tenant
    (instead of falling back to "default"), so a code path that forgot to set the tenant fails loudly. Use it together with MULTI_TENANT_ENABLED."""
    return os.environ.get("MULTI_TENANT_STRICT", "").strip().lower() in ("1", "true", "yes", "on")


def no_env_secrets() -> bool:
    """MULTI_TENANT_NO_ENV_SECRETS. Off by default. In multi-tenant mode, a tenant other than the default one then never uses a secret setting
    (an LLM or embedding API key) that comes from the server's environment: it uses its own stored key or none. Without it a tenant that
    stores no key runs on the operator's key, and the bill is the operator's."""
    return os.environ.get("MULTI_TENANT_NO_ENV_SECRETS", "").strip().lower() in ("1", "true", "yes", "on")


def valid_id(value) -> bool:
    """A tenant id is 1 to 63 characters: lower-case letters, digits and dashes, starting with a letter or digit. Not a reserved word."""
    return isinstance(value, str) and bool(_ID.match(value)) and not value.endswith("-") and value not in _RESERVED


def current_tenant() -> str:
    return _current.get()


@contextlib.contextmanager
def use_tenant(tenant_id):
    if not valid_id(tenant_id):
        raise ValueError("That is not a valid tenant id.")
    token = _current.set(tenant_id)
    try:
        yield tenant_id
    finally:
        _current.reset(token)


def scoped_key(name) -> str:
    """A shared name made tenant specific: unchanged for the default tenant, "<tenant>:<name>" for any other."""
    t = current_tenant()
    return str(name) if t == DEFAULT_TENANT else t + ":" + str(name)


def folder_name(name) -> str:
    """The same for a folder or file name ("__" instead of ":" so it is safe on every file system)."""
    t = current_tenant()
    return str(name) if t == DEFAULT_TENANT else t + "__" + str(name)


def grant_owner(name) -> str:
    """The tenant a folder grant belongs to. A grant named "<tenant>__<name>" belongs to that tenant; a grant with no
    "__" belongs to the default tenant. (A tenant id never contains "_", so the first "__" is always the split.)"""
    name = str(name)
    return name.split("__", 1)[0] if "__" in name else DEFAULT_TENANT


def owns_grant(name) -> bool:
    """Is this folder grant the current tenant's? Flag off: every grant is (nothing changes for a single-tenant install)."""
    return (not enabled()) or grant_owner(name) == current_tenant()


def bind(fn):
    """`fn` made to run in a copy of the CURRENT context (the tenant included), for work that is handed to another thread.

    A new thread, a ThreadPoolExecutor and loop.run_in_executor do NOT inherit the tenant (they start with "default"); asyncio.to_thread and
    asyncio tasks do. Without this a background call would work, and write its rows, for the default tenant. Use it as
    `pool.submit(tenant.bind(fn), ...)` or `Thread(target=tenant.bind(fn))`. The context is captured when bind() is called, and the returned
    function can be run once at a time (a context cannot be entered twice at once). tests/test_tenant_threads.py fails if code starts a
    thread or a pool without it."""
    ctx = contextvars.copy_context()

    @functools.wraps(fn)
    def run(*args, **kwargs):
        return ctx.run(fn, *args, **kwargs)
    return run


def active_tenants():
    """The tenants a scheduled job must run for. Without MULTI_TENANT_ENABLED that is just ["default"] and no database is touched."""
    if not enabled():
        return [DEFAULT_TENANT]
    from core.employees._db import get_connection
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id FROM tenants WHERE status = 'active' ORDER BY id")
        found = [r[0] for r in cur.fetchall()]
        conn.rollback()
    finally:
        conn.close()
    return [t for t in found if valid_id(t)]


_status_cache = {}          # tenant -> (valid until, is active)
STATUS_CACHE_SECONDS = 15.0


def forget_status() -> None:
    _status_cache.clear()


def is_active(tenant_id) -> bool:
    """Is this tenant in `tenants` with status active? The default tenant always is. Kept 15 seconds; a database error means no."""
    if tenant_id == DEFAULT_TENANT or not enabled():
        return True
    now = time.monotonic()
    hit = _status_cache.get(tenant_id)
    if hit is not None and hit[0] > now:
        return hit[1]
    try:
        from core.employees._db import get_connection
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT status FROM tenants WHERE id = %s", (str(tenant_id),))
            row = cur.fetchone()
            conn.rollback()
        finally:
            conn.close()
        found = row is not None and row[0] == "active"
    except Exception as e:
        logger.warning("The tenant status check failed (%s); treating the tenant as not active.", type(e).__name__)
        found = False
    _status_cache[tenant_id] = (now + STATUS_CACHE_SECONDS, found)
    return found


def each_tenant(fn, *args, **kwargs):
    """Run a scheduled job once for every active tenant, each inside its own tenant, and return the list of results.

    Without MULTI_TENANT_ENABLED it is exactly `[fn(*args, **kwargs)]`: one run, and an error is raised as before. With it, an error in
    one tenant is logged (the type only, never the text) and does not stop the others; that tenant's result is None."""
    if not enabled():
        return [fn(*args, **kwargs)]
    results = []
    for t in active_tenants():
        try:
            from core import tenant_guard
            tenant_guard.check(t)                       # a tenant other than the default is skipped while row-level security is not in force
            with use_tenant(t):
                results.append(fn(*args, **kwargs))
        except Exception as e:
            logger.error("A scheduled job failed for one tenant (%s)", type(e).__name__)
            results.append(None)
    return results
