"""
Report templates (#729, third part): ready-made outlines for the office file tool.

A template is data plus a small builder. render(template_id, values) fills it in and returns an outline in exactly the
format create_office_file takes (kind, title, blocks / sheets / slides). It builds NO file and sends nothing: the person
(or an agent) passes the outline to create_office_file, which goes through the approval gate like any other action.
Every value is cleaned and capped, and the finished outline is checked with the same validator the file tool uses, so a
template can never produce something the file tool would refuse for size or shape. Opt-in: REPORT_TEMPLATES_ENABLED=true.
Error texts are fixed strings. Plain text and a bounded numeric sales chart: no links, no formulas.
"""
import json
import os
import re

MAX_TEXT = 200
MAX_LINES = 12
MAX_LINE = 200

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def enabled() -> bool:
    from core import settings
    return settings.flag("REPORT_TEMPLATES_ENABLED")


def _f(name, label, kind="text", required=False):
    return {"name": name, "label": label, "kind": kind, "required": required}


def _section(heading, lines):
    return [{"type": "heading", "level": 2, "text": heading}, {"type": "bullets", "items": lines}] if lines else []


def _meeting(v):
    blocks = []
    if v["date"]:
        blocks.append({"type": "paragraph", "text": "Date: " + v["date"]})
    for head, key in (("Attendees", "attendees"), ("Decisions", "decisions"), ("Action items", "actions")):
        blocks += _section(head, v[key])
    return {"kind": "docx", "title": v["title"], "blocks": blocks or [{"type": "paragraph", "text": v["title"]}]}


def _weekly(v):
    blocks = [{"type": "paragraph", "text": "Week: " + v["week"]}]
    for head, key in (("Done this week", "done"), ("Next week", "next"), ("Risks and blockers", "risks")):
        blocks += _section(head, v[key])
    return {"kind": "docx", "title": "Weekly status", "blocks": blocks}


def _sales(v):
    blocks = [{"type": "bullets", "items": v["summary"]}]
    if v["periods"]:
        pairs = [line.split("|") for line in v["periods"]]
        if any(len(p) != 2 for p in pairs):
            raise ValueError("bad period")
        blocks += [{"type": "sales_chart", "labels": [p[0].strip() for p in pairs],
                    "values": [p[1].strip() for p in pairs]}]
        blocks += [{"type": "table", "rows": [["Period", "Net sales"]] +
                    [[p[0].strip(), p[1].strip()] for p in pairs]}]
    blocks += _section("Notes", v["notes"])
    return {"kind": "docx", "title": v["title"] or "Sales report", "blocks": blocks}


def _project(v):
    slides = [{"title": v["project"], "bullets": [x for x in (v["goal"],) if x]}]
    if v["status"]:
        slides.append({"title": "Status", "bullets": [v["status"]]})
    if v["next_steps"]:
        slides.append({"title": "Next steps", "bullets": v["next_steps"]})
    return {"kind": "pptx", "title": v["project"], "slides": slides}


def _table(v):
    cols = [c.strip() for c in v["columns"].split(",") if c.strip()]
    return {"kind": "xlsx", "title": v["sheet"] or "Table", "sheets": [{"name": v["sheet"] or "Sheet1", "rows": [cols]}]}


TEMPLATES = {
    "sales-report": {"title": "Sales report", "kind": "docx", "build": _sales, "fields": [
        _f("title", "Report title"), _f("summary", "Sales summary, one per line", "lines", required=True),
        _f("periods", "Period | net sales (two decimal places), one per line", "lines"),
        _f("notes", "Notes, one per line", "lines")]},
    "meeting-notes": {"title": "Meeting notes", "kind": "docx", "build": _meeting, "fields": [
        _f("title", "Meeting title", required=True), _f("date", "Date"), _f("attendees", "Attendees, one per line", "lines"),
        _f("decisions", "Decisions, one per line", "lines"), _f("actions", "Action items, one per line", "lines")]},
    "weekly-status": {"title": "Weekly status report", "kind": "docx", "build": _weekly, "fields": [
        _f("week", "Week (for example 1 to 5 December)", required=True), _f("done", "Done this week, one per line", "lines"),
        _f("next", "Next week, one per line", "lines"), _f("risks", "Risks and blockers, one per line", "lines")]},
    "project-summary": {"title": "Project summary slides", "kind": "pptx", "build": _project, "fields": [
        _f("project", "Project name", required=True), _f("goal", "Goal"), _f("status", "Status"),
        _f("next_steps", "Next steps, one per line", "lines")]},
    "table-starter": {"title": "Table with column headers", "kind": "xlsx", "build": _table, "fields": [
        _f("sheet", "Sheet name"), _f("columns", "Column names, separated by commas", required=True)]},
}


def listing() -> list:
    """What a screen needs: id, title, kind and the fields. No code, no secrets."""
    return [{"id": tid, "title": t["title"], "kind": t["kind"], "fields": [dict(f) for f in t["fields"]]}
            for tid, t in TEMPLATES.items()]


def _clean_text(value):
    return _CONTROL.sub("", value).strip() if isinstance(value, str) else None


def _clean_lines(value):
    if isinstance(value, list):
        parts = value
    elif isinstance(value, str):
        parts = value.splitlines()
    else:
        return None
    lines = []
    for p in parts:
        p = _clean_text(p)
        if p is None:
            return None
        if p:
            lines.append(p)
    return lines


def render(template_id, values) -> dict:
    """{"ok": True, "kind", "spec", "content"} or {"ok": False, "status": 400|404, "message": fixed text}. Never raises."""
    t = TEMPLATES.get(template_id) if isinstance(template_id, str) else None
    if t is None:
        return {"ok": False, "status": 404, "message": "No such template."}
    if not isinstance(values, dict) or set(values) - {f["name"] for f in t["fields"]}:
        return {"ok": False, "status": 400, "message": "The values are not valid for this template."}
    clean = {}
    for f in t["fields"]:
        raw = values.get(f["name"], "" if f["kind"] == "text" else [])
        if f["kind"] == "text":
            val = _clean_text(raw)
            bad = val is None or len(val) > MAX_TEXT
        else:
            val = _clean_lines(raw)
            bad = val is None or len(val) > MAX_LINES or any(len(x) > MAX_LINE for x in val)
        if bad:
            return {"ok": False, "status": 400, "message": f"The field '{f['label']}' is not valid or is too long."}
        if f["required"] and not val:
            return {"ok": False, "status": 400, "message": f"The field '{f['label']}' is required."}
        clean[f["name"]] = val
    try:
        from core import office_files
        content = json.dumps(t["build"](clean), separators=(",", ":"), ensure_ascii=False)
        office_files.parse_spec(content)            # the same checks the file tool applies
    except Exception:
        return {"ok": False, "status": 400, "message": "The result is too long or not valid. Shorten the values."}
    return {"ok": True, "kind": t["kind"], "spec": json.loads(content), "content": content}
