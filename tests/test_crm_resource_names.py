"""
Boardy (after #1793): the CRM connectors passed an owner-written resource name raw to getattr on a vendor SDK. The name is validated against
the set each connector supports (the same lists introspect_schema offers) and anything else fails with a named error. The SDKs are faked:
no network, no vendor library needed.
"""
from types import SimpleNamespace

import pytest

from core.integrations import crm_connectors as c


def _ds(name):
    return SimpleNamespace(query_template=name, api_endpoint="shop.example.com", api_key="x", api_headers=None, connection_string=None)


class _Item:
    def to_dict(self):
        return {"id": 1}


class _Resource:
    calls = []

    @classmethod
    def find(cls, limit=0):
        cls.calls.append(cls.__name__)
        return [_Item()]


def _shopify():
    ns = SimpleNamespace(Order=type("Order", (_Resource,), {}), Product=type("Product", (_Resource,), {}),
                         Webhook=type("Webhook", (_Resource,), {}), ScriptTag=type("ScriptTag", (_Resource,), {}), os=__import__("os"))
    return ns


class _Api:
    def __init__(self, tag):
        self.basic_api = SimpleNamespace(get_page=lambda limit=0: (_Resource.calls.append(tag), SimpleNamespace(results=[_Item()]))[1])


def _hubspot():
    crm = SimpleNamespace(contacts=_Api("contacts"), deals=_Api("deals"), owners=_Api("owners"), imports=_Api("imports"))
    return SimpleNamespace(crm=crm)


@pytest.fixture(autouse=True)
def reset():
    _Resource.calls.clear()


def _shopify_connector(name, monkeypatch):
    conn = c.ShopifyConnector(_ds(name))
    monkeypatch.setattr(conn, "_setup_session", lambda: _shopify())
    return conn


def _hubspot_connector(name, monkeypatch):
    conn = c.HubSpotConnector(_ds(name))
    monkeypatch.setattr(conn, "_get_client", lambda: _hubspot())
    return conn


@pytest.mark.parametrize("name", ["Order", "Product"])
def test_a_supported_shopify_resource_is_read(monkeypatch, name):
    assert _shopify_connector(name, monkeypatch).fetch_data() == [{"id": 1}]
    assert _Resource.calls == [name]


def test_the_default_shopify_resource_is_still_order(monkeypatch):
    assert _shopify_connector(None, monkeypatch).fetch_data() == [{"id": 1}] and _Resource.calls == ["Order"]
    assert _shopify_connector("  ", monkeypatch).fetch_data() == [{"id": 1}] and _Resource.calls == ["Order", "Order"]


@pytest.mark.parametrize("name", ["Webhook", "ScriptTag", "os", "__class__", "__dict__", "ShopifyResource", "order", "Orders", "Order.find", "../x", "Nope"])
def test_anything_else_is_refused_before_it_is_looked_up_on_the_sdk(monkeypatch, name):
    conn = _shopify_connector(name, monkeypatch)
    with pytest.raises(c.UnsupportedResource) as e:
        conn.fetch_data()
    assert "supported: Order, Product" in str(e.value) and _Resource.calls == []


@pytest.mark.parametrize("name", ["contacts", "deals"])
def test_a_supported_hubspot_object_is_read(monkeypatch, name):
    assert _hubspot_connector(name, monkeypatch).fetch_data() == [{"id": 1}]
    assert _Resource.calls == [name]


def test_the_default_hubspot_object_is_still_contacts(monkeypatch):
    assert _hubspot_connector(None, monkeypatch).fetch_data() == [{"id": 1}] and _Resource.calls == ["contacts"]


@pytest.mark.parametrize("name", ["owners", "imports", "associations", "__class__", "Contacts", "contacts.basic_api", "nope"])
def test_any_other_hubspot_name_is_refused(monkeypatch, name):
    with pytest.raises(c.UnsupportedResource):
        _hubspot_connector(name, monkeypatch).fetch_data()
    assert _Resource.calls == []


def test_the_refusal_is_loud_not_an_empty_list_and_carries_no_secret(monkeypatch):
    with pytest.raises(c.UnsupportedResource) as e:
        _hubspot_connector("nope", monkeypatch).fetch_data()
    text = str(e.value)
    assert "x" != text and "api_key" not in text and "supported: contacts, companies, deals, tickets, products, line_items" in text
    long = _hubspot_connector("n" * 500, monkeypatch)
    with pytest.raises(c.UnsupportedResource) as e2:
        long.fetch_data()
    assert len(str(e2.value)) < 300


def test_the_lists_are_what_introspect_schema_offers_so_there_is_one_source():
    assert [t["name"] for t in c.HubSpotConnector(_ds(None)).introspect_schema()["tables"]] == list(c.HUBSPOT_OBJECTS)
    assert [t["name"] for t in c.ShopifyConnector(_ds(None)).introspect_schema()["tables"]] == list(c.SHOPIFY_RESOURCES)


def test_no_connector_in_the_package_passes_a_configured_name_raw_to_getattr():
    import ast
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bad = []
    for d, _dirs, files in os.walk(os.path.join(root, "core", "integrations")):
        for f in files:
            if not f.endswith(".py"):
                continue
            tree = ast.parse(open(os.path.join(d, f), encoding="utf-8").read())
            for n in ast.walk(tree):
                if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "getattr" and len(n.args) >= 2 and not isinstance(n.args[1], ast.Constant):
                    arg = n.args[1]
                    # allowed shape: the second argument is the result of _checked_resource(...)
                    if not (isinstance(arg, ast.Call) and getattr(arg.func, "id", "") == "_checked_resource"):
                        bad.append("%s:%d" % (f, n.lineno))
    assert not bad, bad
