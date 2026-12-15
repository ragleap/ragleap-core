"""Synthetic known-answer snapshots, real DOCX images, and scheduled gate checks."""
import json
import uuid
from io import BytesIO
from zipfile import ZipFile

import pytest
from PIL import Image
from core import office_files, scheduled_sales as ss

SOURCE = str(uuid.uuid4())
PROMPT = ss.PREFIX + json.dumps({"source_id": SOURCE, "period": "month", "currency": "INR"})
RETAIL = [
    {"date": "2026-11-01", "total": "1200.50", "currency": "INR", "email": "private@example.com"},
    {"date": "2026-11-03", "total": "799.50", "currency": "INR"},
    {"date": "2026-12-01", "total": "1500.00", "currency": "INR"},
    {"date": "2026-12-02", "total": "-200.00", "currency": "INR"},
]
SERVICES = [
    {"date": "2026-11-01", "total": "-100.00", "currency": "INR"},
    {"date": "2026-12-01", "total": "7500.25", "currency": "INR"},
    {"date": "2026-12-02", "total": "2499.75", "currency": "INR"},
    {"date": "bad", "total": "9", "currency": "INR"},
    {"date": "2026-12-02", "total": "25", "currency": "USD"},
]


@pytest.mark.parametrize("rows,total,values", [(RETAIL, "3300.00", ["2000.00", "1300.00"]),
                                              (SERVICES, "9900.00", ["-100.00", "10000.00"])])
def test_sales_snapshot_and_real_chart(rows, total, values, tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_FILES_ENABLED", "true")
    monkeypatch.setenv("OFFICE_FILES_DIR", str(tmp_path))
    report = ss.build(rows, ss.parse_options(PROMPT))
    assert report["ok"], report
    assert "Net sales: " + total + " INR" in report["summary"]
    assert "private@example.com" not in report["content"]
    spec = office_files.parse_spec(report["content"])
    chart = next(b for b in spec["blocks"] if b["type"] == "sales_chart")
    assert chart["values"] == values
    assert next(b for b in spec["blocks"] if b["type"] == "table")["rows"][1:] == [
        ["2026-11", values[0]], ["2026-12", values[1]]]
    result = office_files.create_office_file(report["content"])
    assert result.startswith("Office file created:"), result
    name = result.split("created: ")[1].split()[0]
    with ZipFile(office_files.resolve(name)) as z:
        images = [n for n in z.namelist() if n.startswith("word/media/")]
        assert len(images) == 1
        with Image.open(BytesIO(z.read(images[0]))) as img:
            assert img.format == "PNG" and img.width == 900
            img.verify()


@pytest.mark.parametrize("change", [{"source_id": "bad"}, {"mapping": []}, {"period": "bad"},
                                    {"currency": "INR/USD"}, {"mask_customers": False}])
def test_invalid_options(change):
    with pytest.raises(ValueError):
        ss.parse_options(ss.PREFIX + json.dumps({"source_id": SOURCE, **change}))


@pytest.mark.parametrize("block", [
    {"type": "sales_chart", "labels": ["2026-01"], "values": ["nan"]},
    {"type": "sales_chart", "labels": ["2026-01"], "values": ["1.00"], "url": "https://example.org/x"},
    {"type": "sales_chart", "labels": ["../../a"], "values": ["1.00"]},
    {"type": "sales_chart", "labels": ["2026-01"], "values": ["1.00", "2.00"]},
])
def test_chart_rejects_untrusted_shapes(block):
    with pytest.raises(office_files.Refused):
        office_files.parse_spec(json.dumps({"kind": "docx", "blocks": [block]}))


def test_schedule_reads_fresh_data_and_uses_only_approval_gate(monkeypatch):
    from core import autonomy, proactive_triggers as pt
    from core.integrations import service
    for flag in ("SALES_ANALYSIS_ENABLED", "REPORT_TEMPLATES_ENABLED", "OFFICE_FILES_ENABLED",
                 "SCHEDULED_SALES_REPORTS_ENABLED"):
        monkeypatch.setenv(flag, "true")
    calls, snapshots = [], iter([RETAIL, SERVICES])
    monkeypatch.setattr(pt, "_claim", lambda trigger: True)
    monkeypatch.setattr(autonomy, "get_autonomy_settings", lambda: {"mode": "full"})
    def source(source_id, *, tenant_scoped=False):
        assert source_id == SOURCE and tenant_scoped
        return object()
    class Connector:
        def fetch_data(self, arg):
            assert arg is None
            return next(snapshots)
    monkeypatch.setattr(service, "get_data_source", source)
    monkeypatch.setattr(service, "get_connector", lambda source: Connector())
    def gate(**kw):
        calls.append(kw)
        return {"status": "pending_approval"}
    monkeypatch.setattr(autonomy, "execute_or_request", gate)
    trigger = {"name": "test", "role": "researcher", "prompt": PROMPT}
    for _ in range(2):
        assert pt.run_trigger(trigger)["status"] == "pending_approval"
    assert [c["channel"] for c in calls] == ["office_file", "notify_owner"] * 2
    assert all(c["force_semi"] and c["target"] == "" for c in calls)
    assert "3300.00" in calls[1]["content"] and "9900.00" in calls[3]["content"]
    monkeypatch.delenv("SCHEDULED_SALES_REPORTS_ENABLED")
    assert pt.run_trigger(trigger)["status"] == "skipped"
    assert len(calls) == 4
