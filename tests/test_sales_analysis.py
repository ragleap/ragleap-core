"""Sales analysis (#730): exact money, periods, growth, refunds, currencies, masking, caps, row numbers, route."""
import datetime
import time
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from core import api as api_module
from core import permissions as perm
from core import sales_analysis as sa

M = {"date": "Order Date", "amount": "Total"}


def _row(date, amount, product=None, customer=None, currency=None):
    r = {"Order Date": date, "Total": amount}
    if product is not None: r["Product"] = product
    if customer is not None: r["Email"] = customer
    if currency is not None: r["Currency"] = currency
    return r


def _ok(rows, **kw):
    out = sa.analyze(rows, kw.pop("mapping", M), **kw)
    assert out["ok"], out
    return out["result"]


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv("SALES_ANALYSIS_ENABLED", "true")


# ---- parsing ----

@pytest.mark.parametrize("raw,want", [
    ("1234.5", "1234.5"), ("1,234.50", "1234.50"), ("$1,234.50", "1234.50"), ("(12.00)", "-12.00"), ("12,50", "12.50"),
    ("-5", "-5"), ("-$5", "-5"), (7, "7"), (1.25, "1.25"), (" 3 ", "3"), ("1 234", "1234"),
    ("abc", None), ("", None), (None, None), (True, None), ("1,2,3", None), ("1e5", None), ("9" * 30, None),
    (float("nan"), None), ("1,", None), ("--5", None),
])
def test_amounts(raw, want):
    got = sa.parse_amount(raw)
    assert (got is None) if want is None else got == Decimal(want)


@pytest.mark.parametrize("raw,order,want", [
    ("2025-01-31", "ymd", datetime.date(2025, 1, 31)), ("2025-01-31T10:00:00Z", "ymd", datetime.date(2025, 1, 31)),
    ("2025-01-31 10:00:00", "ymd", datetime.date(2025, 1, 31)), ("2025/1/5", "ymd", datetime.date(2025, 1, 5)),
    ("31/12/2025", "ymd", None), ("31/12/2025", "dmy", datetime.date(2025, 12, 31)), ("12/31/2025", "mdy", datetime.date(2025, 12, 31)),
    ("2025-13-01", "ymd", None), ("", "ymd", None), ("tomorrow", "ymd", None), (None, "ymd", None), ("31/12/25", "dmy", None),
])
def test_dates(raw, order, want):
    assert sa.parse_date(raw, order) == want


@pytest.mark.parametrize("period,key", [("day", "2025-01-05"), ("week", "2025-W01"), ("month", "2025-01"), ("quarter", "2025-Q1"), ("year", "2025")])
def test_period_keys(period, key):
    assert sa._period_key(datetime.date(2025, 1, 5), period) == key


def test_the_iso_week_can_belong_to_the_next_year():
    assert sa._period_key(datetime.date(2024, 12, 30), "week") == "2025-W01"


# ---- the numbers ----

def test_money_is_exact_not_floating_point():
    res = _ok([_row("2025-10-01", "0.10"), _row("2025-10-02", "0.20")])
    assert res["total"] == "0.30" and res["average"] == "0.15" and res["periods"][0]["total"] == "0.30"


def test_totals_periods_growth_and_refunds():
    res = _ok([_row("2025-10-03", "$1,200.50"), _row("2025-10-15", "0.10"), _row("2025-11-02", "(50.00)"), _row("2025-11-09", "800")])
    assert res["total"] == "1950.60" and res["orders"] == 4 and res["refunds"] == {"count": 1, "total": "-50.00"}
    assert [(p["period"], p["total"]) for p in res["periods"]] == [("2025-10", "1200.60"), ("2025-11", "750.00")]
    assert res["growth"] == {"previous": "2025-10", "latest": "2025-11", "change": "-450.60", "percent": "-37.53"}
    assert res["chart"] == {"labels": ["2025-10", "2025-11"], "values": [1200.6, 750.0]}


def test_growth_from_zero_has_no_percent_and_one_period_has_no_growth():
    res = _ok([_row("2025-10-01", "0"), _row("2025-11-01", "5")])
    assert res["growth"]["percent"] is None and res["growth"]["change"] == "5.00"
    assert _ok([_row("2025-10-01", "5")])["growth"] is None


def test_top_products_and_customers_with_shares_and_source_rows():
    rows = [_row("2025-10-01", "100", "Widget", "ann@shop.com"), _row("2025-10-02", "50", "Gadget", "bob@mail.org"),
            _row("2025-10-03", "100", "Widget", "ann@shop.com"), _row("2025-10-04", "50", "Gadget", "cy@x.io")]
    res = _ok(rows, mapping={**M, "product": "Product", "customer": "Email"})
    assert res["top_products"][0] == {"name": "Widget", "total": "200.00", "orders": 2, "share_percent": "66.67", "rows": [1, 3]}
    assert res["top_products"][1]["rows"] == [2, 4]
    assert res["top_customers"][0]["name"] == "a***@s***.com" and res["top_customers"][0]["rows"] == [1, 3]
    assert res["largest_orders"][0] == {"row": 1, "amount": "100.00"}


def test_source_rows_are_limited_and_numbers_start_at_one():
    res = _ok([_row("2025-10-01", "1", "W") for _ in range(12)], mapping={**M, "product": "Product"})
    assert res["top_products"][0]["rows"] == [1, 2, 3, 4, 5] and res["top_products"][0]["orders"] == 12


def test_ties_are_ordered_by_name_so_the_result_is_stable():
    rows = [_row("2025-10-01", "10", "B"), _row("2025-10-02", "10", "A")]
    assert [t["name"] for t in _ok(rows, mapping={**M, "product": "Product"})["top_products"]] == ["A", "B"]


def test_columns_are_detected_when_not_named():
    res = _ok([{"order date": "2025-10-01", "Order_Total": "5", "item": "W", "Customer Email": "x@y.com"}], mapping={})
    assert res["columns"] == {"date": "order date", "amount": "Order_Total", "product": "item", "customer": "Customer Email"}


# ---- bad rows, currencies, privacy ----

def test_bad_rows_are_counted_and_skipped():
    res = _ok([_row("2025-10-01", "5"), _row("nope", "5"), _row("2025-10-02", "abc"), "junk", None])
    assert res["rows_total"] == 5 and res["rows_used"] == 1
    assert res["rows_skipped"] == {"bad_date": 1, "bad_amount": 1, "other_currency": 0, "not_a_row": 2}
    assert any("skipped" in n for n in res["notes"])


def test_the_date_order_decides_slash_dates():
    rows = [_row("31/12/2025", "5")]
    assert not sa.analyze(rows, M)["ok"]
    assert _ok(rows, date_order="dmy")["periods"][0]["period"] == "2025-12"


def test_mixed_currencies_need_a_choice():
    rows = [_row("2025-10-01", "10", currency="USD"), _row("2025-10-02", "5", currency="EUR")]
    out = sa.analyze(rows, M)
    assert not out["ok"] and "EUR, USD" in out["message"]
    res = _ok(rows, currency="eur")
    assert res["total"] == "5.00" and res["currency"] == "EUR" and res["rows_skipped"]["other_currency"] == 1


def test_customers_are_masked_by_default_and_can_be_shown():
    rows = [_row("2025-10-01", "5", customer="ann@shop.com")]
    m = {**M, "customer": "Email"}
    assert _ok(rows, mapping=m)["top_customers"][0]["name"] == "a***@s***.com"
    assert _ok(rows, mapping=m, mask_customers=False)["top_customers"][0]["name"] == "ann@shop.com"
    assert sa.mask("Ann Smith") == "An***" and sa.mask("") == "" and sa.mask("a@b") == "a***@b***"


def test_a_secret_looking_column_is_refused():
    rows = [{"d": "2025-01-01", "a": "1", "api_token": "x"}]
    for role in ("customer", "product"):
        out = sa.analyze(rows, {"date": "d", "amount": "a", role: "api_token"})
        assert not out["ok"] and "secret" in out["message"]


@pytest.mark.parametrize("col,secret", [
    ("shipping_date", False), ("discount", False), ("hashtag", False), ("order_total", False), ("Order Date", False),
    ("PIN", True), ("Password", True), ("api_key", True), ("credit_card_number", True), ("salt", True), ("customer_ssn", True),
    ("access-token", True), ("password_hash", True), ("Private Key", True),
])
def test_what_looks_like_a_secret(col, secret):
    assert sa._sensitive(col) is secret


@pytest.mark.parametrize("mapping", [{"date": ""}, {"nope": "x"}, {"date": 5}, "x"])
def test_a_bad_mapping_is_refused(mapping):
    assert not sa.analyze([_row("2025-10-01", "5")], mapping)["ok"]


def test_a_mapped_column_that_does_not_exist_is_refused():
    out = sa.analyze([_row("2025-10-01", "5")], {"date": "Order Date", "amount": "Nope"})
    assert not out["ok"] and "does not exist" in out["message"]


def test_missing_columns_and_empty_data_and_bad_options():
    assert "date column" in sa.analyze([{"x": 1}], {})["message"]
    assert not sa.analyze([], M)["ok"] and not sa.analyze("x", M)["ok"] and not sa.analyze(None, M)["ok"]
    assert not sa.analyze([_row("2025-10-01", "5")], M, period="decade")["ok"]
    assert not sa.analyze([_row("2025-10-01", "5")], M, date_order="xyz")["ok"]
    assert "No row had a usable" in sa.analyze([_row("x", "y")], M)["message"]


def test_limits(monkeypatch):
    monkeypatch.setattr(sa, "MAX_ROWS", 3)
    assert "more than 3 rows" in sa.analyze([_row("2025-10-01", "1")] * 4, M)["message"]
    monkeypatch.undo()
    rows = [_row("2025-10-01", "1", f"P{i}") for i in range(30)]
    m = {**M, "product": "Product"}
    assert len(_ok(rows, mapping=m, top_n=100)["top_products"]) == sa.MAX_TOP
    assert len(_ok(rows, mapping=m, top_n=0)["top_products"]) == 1
    assert len(_ok(rows, mapping=m, top_n="x")["top_products"]) == 5
    assert len(_ok(rows, mapping=m, top_n=True)["top_products"]) == 5


def test_long_text_is_capped_and_never_raises():
    res = _ok([_row("2025-10-01", "5", "x" * 500)], mapping={**M, "product": "Product"})
    assert len(res["top_products"][0]["name"]) == sa.STR_CAP
    assert not sa.analyze([{"Order Date": object(), "Total": object()}], M)["ok"]


def test_hostile_input_is_fast():
    t0 = time.time()
    sa.analyze([_row("2025-10-01", "9" * 5000 + ",")] * 2000, M)
    sa.parse_amount("1," * 5000)
    sa.parse_date("1-" * 5000)
    assert time.time() - t0 < 3


# ---- the route ----

class FakeConnector:
    def __init__(self, rows, boom=False):
        self.rows, self.calls, self.boom = rows, [], boom

    def fetch_data(self, user_identifier=None):
        self.calls.append(user_identifier)
        if self.boom:
            raise RuntimeError("secret detail")
        return self.rows

    def __getattr__(self, name):
        raise AssertionError("the analysis may only call fetch_data, not " + name)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "")
    return TestClient(api_module.app)


def _wire(monkeypatch, connector, found=True):
    monkeypatch.setattr(api_module.integrations_service, "get_data_source", lambda i: object() if found else None)
    monkeypatch.setattr(api_module, "get_connector", lambda s: connector)


def test_the_route_is_admin_only_and_needs_the_key(monkeypatch):
    assert perm.required_role("POST", "/integrations/{data_source_id}/sales-analysis") == "admin"
    assert not perm.allows("operator", "admin")
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "s3cret")
    assert TestClient(api_module.app).post("/integrations/x/sales-analysis", json={}).status_code == 401


def test_the_route_is_off_by_default(client, monkeypatch):
    monkeypatch.delenv("SALES_ANALYSIS_ENABLED")
    assert client.post("/integrations/x/sales-analysis", json={}).status_code == 404


def test_the_route_reads_only_and_returns_the_analysis(client, monkeypatch):
    fake = FakeConnector([_row("2025-10-01", "10"), _row("2025-11-01", "20")])
    _wire(monkeypatch, fake)
    r = client.post("/integrations/abc/sales-analysis", json={"mapping": M})
    assert r.status_code == 200 and r.json()["total"] == "30.00" and r.json()["growth"]["change"] == "10.00"
    assert fake.calls == [None]                       # one read of everything, nothing else touched


def test_the_route_errors_are_fixed_texts(client, monkeypatch):
    _wire(monkeypatch, FakeConnector([]), found=False)
    assert client.post("/integrations/abc/sales-analysis", json={}).status_code == 404
    _wire(monkeypatch, FakeConnector([], boom=True))
    r = client.post("/integrations/abc/sales-analysis", json={})
    assert r.status_code == 502 and "secret" not in r.text
    _wire(monkeypatch, FakeConnector([{"x": 1}]))
    r = client.post("/integrations/abc/sales-analysis", json={})
    assert r.status_code == 400 and "date column" in r.json()["detail"]
