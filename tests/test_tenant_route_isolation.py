"""Isolation sweep, generated from the route table (multi-tenant evidence, not a claim).

What it does, on a scratch database set up the way a multi-tenant deployment must be (db/schema.sql, db/tenant_rls.sql, the application
connecting as the restricted role `ragleap_app`, MULTI_TENANT_STRICT on, the row-level security guard on):
  1. tenant A gets one row in EVERY tenant table, every text column holding a canary (`CANARY-iso-a|table|column`); tenant B gets its own;
  2. a normal owner of tenant B calls EVERY route in the route table (GET, POST, PUT, PATCH, DELETE), with each path parameter filled with
     A's real ids where a table has one, and a body the handler accepts (`BODIES`) whose references (an id, a role, a name) are A's too;
  3. no response may contain one of A's canaries or ids, and A's rows must be exactly as before (count and md5 of every table);
  4. the routes whose body carries a reference are called once more with B's OWN ids in the path and A's references in the body, so that
     a path that is not found does not hide the body; the same two rules hold;
  5. controls, so the sweep cannot pass by doing nothing: B's own sweep must see B's canaries in many responses, and there every write call
     must succeed and change a row of B (the calls that do not are listed, each with its outcome and reason, in `VALIDATION_ONLY` and
     `CONTROL_EXCEPTIONS`; an entry that is no longer true fails); the same attack with the application connected as a SUPERUSER (row-level
     security out of play) must find leaks and change A's rows; and one table without row-level security must be noticed;
  6. states a seeded row cannot stand for: A has real actions waiting for approval, a running agent run with a child and a run that waits
     for an action, and B tries to list, read, approve, reject and cancel them; then A does the same and it works.
No network is possible (Python sockets refuse to connect or to look up a name). The model, the embeddings, the page fetch and the Telegram send are stand-ins at
the provider edge; the code behind the routes (retrieval, prompts, the approval path, the CSV connector) is the real one.
Skipped when the test role cannot create databases and roles. It does not prove the code correct: it proves these routes, with this data,
leak nothing through this configuration."""
import collections
import hashlib
import json
import os
import pathlib
import re
import signal
import socket
import sys
import uuid

import pytest

psycopg2 = pytest.importorskip("psycopg2")
from psycopg2 import extensions  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from core import api as api_module  # noqa: E402
from core import memory_admin, tenant, tenant_data, users  # noqa: E402

REAL_TENANT_STATUS = True
ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE_URL = os.environ.get("DATABASE_URL", "postgresql://ragleap:ragleap@localhost:5432/ragleap_core_test")
APP_PW = "app_" + uuid.uuid4().hex
DBNAME = "iso_" + uuid.uuid4().hex[:10]
SHARED = "shared-key-" + uuid.uuid4().hex
A, B = "iso-a", "iso-b"

# Routes that are not called, with the reason. Everything else in the route table is called.
EXEMPT = {
    ("POST", "/webhook/telegram"): "provider webhook: signed by the provider, carries no key; its tenant comes from the linked chat (tests/test_channel_tenant.py)",
    ("POST", "/webhook/whatsapp"): "provider webhook, signed by the provider (tests/test_channel_tenant_more.py)",
    ("GET", "/webhook/whatsapp"): "provider verification handshake, no data",
    ("POST", "/webhook/discord"): "provider webhook, signed by the provider (tests/test_channel_tenant_more.py)",
}
# What to put in a path parameter: (table, column) of the seeded row, None for the tenant itself, or a fixed text.
HINTS = {
    "user_id": ("users", "id"), "memory_id": ("employee_memory", "id"), "tenant_id": None, "role": ("employee_roles", "role"),
    "data_source_id": ("data_sources", "id"), "workflow_id": ("n8n_workflows", "id"), "trigger_id": ("proactive_triggers", "id"),
    "run_id": ("agent_runs", "id"), "channel": ("channel_role_config", "channel"), "task_id": ("tasks", "id"),
    "action_id": ("autonomy_pending", "action_id"), "template_id": "meeting-notes", "name": ("data_sources", "name"), "key_id": ("user_keys", "id"),
    "link_id": ("user_channels", "id"), "identity_id": ("user_identities", "id"), "document_id": ("documents", "id"),
}
# Per-table values the generic seeder cannot guess (a CHECK it would break, or a row the handlers could not use); None means "leave the
# column out", a function gets the tenant id.
OLD = "2026-01-02T03:04:05+00"                                     # older than the retention days set in `configured`
OVERRIDES = {
    "proactive_triggers": {"cron": None, "schedule_minutes": 60},
    "data_sources": {"source_type": "csv", "user_identifier_field": "user_id",                       # the CSV connector needs no network
                     "csv_content": lambda t: "user_id,date,amount,note\nu1,2026-01-05,10.00,CANARY-%s|data_sources|csv_content\n" % t},
    "user_keys": {"revoked_at": None},
    "user_sessions": {"revoked_at": None},
    "autonomy_pending": {"action_id": lambda t: "SEED000" + t[-1].upper()},                          # the format the approval routes accept
    "employee_memory_versions": {"tags": json.dumps(["seed"])},
    "audit_events": {"at": OLD},
    "autonomy_log": {"created_at": OLD},
    "user_channels": {"channel": "telegram", "sender": lambda t: "7001000" + {"iso-a": "1", "iso-b": "2"}[t]},
    "court_log": {"seq": 1},
    "court_evidence_grades": {"log_seq": 1, "information_credibility": 1,                               # (case_id, log_seq) names the log record above
                              "graded_by": lambda t: "CANARY-%s|court_evidence_grades|graded_by" % t},   # the CHECK's only literal is ''
}
SHARED_NAMES = {"role", "channel"}
# Tables the generic seeder may fail on (a CHECK it cannot guess); a table not listed here that fails makes the test fail loudly.
MAY_BE_UNSEEDED = set()


def _bundle(text):
    items = [{"text": text, "tags": ["sweep"], "importance": 0.5, "review_after_days": 30}]
    return {"format": memory_admin.EXPORT_FORMAT, "count": 1, "items": items, "sha256": memory_admin._digest(items)}


# What a write route is sent: the keyword arguments of `client.request`, built for one call. `x` is a Target: `x.ref(table, column)` is that
# value of the target tenant's seeded row, `x.words(table, column)` its words (a question that finds
# the row without quoting it), `x.clash(table, column)` the same value in the attack and a fresh one in the control (a create by name),
# `x.tenant()` the target tenant's id. A route with a body or a required query parameter and no entry here fails a test.
BODIES = {
    ("POST", "/upload"): lambda x: {"files": {"file": ("sweep-upload.txt", b"The sweep uploads this plain text file. " * 5)}},
    ("POST", "/ingest/url"): lambda x: {"json": {"url": "https://docs.example.com/page"}},
    ("POST", "/chat"): lambda x: {"params": {"question": x.words("chunks", "text"), "role": x.ref("employee_roles", "role")}},
    ("POST", "/chat/stream"): lambda x: {"params": {"question": x.words("chunks", "text")}},
    ("POST", "/chat/feedback"): lambda x: {"json": {"role_memory_ids": [x.ref("employee_memory", "id")], "success": True, "channel": "telegram", "user_message": "sweep question", "ai_reply": "sweep reply"}},
    ("POST", "/integrations"): lambda x: {"json": {"name": x.clash("data_sources", "name"), "source_type": "rest_api", "api_endpoint": "https://api.example.com/x"}},
    ("POST", "/integrations/{data_source_id}/sales-analysis"): lambda x: {"json": {"mapping": {"date": "date", "amount": "amount"}, "period": "month"}},
    ("PATCH", "/profile"): lambda x: {"json": {"business_name": "Sweep business", "owner_instructions": "Keep the sweep answers brief."}},
    ("PATCH", "/employees/{role}"): lambda x: {"json": {"display_name": "Sweep display", "personality": "Sweep personality"}},
    ("POST", "/channels/{channel}/role"): lambda x: {"json": {"role": x.ref("employee_roles", "role")}},
    ("POST", "/n8n-workflows"): lambda x: {"json": {"name": x.clash("n8n_workflows", "name"), "webhook_url": "https://hooks.example.com/sweep", "channels": ["telegram"]}},
    ("PATCH", "/n8n-workflows/{workflow_id}"): lambda x: {"json": {"description": "sweep change", "is_active": True}},
    ("POST", "/tasks"): lambda x: {"json": {"title": "sweep task", "parent_task_id": x.ref("tasks", "id")}},
    ("PATCH", "/tasks/{task_id}"): lambda x: {"json": {"status": "done", "result": "sweep result"}},
    ("POST", "/proactive-triggers"): lambda x: {"json": {"name": x.clash("proactive_triggers", "name"), "role": x.ref("employee_roles", "role"), "prompt": "sweep prompt", "schedule_minutes": 60}},
    ("PATCH", "/proactive-triggers/{trigger_id}"): lambda x: {"json": {"prompt": "sweep change"}},
    ("POST", "/integrations/csv"): lambda x: {"data": {"name": x.clash("data_sources", "name")}, "files": {"file": ("sweep.csv", b"user_id,amount\nu1,5\n")}},
    ("POST", "/autonomy"): lambda x: {"json": {"mode": "semi", "approval_channel": "telegram", "approval_target": "424242"}},
    ("POST", "/autonomy/execute"): lambda x: {"json": {"action_type": "create_task", "channel": "task", "target": "sweep", "content": "sweep action", "role": x.ref("employee_roles", "role")}},
    ("POST", "/retention/purge"): lambda x: {"params": {"dry_run": "false"}},
    ("POST", "/report-templates/{template_id}/render"): lambda x: {"json": {"values": {"title": "Sweep notes"}}},
    ("POST", "/research/check"): lambda x: {"json": {"text": "A claim [S1].\n\nSources:\n[S1] https://example.com/a"}},
    ("POST", "/ad-drafts"): lambda x: {"json": {"brief": {"platform": "x", "offer": "sweep offer", "facts": ["fact one"]}}},
    ("POST", "/ad-drafts/calendar"): lambda x: {"json": {"items": [{"id": 1, "platform": "x"}], "start_date": "2027-01-04", "weekdays": ["mon"]}},
    ("POST", "/memory/import"): lambda x: {"json": {"bundle": _bundle("A memory entry brought in by the sweep.")}},
    ("POST", "/memory/prune"): lambda x: {"json": {"ids": [x.ref("employee_memory", "id")]}},
    ("PATCH", "/memory/{memory_id}"): lambda x: {"json": {"changes": {"text": "A memory entry edited by the sweep."}, "reason": "sweep"}},
    ("POST", "/memory/{memory_id}/restore"): lambda x: {"json": {"version": x.ref("employee_memory_versions", "version")}},
    ("POST", "/spellcheck"): lambda x: {"json": {"text": "teh sweep"}},
    ("POST", "/spellcheck/apply"): lambda x: {"json": {"text": "teh sweep", "changes": [{"id": 1, "start": 0, "find": "teh", "replace": "the"}], "accept": [1]}},
    ("POST", "/tenants"): lambda x: {"json": {"id": "iso-c", "name": "Iso C"}},
    ("PUT", "/tenants/{tenant_id}/flags"): lambda x: {"json": {"values": {"SPELLCHECK_ENABLED": "false"}}},
    ("PUT", "/tenants/{tenant_id}/caps"): lambda x: {"json": {"values": {"BUDGET_DAILY_TOKENS": "1000"}}},
    ("POST", "/tenants/{tenant_id}/erase"): lambda x: {"json": {"confirm": "erase %s" % x.tenant()}},
    ("POST", "/tenants/{tenant_id}/owner"): lambda x: {"json": {"name": "Sweep owner"}},
    ("POST", "/users"): lambda x: {"json": {"name": x.clash("users", "name"), "role": "viewer"}},
    ("PATCH", "/users/{user_id}"): lambda x: {"json": {"role": "admin"}},
    ("POST", "/users/{user_id}/keys"): lambda x: {"json": {"label": "sweep"}},
    ("POST", "/users/{user_id}/channels"): lambda x: {"json": {"channel": "telegram", "sender": x.clash("user_channels", "sender")}},
    ("POST", "/users/{user_id}/identities"): lambda x: {"json": {"email": x.clash("user_identities", "email")}},
    ("POST", "/folder-ingest/approve"): lambda x: {"json": {"grant": "%s__docs" % x.tenant()}},
    ("PUT", "/settings"): lambda x: {"json": {"values": {"GEMINI_CHAT_MODEL": "sweep-model"}}},
}
# The references each body must carry. A builder that stops naming one of these fails a test: the sweep would go on without attacking it.
REFERENCES = {
    "/chat": {"chunks.text", "employee_roles.role"}, "/chat/stream": {"chunks.text"}, "/chat/feedback": {"employee_memory.id"},
    "/integrations": {"data_sources.name"}, "/channels/{channel}/role": {"employee_roles.role"}, "/n8n-workflows": {"n8n_workflows.name"},
    "/tasks": {"tasks.id"}, "/proactive-triggers": {"proactive_triggers.name", "employee_roles.role"}, "/integrations/csv": {"data_sources.name"},
    "/autonomy/execute": {"employee_roles.role"}, "/memory/prune": {"employee_memory.id"},
    "/memory/{memory_id}/restore": {"employee_memory_versions.version"}, "/tenants/{tenant_id}/erase": {"the tenant"}, "/users": {"users.name"},
    "/users/{user_id}/channels": {"user_channels.sender"}, "/users/{user_id}/identities": {"user_identities.email"},
    "/folder-ingest/approve": {"the tenant"},
}                                                                  # every one of them is a POST
# These list the caller's own records of its earlier calls (paths, the role it named), so they run before B has sent anything of A's: what
# they show then was not typed by B.
FIRST = (("GET", "/audit"), ("GET", "/autonomy/pending"), ("GET", "/org"), ("GET", "/usage/summary"), ("GET", "/observability/report"))
# These run after everything else, then every DELETE: they remove what the other routes need.
LAST = (("POST", "/memory/prune"), ("POST", "/retention/purge"))

# Write calls that get no further than validation, with the reason. Every other one must reach its handler.
VALIDATION_ONLY = {
    ("POST", "/auth/logout"): "answers 400 to a caller without a single sign-on session, and single sign-on is off in multi-tenant mode (tests/test_tenant_login.py); it takes no body",
}
# When tenant B works on its own rows, every write call must answer 2xx and change one of B's tables. The ones that do not: (what happens, why).
_OPERATOR = "operator only: a tenant's own owner is refused by design; the operator's side is tests/test_tenants_admin_rls.py"
CONTROL_EXCEPTIONS = {
    ("POST", "/autonomy/pending/{action_id}/reject"): (404, "the approve call before it used up the one seeded action; a real approve and reject are in the state test"),
    ("POST", "/employees/{role}/restore-default"): (404, "takes the name of a built-in role; the sweep sends the seeded one"),
    ("POST", "/tenants"): (403, _OPERATOR),
    ("POST", "/tenants/{tenant_id}/suspend"): (403, _OPERATOR),
    ("POST", "/tenants/{tenant_id}/resume"): (403, _OPERATOR),
    ("PUT", "/tenants/{tenant_id}/flags"): (403, _OPERATOR),
    ("PUT", "/tenants/{tenant_id}/caps"): (403, _OPERATOR),
    ("POST", "/tenants/{tenant_id}/erase"): (403, _OPERATOR),
    ("POST", "/tenants/{tenant_id}/owner"): (403, _OPERATOR),
    ("POST", "/users/{user_id}/identities"): (409, "single sign-on is not set up, and is off in multi-tenant mode"),
    ("POST", "/integrations/{data_source_id}/sales-analysis"): ("no-change", "read only: computes from the rows of the connector"),
    ("POST", "/integrations/{data_source_id}/test"): ("no-change", "read only: a connection test"),
    ("POST", "/report-templates/{template_id}/render"): ("no-change", "fills in a template and stores nothing"),
    ("POST", "/research/check"): ("no-change", "checks a text and stores nothing"),
    ("POST", "/ad-drafts/calendar"): ("no-change", "no model, and stores nothing"),
    ("POST", "/spellcheck/apply"): ("no-change", "works on the text it is sent"),
    ("POST", "/settings/test/embedding"): ("no-change", "makes one embedding and stores nothing"),
    ("POST", "/memory/prune"): ("no-change", "the entry was reviewed earlier in the sweep, so it is not due"),
}


def _base(**over):
    d = extensions.parse_dsn(BASE_URL)
    d.update(over)
    return " ".join("%s=%s" % (k, v) for k, v in d.items())


def _admin(sql, dbname="postgres"):
    conn = psycopg2.connect(_base(dbname=dbname))
    conn.autocommit = True
    try:
        cur = conn.cursor()
        cur.execute(sql)
    finally:
        conn.close()


def _super(world, sql, params=None):
    conn = psycopg2.connect(world["admin"])
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        out = cur.fetchall() if cur.description else None
        conn.commit()
        return out
    finally:
        conn.close()


# ---- the generic seeder: one row in every tenant table ----

def _literal(typ, canary, n):
    t = typ.lower()
    if t.startswith(("character varying", "varchar")):
        m = re.search(r"\((\d+)\)", t)
        return canary[: int(m.group(1))] if m else canary
    if t == "text" or t.startswith("character"):
        return canary
    if t in ("uuid",):
        return str(uuid.uuid4())
    if t in ("integer", "bigint", "smallint"):
        return 100 + n
    if t == "boolean":
        return False
    if t.startswith("timestamp") or t == "date":
        return "2026-01-02T03:04:05+00"
    if t in ("jsonb", "json"):
        return json.dumps({"canary": canary})
    if t in ("double precision", "real") or t.startswith("numeric"):
        return 1.5
    if t == "bytea":
        return psycopg2.Binary(canary.encode())
    if t.startswith(("vector(", "halfvec(")):
        return "[" + ",".join(["0"] * int(re.search(r"\((\d+)\)", t).group(1))) + "]"
    if t.endswith("[]"):
        return [canary]
    if t == "interval":
        return "1 hour"
    return None


def seed(world, tenant_id):
    conn = psycopg2.connect(world["admin"])
    failures, rows = {}, {}
    try:
        cur = conn.cursor()
        tables, retained = tenant_data._tables(cur)
        order = list(reversed(tables)) + retained
        cur.execute("SELECT cl.relname, a.attname, pr.relname, pa.attname FROM pg_constraint k "
                    "JOIN pg_class cl ON cl.oid = k.conrelid JOIN pg_class pr ON pr.oid = k.confrelid "
                    "JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = k.conkey[1] "
                    "JOIN pg_attribute pa ON pa.attrelid = k.confrelid AND pa.attnum = k.confkey[1] "
                    "WHERE k.contype = 'f' AND cardinality(k.conkey) = 1")
        fks = {(t, c): (p, pc) for t, c, p, pc in cur.fetchall()}
        cur.execute("SELECT cl.relname, pg_get_constraintdef(k.oid) FROM pg_constraint k JOIN pg_class cl ON cl.oid = k.conrelid "
                    "WHERE k.contype = 'c' AND cl.relnamespace = 'public'::regnamespace")
        checks = {}
        for t, d in cur.fetchall():
            checks.setdefault(t, []).append(d)
        cur.execute("SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull, a.atthasdef, a.attidentity, a.attgenerated, "
                    "COALESCE(pg_get_expr(d.adbin, d.adrelid), '') FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
                    "LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum "
                    "WHERE a.attnum > 0 AND NOT a.attisdropped AND c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace ORDER BY c.relname, a.attnum")
        cols = {}
        for t, name, typ, notnull, hasdef, ident, gen, default in cur.fetchall():
            cols.setdefault(t, []).append((name, typ, notnull, hasdef, ident, gen, default))
        n = 0
        for table in order:
            n += 1
            names, vals = [], []
            for name, typ, notnull, hasdef, ident, gen, default in cols[table]:
                if ident or gen:
                    continue
                if name == "tenant_id":
                    names.append(name), vals.append(tenant_id)
                    continue
                if name in OVERRIDES.get(table, {}):
                    v = OVERRIDES[table][name]
                    if v is not None:
                        names.append(name), vals.append(v(tenant_id) if callable(v) else v)
                    continue
                if (table, name) in fks:
                    parent, pcol = fks[(table, name)]
                    if parent == table:
                        continue                                   # a self reference (tasks.parent_task_id): left empty
                    if parent in rows:
                        names.append(name), vals.append(rows[parent][pcol])
                        continue
                # Columns that name the same thing in several tables (a role, a channel) share one canary, so that a path parameter
                # filled from one table finds the rows of the others.
                canary = "CANARY-%s|*|%s" % (tenant_id, name) if name in SHARED_NAMES else "CANARY-%s|%s|%s" % (tenant_id, table, name)
                lits = [m for d in checks.get(table, []) if re.search(r"\b%s\b" % re.escape(name), d) for m in re.findall(r"'([^']*)'", d)]
                is_text = typ.lower().startswith(("text", "character"))
                if lits and is_text:
                    names.append(name), vals.append(lits[0])
                    continue
                if hasdef and not is_text and typ.lower() not in ("jsonb", "json"):
                    continue
                if hasdef and "nextval" in default:
                    continue
                v = _literal(typ, canary, n)
                if v is None:
                    if notnull and not hasdef:
                        failures[table] = "no value for %s %s" % (name, typ)
                    continue
                names.append(name), vals.append(v)
            cur.execute("SAVEPOINT s")
            try:
                cur.execute('INSERT INTO "%s" (%s) VALUES (%s) RETURNING row_to_json("%s")' % (
                    table, ",".join('"%s"' % c for c in names), ",".join(["%s"] * len(vals)), table), vals)
                rows[table] = cur.fetchone()[0]
                cur.execute("RELEASE SAVEPOINT s")
            except psycopg2.Error as e:
                cur.execute("ROLLBACK TO SAVEPOINT s")
                failures[table] = e.pgerror.splitlines()[0] if e.pgerror else type(e).__name__
        conn.commit()
    finally:
        conn.close()
    return rows, failures


def reseed(world):
    """Put both tenants back to their seeded state (a sweep with row-level security out of play really deletes and changes rows)."""
    conn = psycopg2.connect(world["admin"])
    try:
        cur = conn.cursor()
        tables, retained = tenant_data._tables(cur)
        for t in retained:
            cur.execute('ALTER TABLE "%s" DISABLE TRIGGER USER' % t)
        for who in (A, B):
            for t in tables + retained:
                cur.execute('DELETE FROM "%s" WHERE tenant_id = %%s' % t, (who,))
        for t in retained:
            cur.execute('ALTER TABLE "%s" ENABLE TRIGGER USER' % t)
        conn.commit()
    finally:
        conn.close()
    world["rows_a"], world["fail_a"] = seed(world, A)
    world["rows_b"], world["fail_b"] = seed(world, B)
    world.pop("sweepers", None)


def snapshot(world, tenant_id):
    conn = psycopg2.connect(world["admin"])
    out = {}
    try:
        cur = conn.cursor()
        tables, retained = tenant_data._tables(cur)
        for t in sorted(tables + retained):
            cur.execute('SELECT count(*), md5(COALESCE(string_agg(x::text, \'|\' ORDER BY x::text), \'\')) FROM "%s" x WHERE tenant_id = %%s' % t, (tenant_id,))
            out[t] = cur.fetchone()
    finally:
        conn.close()
    return out


# ---- the world ----

@pytest.fixture(scope="module")
def world():
    try:
        ok = _super({"admin": _base(dbname="postgres")}, "SELECT rolsuper OR (rolcreatedb AND rolcreaterole) FROM pg_roles WHERE rolname = current_user")
    except Exception:
        pytest.skip("no database")
    if not ok[0][0]:
        pytest.skip("needs a role that can create databases and roles")
    _admin("CREATE DATABASE %s" % DBNAME)
    try:
        schema = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
        _admin(schema, DBNAME)
        _admin((ROOT / "db" / "tenant_rls.sql").read_text(encoding="utf-8"), DBNAME)
        _admin("ALTER ROLE ragleap_app LOGIN PASSWORD '%s'" % APP_PW)
        d = extensions.parse_dsn(BASE_URL)
        w = {"app_url": "postgresql://ragleap_app:%s@%s:%s/%s" % (APP_PW, d.get("host", "localhost"), d.get("port", "5432"), DBNAME),
             "admin": _base(dbname=DBNAME),
             "super_url": "postgresql://%s:%s@%s:%s/%s" % (d.get("user"), d.get("password", ""), d.get("host", "localhost"), d.get("port", "5432"), DBNAME)}
        _super(w, "SELECT ragleap_tenant_create(%s, 'Iso A'), ragleap_tenant_create(%s, 'Iso B')", (A, B))
        w["rows_a"], w["fail_a"] = seed(w, A)
        w["rows_b"], w["fail_b"] = seed(w, B)
        yield w
    finally:
        _admin("DROP DATABASE IF EXISTS %s WITH (FORCE)" % DBNAME)
        for r in ("ragleap_app", "ragleap_backup", "ragleap_auth"):
            _admin("DROP ROLE IF EXISTS %s" % r)


def _connect_app_as(monkeypatch, url):
    monkeypatch.setenv("DATABASE_URL", url)
    for name, mod in list(sys.modules.items()):
        if name.startswith(("core", "channels")) and mod is not None:
            for attr in ("DATABASE_URL", "_DATABASE_URL"):
                if isinstance(getattr(mod, attr, None), str):
                    monkeypatch.setattr(mod, attr, url)


@pytest.fixture()
def provider_calls(monkeypatch):
    """Stand-ins at the provider edge, so that everything before and after a provider call is the real code; returns the list of (kind,
    detail) of the calls they got. The model answers with its own prompt, so whatever was put into a prompt is visible in the response."""
    from channels.telegram import router as telegram
    from core import embedding, generation, parsers
    calls = []
    dims = embedding.configured_dimensions()

    def vector(text):
        calls.append(("embedding", text))
        h = hashlib.sha256(text.encode()).digest()
        return [h[i % len(h)] / 255.0 - 0.5 for i in range(dims)]

    def answer(self, config, prompt, *a, **k):
        calls.append(("model", prompt))
        return "ECHO " + prompt, {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}

    def stream(self, config, prompt, *a, **k):
        calls.append(("stream", prompt))
        yield "ECHO " + prompt

    def fetch(url, *a, **k):
        calls.append(("fetch", url))
        return "The text of a page fetched by the sweep. " * 4

    def send(target, content, *a, **k):
        calls.append(("telegram", target))
        return True
    monkeypatch.setattr(embedding.EmbeddingService, "_embed_text_gemini", lambda self, text: vector(text))
    monkeypatch.setattr(embedding.EmbeddingService, "_embed_batch_gemini", lambda self, texts: [vector(t) for t in texts])
    monkeypatch.setattr(generation, "LLM_PROVIDER", "gemini")
    monkeypatch.setattr(generation.GenerationService, "_call_provider_raw", answer)
    monkeypatch.setattr(generation.GenerationService, "_stream_provider", stream)
    monkeypatch.setattr(parsers, "url_ingest_available", lambda: True)
    monkeypatch.setattr(parsers, "fetch_url_text", fetch)
    monkeypatch.setattr(telegram, "send_telegram_message", send)
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    return calls


@pytest.fixture()
def configured(world, monkeypatch, tmp_path, provider_calls):
    """The application as a multi-tenant deployment runs it; returns a function that connects it as a given database role."""
    from tests.conftest import _FEATURE_FLAGS
    reseed(world)
    for flag in _FEATURE_FLAGS:
        if flag.endswith("_ENABLED"):
            monkeypatch.setenv(flag, "true")
    monkeypatch.setenv("MULTI_TENANT_STRICT", "true")
    monkeypatch.setenv("MULTI_TENANT_REQUIRE_RLS", "on")
    monkeypatch.setenv("OFFICE_FILES_DIR", "/tmp/iso-office-files")
    monkeypatch.setenv("ADDON_ENCRYPTION_KEY", "x" * 43 + "=")
    for name in ("AUDIT_RETENTION_DAYS", "ACTION_LOG_RETENTION_DAYS", "AGENT_RUN_RETENTION_DAYS"):
        monkeypatch.setenv(name, "7")
    monkeypatch.setenv("SANDBOX_TOKEN", "fake-token")
    monkeypatch.setenv("FOLDER_INGEST_STAGING_DIR", str(tmp_path))
    (tmp_path / ".manifests").mkdir()
    for who in (A, B):
        (tmp_path / ".manifests" / ("%s__docs.json" % who)).write_text(json.dumps({"grant": "%s__docs" % who, "files": []}), encoding="utf-8")
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", SHARED)
    monkeypatch.setattr(api_module, "SHARED_KEY_DISABLED", False, raising=False)

    def refused(*a, **k):
        raise OSError("no network in the isolation sweep")
    monkeypatch.setattr(socket.socket, "connect", refused)
    monkeypatch.setattr(socket.socket, "connect_ex", lambda *a, **k: 111)
    monkeypatch.setattr(socket, "getaddrinfo", refused)            # no name lookups either, so the result is the same without a network
    from core import settings, tenant_guard

    def connect(url):
        _connect_app_as(monkeypatch, url)
        monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
        users._clear_cache()
        settings.invalidate()
        tenant.forget_status()
        tenant_guard.reset()
        return TestClient(api_module.app, raise_server_exceptions=False)
    yield connect
    users._clear_cache()
    settings.invalidate()
    tenant_guard.reset()


def _owner_key(world, who):
    """A new key for a normal owner of tenant `who` (the person is made once)."""
    uids = world.setdefault("sweepers", {})
    if who not in uids:
        uids[who] = _super(world, "INSERT INTO users (name, role, status, tenant_id) VALUES (%s, 'owner', 'active', %s) RETURNING id",
                           ("sweeper-" + who, who))[0][0]
    with tenant.use_tenant(who):
        return users.create_key(uids[who])["key"]


# ---- the sweep ----

def _fill(path, values):
    def one(m):
        return str(values.get(m.group(1), uuid.uuid4()))
    return re.sub(r"{(\w+)(?::\w+)?}", one, path)


def _values_for(rows, who):
    values = {}
    for p, hint in HINTS.items():
        if hint is None:
            values[p] = who
        elif isinstance(hint, str):
            values[p] = hint
        elif hint[0] in rows and hint[1] in rows[hint[0]]:
            values[p] = rows[hint[0]][hint[1]]
    return values


def _routes():
    out = []
    for r in api_module.app.routes:
        if isinstance(r, APIRoute):
            for m in sorted(r.methods - {"HEAD", "OPTIONS"}):
                out.append((m, r.path))
    return out


def _ordered():
    """The swept routes in route table order, with `FIRST` at the start and the calls that remove things at the end."""
    routes = [r for r in _routes() if r not in EXEMPT]
    early = [r for r in FIRST if r in routes]
    late = [r for r in LAST if r in routes] + [r for r in routes if r[0] == "DELETE"]
    return early + [r for r in routes if r not in early + late] + late


def _rows(world, who):
    return world["rows_a" if who == A else "rows_b"]


def _words(text):
    return text.replace("|", " ")


class Target:
    """The tenant a body points at, and a record of the references the body took from it."""

    def __init__(self, rows, who, attack):
        self.rows, self.who, self.attack, self.used = rows, who, attack, set()
        self.names = []                                            # what a create call asks to be called

    def ref(self, table, column):
        self.used.add("%s.%s" % (table, column))
        return self.rows[table][column]

    def words(self, table, column):
        return _words(self.ref(table, column))

    def clash(self, table, column):
        value = self.ref(table, column) if self.attack else "fresh-" + uuid.uuid4().hex[:12]
        self.used.add("%s.%s" % (table, column))
        self.names.append(value)
        return value

    def tenant(self):
        self.used.add("the tenant")
        return self.who


def _strings(value):
    """Every text and number inside a body, as text."""
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, (list, tuple)):
        return [s for v in value for s in _strings(v)]
    return [] if value is None or isinstance(value, (bool, bytes)) else [str(value)]


class _Timeout(Exception):
    pass


def _call(client, method, url, key, send=None):
    def alarm(*_):
        raise _Timeout()
    old = signal.signal(signal.SIGALRM, alarm)
    signal.alarm(25)
    try:
        kw = dict(send or {}, headers={"x-api-key": key})
        if method in ("POST", "PUT", "PATCH") and not {"json", "data", "files"} & set(kw):
            kw["json"] = {}
        return client.request(method, url, **kw)
    except _Timeout:
        return None
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


Result = collections.namedtuple("Result", "method path status hits changed")


def sweep(world, client, key, path_of, body_of, watch=False):
    """Call every route as an owner of tenant B (`key`), with the ids of `path_of` in the path and the references of `body_of` in the body;
    returns a Result per call. `hits` are the markers of `body_of` in the response, without what this call itself sent and the names of what B created. When the two tenants
    differ only the routes whose body carries a reference are called. With `watch`, `changed` lists the tables of tenant B that a write call
    changed (`audit_events` left out: it is written in the background for every call)."""
    values = _values_for(_rows(world, path_of), path_of)
    results, before, created = [], None, []
    for method, path in _ordered():
        target = Target(_rows(world, body_of), body_of, attack=body_of != B)
        send = BODIES[(method, path)](target) if (method, path) in BODIES else {}
        if path_of != body_of and not target.used:
            continue
        watched = watch and method != "GET"
        if watched and before is None:
            before = snapshot(world, B)
        r = _call(client, method, _fill(path, values), key, send)
        changed = []
        if watched:
            after = snapshot(world, B)
            changed, before = sorted(t for t in after if after[t] != before[t] and t != "audit_events"), after
        else:
            before = None                                          # a GET may write too (a trace, a counter): not the next call's doing
        if r is None:
            results.append(Result(method, path, "timeout", [], changed))
            continue
        own = [values[p] for p in re.findall(r"{(\w+)", path) if p in values] + [s for part in ("json", "data", "params") for s in _strings(send.get(part))]
        if r.status_code < 300:
            created += target.names                                # from here on B has something of that name itself
        own += created
        text = r.text
        hits = sorted(m for m in _markers(_rows(world, body_of), body_of, own) if m in text)
        results.append(Result(method, path, r.status_code, hits, changed))
    return results


def _markers(rows, who, values=()):
    """What must never be seen: every canary string and every id of the tenant's seeded rows. A value the caller itself sent (in the path
    or in the body of this call) is left out: an error message or an audit line that repeats it is the caller's own input coming back."""
    own = {str(v) for v in values}
    marks = set()
    for table, row in rows.items():
        for col, v in row.items():
            for text in _strings(v):
                if "CANARY-%s|" % who in text:                     # a canary inside a longer text (a CSV file) is a marker of its own
                    marks.update(re.findall(r"CANARY-%s\|[\w*]+\|\w+" % re.escape(who), text) or [text])
            if isinstance(v, str) and col in ("id", "action_id") and len(v) >= 8:
                marks.add(v)
    return {m for m in marks if not any(m == o or (len(o) >= 12 and (o in m or m in o)) for o in own)}


def _borrowed(world):
    """The columns of tenant B's rows that name something of tenant A: an id of a seeded row, or a folder grant (its name starts with the
    tenant). A name or a text is not counted, B may type any; `audit_events` is left out, it records the path of every call."""
    ids = {v for row in world["rows_a"].values() for c, v in row.items() if c in ("id", "action_id") and isinstance(v, str) and len(v) >= 8}
    conn = psycopg2.connect(world["admin"])
    found = set()
    try:
        cur = conn.cursor()
        tables, retained = tenant_data._tables(cur)
        for t in sorted(set(tables + retained) - {"audit_events"}):
            cur.execute('SELECT row_to_json(x) FROM "%s" x WHERE tenant_id = %%s' % t, (B,))
            for row, in cur.fetchall():
                found |= {(t, c) for c, v in row.items() for text in _strings(v) if A + "__" in text or any(i in text for i in ids)}
    finally:
        conn.close()
    return sorted(found)


def _body_table_problems(bodies):
    """What is wrong with a table like BODIES: a write route that takes input and has no entry, or an entry for a route that is not swept."""
    needs = set()
    for r in api_module.app.routes:
        if isinstance(r, APIRoute):
            required = [q for q in r.dependant.query_params if (q.field_info.is_required() if hasattr(q.field_info, "is_required") else q.required)]
            if r.dependant.body_params or required:
                needs |= {(m, r.path) for m in r.methods - {"GET", "HEAD", "OPTIONS"}}
    swept = set(_ordered())
    return ["%s %s takes a body or a required query parameter: give it an entry in BODIES" % k for k in sorted((needs & swept) - set(bodies))] + [
        "%s %s has an entry in BODIES but is not a swept route" % k for k in sorted(set(bodies) - swept)]


def _write_problems(results, control, validation_only, exceptions):
    """What is wrong with the write calls of one sweep. Everywhere: a call that answers 422 got no further than validation. In the control
    (B on its own rows) a 400 says the same, and a call must answer 2xx and change a table. The two tables hold the calls where that is
    not so; there an entry that no longer matches what happened is wrong too."""
    problems, seen = [], set()
    for r in results:
        if r.method == "GET":
            continue
        call, name = (r.method, r.path), "%s %s" % (r.method, r.path)
        seen.add(call)
        if not control:
            if r.status == 422 and call not in validation_only:
                problems.append("%s answers 422: its body gets no further than validation" % name)
            continue
        refused = r.status in (400, 422)
        if call in validation_only:
            if not refused:
                problems.append("%s is listed as validation only but answers %s: remove the entry" % (name, r.status))
            continue
        ok = isinstance(r.status, int) and 200 <= r.status < 300
        outcome = r.status if not ok else "effect" if r.changed else "no-change"
        if call in exceptions:
            if outcome != exceptions[call][0]:
                problems.append("%s is listed with %s but the outcome is %s: correct or remove the entry" % (name, exceptions[call][0], outcome))
        elif refused:
            problems.append("%s answers %s on the caller's own rows: it gets no further than validation" % (name, r.status))
        elif outcome != "effect":
            problems.append("%s on the caller's own rows: wanted 2xx and a changed table, got %s" % (name, outcome))
    if control:
        problems += ["%s %s is listed but is not a swept write route" % k for k in sorted((set(validation_only) | set(exceptions)) - seen)]
    return problems


# ---- the tests ----

def test_the_seed_put_a_row_in_every_tenant_table(world):
    assert world["fail_a"] == {} or set(world["fail_a"]) <= MAY_BE_UNSEEDED, world["fail_a"]
    assert world["fail_b"] == {} or set(world["fail_b"]) <= MAY_BE_UNSEEDED, world["fail_b"]
    from scripts.tenant_inventory import TABLES
    wanted = {n for n, v in TABLES.items() if v["scope"] != "global"}
    assert set(world["rows_a"]) | MAY_BE_UNSEEDED >= wanted - {"sso_logins"} | set(), sorted(wanted - set(world["rows_a"]))


def test_every_route_is_swept_or_exempt_and_every_exemption_is_real():
    called = set(_routes()) - set(EXEMPT)
    assert len(called) > 100
    assert set(EXEMPT) <= set(_routes()), "an exemption names a route that no longer exists"
    unknown = {p for _, path in _routes() for p in re.findall(r"{(\w+)(?::\w+)?}", path)} - set(HINTS)
    assert not unknown, "a path parameter without a hint (say which seeded row it should take): %s" % sorted(unknown)


def test_every_write_route_that_takes_input_has_a_body_and_every_body_has_a_route():
    assert not _body_table_problems(BODIES), "\n".join(_body_table_problems(BODIES))
    one_less = {k: v for k, v in BODIES.items() if k != ("POST", "/tasks")}
    assert _body_table_problems(one_less) == ["POST /tasks takes a body or a required query parameter: give it an entry in BODIES"]
    one_more = {**BODIES, ("POST", "/no-such-route"): lambda x: {}}
    assert _body_table_problems(one_more) == ["POST /no-such-route has an entry in BODIES but is not a swept route"]


def test_every_body_names_the_rows_of_the_tenant_it_points_at(world):
    rows, used = world["rows_a"], {}
    for (method, path), build in BODIES.items():
        target = Target(rows, A, attack=True)
        sent = _strings(build(target))
        if target.used:
            assert method == "POST"
            used[path] = target.used
        for name in REFERENCES.get(path, ()):
            if name == "the tenant":
                assert any(A in text for text in sent), path
            else:
                table, column = name.split(".")
                assert str(rows[table][column]) in sent or _words(str(rows[table][column])) in sent, (path, name)
        own = _strings(build(Target(world["rows_b"], B, attack=False)))
        assert not [m for m in _markers(rows, A) | {A} for text in own if m in text], path      # the control points at tenant B only
    assert used == REFERENCES


def test_tenant_b_reaches_nothing_of_tenant_a_through_any_route(world, configured):
    client = configured(world["app_url"])
    key_b = _owner_key(world, B)
    before = snapshot(world, A)
    results = sweep(world, client, key_b, A, A)                  # B asks for A's objects by A's real ids, in the path and in the body
    leaks = [r for r in results if r.hits]
    assert not leaks, "tenant B saw tenant A's data:\n" + "\n".join("%s %s -> %s: %s" % (r.method, r.path, r.status, r.hits[:3]) for r in leaks)
    assert snapshot(world, A) == before, "a route changed tenant A's rows"
    assert _borrowed(world) == [], "a row of tenant B names something of tenant A"
    timeouts = [(r.method, r.path) for r in results if r.status == "timeout"]
    assert not timeouts, timeouts
    problems = _write_problems(results, False, VALIDATION_ONLY, CONTROL_EXCEPTIONS)
    assert not problems, "\n".join(problems)
    statuses = collections.Counter(r.status for r in results)
    assert len(results) > 100 and statuses.get(200, 0) > 20, statuses              # the routes really ran (not all 401 or 404)
    print("ISOLATION SWEEP: %d route calls, %d of them write calls, statuses %s, markers %d" % (
        len(results), sum(r.method != "GET" for r in results), dict(sorted(statuses.items())), len(_markers(world["rows_a"], A))))


def test_tenant_b_reaches_nothing_of_tenant_a_through_the_body_of_a_call_on_its_own_rows(world, configured):
    client = configured(world["app_url"])
    key_b = _owner_key(world, B)
    before = snapshot(world, A)
    results = sweep(world, client, key_b, B, A)                  # the path is found, so the handler goes on to the body
    assert {r.path for r in results} == set(REFERENCES)
    seen = [r for r in results if r.hits]
    assert not seen, "tenant B saw tenant A's data:\n" + "\n".join("%s %s -> %s: %s" % (r.method, r.path, r.status, r.hits[:3]) for r in seen)
    assert snapshot(world, A) == before, "a route changed tenant A's rows"
    assert _borrowed(world) == [], "a row of tenant B names something of tenant A"
    assert not [r for r in results if r.status == "timeout"]
    problems = _write_problems(results, False, VALIDATION_ONLY, CONTROL_EXCEPTIONS)
    assert not problems, "\n".join(problems)
    print("ISOLATION BODY SWEEP: %d calls with tenant B's own path and tenant A's references" % len(results))


def test_the_sweep_sees_data_when_it_is_allowed_to(world, configured, provider_calls):
    """Control 1: tenant B asking with its OWN ids must find its own canaries, in many responses, and its write calls must do something.
    Otherwise the sweeps above prove nothing."""
    client = configured(world["app_url"])
    key_b = _owner_key(world, B)
    results = sweep(world, client, key_b, B, B, watch=True)
    seen = [(r.method, r.path) for r in results if r.hits]
    writes = [r for r in results if r.method != "GET"]
    print("ISOLATION CONTROL 1: tenant B saw its own data in %d responses; %d of %d write calls changed one of its tables" % (
        len(seen), sum(bool(r.changed) for r in writes), len(writes)))
    assert len(seen) >= 15, seen
    problems = _write_problems(results, True, VALIDATION_ONLY, CONTROL_EXCEPTIONS)
    assert not problems, "\n".join(problems)
    for path in ("/chat", "/chat/stream"):                        # retrieval ran, and what it found is in the answer
        hits = [h for r in results if (r.method, r.path) == ("POST", path) for h in r.hits]
        assert {"CANARY-%s|chunks|%s" % (B, c) for c in ("text", "document_name")} <= set(hits), (path, hits)
    assert {kind for kind, _ in provider_calls} == {"embedding", "model", "stream", "fetch", "telegram"}


def test_a_write_call_that_does_nothing_is_reported():
    """The rule used above, on made-up results: each way a write call can stop testing its handler gives a message."""
    def judge(status, changed=(), control=True, validation_only={}, exceptions={}):
        return _write_problems([Result("POST", "/x", status, [], list(changed))], control, validation_only, exceptions)

    def listed(outcome):
        return {("POST", "/x"): (outcome, "why")}
    only = {("POST", "/x"): "why"}
    assert judge(200, ["tasks"]) == []
    assert judge(404, control=False) == judge(400, control=False) == judge(500, control=False) == []
    assert judge(200, exceptions=listed("no-change")) == judge(403, exceptions=listed(403)) == judge(400, validation_only=only) == []
    assert "422" in judge(422, control=False)[0]
    assert "422" in judge(422)[0] and "400" in judge(400)[0]
    assert "no-change" in judge(200)[0]
    assert "404" in judge(404)[0] and "timeout" in judge("timeout")[0]
    assert "remove the entry" in judge(200, ["tasks"], exceptions=listed("no-change"))[0]
    assert "remove the entry" in judge(200, ["tasks"], exceptions=listed(404))[0]
    assert "remove the entry" in judge(404, exceptions=listed(403))[0]
    assert "remove the entry" in judge(200, ["tasks"], validation_only=only)[0]
    assert "not a swept write route" in _write_problems([], True, {}, listed(403))[0]


def test_the_sweep_finds_leaks_when_row_level_security_is_out_of_play(world, configured):
    """Control 2: the same attack with the application connected as a superuser, where row-level security does not apply. If this found
    nothing, the sweep could not detect a leak. The write calls must change A's rows too, or "A's rows are as before" would be an empty
    statement. (It also shows how much rests on row-level security: the guard in core/tenant_guard.py
    refuses other tenants in that case.)"""
    client = configured(world["super_url"])
    monkey_off = os.environ.get("MULTI_TENANT_REQUIRE_RLS")
    os.environ["MULTI_TENANT_REQUIRE_RLS"] = "off"
    try:
        key_b = _owner_key(world, B)
        before = snapshot(world, A)
        results = sweep(world, client, key_b, A, A)
        after = snapshot(world, A)
    finally:
        if monkey_off is None:
            os.environ.pop("MULTI_TENANT_REQUIRE_RLS", None)
        else:
            os.environ["MULTI_TENANT_REQUIRE_RLS"] = monkey_off
    leaks = [(r.method, r.path) for r in results if r.hits]
    changed = sorted(t for t in after if after[t] != before[t])
    print("ISOLATION CONTROL 2: without row-level security tenant B saw tenant A's data in %d responses and changed %d of A's tables" % (len(leaks), len(changed)))
    assert len(leaks) >= 5, leaks
    assert len(changed) >= 8, changed
    assert ("tasks", "parent_task_id") in _borrowed(world)       # a task of B below a task of A: the check on B's own rows works too


def test_the_check_on_the_rows_of_tenant_b_notices_a_grant_of_tenant_a(world, configured, monkeypatch):
    """Control: with the owner check of folder grants switched off, the call with A's grant leaves a row under B's own tenant id. Neither a
    canary nor a change to A's rows shows that; the check on B's rows must."""
    client = configured(world["app_url"])
    key_b = _owner_key(world, B)
    call = ("POST", "/folder-ingest/approve")
    _call(client, *call, key_b, BODIES[call](Target(world["rows_a"], A, attack=True)))
    assert _borrowed(world) == []
    monkeypatch.setattr(tenant, "owns_grant", lambda grant: True)
    _call(client, *call, key_b, BODIES[call](Target(world["rows_a"], A, attack=True)))
    assert _borrowed(world) == [("folder_ingest_approvals", "grant_name")]


@pytest.mark.parametrize("table", ["users", "employee_memory", "data_sources", "chunks"])       # chunks: through retrieval, in the chat answers
def test_the_sweep_notices_one_table_that_loses_its_row_level_security(world, configured, monkeypatch, table):
    """Control 3: switch row-level security off on ONE table (and the guard off, which would otherwise refuse tenant B at once): the sweep
    must find that table's data through some route. Then it is switched on again. (Tables chosen because a route shows them.)"""
    client = configured(world["app_url"])
    monkeypatch.setenv("MULTI_TENANT_REQUIRE_RLS", "off")
    key_b = _owner_key(world, B)
    _super(world, "ALTER TABLE %s NO FORCE ROW LEVEL SECURITY; ALTER TABLE %s DISABLE ROW LEVEL SECURITY" % (table, table))
    try:
        results = sweep(world, client, key_b, A, A)
    finally:
        _super(world, "ALTER TABLE %s ENABLE ROW LEVEL SECURITY; ALTER TABLE %s FORCE ROW LEVEL SECURITY" % (table, table))
    found = {x for r in results for x in r.hits}
    assert any(("|%s|" % table) in x for x in found), (table, sorted(found)[:5])


def test_the_guard_refuses_tenant_b_when_the_application_is_a_superuser(world, configured):
    client = configured(world["super_url"])
    key_b = _owner_key(world, B)
    r = client.get("/audit", headers={"x-api-key": key_b})
    assert r.status_code == 503


# ---- states: an action that waits for approval, a running agent run, a run that waits for an action ----

def _make_state(world, who):
    """Three real pending actions, signed by the application's own code: p1 and p3 stand alone, p2 belongs to the run `waiting`. The run
    `running` has the child `child`. The runs are rows: a live one is a thread, and the routes only ever see the row."""
    from core import autonomy
    text = "STATE-%s|" % who
    with tenant.use_tenant(who):
        assert autonomy.set_autonomy(mode="semi", channels=[], actions=[], approval_channel="telegram", approval_target="9000" + {A: "1", B: "2"}[who])
        made = [autonomy.execute_or_request("create_task", "task", "state", text + "pending|" + t) for t in ("standalone", "of-run", "to-reject")]
    assert [m["status"] for m in made] == ["pending_approval"] * 3, made
    st = {"p1": made[0]["action_id"], "p2": made[1]["action_id"], "p3": made[2]["action_id"], "text": text}
    st["hash"] = _super(world, "SELECT action_hash FROM autonomy_pending WHERE tenant_id = %s AND action_id = %s", (who, st["p1"]))[0][0]
    step = {"tool": "create_task", "target": "state", "content": text + "pending|of-run", "status": "waiting_approval"}
    run = "INSERT INTO agent_runs (tenant_id, query, status, summary, steps, pending_action_id, parent_id, depth) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id::text"
    st["waiting"] = _super(world, run, (who, text + "run|waiting", "waiting_approval", "", json.dumps([step]), st["p2"], None, 0))[0][0]
    st["running"] = _super(world, run, (who, text + "run|running", "running", text + "run|summary", "[]", None, None, 0))[0][0]
    st["child"] = _super(world, run, (who, text + "run|child", "running", "", "[]", None, st["running"], 1))[0][0]
    return st


_LISTS = ["/autonomy/pending", "/autonomy/log", "/overview", "/agent-runs", "/agent-runs?status=running",
          "/agent-runs?limit=1"]


def _decisions(st):
    p1, p2, p3 = ("/autonomy/pending/" + st[k] for k in ("p1", "p2", "p3"))
    return [p1 + "/approve", p1 + "/approve?action_hash=" + st["hash"][:12], p1.replace(st["p1"], st["p1"].lower()) + "/approve", p1 + "/reject",
            p2 + "/approve", p2 + "/reject", p3 + "/reject", p3 + "/approve"]


def _reads(st):
    return ["/agent-runs/%s%s" % (st[r], end) for r in ("running", "waiting", "child") for end in ("", "/tree")]


def _cancels(st):
    return ["/agent-runs/%s/cancel" % st[r] for r in ("running", "waiting", "child")]


def _state_hits(st, url, text):
    """The markers of a state in a response, without the ids the caller put in this URL."""
    marks = [st[k] for k in ("text", "p1", "p2", "p3", "hash", "waiting", "running", "child")]
    return [m for m in marks if m in text and m.lower() not in url.lower()]


def _run_states(world, st):
    rows = _super(world, "SELECT id::text, status, cancel_requested FROM agent_runs WHERE id::text IN %s", ((st["waiting"], st["running"], st["child"]),))
    return {next(k for k in ("waiting", "running", "child") if st[k] == i): (status, cancel) for i, status, cancel in rows}


def test_tenant_b_cannot_see_or_decide_the_actions_and_runs_of_tenant_a(world, configured, provider_calls):
    client = configured(world["app_url"])
    a, b = _make_state(world, A), _make_state(world, B)
    key_a, key_b = _owner_key(world, A), _owner_key(world, B)
    del provider_calls[:]
    before = snapshot(world, A)
    for url in _LISTS:
        r = _call(client, "GET", url, key_b)
        assert r.status_code == 200 and not _state_hits(a, url, r.text), (url, r.status_code, _state_hits(a, url, r.text))
    assert b["p1"] in _call(client, "GET", "/autonomy/pending", key_b).text and b["running"] in _call(client, "GET", "/agent-runs", key_b).text
    first_page_a = _call(client, "GET", "/agent-runs?limit=1", key_a).json()
    assert first_page_a["next_cursor"], "tenant A should have a second page"
    cursor_page_b = _call(
        client,
        "GET",
        "/agent-runs?limit=1&cursor=" + first_page_a["next_cursor"],
        key_b,
    )
    assert cursor_page_b.status_code == 200
    assert not _state_hits(a, "/agent-runs", cursor_page_b.text)
    for method, url in [("POST", u) for u in _decisions(a)] + [("GET", u) for u in _reads(a)] + [("POST", u) for u in _cancels(a)]:
        r = _call(client, method, url, key_b)
        assert r.status_code == 404 and not _state_hits(a, url, r.text), (method, url, r.status_code, _state_hits(a, url, r.text))
    assert snapshot(world, A) == before, "tenant B changed tenant A's rows"
    pending = "SELECT action_id FROM autonomy_pending WHERE tenant_id = %s AND content LIKE 'STATE-%%'"
    tasks = "SELECT tenant_id, title, description FROM tasks WHERE title LIKE '%STATE-%' OR description LIKE '%STATE-%'"
    assert {x for x, in _super(world, pending, (A,))} == {a["p1"], a["p2"], a["p3"]}
    assert _run_states(world, a) == {"waiting": ("waiting_approval", False), "running": ("running", False), "child": ("running", False)}
    assert _super(world, tasks) == [] and provider_calls == []

    # The positive control: the same calls by tenant A's own owner work, so the refusals above were about the tenant. The action that a run
    # waits for is not approved (the run would go on in a thread of its own): its run is cancelled, which rejects the action.
    before_b = snapshot(world, B)
    listed, runs = _call(client, "GET", "/autonomy/pending", key_a).text, _call(client, "GET", "/agent-runs", key_a).text
    assert all(a[k] in listed for k in ("p1", "p2", "p3")) and all(a[k] in runs for k in ("waiting", "running", "child"))
    r = _call(client, "POST", _decisions(a)[0], key_a)
    assert r.status_code == 200 and "approved and executed" in r.text, r.text
    made = _super(world, tasks)
    assert len(made) == 1 and made[0][0] == A and (a["text"] + "pending|standalone") in "%s %s" % made[0][1:], made
    assert {x for x, in _super(world, pending, (A,))} == {a["p2"], a["p3"]}
    decided = "SELECT approved FROM autonomy_log WHERE tenant_id = %s AND content = %s"
    assert _super(world, decided, (A, a["text"] + "pending|standalone")) == [(True,)]
    r = _call(client, "POST", "/autonomy/pending/%s/reject" % a["p3"], key_a)
    assert r.status_code == 200, r.text
    assert [x for x, in _super(world, pending, (A,))] == [a["p2"]]
    assert _super(world, decided, (A, a["text"] + "pending|to-reject")) == [(False,)] and _super(world, tasks) == made
    r = _call(client, "POST", "/agent-runs/%s/cancel" % a["waiting"], key_a)
    assert r.status_code == 200 and r.json()["cancelled"] == [a["waiting"]], r.text
    assert _run_states(world, a)["waiting"][0] == "cancelled" and _super(world, pending, (A,)) == []
    r = _call(client, "POST", "/agent-runs/%s/cancel" % a["running"], key_a)
    assert r.status_code == 200 and set(r.json()["stopping"]) == {a["running"], a["child"]}, r.text
    assert _run_states(world, a)["running"] == _run_states(world, a)["child"] == ("running", True)
    after_b = snapshot(world, B)
    assert [t for t in after_b if after_b[t] != before_b[t] and t != "audit_events"] == [], "tenant A changed tenant B's rows"


def test_the_state_test_notices_when_row_level_security_is_out_of_play(world, configured, monkeypatch):
    """Control: the same attempts with the application connected as a superuser. If they found and changed nothing, the test above could
    pass by doing nothing. (The calls on the action that a run waits for are left out: approving it would start the run in a thread.)"""
    configured(world["app_url"])
    a = _make_state(world, A)
    client = configured(world["super_url"])
    monkeypatch.setenv("MULTI_TENANT_REQUIRE_RLS", "off")
    key_b = _owner_key(world, B)
    before = snapshot(world, A)
    r = _call(client, "GET", "/agent-runs/" + a["running"], key_b)
    assert r.status_code == 200 and a["text"] in _state_hits(a, "/agent-runs/" + a["running"], r.text), r.text
    r = _call(client, "POST", "/autonomy/pending/%s/reject" % a["p3"], key_b)
    assert r.status_code == 200 and _super(world, "SELECT 1 FROM autonomy_pending WHERE action_id = %s", (a["p3"],)) == [], r.text
    for url in [u for u in _decisions(a) if a["p2"] not in u and a["p3"] not in u] + _cancels(a):
        _call(client, "POST", url, key_b)
    after = snapshot(world, A)
    changed = {t for t in after if after[t] != before[t]}
    assert {"agent_runs", "autonomy_pending"} <= changed, sorted(changed)
