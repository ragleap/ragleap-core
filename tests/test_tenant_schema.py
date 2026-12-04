"""The tenant columns and the stamping default of db/schema.sql (multi-tenant stage 2). Needs the test database."""
import pathlib
import sys

import pytest

from core.employees._db import get_connection

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import tenant_inventory as inv  # noqa: E402


def _q(sql, params=None, setting=None, commit=False):
    conn = get_connection()
    try:
        cur = conn.cursor()
        if setting is not None:
            cur.execute("SELECT set_config('app.tenant', %s, false)", (setting,))
        cur.execute(sql, params)
        out = cur.fetchall() if cur.description else None
        if commit:
            conn.commit()
        else:
            conn.rollback()
        cur.close()
        return out
    finally:
        conn.close()


def test_every_tenant_table_has_a_required_stamped_column_and_the_global_one_has_none():
    rows = _q("SELECT table_name, column_name, is_nullable, column_default, data_type FROM information_schema.columns "
              "WHERE table_schema = 'public' AND column_name = 'tenant_id'")
    have = {r[0]: r for r in rows}
    assert set(have) == {n for n, i in inv.TABLES.items() if i["scope"] != "global"}
    for name, (_t, _c, nullable, default, dtype) in have.items():
        assert nullable == "NO" and dtype == "text" and "ragleap_tenant()" in default, name


def test_the_default_tenant_exists_and_tenant_ids_are_checked():
    assert _q("SELECT id, status FROM tenants ORDER BY id")[0] == ("default", "active")
    for bad in ("Acme", "a_b", "-a", "a-", "", "x" * 64, "a b"):
        with pytest.raises(Exception):
            _q("INSERT INTO tenants (id) VALUES (%s)", (bad,))
    with pytest.raises(Exception):
        _q("INSERT INTO tenants (id, status) VALUES ('ok-1', 'gone')")


def test_without_a_setting_rows_are_stamped_default_and_with_one_they_take_it():
    assert _q("SELECT ragleap_tenant()")[0][0] == "default"
    assert _q("SELECT ragleap_tenant()", setting="")[0][0] == "default"          # an empty setting also means default
    assert _q("SELECT ragleap_tenant()", setting="acme")[0][0] == "acme"
    assert _q("INSERT INTO llm_usage DEFAULT VALUES RETURNING tenant_id")[0][0] == "default"
    assert _q("INSERT INTO llm_usage DEFAULT VALUES RETURNING tenant_id", setting="acme")[0][0] == "acme"
    assert _q("INSERT INTO llm_usage DEFAULT VALUES RETURNING tenant_id", setting="beta")[0][0] == "beta"


def test_a_setting_belongs_to_one_connection_only():
    _q("SELECT 1", setting="acme")
    assert _q("SELECT ragleap_tenant()")[0][0] == "default"
