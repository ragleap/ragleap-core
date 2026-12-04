"""The one place that opens a connection to the application database (multi-tenant stage 2, docs/multi-tenant.md).

When MULTI_TENANT_ENABLED is on, every connection is told which tenant it works for (`app.tenant`, read by the SQL function
ragleap_tenant()), so the database stamps new rows with it and, when row-level security is switched on, shows the connection only its
own rows. When the flag is off nothing is added: a single-tenant install behaves exactly as before.

With MULTI_TENANT_STRICT on, the connection also tells the database to refuse any row that has no tenant (see ragleap_tenant() in
db/schema.sql). The setting is session wide and is committed straight away, so a later rollback cannot undo it. If it cannot be set the connection is
closed and the error is raised: a connection never works for the wrong tenant by accident.

Connections to a customer's own database (core/integrations/sql_connectors.py) are not application connections and do not use this.
tests/test_db_tenant.py fails if any other module opens an application connection itself.
"""
from core import tenant


def connect(dsn, **kwargs):
    import psycopg2
    conn = psycopg2.connect(dsn, **kwargs)
    if tenant.enabled():
        try:
            cur = conn.cursor()
            # Always set, also for the default tenant: a connection that forgot to set it would otherwise fall back to "default" silently.
            cur.execute("SELECT set_config('app.tenant', %s, false), set_config('app.tenant_strict', %s, false)",
                        (tenant.current_tenant(), "on" if tenant.strict() else "off"))
            cur.close()
            conn.commit()
        except Exception:
            conn.close()
            raise
    return conn
