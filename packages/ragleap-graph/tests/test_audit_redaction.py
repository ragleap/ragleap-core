import logging
import sys
from types import SimpleNamespace

import pytest

from ragleap_graph._audit import AuditConfig, AuditLogger


SENTINEL = "database-detail-must-not-be-logged"


class _FailingCursor:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, *args):
        raise RuntimeError(SENTINEL)


class _Connection:
    autocommit = True

    def cursor(self):
        return _FailingCursor()

    def close(self):
        pass


@pytest.mark.parametrize("failure", ["connect", "schema", "write"])
def test_audit_warnings_keep_exception_type_but_redact_driver_text(monkeypatch, caplog, failure):
    def connect(_url):
        if failure == "connect":
            raise RuntimeError(SENTINEL)
        return _Connection()

    monkeypatch.setitem(sys.modules, "psycopg2", SimpleNamespace(connect=connect))
    audit = AuditLogger(AuditConfig(database_url="postgresql://example.invalid/test"))
    if failure == "schema":
        audit._conn = _Connection()
    elif failure == "write":
        audit._conn = _Connection()
        audit._schema_ready = True

    with caplog.at_level(logging.WARNING, logger="ragleap_graph.audit"):
        audit.log("user", "namespace", "test")

    messages = "\n".join(record.getMessage() for record in caplog.records)
    assert "RuntimeError" in messages
    assert SENTINEL not in messages
