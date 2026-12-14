"""
Connectors outside the shared HTTP client, made visible (Boardy, Step B). What these pin: every connector TYPE has exactly one place (outside the
client, on the client, direct requests (legacy baseline), or no network); the library versions in tests/data/integration_egress_baseline.json
are the ones in requirements.lock (an update forces a conscious look at the entry); a vendor import under core/integrations that is not
classified fails; the declared imports are still used (the list can only shrink); the startup listing names TYPES and COUNTS only and never
stops the start. Nothing here routes or blocks a connector.
"""
import ast
import inspect
import json
import logging
import pathlib
import re
import sys

import pytest

from core import egress_scope
from core.integrations import factory
from core.integrations.outside_client import KIND_DRIVER, KIND_HTTP, OUTSIDE_SHARED_CLIENT

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = json.loads((ROOT / "tests" / "data" / "integration_egress_baseline.json").read_text(encoding="utf-8"))
OUT = BASE["outside_shared_client"]
THROUGH = BASE["through_adapter"]          # vendor-library connectors whose session is mounted on core/http_adapter.py
INTEG = ROOT / "core" / "integrations"


def _lock():
    out = {}
    for line in (ROOT / "requirements.lock").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s;#]+)", line.strip())
        if m:
            out[re.sub(r"[-_.]+", "-", m.group(1)).lower()] = m.group(2)
    return out


def _top_imports(path):
    names = set()
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(n, ast.Import):
            names.update(a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            names.add(n.module.split(".")[0])
    return names


def test_the_code_list_and_the_baseline_file_name_the_same_types_with_the_same_kind():
    assert set(OUTSIDE_SHARED_CLIENT) == set(OUT)
    for t, e in OUT.items():
        assert OUTSIDE_SHARED_CLIENT[t] == {"http": KIND_HTTP, "driver": KIND_DRIVER}[e["kind"]], t
        assert e["route"].strip() and e["module"].endswith(".py")


def test_every_connector_type_has_exactly_one_place():
    legacy = set(BASE["legacy_connectors"])
    places = {}
    for t, cls in factory.CONNECTOR_MAP.items():
        found = []
        if t in OUT:
            found.append("outside")
        if t in THROUGH:
            found.append("through_adapter")
        if t in BASE["on_shared_client"]:
            found.append("on_shared_client")
        if t in BASE["no_network"]:
            found.append("no_network")
        if pathlib.Path(inspect.getfile(cls)).name in legacy:
            found.append("legacy_requests")
        places[t] = found
    assert all(len(v) == 1 for v in places.values()), {t: v for t, v in places.items() if len(v) != 1}
    stale = (set(OUT) | set(THROUGH) | set(BASE["on_shared_client"]) | set(BASE["no_network"])) - set(factory.CONNECTOR_MAP)
    assert not stale, "classified but not a connector type any more: %s" % sorted(stale)


def test_an_outside_entry_names_the_file_of_its_connector_class():
    for t, e in {**OUT, **THROUGH}.items():
        assert pathlib.Path(inspect.getfile(factory.CONNECTOR_MAP[t])).name == e["module"], t


def test_the_pinned_versions_are_the_ones_in_the_lock_file():
    lock = _lock()
    for t, e in {**OUT, **THROUGH}.items():
        for lib, version in e["libraries"].items():
            assert lock.get(re.sub(r"[-_.]+", "-", lib).lower()) == version, (
                "%s: %s is pinned at %s in requirements.lock; look at the route entry of '%s' in the baseline before changing this" %
                (t, lib, lock.get(lib.lower()), t))
        for lib in e["optional_not_in_lock"]:
            assert re.sub(r"[-_.]+", "-", lib).lower() not in lock, "%s is now in requirements.lock: classify it (library and version) for '%s'" % (lib, t)


def test_a_vendor_import_that_is_not_classified_fails_and_the_declared_ones_are_still_used():
    declared = {}
    for t, e in {**OUT, **THROUGH}.items():
        declared.setdefault(e["module"], set()).update(e["imports"])
    allowed_everywhere = set(sys.stdlib_module_names) | {"core", "requests", "cryptography"}   # requests: the legacy list (boundary scan)
    for f in sorted(INTEG.glob("*.py")):
        imports = _top_imports(f)
        unknown = imports - allowed_everywhere - declared.get(f.name, set())
        assert not unknown, "core/integrations/%s imports %s: a library that dials by itself must be classified under outside_shared_client" % (f.name, sorted(unknown))
    for module, names in declared.items():
        assert names <= _top_imports(INTEG / module), "declared import no longer used in %s: shrink the entry (%s)" % (module, sorted(names - _top_imports(INTEG / module)))


# ---- the startup listing ----

class _Cur:
    def __init__(self, rows, log):
        self.rows, self.log = rows, log

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.log.append(sql)

    def fetchall(self):
        return self.rows


class _Conn:
    def __init__(self, rows):
        self.rows, self.sql, self.closed = rows, [], False

    def cursor(self):
        return _Cur(self.rows, self.sql)

    def close(self):
        self.closed = True


def test_the_startup_listing_names_types_and_counts_only(monkeypatch, caplog):
    conn = _Conn([("csv", 1), ("mysql", 1), ("shopify", 2), ("rest_api", 3)])
    monkeypatch.setattr("core.db.connect", lambda *a, **k: conn)
    with caplog.at_level(logging.INFO, logger="core.egress_scope"):
        egress_scope.log_outside_client_sources()
    msgs = [r.getMessage() for r in caplog.records]
    assert any(m.startswith("data sources of type shopify: 2;") for m in msgs) and any(m.startswith("data sources of type mysql: 1;") for m in msgs)
    assert not any("csv" in m or "rest_api" in m for m in msgs)               # types that are not outside are not listed
    assert [m for m in msgs if "outside the shared HTTP client" in m and m.startswith("3 data source(s) of 2 type(s)")]
    assert len(conn.sql) == 1 and "source_type" in conn.sql[0] and "count(*)" in conn.sql[0]
    for forbidden in ("name", "api_endpoint", "connection_string", "api_key", "api_headers", "query_template"):
        assert forbidden not in conn.sql[0], forbidden
    assert conn.closed


def test_nothing_outside_means_no_line(monkeypatch, caplog):
    monkeypatch.setattr("core.db.connect", lambda *a, **k: _Conn([("csv", 1)]))
    with caplog.at_level(logging.INFO, logger="core.egress_scope"):
        egress_scope.log_outside_client_sources()
    assert not caplog.records


def test_an_unreadable_database_only_warns_and_does_not_stop_the_start(monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("password=hunter2 host=10.1.2.3")
    monkeypatch.setattr("core.db.connect", boom)
    with caplog.at_level(logging.INFO, logger="core.egress_scope"):
        egress_scope.log_outside_client_sources()
    msgs = [r.getMessage() for r in caplog.records]
    assert msgs == ["data sources outside the shared HTTP client could not be listed"] and "hunter2" not in " ".join(msgs)


def test_the_listing_runs_against_the_real_table(caplog):
    import os
    import psycopg2
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("no database")
    conn = psycopg2.connect(url)
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO data_sources (name, source_type) VALUES ('zz-outside-test', 'shopify')")
        with caplog.at_level(logging.INFO, logger="core.egress_scope"):
            egress_scope.log_outside_client_sources()
        msgs = [r.getMessage() for r in caplog.records]
        assert any(m.startswith("data sources of type shopify:") for m in msgs), msgs
        assert not any("zz-outside-test" in m for m in msgs)
    finally:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM data_sources WHERE name = 'zz-outside-test'")
        conn.close()


def test_the_app_starts_the_listing_once_after_the_egress_scope_check():
    src = (ROOT / "core" / "api.py").read_text(encoding="utf-8")
    assert src.count("_egress_scope.log_outside_client_sources()") == 1
    assert src.index("_egress_scope.check_startup()") < src.index("_egress_scope.log_outside_client_sources()")
