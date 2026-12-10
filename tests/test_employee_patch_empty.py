"""PATCH /employees/{role} with nothing to change is refused, and creates nothing."""
import os
import sys

import psycopg2
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import api  # noqa: E402

ROLE = "zz-empty-patch-role"


def _exists(role):
    conn = psycopg2.connect(os.environ["DATABASE_URL"])
    try:
        cur = conn.cursor()
        cur.execute("SELECT count(*) FROM employee_roles WHERE role = %s", (role,))
        return cur.fetchone()[0] == 1
    finally:
        conn.close()


def _drop(role):
    conn = psycopg2.connect(os.environ["DATABASE_URL"])
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM employee_roles WHERE role = %s", (role,))
        conn.commit()
    finally:
        conn.close()


@pytest.fixture()
def client():
    _drop(ROLE)
    yield TestClient(api.app)
    _drop(ROLE)


def test_an_empty_body_is_refused_and_creates_no_role(client):
    r = client.patch("/employees/%s" % ROLE, json={})
    assert r.status_code == 400
    assert r.json()["detail"] == "Nothing to change."
    assert not _exists(ROLE)


def test_a_body_with_only_nulls_is_also_refused(client):
    r = client.patch("/employees/%s" % ROLE, json={"display_name": None, "is_active": None})
    assert r.status_code == 400
    assert not _exists(ROLE)


def test_an_empty_body_on_an_existing_role_is_refused_and_keeps_it(client):
    assert client.patch("/employees/%s" % ROLE, json={"display_name": "Zed"}).status_code == 200
    r = client.patch("/employees/%s" % ROLE, json={})
    assert r.status_code == 400
    assert client.get("/employees/%s" % ROLE).json()["display_name"] == "Zed"


def test_a_real_change_still_creates_and_updates(client):
    r = client.patch("/employees/%s" % ROLE, json={"display_name": "A"})
    assert r.status_code == 200 and r.json()["display_name"] == "A"
    r = client.patch("/employees/%s" % ROLE, json={"is_active": False})
    assert r.status_code == 200 and r.json()["is_active"] is False


def test_an_empty_string_is_a_real_value_not_an_empty_body(client):
    assert client.patch("/employees/%s" % ROLE, json={"personality": "calm"}).status_code == 200
    r = client.patch("/employees/%s" % ROLE, json={"personality": ""})
    assert r.status_code == 200 and r.json()["personality"] == ""
