"""Opt-in deterministic scheduled sales reports. No LLM, no direct sends."""
import json
import uuid

from core import office_files, report_templates, sales_analysis, settings

PREFIX = "sales-report:"
OPTIONS = {"source_id", "mapping", "period", "currency", "date_order"}


def is_report(prompt):
    return isinstance(prompt, str) and prompt.startswith(PREFIX)


def parse_options(prompt):
    try:
        if not is_report(prompt) or len(prompt) > 4000:
            raise ValueError
        opts = json.loads(prompt[len(PREFIX):])
        if not isinstance(opts, dict) or set(opts) - OPTIONS:
            raise ValueError
        source_id = str(uuid.UUID(opts["source_id"]))
        mapping = opts.get("mapping", {})
        if (not isinstance(mapping, dict) or set(mapping) - set(sales_analysis.CANDIDATES)
                or any(not isinstance(v, str) or not v or len(v) > 200 for v in mapping.values())):
            raise ValueError
        period, order = opts.get("period", "month"), opts.get("date_order", "ymd")
        currency = opts.get("currency", "")
        if (period not in sales_analysis.PERIODS or order not in sales_analysis.DATE_ORDERS
                or not isinstance(currency, str) or len(currency) > 8
                or (currency and (not currency.isascii() or not currency.isalpha()))):
            raise ValueError
        return dict(source_id=source_id, mapping=mapping, period=period, currency=currency, date_order=order)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise ValueError("invalid sales report configuration") from None


def build(rows, opts):
    """Analyze an immutable snapshot and return the same exact values in summary and Word outline."""
    out = sales_analysis.analyze(rows, opts["mapping"], opts["period"], currency=opts["currency"],
                                 date_order=opts["date_order"], mask_customers=True)
    if not out["ok"]:
        return out
    r = out["result"]
    currency = r["currency"] or "currency unspecified"
    # Only accept a currency label, not arbitrary source text.
    if r["currency"] and (not currency.isascii() or not currency.isalpha()):
        return {"ok": False, "message": "Invalid source currency."}
    summary = [
        "Net sales: " + r["total"] + " " + currency,
        "Rows used: %d / %d (orders as counted by the analysis)" % (r["rows_used"], r["rows_total"]),
        "Average: " + r["average"] + " " + currency,
        "Refunds: %d rows, %s %s" % (r["refunds"]["count"], r["refunds"]["total"], currency),
        "Skipped rows: %d" % sum(r["rows_skipped"].values()),
    ]
    if r["growth"]:
        g = r["growth"]
        summary.append("Change %s to %s: %s %s (%s)" % (g["previous"], g["latest"], g["change"], currency,
                       g["percent"] + "%" if g["percent"] is not None else "percent undefined"))
    periods = [p["period"] + " | " + p["total"] for p in r["periods"][-office_files.MAX_CHART_POINTS:]]
    notes = ["Latest period may be incomplete.", "Chart and table show at most the latest 12 available periods.",
             "Totals cover all usable returned rows; this is a snapshot, not a live stream.",
             "Skipped: " + ", ".join("%s=%d" % (k, v) for k, v in r["rows_skipped"].items())]
    report = report_templates.render("sales-report", {"title": "Sales report (" + currency + ")",
                                    "summary": summary, "periods": periods, "notes": notes})
    if not report["ok"]:
        return report
    return {"ok": True, "summary": "\n".join(summary + notes), "content": report["content"]}


def run(trigger):
    """Read on each claimed run and submit independently gated owner/file actions."""
    try:
        if not (settings.flag("SCHEDULED_SALES_REPORTS_ENABLED") and sales_analysis.enabled()
                and report_templates.enabled() and office_files.enabled()):
            return {"status": "skipped", "result": "scheduled sales reports not enabled"}
        opts = parse_options(trigger["prompt"])
        from core import autonomy, tenant, tenant_guard
        tenant_guard.check(tenant.current_tenant())
        if autonomy.get_autonomy_settings()["mode"] == "off":
            return {"status": "skipped", "result": "autonomy off"}
        from core.integrations import service
        source = service.get_data_source(opts["source_id"], tenant_scoped=True)
        if source is None:
            return {"status": "error", "result": "sales source not found"}
        report = build(service.get_connector(source).fetch_data(None), opts)
        if not report["ok"]:
            return {"status": "error", "result": "sales report could not be built"}
        file = autonomy.execute_or_request(action_type="create_office_file", channel="office_file",
                                           target="", content=report["content"], role=trigger["role"], force_semi=True)
        if file.get("status") not in ("executed", "pending_approval"):
            return {"status": file.get("status", "error"), "file": file}
        notification = autonomy.execute_or_request(action_type="proactive_update", channel="notify_owner",
                                                   target="", content=report["summary"], role=trigger["role"], force_semi=True)
        return {"status": notification.get("status", "error"), "file": file, "notification": notification}
    except Exception:
        # Do not leak connector errors, rows or credentials.
        return {"status": "error", "result": "scheduled sales report failed"}
