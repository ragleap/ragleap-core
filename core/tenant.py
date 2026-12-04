"""The tenant context: groundwork for serving several customers (see docs/multi-tenant.md). Nothing calls it yet.

One request or job runs for one tenant. `current_tenant()` says which; it is "default" until something sets it, so a single-tenant install
behaves exactly as before. The value must come from the login (auth, the senior session's files), never from a request body: wiring that
is a later step. `use_tenant()` sets it for a block and always puts the old value back, also on an error. The value is a contextvar, so a
new thread starts with "default" and one asyncio task never sees another task's tenant.

`scoped_key()` and `folder_name()` are the one place a name that is shared today (a Redis key, a folder) gets its tenant part later.
"""
import contextlib
import contextvars
import os
import re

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
