"""Learning keeps no copy of document text in the business profile or role memory."""
import pytest

from core import document_store
from core.employees import learning, memory, profile
from core.employees._db import get_connection

MARKER = "zz-learn-marker-4471"
OLD = "BUSINESS\n\nFROM UPLOADED DOCUMENTS:\nold copied text " + MARKER


def run(sql, *args):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(sql, args)
        rows = cur.fetchall() if cur.description else []
        conn.commit()
        return rows
    finally:
        conn.close()


@pytest.fixture
def document(monkeypatch):
    monkeypatch.setattr(memory, "EmbeddingService", lambda: type("NoEmbeddings", (), {"embed_text": lambda self, text: None})())
    doc = run("INSERT INTO documents (filename) VALUES (%s) RETURNING id", "zz-learn.txt")[0][0]
    run("INSERT INTO chunks (document_id, document_name, chunk_index, text) VALUES (%s, %s, 0, %s)", doc, "zz-learn.txt", "Secret price list " + MARKER)
    profile.get_profile()
    run("UPDATE business_profile SET description = %s", "A test shop that sells test things.")
    yield str(doc)
    run("DELETE FROM documents WHERE id = %s", doc)
    run("DELETE FROM employee_memory WHERE source = 'auto_learn'")
    run("UPDATE business_profile SET description = '', auto_learned_profile = ''")


def copies():
    return (run("SELECT count(*) FROM business_profile WHERE auto_learned_profile LIKE %s", "%" + MARKER + "%")[0][0]
            + run("SELECT count(*) FROM employee_memory WHERE text_content LIKE %s OR summary LIKE %s",
                  "%" + MARKER + "%", "%" + MARKER + "%")[0][0])


def test_learning_copies_no_document_text_and_deleting_leaves_none(document):
    learning.auto_learn_from_all()
    assert run("SELECT count(*) FROM employee_memory WHERE source = 'auto_learn'")[0][0] == 1     # it did learn
    assert copies() == 0
    assert document_store.delete_document(document) is True
    assert copies() == 0


def cleanup_statements():
    sql = open("db/schema.sql", encoding="utf-8").read()
    return [line for line in sql.splitlines() if line.startswith(("UPDATE", "DELETE")) and "FROM UPLOADED DOCUMENTS:" in line]


def test_the_schema_removes_old_copies_and_nothing_else(document):
    profile.get_profile()
    run("UPDATE business_profile SET auto_learned_profile = %s", OLD)
    insert = "INSERT INTO employee_memory (text_content, summary, source, content_hash) VALUES (%s, %s, %s, %s)"
    run(insert, OLD, OLD[:150], "auto_learn", "zz000001")
    run(insert, "an owner note that stays", "note", "owner", "zz000002")
    statements = cleanup_statements()
    assert len(statements) == 2
    for _ in range(2):                                        # safe to apply again
        for statement in statements:
            run(statement.rstrip(";").replace("%", "%%"))
    assert copies() == 0
    assert run("SELECT count(*) FROM employee_memory WHERE content_hash = 'zz000002'")[0][0] == 1
    run("DELETE FROM employee_memory WHERE content_hash = 'zz000002'")
