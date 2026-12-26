"""
The outbound tools are configured GLOBALLY, for the whole process: BROWSER_ALLOWED_DOMAINS (the page fetch), MCP_SERVERS (the MCP client),
WEBHOOK_TARGETS (the webhook sender) and HTTP_PRIVATE_ALLOW (the private addresses the shared HTTP client may reach). With one customer that
is the point. With several, every tenant's agent would share one allow list, one server list, one webhook list and one private-address
list, so one compromised listed host is a cross-tenant path even when every hop is classified correctly (Boardy, after #1875).

Until per-tenant lists exist (a step-5 design, not built) this module keeps that from happening in two ways:

1. STARTUP (the real guard): when tenants are in use (MULTI_TENANT_ENABLED), or a second tenant already exists in the database, the app
   REFUSES TO START while any of the settings in GLOBAL_SETTINGS is populated, and says which one and why. The tools are then simply off. This does
   not depend on any code path having bound its tenant correctly.
2. CALL TIME (a second line): the page fetch, the MCP call and the webhook, Slack, email, CRM and calendar sends refuse when the RESOLVED tenant is not the default one,
   whatever MULTI_TENANT_ENABLED says (an unset flag is also how a partly migrated deploy looks). The shared HTTP client likewise ignores
   HTTP_PRIVATE_ALLOW and the warn policy for a resolved non-default tenant (see core/http_client.py).

Limit, stated out loud: the resolved tenant is only as good as the binding of every thread and job. A thread that did not copy the
context resolves as "default" (core/tenant.py), and the call-time check cannot tell that from the default tenant: that is why the startup
condition exists and why it does not look at the resolved tenant at all.
"""
import logging
import os
from typing import List, Optional

from core import tenant

logger = logging.getLogger(__name__)

# setting -> what it would let EVERY tenant do if it were populated while tenants are in use
GLOBAL_SETTINGS = {
    "BROWSER_ALLOWED_DOMAINS": "it is one allow list of hosts that every tenant's agent could fetch pages from",
    "MCP_SERVERS": "it is one list of MCP servers (and their tokens) that every tenant's agent could call",
    "WEBHOOK_TARGETS": "it is one list of webhook URLs that every tenant's agent could send to",
    "HTTP_PRIVATE_ALLOW": "it is one list of private-network addresses that every tenant's requests could reach",
    "SLACK_WEBHOOK_URL": "it is one Slack channel that every tenant's agent could post to",
    "SMTP_HOST": "it is one mail account that every tenant's agent could send from",
    "HUBSPOT_ACCESS_TOKEN": "it is one HubSpot account that every tenant's agent could reach",
    "GOOGLE_CALENDAR_REFRESH_TOKEN": "it is one Google calendar that every tenant's agent could write to",
}
NOT_FOR_THIS_TENANT = "not available for this tenant yet"


class EgressScopeError(RuntimeError):
    """Tenants are in use and a global outbound setting is populated. The app does not start."""


def populated() -> List[str]:
    """The global outbound settings that are set to something (a blank or whitespace-only value counts as not set)."""
    return [name for name in GLOBAL_SETTINGS if (os.environ.get(name) or "").strip()]


def other_tenants_exist() -> Optional[bool]:
    """True when the tenants table has a row besides the default one, False when it has not, None when it cannot be read (then the
    caller does not guess)."""
    try:
        from core import db
        conn = db.connect(os.environ.get("DATABASE_URL", "postgresql://ragleap:ragleap@localhost:5432/ragleap_core"))
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT EXISTS (SELECT 1 FROM tenants WHERE id <> %s)", (tenant.DEFAULT_TENANT,))
                return bool(cur.fetchone()[0])
        finally:
            conn.close()
    except Exception:
        return None


def check_startup() -> None:
    """Raise EgressScopeError, naming each setting and why, when tenants are in use and a global outbound setting is populated."""
    names = populated()
    if not names:
        return
    in_use = tenant.enabled()
    why_in_use = "MULTI_TENANT_ENABLED is on"
    if not in_use:
        others = other_tenants_exist()
        if others:
            in_use, why_in_use = True, "a tenant other than the default one exists in the database"
        elif others is None:
            logger.warning("Could not read the tenants table at startup: the global outbound settings (%s) are not checked against "
                           "other tenants; the call-time check still refuses a resolved non-default tenant", ", ".join(names))
    if not in_use:
        return
    lines = ["%s is set, and %s: %s." % (n, why_in_use, GLOBAL_SETTINGS[n]) for n in names]
    message = ("Refusing to start: " + " ".join(lines) + " Per-tenant lists do not exist yet. Unset %s (the tool is then off), or run "
               "one deployment per tenant." % ", ".join(names))
    logger.critical(message)
    raise EgressScopeError(message)


def not_default_tenant() -> bool:
    """True when the RESOLVED tenant is not the default one (the flag MULTI_TENANT_ENABLED is deliberately not consulted)."""
    return tenant.current_tenant() != tenant.DEFAULT_TENANT


def log_outside_client_sources() -> None:
    """At startup: which data source TYPES are configured that make their own network calls outside the shared HTTP client (the vendor
    library or database driver dials by itself; core/integrations/outside_client.py). Type names and counts ONLY: never a name,
    endpoint, connection string or any other field. Best effort: it never stops the start. Limit: it counts what the startup connection
    can read (with row-level security on, that is the default tenant's rows), and a type being listed says nothing about where it points."""
    try:
        from core.integrations.outside_client import OUTSIDE_SHARED_CLIENT
        from core import db
        conn = db.connect(os.environ.get("DATABASE_URL", "postgresql://ragleap:ragleap@localhost:5432/ragleap_core"))
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT source_type, count(*) FROM data_sources GROUP BY 1 ORDER BY 1")
                rows = cur.fetchall()
        finally:
            conn.close()
        total = 0
        kinds = 0
        for source_type, n in rows:
            kind = OUTSIDE_SHARED_CLIENT.get(source_type)
            if kind is None:
                continue
            safe = "".join(c for c in str(source_type) if c.isalnum() or c in "_.-")[:40]
            logger.info("data sources of type %s: %d; %s, outside the shared HTTP client", safe, int(n), kind)
            total += int(n)
            kinds += 1
        if total:
            logger.warning("%d data source(s) of %d type(s) make their own network calls outside the shared HTTP client "
                           "(see docs/http-client.md); its address checks do not apply to them", total, kinds)
    except Exception:
        logger.warning("data sources outside the shared HTTP client could not be listed")
