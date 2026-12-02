"""
Sales analysis (#730): totals, periods, growth, top products and top customers from the rows of a connected data source.

Plain code does all the math, with exact decimals. No model writes or runs code here, and nothing is sent anywhere. The rows come
from a connector's read-only fetch_data (the route calls nothing else). Every number comes with the numbers of the source rows
behind it (1 = the first row as fetched), so a person can check it against the data. Customers are masked by default.

Opt-in: SALES_ANALYSIS_ENABLED=true. Limits: MAX_ROWS rows, a few dozen groups, short strings. Never raises.
"""
import datetime
import os
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

MAX_ROWS = 50000
MAX_TOP = 20
MAX_PERIODS = 120
SAMPLE_ROWS = 5
STR_CAP = 80
PERIODS = ("day", "week", "month", "quarter", "year")
DATE_ORDERS = ("ymd", "dmy", "mdy")

CANDIDATES = {
    "date": ("date", "order_date", "created_at", "created", "ordered_at", "timestamp", "processed_at", "closed_date", "close_date"),
    "amount": ("amount", "total", "order_total", "total_price", "revenue", "net_total", "grand_total", "subtotal", "sales", "price", "value"),
    "product": ("product", "product_name", "item", "sku", "title", "line_item", "service"),
    "customer": ("customer", "customer_name", "customer_email", "email", "client", "buyer", "account"),
    "currency": ("currency", "currency_code"),
}
SENSITIVE = ("password", "secret", "token", "api_key", "private_key", "credit_card", "ssn", "social_security", "cvv", "pin",
             "encryption_key", "salt", "hash")

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_PLAIN = re.compile(r"-?\d{1,18}(\.\d{1,8})?")
_THOUSANDS = re.compile(r"-?\d{1,3}(,\d{3}){1,6}(\.\d{1,8})?")
_COMMA_DECIMAL = re.compile(r"-?\d{1,18},\d{1,2}")
_DATE = re.compile(r"(\d{1,4})[-/.](\d{1,2})[-/.](\d{1,4})")
_CENT = Decimal("0.01")


def enabled() -> bool:
    return os.environ.get("SALES_ANALYSIS_ENABLED", "").strip().lower() == "true"


def _text(value, cap=STR_CAP) -> str:
    return _CONTROL.sub("", str(value if value is not None else "")).strip()[:cap]


def parse_amount(value):
    """An exact Decimal, or None. Understands 1234.5, 1,234.50, $1,234.50, (12.00) as -12, and 12,50. Never raises."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, Decimal)):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(value)) if value == value and abs(value) < 1e15 else None
    s = _text(value, 40)
    if not s:
        return None
    negative = s.startswith("(") and s.endswith(")")
    s = s.strip("()").replace(" ", "").lstrip("$€£₹")
    if s.startswith("-$") or s.startswith("-€"):
        s = "-" + s[2:]
    if _PLAIN.fullmatch(s):
        text = s
    elif _THOUSANDS.fullmatch(s):
        text = s.replace(",", "")
    elif _COMMA_DECIMAL.fullmatch(s):
        text = s.replace(",", ".")
    else:
        return None
    try:
        d = Decimal(text)
    except InvalidOperation:
        return None
    return -abs(d) if negative else d


def parse_date(value, order="ymd"):
    """A datetime.date, or None. ISO dates (2025-01-31, with an optional time) always work; other orders only as asked."""
    s = _text(value, 40)
    if not s:
        return None
    head = s.replace("T", " ").split(" ")[0]
    m = _DATE.fullmatch(head)
    if not m:
        return None
    a, b, c = (int(x) for x in m.groups())
    try:
        if len(m.group(1)) == 4:
            return datetime.date(a, b, c)
        if len(m.group(3)) != 4:
            return None
        return datetime.date(c, b, a) if order == "dmy" else datetime.date(c, a, b) if order == "mdy" else None
    except ValueError:
        return None


def _period_key(d, period):
    if period == "day":
        return d.isoformat()
    if period == "week":
        y, w, _ = d.isocalendar()
        return f"{y}-W{w:02d}"
    if period == "quarter":
        return f"{d.year}-Q{(d.month - 1) // 3 + 1}"
    if period == "year":
        return str(d.year)
    return f"{d.year}-{d.month:02d}"


def _money(d: Decimal) -> str:
    return str(d.quantize(_CENT, rounding=ROUND_HALF_UP))


def mask(value: str) -> str:
    """a***@d***.com for an email, the first two characters and *** for anything else."""
    v = _text(value)
    if "@" in v:
        local, _, domain = v.partition("@")
        tld = domain.rsplit(".", 1)[1] if "." in domain else ""
        return f"{local[:1]}***@{domain[:1]}***" + (f".{tld[:6]}" if tld else "")
    return v[:2] + "***" if v else ""


def detect_columns(rows) -> dict:
    keys = {}
    for r in rows[:50]:
        if isinstance(r, dict):
            for k in r:
                keys.setdefault(re.sub(r"[\s\-]+", "_", str(k).strip().lower()), str(k))      # "Order Date" -> order_date
    return {role: next((keys[n] for n in names if n in keys), None) for role, names in CANDIDATES.items()}


def _sensitive(col: str) -> bool:
    """A column name that looks like a secret. Whole words, so shipping_date is fine and api_token, PIN or password_hash are not."""
    tokens = [t for t in re.split(r"[^a-z0-9]+", col.lower()) if t]
    joined = "_".join(tokens)
    for p in SENSITIVE:
        if "_" in p:
            if p in joined:
                return True
        elif len(p) >= 5:
            if any(t == p or t.startswith(p) or t.endswith(p) for t in tokens):
                return True
        elif p in tokens:
            return True
    return False


def analyze(rows, mapping=None, period="month", top_n=5, currency="", date_order="ymd", mask_customers=True) -> dict:
    """{"ok": True, "result": {...}} or {"ok": False, "message": fixed text}. Never raises."""
    try:
        return _analyze(rows, mapping or {}, period, top_n, currency, date_order, mask_customers)
    except Exception:
        return {"ok": False, "message": "The analysis failed on this data."}


def _fail(message):
    return {"ok": False, "message": message}


def _analyze(rows, mapping, period, top_n, currency, date_order, mask_customers):
    if not isinstance(rows, list) or not rows:
        return _fail("There are no rows to analyze.")
    if len(rows) > MAX_ROWS:
        return _fail(f"There are more than {MAX_ROWS} rows. Filter the data at its source first.")
    if period not in PERIODS or date_order not in DATE_ORDERS or not isinstance(mapping, dict):
        return _fail("The period, the date order or the column mapping is not valid.")
    top_n = max(1, min(int(top_n), MAX_TOP)) if isinstance(top_n, int) and not isinstance(top_n, bool) else 5
    cols = detect_columns(rows)
    for role, col in mapping.items():
        if role not in CANDIDATES or not isinstance(col, str) or not col:
            return _fail("The column mapping is not valid.")
        cols[role] = col
    if not cols["date"] or not cols["amount"]:
        return _fail("A date column and an amount column are needed. Name them in the mapping.")
    first = next((r for r in rows if isinstance(r, dict)), {})
    for role, col in cols.items():
        if col and role in mapping and col not in first:
            return _fail("A mapped column does not exist in the data.")
        if col and _sensitive(col):
            return _fail("A column that looks like a secret cannot be used.")

    currencies = {}
    if cols["currency"]:
        for r in rows:
            c = _text(r.get(cols["currency"]), 8).upper() if isinstance(r, dict) else ""
            if c:
                currencies[c] = currencies.get(c, 0) + 1
    want = _text(currency, 8).upper()
    if len(currencies) > 1 and not want:
        return _fail("The rows have more than one currency (" + ", ".join(sorted(currencies)[:6]) + "). Name the one to analyze.")
    chosen = want or (next(iter(currencies)) if currencies else None)

    skipped = {"bad_date": 0, "bad_amount": 0, "other_currency": 0, "not_a_row": 0}
    total, orders, refunds_total, refunds_n = Decimal(0), 0, Decimal(0), 0
    by_period, by_product, by_customer, largest = {}, {}, {}, []

    def add(table, key, amount, n):
        e = table.setdefault(key, {"total": Decimal(0), "orders": 0, "rows": []})
        e["total"] += amount
        e["orders"] += 1
        if len(e["rows"]) < SAMPLE_ROWS:
            e["rows"].append(n)

    for n, r in enumerate(rows, start=1):
        if not isinstance(r, dict):
            skipped["not_a_row"] += 1
            continue
        if cols["currency"] and chosen and _text(r.get(cols["currency"]), 8).upper() not in ("", chosen):
            skipped["other_currency"] += 1
            continue
        d = parse_date(r.get(cols["date"]), date_order)
        if d is None:
            skipped["bad_date"] += 1
            continue
        amount = parse_amount(r.get(cols["amount"]))
        if amount is None:
            skipped["bad_amount"] += 1
            continue
        total += amount
        orders += 1
        if amount < 0:
            refunds_total += amount
            refunds_n += 1
        add(by_period, _period_key(d, period), amount, n)
        if cols["product"]:
            add(by_product, _text(r.get(cols["product"])) or "(none)", amount, n)
        if cols["customer"]:
            c = _text(r.get(cols["customer"])) or "(none)"
            add(by_customer, mask(c) if mask_customers and c != "(none)" else c, amount, n)
        largest.append((amount, n))
    if not orders:
        return _fail("No row had a usable date and amount. Check the column mapping and the date order.")

    def ranked(table):
        out = sorted(table.items(), key=lambda kv: (-kv[1]["total"], kv[0]))[:top_n]
        return [{"name": k, "total": _money(v["total"]), "orders": v["orders"],
                 "share_percent": _money(v["total"] * 100 / total) if total else None, "rows": v["rows"]} for k, v in out]

    keys = sorted(by_period)[-MAX_PERIODS:]
    periods = [{"period": k, "total": _money(by_period[k]["total"]), "orders": by_period[k]["orders"], "rows": by_period[k]["rows"]} for k in keys]
    growth = None
    if len(keys) >= 2:
        a, b = by_period[keys[-2]]["total"], by_period[keys[-1]]["total"]
        growth = {"previous": keys[-2], "latest": keys[-1], "change": _money(b - a),
                  "percent": _money((b - a) * 100 / abs(a)) if a else None}
    largest.sort(key=lambda t: (-t[0], t[1]))
    notes = ["Numbers are computed by code from the rows; row numbers start at 1 for the first row as fetched.",
             "The latest period may be incomplete."]
    if any(skipped.values()):
        notes.append("Some rows were skipped; see rows_skipped.")
    if mask_customers and cols["customer"]:
        notes.append("Customer names and emails are masked.")
    return {"ok": True, "result": {
        "columns": {k: v for k, v in cols.items() if v}, "currency": chosen, "period": period,
        "rows_total": len(rows), "rows_used": orders, "rows_skipped": skipped,
        "total": _money(total), "orders": orders, "average": _money(total / orders),
        "refunds": {"count": refunds_n, "total": _money(refunds_total)},
        "periods": periods, "growth": growth,
        "top_products": ranked(by_product) if cols["product"] else [],
        "top_customers": ranked(by_customer) if cols["customer"] else [],
        "largest_orders": [{"row": n, "amount": _money(a)} for a, n in largest[:SAMPLE_ROWS]],
        "chart": {"labels": [p["period"] for p in periods], "values": [float(by_period[k]["total"]) for k in keys]},
        "notes": notes}}
