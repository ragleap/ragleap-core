"""Every table in db/schema.sql is classified for multi-tenant use (scripts/tenant_inventory.py). A new table needs one line there.
If this test fails because you added a table: add it to TABLES in scripts/tenant_inventory.py with scope "tenant" (rows belong to one tenant), "mixed" or "transient",
and list in widen any key or unique index that would have to include the tenant. See docs/multi-tenant.md."""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import tenant_inventory as inv  # noqa: E402

SCHEMA = (ROOT / "db" / "schema.sql").read_text()
SCOPES = {"tenant", "mixed", "transient", "global"}


def _tables():
    """{table: the text of its CREATE TABLE block plus every index created on it}"""
    out = {}
    for m in re.finditer(r"CREATE TABLE IF NOT EXISTS (\w+)\s*\((.*?)\n\);", SCHEMA, re.S):
        out[m.group(1)] = m.group(0)
    for name, table in re.findall(r"CREATE (?:UNIQUE )?INDEX IF NOT EXISTS (\w+)\s+ON (\w+)", SCHEMA):
        if table in out:
            out[table] += "\nINDEX " + name
    return out


def test_the_schema_is_read_and_has_tables():
    assert len(_tables()) >= 29


def test_every_table_in_the_schema_is_classified_and_nothing_else_is():
    tables = set(_tables())
    assert tables - set(inv.TABLES) == set(), "Add these tables to scripts/tenant_inventory.py: %s" % sorted(tables - set(inv.TABLES))
    assert set(inv.TABLES) - tables == set(), "These inventory lines match no table: %s" % sorted(set(inv.TABLES) - tables)


def test_every_line_is_well_formed_and_its_keys_exist_in_the_schema():
    tables = _tables()
    for name, info in inv.TABLES.items():
        assert set(info) == {"scope", "widen"}, name
        assert info["scope"] in SCOPES, name
        assert isinstance(info["widen"], list) and all(isinstance(w, str) and w for w in info["widen"]), name
        for key in info["widen"]:
            assert key in tables[name], "%s: %r is not in its schema block or indexes" % (name, key)


def test_users_keep_their_tenant_hook_and_the_sensitive_tables_are_not_global():
    assert "org_id UUID" in _tables()["users"]          # an unused column today; the plan decides whether it becomes the tenant id
    for name in ("users", "user_keys", "user_sessions", "audit_events", "employee_memory", "documents", "chunks", "autonomy_settings", "autonomy_pending"):
        assert inv.TABLES[name]["scope"] == "tenant", name
    assert [n for n, i in inv.TABLES.items() if i["scope"] == "mixed"] == ["app_settings"]


def test_the_places_outside_the_database_are_listed():
    assert len(inv.OUTSIDE_THE_DATABASE) >= 5 and all(isinstance(x, str) and x for x in inv.OUTSIDE_THE_DATABASE)


def test_every_table_except_the_global_one_gets_a_stamped_tenant_column_in_the_schema():
    for name, info in inv.TABLES.items():
        stamped = "ALTER TABLE %s ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();" % name in SCHEMA
        assert stamped == (info["scope"] != "global"), name
    assert [n for n, i in inv.TABLES.items() if i["scope"] == "global"] == ["tenants"]
