"""Multi-tenant: the knowledge graph keeps one set of node labels per tenant (Neo4j Community has one database).
The tests use a stand-in driver that records the Cypher text: the real Neo4j is not needed to see which labels a query uses."""
import os
import re

import pytest

from core import graph as g
from core import tenant

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Result(list):
    def single(self):
        return {"removed": 0, "test": 1}


class _Session:
    def __init__(self, log):
        self.log = log

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def run(self, query, **params):
        self.log.append(query)
        return _Result()


class _Driver:
    def __init__(self):
        self.log = []

    def session(self):
        return _Session(self.log)


@pytest.fixture
def svc(monkeypatch):
    s = g.GraphService.__new__(g.GraphService)
    s.driver = _Driver()
    return s


def _all_calls(s):
    s.upsert_document_graph("d1", "Doc", [{"text": "Acme Corp and Globex Inc signed with Initech Ltd"}])
    s.delete_document_graph("d1")
    s.find_documents_by_entities(["acme corp"])
    s.search_related_entities(["acme corp"])
    return "\n".join(s.driver.log)


def _bare(text):
    """Plain labels left in the text: ':Entity' or ':Document' not followed by '__' (the tenant form)."""
    return re.findall(r":(?:Entity|Document)(?!__)\b", text)


def test_the_source_has_no_literal_labels_in_cypher():
    """Every Cypher text must use the __DOC__ and __ENT__ tokens, so a new query cannot forget the tenant."""
    src = open(os.path.join(ROOT, "core", "graph.py"), encoding="utf-8").read()
    assert not re.search(r":(Document|Entity)\b", src.split("class GraphService:")[1])


def test_flag_off_keeps_the_plain_labels(svc, monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED", raising=False)
    with tenant.use_tenant("acme"):
        text = _all_calls(svc)
    assert ":Document" in text and ":Entity" in text and "__" not in text.replace("__DOC__", "")
    assert "Entity__acme" not in text


def test_the_default_tenant_keeps_the_plain_labels(svc, monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    text = _all_calls(svc)
    assert ":Document" in text and ":Entity" in text and "Entity__" not in text and "__DOC__" not in text


def test_another_tenant_uses_only_its_own_labels(svc, monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("acme"):
        text = _all_calls(svc)
    assert "`Entity__acme`" in text and "`Document__acme`" in text
    assert _bare(text) == []
    assert "__DOC__" not in text and "__ENT__" not in text


def test_two_tenants_never_share_a_label(svc, monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("acme"):
        a = _all_calls(svc)
    svc.driver.log.clear()
    with tenant.use_tenant("my-co"):
        b = _all_calls(svc)
    assert "`Entity__my-co`" in b and "acme" not in b and "my-co" not in a


def test_every_query_of_every_method_is_labelled(svc, monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("acme"):
        _all_calls(svc)
    # upsert: 1 document + entities + pairs; delete: 2 (+1 when names exist); lookup: 1; related: 1
    assert len(svc.driver.log) >= 5
    for q in svc.driver.log:
        assert "Document" not in q.replace("`Document__acme`", "") and "Entity" not in q.replace("`Entity__acme`", ""), q


def test_a_bad_tenant_id_never_reaches_a_query(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    for bad in ("a`b", "A", "x y", "", "a" * 64, "all"):
        monkeypatch.setattr(tenant, "current_tenant", lambda b=bad: b)
        with pytest.raises(ValueError):
            g._labels()


def test_a_bad_tenant_makes_a_method_fail_safely(svc, monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setattr(tenant, "current_tenant", lambda: "a`b")
    assert svc.find_documents_by_entities(["acme corp"]) == []
    assert svc.driver.log == []
