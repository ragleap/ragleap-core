"""Real Neo4j 5 coverage for the core tenant graph (#1808).

Set RAGLEAP_TEST_NEO4J_URI and RAGLEAP_TEST_NEO4J_PASSWORD to opt in.
Use a disposable Neo4j, never a production graph. A configured but broken
connection is a failure, not a skip. No mocks of the Cypher or driver.
"""
import os
import uuid

import pytest

from core import graph, tenant


@pytest.fixture
def real_graph(monkeypatch):
    uri = os.environ.get("RAGLEAP_TEST_NEO4J_URI", "").strip()
    if not uri:
        pytest.skip("RAGLEAP_TEST_NEO4J_URI is not configured")
    password = os.environ.get("RAGLEAP_TEST_NEO4J_PASSWORD", "")
    assert password, "RAGLEAP_TEST_NEO4J_PASSWORD is required"
    assert graph.GraphDatabase is not None, "Install the Neo4j Python driver"
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setattr(graph, "NEO4J_URI", uri)
    monkeypatch.setattr(graph, "NEO4J_USER", os.environ.get("RAGLEAP_TEST_NEO4J_USER", "neo4j"))
    monkeypatch.setattr(graph, "NEO4J_PASSWORD", password)
    svc = graph.GraphService()
    assert svc.driver is not None
    try:
        svc.driver.verify_connectivity()
        assert svc.driver.get_server_info().agent.startswith("Neo4j/5.")
        assert svc.health_check()
        yield svc
    finally:
        svc.close()


@pytest.fixture
def sample(real_graph):
    # Random tenant labels, document IDs and all-letter entity names. The
    # shared document ID and entity name are deliberately reused in each
    # tenant, to catch an accidentally unscoped MERGE or lookup.
    uid = uuid.uuid4().hex
    prefix = "RG" + uid.translate(str.maketrans("0123456789", "ABCDEFGHIJ")).upper()
    a, b = "pytest-graph-" + uid + "-a", "pytest-graph-" + uid + "-b"
    doc, extra = uid + "-doc", uid + "-extra"
    shared, only_a, only_b, only_default, orphan = (
        prefix + suffix for suffix in ("SHARED", "ALPHA", "BETA", "DEFAULT", "ORPHAN")
    )
    names = [shared, only_a, only_b, only_default, orphan]
    try:
        for who, marker in ((a, only_a), (b, only_b), (tenant.DEFAULT_TENANT, only_default)):
            with tenant.use_tenant(who):
                result = real_graph.upsert_document_graph(
                    doc, who, [{"text": shared + " and " + marker}]
                )
                assert result["success"], result
                assert result["entities_indexed"] == 2
                assert result["relationships_indexed"] == 1
        yield a, b, doc, extra, shared, only_a, only_b, only_default, orphan
    finally:
        # Independent cleanup, including on a failed assertion. Never
        # delete all plain-label nodes: only the randomized test records.
        # These interpolated labels contain only generated hex and dashes.
        with real_graph.driver.session() as session:
            for who in (a, b):
                for label in ("Document__", "Entity__"):
                    session.run("MATCH (n:`" + label + who + "`) DETACH DELETE n").consume()
            session.run("MATCH (n:Document) WHERE n.id IN $ids DETACH DELETE n",
                        ids=[doc, extra]).consume()
            session.run("MATCH (n:Entity) WHERE n.name IN $names DETACH DELETE n",
                        names=names).consume()


def _assert_view(svc, who, doc, shared, marker, foreign):
    with tenant.use_tenant(who):
        found = svc.find_documents_by_entities([shared])
        assert [(row["document_id"], row["document_name"]) for row in found] == [(doc, who)]
        assert svc.find_documents_by_entities([marker])[0]["document_id"] == doc
        assert svc.find_documents_by_entities(foreign) == []
        related = {row["entity_name"] for row in svc.search_related_entities([shared], max_depth=2)}
        assert marker in related
        assert not related.intersection(foreign)


def _label_count(svc, label):
    # Labels are parameters here, independent of GraphService._labels.
    with svc.driver.session() as session:
        return session.run("MATCH (n) WHERE $label IN labels(n) RETURN count(n) AS n",
                           label=label).single()["n"]


def _assert_erased(svc, who, shared):
    for label in ("Document__", "Entity__"):
        assert _label_count(svc, label + who) == 0
    with tenant.use_tenant(who):
        assert svc.find_documents_by_entities([shared]) == []
        assert svc.search_related_entities([shared]) == []


def test_real_tenant_graph_isolation_and_delete(real_graph, sample, monkeypatch):
    a, b, doc, extra, shared, only_a, only_b, only_default, orphan = sample
    for who, marker, foreign in (
        (a, only_a, [only_b, only_default]),
        (b, only_b, [only_a, only_default]),
        (tenant.DEFAULT_TENANT, only_default, [only_a, only_b]),
    ):
        _assert_view(real_graph, who, doc, shared, marker, foreign)
    for who in (a, b):
        assert _label_count(real_graph, "Document__" + who) == 1
        assert _label_count(real_graph, "Entity__" + who) == 2

    with tenant.use_tenant(a):
        result = real_graph.upsert_document_graph(
            extra, "extra", [{"text": shared + " and " + orphan}]
        )
        assert result["success"], result
        deleted = real_graph.delete_document_graph(extra)
        assert deleted["success"] and deleted["entities_removed"] == 1
        assert real_graph.find_documents_by_entities([orphan]) == []

    _assert_view(real_graph, a, doc, shared, only_a, [only_b, only_default, orphan])
    with tenant.use_tenant(tenant.DEFAULT_TENANT):
        assert not real_graph.delete_tenant_graph()["success"]
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "false")
    with tenant.use_tenant(a):
        assert not real_graph.delete_tenant_graph()["success"]
        assert real_graph.find_documents_by_entities([shared])[0]["document_name"] == tenant.DEFAULT_TENANT
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")

    with tenant.use_tenant(a):
        assert real_graph.delete_tenant_graph() == {
            "success": True, "skipped": False, "nodes_removed": 3,
        }
        assert real_graph.delete_tenant_graph() == {
            "success": True, "skipped": False, "nodes_removed": 0,
        }
    _assert_erased(real_graph, a, shared)
    _assert_view(real_graph, b, doc, shared, only_b, [only_a, only_default])
    _assert_view(real_graph, tenant.DEFAULT_TENANT, doc, shared, only_default, [only_a, only_b])


def test_real_graph_in_tenant_erase_path(real_graph, sample, monkeypatch, tmp_path):
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("DATABASE_URL is required for the full tenant erase path")
    from core import tenant_data, tenants

    a, b, doc, _, shared, only_a, only_b, only_default, _ = sample
    monkeypatch.setenv("OFFICE_FILES_DIR", str(tmp_path / "office"))
    monkeypatch.setattr(graph, "graph_service", real_graph)
    tenants.create(a, "Synthetic graph test tenant")
    try:
        tenants.set_status(a, "suspended")
        proof = tenant_data.erase_tenant(a, "erase " + a)
        assert proof["complete"], proof
        assert proof["steps"]["graph"] == "done"
        assert proof["steps"]["tenant_row"] == "done"
        _assert_erased(real_graph, a, shared)
        _assert_view(real_graph, b, doc, shared, only_b, [only_a, only_default])
        _assert_view(real_graph, tenant.DEFAULT_TENANT, doc, shared, only_default, [only_a, only_b])
    finally:
        # If the test failed before deleting the row, clean up only its
        # generated tenant (the fixture independently cleans graph nodes).
        conn = tenant_data._conn()
        try:
            cur = conn.cursor()
            cur.execute("SELECT ragleap_tenant_set_status(%s, 'suspended')", (a,))
            cur.execute("SELECT ragleap_tenant_delete(%s)", (a,))
            conn.commit()
        finally:
            conn.close()
        tenant.forget_status()
