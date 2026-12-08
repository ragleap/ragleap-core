"""Which tenant does an incoming chat message belong to? (multi-tenant mode)

A message arrives before any tenant is known. The tenant is the tenant of the active person whose chat is linked (core/users.py,
link_channel); a chat that is linked to nobody belongs to the default tenant, as before. The tenant is NEVER read from the message.
If the lookup itself fails, the message is ignored (LookupFailed): it is never given to the default tenant by mistake.
With MULTI_TENANT_ENABLED off nothing happens and nothing is looked up."""
import contextlib
import logging

from core import tenant

logger = logging.getLogger(__name__)


class LookupFailed(Exception):
    """The tenant of the sender could not be found out. The caller ignores the message."""


@contextlib.contextmanager
def for_sender(channel: str, sender):
    """Run the body as the tenant of this chat. Raises LookupFailed (before the body) when the tenant cannot be found out."""
    if not tenant.enabled() or tenant.current_tenant() != tenant.DEFAULT_TENANT:       # flag off, or an outer scope already chose
        yield
        return
    try:
        from core import users
        found = users.channel_tenant(channel, sender)
        who = found if found else tenant.DEFAULT_TENANT
        if not tenant.valid_id(who):
            raise ValueError("bad tenant")
        from core import tenant_guard
        tenant_guard.check(who)
        if not tenant.is_active(who):
            raise ValueError("tenant not active")
    except Exception as e:
        logger.warning("could not find the tenant of a %s sender (%s); the message is ignored", channel, type(e).__name__)
        raise LookupFailed() from None
    with tenant.use_tenant(who):
        yield
