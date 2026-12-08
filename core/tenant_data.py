"""Export and erase one tenant's data (multi-tenant mode). Operator only (the routes in core/api.py).

The list of tables is read from the database: every table in the public schema that has a `tenant_id` column. Nothing here names a table,
so a table added later is covered. Two kinds of table are special and found by what they are, not by name:
  * a table with an "append-only" delete trigger (the signed agent run starts) can never be erased: its rows are KEPT and reported as
    `retained`. They hold ids, a role name, a depth and signatures, no content.
  * columns that are secrets (key, token and login-state hashes), vectors (embeddings, derived data) and the value of a secret setting
    are left out of an export.
Work happens inside `use_tenant(target)` and every statement also says `WHERE tenant_id = %s`, so it is correct with or without
row-level security."""
import hashlib
import json
import logging
import os
import shutil

from psycopg2 import sql

from core import tenant
from core.tenants import TenantError, _clean_id

logger = logging.getLogger(__name__)

MAX_EXPORT_BYTES = 25 * 1024 * 1024
SECRET_COLUMNS = ("key_hash", "token_hash", "state_hash")
VECTOR_TYPES = ("vector", "halfvec", "sparsevec")
SECRET_PLACEHOLDER = "[secret, not exported]"


def _conn():
    from core.employees._db import get_connection
    return get_connection()


def _status(tenant_id):
    conn = _conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT status FROM tenants WHERE id = %s", (tenant_id,))
        row = cur.fetchone()
        conn.rollback()
        return None if row is None else row[0]
    finally:
        conn.close()


def _tables(cur):
    """(tables to export or erase, children before parents; tables that can never be erased)."""
    cur.execute("SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'tenant_id' AND a.attnum > 0 AND NOT a.attisdropped "
                "WHERE n.nspname = 'public' AND c.relkind = 'r' ORDER BY 1")
    names = [r[0] for r in cur.fetchall()]
    cur.execute("SELECT DISTINCT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_proc p ON p.oid = t.tgfoid "
                "WHERE NOT t.tgisinternal AND p.proname LIKE '%%append\\_only' AND (t.tgtype & 8) = 8")
    retained = sorted(r[0] for r in cur.fetchall() if r[0] in names)
    erasable = [n for n in names if n not in retained]
    cur.execute("SELECT cl.relname, pr.relname FROM pg_constraint k JOIN pg_class cl ON cl.oid = k.conrelid JOIN pg_class pr ON pr.oid = k.confrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace WHERE k.contype = 'f' AND n.nspname = 'public'")
    parents = {}                                           # child -> the tables it points at (other than itself)
    for child, parent in cur.fetchall():
        if child != parent and child in erasable and parent in erasable:
            parents.setdefault(child, set()).add(parent)
    ordered, left = [], list(erasable)
    while left:                                            # a table goes first when no table still waiting points at it
        waiting_on = {p for c in left for p in parents.get(c, ())}
        ready = [t for t in left if t not in waiting_on]
        if not ready:
            raise TenantError(500, "The tables could not be put in order.")
        ordered += ready
        left = [t for t in left if t not in ready]
    return ordered, retained


def _count(cur, table, tenant_id):
    cur.execute(sql.SQL("SELECT count(*) FROM {} WHERE tenant_id = %s").format(sql.Identifier(table)), (tenant_id,))
    return int(cur.fetchone()[0])


def export_tenant(tenant_id) -> dict:
    """Every row of the tenant, as JSON, with a sha256 of the data. Secrets and embeddings are left out. 413 when it is too big."""
    tenant_id = _clean_id(tenant_id)
    if _status(tenant_id) is None:
        raise TenantError(404, "There is no such tenant.")
    data, counts, size = {}, {}, 0
    with tenant.use_tenant(tenant_id):
        conn = _conn()
        try:
            cur = conn.cursor()
            tables, retained = _tables(cur)
            for table in sorted(tables + retained):
                cur.execute("SELECT column_name, udt_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s",
                            (table,))
                drop = [c for c, t in cur.fetchall() if c in SECRET_COLUMNS or t in VECTOR_TYPES]
                cur.execute(sql.SQL("SELECT to_jsonb(r) - %s::text[] FROM {} r WHERE r.tenant_id = %s ORDER BY 1::text")
                            .format(sql.Identifier(table)), (drop, tenant_id))
                rows = [r[0] for r in cur.fetchall()]
                if table == "app_settings":
                    for row in rows:
                        if row.get("is_secret"):
                            row["value"] = SECRET_PLACEHOLDER
                size += len(json.dumps(rows, default=str))
                if size > MAX_EXPORT_BYTES:
                    raise TenantError(413, "This tenant is too big to export through the API. Use pg_dump as ragleap_backup (docs/tenant-rls.md).")
                data[table], counts[table] = rows, len(rows)
            conn.rollback()
        finally:
            conn.close()
    digest = hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")).hexdigest()
    return {"tenant": tenant_id, "status": _status(tenant_id), "counts": counts, "total_rows": sum(counts.values()),
            "left_out": "secret hashes, embeddings and the value of secret settings", "sha256": digest, "tables": data}


def _erase_rows(tenant_id):
    conn = _conn()
    try:
        cur = conn.cursor()
        tables, retained = _tables(cur)
        before, deleted = {}, {}
        for table in tables:
            before[table] = _count(cur, table, tenant_id)
        for table in tables:
            cur.execute(sql.SQL("DELETE FROM {} WHERE tenant_id = %s").format(sql.Identifier(table)), (tenant_id,))
            deleted[table] = cur.rowcount
        remaining = {t: n for t in tables for n in [_count(cur, t, tenant_id)] if n}
        if remaining:
            conn.rollback()
            raise TenantError(500, "Rows were left behind, so nothing was deleted.")
        kept = {t: _count(cur, t, tenant_id) for t in retained}
        conn.commit()
        return before, deleted, {t: n for t, n in kept.items() if n}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def erase_tenant(tenant_id, confirm) -> dict:
    """Erase everything of a SUSPENDED tenant: database rows, its office files, its graph; then its row in `tenants`.
    Returns a proof (rows before and deleted per table, what was kept and why, what is left for the operator). It can be run again."""
    tenant_id = _clean_id(tenant_id)
    state = _status(tenant_id)
    if state is None:
        raise TenantError(404, "There is no such tenant.")
    if state != "suspended":
        raise TenantError(409, "Suspend the tenant first. Only a suspended tenant can be erased.")
    if confirm != "erase " + tenant_id:
        raise TenantError(400, 'To erase it, send {"confirm": "erase %s"}.' % tenant_id)
    steps = {}
    with tenant.use_tenant(tenant_id):
        before, deleted, kept = _erase_rows(tenant_id)
        steps["database"] = "done"
        try:
            from core import office_files
            folder = office_files.out_dir()
            if os.path.basename(folder) != tenant_id:
                raise ValueError("not a tenant folder")
            shutil.rmtree(folder)
            steps["office_files"] = "done"
        except Exception as e:
            logger.error("Erasing the office files of a tenant failed (%s)", type(e).__name__)
            steps["office_files"] = "failed"
        try:
            from core.graph import graph_service
            g = graph_service.delete_tenant_graph()
            steps["graph"] = "skipped (no graph)" if g.get("skipped") else ("done" if g.get("success") else "failed")
        except Exception as e:
            logger.error("Erasing the graph of a tenant failed (%s)", type(e).__name__)
            steps["graph"] = "failed"
    try:
        from core import settings, users
        settings.invalidate()
        users._clear_cache()
    except Exception:
        pass
    tenant.forget_status()
    complete = not any(v == "failed" for v in steps.values())
    if complete:
        conn = _conn()
        try:
            cur = conn.cursor()
            cur.execute("SELECT ragleap_tenant_delete(%s)", (tenant_id,))
            steps["tenant_row"] = "done" if cur.fetchone()[0] else "failed"
            conn.commit()
        finally:
            conn.close()
        tenant.forget_status()
        complete = steps["tenant_row"] == "done"
    try:
        from core import audit
        audit.emit("tenant.erased", erased_tenant=tenant_id, rows_deleted=sum(deleted.values()), complete=str(complete))
    except Exception:
        pass
    return {"tenant": tenant_id, "complete": complete, "steps": steps,
            "rows_before": {t: n for t, n in before.items() if n}, "rows_deleted": {t: n for t, n in deleted.items() if n},
            "total_rows_deleted": sum(deleted.values()), "retained": kept,
            "retained_reason": "append-only tables refuse every delete by design; they hold ids, roles and signatures, no content" if kept else "",
            "for_the_operator": ["Remove the host folder grants named %s__* and their staged files." % tenant_id,
                                 "Queued sync jobs for this tenant fail by themselves (they carry only ids).",
                                 "Backups taken before now still contain the data until they expire."] if complete
            else ["A step failed (see steps). Nothing else was touched. Fix the cause and send the same request again."]}
