"""Managing tenants (multi-tenant mode): list, create, suspend, resume, and make the first owner. Operator only: the routes in core/api.py
let only the DEFAULT tenant's owner (the shared key, or the owner of the default tenant) call these.

The application role may not write the `tenants` table, so create and suspend go through two small database functions
(ragleap_tenant_create, ragleap_tenant_set_status) that do that and nothing else. A suspended tenant is refused at login (core/api.py)
and by the jobs; nothing is deleted. Export and erase are separate steps and do not exist yet."""
import logging

from core import tenant, users

logger = logging.getLogger(__name__)


class TenantError(Exception):
    """A refused request with the HTTP status to answer it with. The message is fixed text, never exception text."""
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _conn():
    from core.employees._db import get_connection
    return get_connection()


def _clean_id(raw) -> str:
    if not isinstance(raw, str) or not tenant.valid_id(raw):
        raise TenantError(400, "The tenant id must be 1 to 63 characters: a to z, 0 to 9 and dashes, starting with a letter or number, "
                               "and not a reserved word.")
    if raw == tenant.DEFAULT_TENANT:
        raise TenantError(400, "The default tenant cannot be changed here.")
    return raw


def _clean_name(raw) -> str:
    import re
    if not isinstance(raw, str) or not raw.strip() or len(raw.strip()) > 200 or re.search(r"[\x00-\x1f\x7f]", raw):
        raise TenantError(400, "The name must be 1 to 200 characters, with no control characters.")
    return raw.strip()


def list_tenants() -> list:
    conn = _conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, name, status, created_at FROM tenants ORDER BY id")
        out = [{"id": r[0], "name": r[1], "status": r[2], "created_at": r[3].isoformat()} for r in cur.fetchall()]
        conn.rollback()
        return out
    finally:
        conn.close()


def create(tenant_id, name) -> dict:
    tenant_id, name = _clean_id(tenant_id), _clean_name(name)
    conn = _conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT ragleap_tenant_create(%s, %s)", (tenant_id, name))
        made = cur.fetchone()[0]
        conn.commit()
    finally:
        conn.close()
    if not made:
        raise TenantError(409, "That tenant already exists.")
    tenant.forget_status()
    logger.info("tenant created: %s", tenant_id)
    return {"id": tenant_id, "name": name, "status": "active",
            "next": "POST /tenants/%s/owner makes its first owner and shows the owner's key once." % tenant_id}


def set_status(tenant_id, status) -> dict:
    tenant_id = _clean_id(tenant_id)
    if status not in ("active", "suspended"):
        raise TenantError(400, "The status must be active or suspended.")
    conn = _conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT ragleap_tenant_set_status(%s, %s)", (tenant_id, status))
        changed = cur.fetchone()[0]
        conn.commit()
    finally:
        conn.close()
    if not changed:
        raise TenantError(404, "There is no such tenant.")
    tenant.forget_status()
    logger.info("tenant %s is now %s", tenant_id, status)
    return {"id": tenant_id, "status": status}


def create_owner(tenant_id, name) -> dict:
    """The first owner of a tenant and that owner's key (shown once). Refused when the tenant already has an active owner."""
    tenant_id = _clean_id(tenant_id)
    conn = _conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM tenants WHERE id = %s", (tenant_id,))
        exists = cur.fetchone() is not None
        conn.rollback()
    finally:
        conn.close()
    if not exists:
        raise TenantError(404, "There is no such tenant.")
    with tenant.use_tenant(tenant_id):
        conn = users._connect()
        try:
            cur = conn.cursor()
            cur.execute("SELECT 1 FROM users WHERE role = 'owner' AND status = 'active' AND tenant_id = %s LIMIT 1", (tenant_id,))
            has_owner = cur.fetchone() is not None
            conn.rollback()
        finally:
            conn.close()
        if has_owner:
            raise TenantError(409, "That tenant already has an active owner. The owner makes more people and keys.")
        try:
            person = users.create_user(name, "owner")
            key = users.create_key(person["id"], "first key")
        except users.UserError as e:
            raise TenantError(e.status, e.message)
    logger.info("first owner made for tenant %s", tenant_id)
    return {"tenant": tenant_id, "owner": {"id": person["id"], "name": person["name"]}, "key": key["key"], "key_prefix": key["key_prefix"],
            "note": "Copy this key now. It is shown only once."}


def _known_tenant(tenant_id) -> str:
    if not isinstance(tenant_id, str) or not tenant.valid_id(tenant_id):
        raise TenantError(400, "The tenant id must be 1 to 63 characters: a to z, 0 to 9 and dashes, starting with a letter or number, "
                               "and not a reserved word.")
    if tenant_id != tenant.DEFAULT_TENANT and tenant_id not in [t["id"] for t in list_tenants()]:
        raise TenantError(404, "There is no such tenant.")
    return tenant_id


def _get_settings(tenant_id, names) -> dict:
    from core import settings
    who = _known_tenant(tenant_id)
    with tenant.use_tenant(who):
        return {"tenant": who, "values": {n: {"value": settings.get(n, ""), "source": settings.source(n)} for n in names}}


def _set_settings(tenant_id, values, names, kind) -> dict:
    from core import settings
    who = _known_tenant(tenant_id)
    if not isinstance(values, dict) or not 1 <= len(values) <= len(names) or any(n not in names for n in values):
        raise TenantError(400, "Send one or more of: " + ", ".join(names) + ".")
    with tenant.use_tenant(who):
        try:
            updated = settings.set_many(values, operator=True)
        except ValueError:
            raise TenantError(400, "These " + kind + " are not valid.")
    return {"tenant": who, "updated": updated}


def get_caps(tenant_id) -> dict:
    """The usage caps one tenant has now: each value and where it comes from (dashboard = set for this tenant, env = the operator's default)."""
    from core import settings
    out = _get_settings(tenant_id, settings.BUDGET_SETTINGS)
    return {"tenant": out["tenant"], "caps": out["values"]}


def set_caps(tenant_id, values) -> dict:
    """The operator sets a tenant's usage caps (a tenant's own people cannot). A blank value removes the tenant's own cap (the environment default applies)."""
    from core import settings
    return _set_settings(tenant_id, values, settings.BUDGET_SETTINGS, "caps (whole numbers of tokens, 0 = no cap, and role=number lists)")


def get_flags(tenant_id) -> dict:
    """The feature switches one tenant has now: each value and where it comes from (dashboard = set for this tenant, env = the operator's default)."""
    from core import settings
    out = _get_settings(tenant_id, settings.FLAG_SETTINGS)
    return {"tenant": out["tenant"], "flags": out["values"]}


def set_flags(tenant_id, values) -> dict:
    """The operator switches a product feature on or off for one tenant (true or false). A blank value removes it (the environment default applies)."""
    from core import settings
    return _set_settings(tenant_id, values, settings.FLAG_SETTINGS, "feature switches (true or false)")
