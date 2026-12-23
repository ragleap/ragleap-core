"""
Office file generator (#729): Word, Excel and PowerPoint files built from structured JSON.

No model-written code runs here. The model gives a small JSON spec (text and tables); this module
builds the file with python-docx, openpyxl and python-pptx, which are already in requirements.lock.
Only the gate may call create_office_file (the boundary scan lists it as an executor).

Safety rules, each with a test:
  * opt-in: OFFICE_FILES_ENABLED=true, off by default;
  * caps on spec size, blocks, tables, rows, columns, slides, sheets and string length, and a time cap
    (the build runs in a worker thread so the event loop is never blocked);
  * Excel: a cell text that starts with = + - @ (or a tab or CR) is stored as plain text, so no
    formula is ever created; no hyperlinks, external images, external links or macros in any format; only a bounded generated sales chart;
  * the file name is a uuid made here, never chosen by the model; the folder is fixed, private to the
    app and is not an ingest or file-access root;
  * disk: 16 MB per file, 100 MB for the folder, files older than 7 days are deleted.
Files live in the app container, so a redeploy removes them. That is acceptable for a 7-day hand-over.
Never raises: each answer is an ActionResult, which says whether a file was made, was not made, or may have been made.
"""
import concurrent.futures
import contextvars
from decimal import Decimal
from io import BytesIO
import json
import logging
import os
import re
import shutil
import tempfile
import time
import uuid

from core.action_result import ActionResult, done, not_run, unknown

logger = logging.getLogger(__name__)

KINDS = ("docx", "xlsx", "pptx")
CONTENT_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
NAME_RE = re.compile(r"[0-9a-f]{32}\.(docx|xlsx|pptx)")

MAX_SPEC_CHARS = 3500
MAX_BLOCKS = 200   # with the 3500 character spec cap a block count of 200 cannot be reached; kept as a second line of defence
MAX_TABLES = 10
MAX_CHART_POINTS = 12
_CHART_LABEL = re.compile(r"[0-9]{4}(?:-(?:[0-9]{2}(?:-[0-9]{2})?|W[0-9]{2}|Q[1-4]))?")
_CHART_VALUE = re.compile(r"-?[0-9]{1,24}\.[0-9]{2}")
MAX_ROWS = 500
MAX_COLS = 20
MAX_SHEETS = 10
MAX_SLIDES = 30
MAX_BULLETS = 12
MAX_STRING = 2000
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 100 * 1024 * 1024
MAX_AGE_SECONDS = 7 * 24 * 3600
TIME_CAP_SECONDS = 20

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
_EXT = {"docx": "docx", "xlsx": "xlsx", "pptx": "pptx"}   # the extension comes from this table, never from the spec text


_REASON = contextvars.ContextVar("office_refusal_reason", default="not accepted")


class Refused(Exception):
    """The spec is not acceptable. It carries no text: the reason is a fixed string kept by _refuse."""


def _refuse(reason: str):
    """Remember the (fixed, owner-safe) reason and stop. The reason never comes from an exception object."""
    _REASON.set(reason)
    raise Refused()


def enabled() -> bool:
    from core import settings
    return settings.flag("OFFICE_FILES_ENABLED")


def out_dir() -> str:
    """The fixed output folder (inside the container's temp area). OFFICE_FILES_DIR is owner configuration."""
    d = os.environ.get("OFFICE_FILES_DIR", "").strip() or os.path.join(tempfile.gettempdir(), "ragleap-office-files")
    from core import tenant
    if tenant.enabled() and tenant.current_tenant() != tenant.DEFAULT_TENANT:
        # Multi-tenant: one sub-folder per tenant. The id is checked (a-z, 0-9, dash), so it is a safe folder name.
        # The save, the size cap, the cleanup and the download all use this folder, so one tenant never sees another's files.
        d = os.path.join(d, tenant.current_tenant())
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


# ---------- spec checks ----------

def _s(value, what="text") -> str:
    """One cleaned string: control characters removed, length capped by refusing, never by cutting."""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        _refuse(f"{what} must be plain text")
    text = _CONTROL.sub("", str(value))
    if len(text) > MAX_STRING:
        _refuse(f"{what} is longer than {MAX_STRING} characters")
    return text


def _rows(rows, what="table") -> list:
    if not isinstance(rows, list) or not rows:
        _refuse(f"{what} needs a list of rows")
    if len(rows) > MAX_ROWS:
        _refuse(f"{what} has more than {MAX_ROWS} rows")
    out = []
    for r in rows:
        if not isinstance(r, list):
            _refuse(f"each row of {what} must be a list")
        if len(r) > MAX_COLS:
            _refuse(f"{what} has more than {MAX_COLS} columns")
        out.append([_s(c, "a cell") for c in r])
    return out


def _chart(block):
    """Only bounded, local numeric data; never accepts image bytes, URLs or paths."""
    labels, values = block.get("labels"), block.get("values")
    if (set(block) != {"type", "labels", "values"} or not isinstance(labels, list)
            or not isinstance(values, list) or not 1 <= len(labels) <= MAX_CHART_POINTS
            or len(labels) != len(values)):
        _refuse("invalid sales chart")
    if (not all(isinstance(s, str) and _CHART_LABEL.fullmatch(s) for s in labels)
            or not all(isinstance(s, str) and _CHART_VALUE.fullmatch(s) for s in values)
            or len(set(labels)) != len(labels)):
        _refuse("invalid sales chart")
    return {"type": "sales_chart", "labels": labels[:], "values": values[:]}


def parse_spec(content: str) -> dict:
    """The validated spec, or Refused. Nothing is built before every check has passed."""
    text = (content or "").strip()
    if not text:
        _refuse("empty")
    if len(text) > MAX_SPEC_CHARS:
        _refuse(f"the spec is longer than {MAX_SPEC_CHARS} characters")
    try:
        spec = json.loads(text)
    except Exception:
        _refuse("the spec is not valid JSON")
    if not isinstance(spec, dict):
        _refuse("the spec must be a JSON object")
    kind = spec.get("kind")
    if kind not in KINDS:
        _refuse("kind must be docx, xlsx or pptx")
    clean = {"kind": kind, "title": _s(spec.get("title"), "the title")}
    if kind == "docx":
        blocks = spec.get("blocks")
        if not isinstance(blocks, list) or not blocks:
            _refuse("a docx needs a list of blocks")
        if len(blocks) > MAX_BLOCKS:
            _refuse(f"more than {MAX_BLOCKS} blocks")
        out, tables, charts = [], 0, 0
        for b in blocks:
            if not isinstance(b, dict):
                _refuse("each block must be an object")
            t = b.get("type")
            if t == "heading":
                level = b.get("level", 1)
                if level not in (1, 2, 3):
                    _refuse("heading level must be 1, 2 or 3")
                out.append({"type": t, "level": level, "text": _s(b.get("text"))})
            elif t == "paragraph":
                out.append({"type": t, "text": _s(b.get("text"))})
            elif t == "bullets":
                items = b.get("items")
                if not isinstance(items, list) or not items or len(items) > MAX_ROWS:
                    _refuse("bullets need a list of items")
                out.append({"type": t, "items": [_s(i, "a bullet") for i in items]})
            elif t == "table":
                tables += 1
                if tables > MAX_TABLES:
                    _refuse(f"more than {MAX_TABLES} tables")
                out.append({"type": t, "rows": _rows(b.get("rows"))})
            elif t == "sales_chart":
                charts += 1
                if charts > 1:
                    _refuse("at most one sales chart")
                out.append(_chart(b))
            else:
                _refuse("block type must be heading, paragraph, bullets, table or sales_chart")
        clean["blocks"] = out
    elif kind == "xlsx":
        sheets = spec.get("sheets")
        if not isinstance(sheets, list) or not sheets:
            _refuse("an xlsx needs a list of sheets")
        if len(sheets) > MAX_SHEETS:
            _refuse(f"more than {MAX_SHEETS} sheets")
        out = []
        for i, sh in enumerate(sheets):
            if not isinstance(sh, dict):
                _refuse("each sheet must be an object")
            name = re.sub(r"[\[\]:*?/\\]", " ", _s(sh.get("name"), "a sheet name")).strip()[:31] or f"Sheet{i + 1}"
            out.append({"name": name, "rows": _rows(sh.get("rows"), "a sheet")})
        clean["sheets"] = out
    else:
        slides = spec.get("slides")
        if not isinstance(slides, list) or not slides:
            _refuse("a pptx needs a list of slides")
        if len(slides) > MAX_SLIDES:
            _refuse(f"more than {MAX_SLIDES} slides")
        out = []
        for sl in slides:
            if not isinstance(sl, dict):
                _refuse("each slide must be an object")
            bullets = sl.get("bullets", [])
            if not isinstance(bullets, list) or len(bullets) > MAX_BULLETS:
                _refuse(f"a slide has at most {MAX_BULLETS} bullets")
            out.append({"title": _s(sl.get("title"), "a slide title"),
                        "bullets": [_s(b, "a bullet") for b in bullets]})
        clean["slides"] = out
    return clean


# ---------- builders (no links, external images or formulas) ----------

def _sales_chart_png(block):
    """Render a small fixed-size PNG, with a zero baseline and exact value labels."""
    from PIL import Image, ImageDraw
    labels, texts = block["labels"], block["values"]
    values = [Decimal(v) for v in texts]
    low, high = min([Decimal(0)] + values), max([Decimal(0)] + values)
    span = high - low or Decimal(1)
    image = Image.new("RGB", (900, 55 + 36 * len(labels)), "white")
    draw = ImageDraw.Draw(image)
    draw.text((12, 12), "Net sales by period (latest periods)", fill="#172c46")
    def x(value):
        return 125 + int((value - low) * 465 / span)
    baseline = x(Decimal(0))
    draw.line((baseline, 36, baseline, image.height - 9), fill="#888888", width=2)
    for i, (label, text, value) in enumerate(zip(labels, texts, values)):
        y = 38 + 36 * i
        draw.text((12, y + 4), label, fill="#172c46")
        if value:
            end = x(value)
            draw.rectangle((min(baseline, end), y, max(baseline, end), y + 20),
                           fill="#b04a48" if value < 0 else "#287a9b")
        draw.text((610, y + 4), text, fill="#172c46")
    stream = BytesIO()
    image.save(stream, format="PNG")
    stream.seek(0)
    return stream


def _build_docx(spec, path):
    import docx
    d = docx.Document()
    if spec["title"]:
        d.add_heading(spec["title"], 0)
    for b in spec["blocks"]:
        if b["type"] == "heading":
            d.add_heading(b["text"], b["level"])
        elif b["type"] == "paragraph":
            d.add_paragraph(b["text"])
        elif b["type"] == "bullets":
            for i in b["items"]:
                d.add_paragraph(i, style="List Bullet")
        elif b["type"] == "sales_chart":
            from docx.shared import Inches
            d.add_picture(_sales_chart_png(b), width=Inches(6))
        else:
            rows = b["rows"]
            cols = max(len(r) for r in rows) or 1
            t = d.add_table(rows=len(rows), cols=cols)
            for ri, r in enumerate(rows):
                for ci, c in enumerate(r):
                    t.cell(ri, ci).text = c
    d.save(path)


def _build_xlsx(spec, path):
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for sh in spec["sheets"]:
        ws = wb.create_sheet(sh["name"])
        for ri, r in enumerate(sh["rows"], start=1):
            for ci, text in enumerate(r, start=1):
                cell = ws.cell(row=ri, column=ci)
                cell.value = text
                if text.startswith(_FORMULA_START):
                    cell.data_type = "s"   # plain text: a formula is never created
    wb.save(path)


def _build_pptx(spec, path):
    import pptx
    p = pptx.Presentation()
    for sl in spec["slides"]:
        slide = p.slides.add_slide(p.slide_layouts[1])
        slide.shapes.title.text = sl["title"]
        frame = slide.placeholders[1].text_frame
        frame.text = sl["bullets"][0] if sl["bullets"] else ""
        for b in sl["bullets"][1:]:
            frame.add_paragraph().text = b
    p.save(path)


_BUILDERS = {"docx": _build_docx, "xlsx": _build_xlsx, "pptx": _build_pptx}


# ---------- disk ----------

def cleanup(now=None) -> int:
    """Delete our files older than MAX_AGE_SECONDS. Returns how many were removed."""
    now = time.time() if now is None else now
    removed = 0
    d = out_dir()
    for name in os.listdir(d):
        p = os.path.join(d, name)
        try:
            if NAME_RE.fullmatch(name) and os.path.isfile(p) and now - os.path.getmtime(p) > MAX_AGE_SECONDS:
                os.remove(p)
                removed += 1
        except OSError:
            pass
    return removed


def _folder_bytes() -> int:
    d = out_dir()
    total = 0
    for name in os.listdir(d):
        if NAME_RE.fullmatch(name):
            try:
                total += os.path.getsize(os.path.join(d, name))
            except OSError:
                pass
    return total


def _safe_path(name):
    """The full path of a file name we made, or None. Strict name, normalised path, must stay inside the folder."""
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        return None
    base = os.path.realpath(out_dir())
    full = os.path.realpath(os.path.join(base, name))
    if not full.startswith(base + os.sep):
        return None
    return full


def resolve(name: str):
    """The full path of one of our existing files, or None. Only a name we made is accepted (no path, no dots)."""
    full = _safe_path(name)
    if full is None or not os.path.isfile(full):
        return None
    return full


# ---------- the executor the gate calls ----------

def create_office_file(content: str) -> ActionResult:
    """Build one file from a JSON spec. Returns a short result text. Never raises."""
    try:
        if not enabled():
            return not_run("Office file: refused (not enabled)", "not_enabled")
        spec = parse_spec(content)
        cleanup()
        if _folder_bytes() >= MAX_TOTAL_BYTES:
            return not_run("Office file: refused (the folder is full; files are deleted after 7 days)", "folder_full")
        name = uuid.uuid4().hex + "." + _EXT[spec["kind"]]
        path = _safe_path(name)
        if path is None:
            return not_run("Office file: failed", "unsafe_path")
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        build_dir = None
        try:
            # A timed-out Python thread cannot be stopped, so it must not write
            # directly to a path that the download endpoint can serve.
            build_dir = tempfile.TemporaryDirectory(prefix="ragleap-office-build-")
            build_path = os.path.join(build_dir.name, name)
            from core import tenant
            fut = pool.submit(tenant.bind(_BUILDERS[spec["kind"]]), spec, build_path)
            try:
                fut.result(timeout=TIME_CAP_SECONDS)
            except concurrent.futures.TimeoutError:
                # Transfer cleanup ownership to the callback; the worker may
                # still be writing to its private directory.
                fut.add_done_callback(
                    lambda _future, directory=build_dir: _cleanup_build_dir(directory))
                build_dir = None
                return unknown("Office file: refused (took too long)", "timed_out")

            size = os.path.getsize(build_path)
            if size > MAX_FILE_BYTES or _folder_bytes() + size > MAX_TOTAL_BYTES:
                return not_run("Office file: refused (too large)", "too_large")

            # Stage in the destination directory so the final rename remains
            # atomic even when OFFICE_FILES_DIR is on a different filesystem.
            fd, staging_path = tempfile.mkstemp(prefix=".office-publish-", dir=out_dir())
            os.close(fd)
            try:
                shutil.copyfile(build_path, staging_path)
                os.replace(staging_path, path)
            finally:
                _remove(staging_path)
        finally:
            pool.shutdown(wait=False)

            if build_dir is not None:
                _cleanup_build_dir(build_dir)

        if _folder_bytes() > MAX_TOTAL_BYTES:
            _remove(path)
            if os.path.lexists(path):
                return unknown("Office file: refused (too large)", "too_large")
            return not_run("Office file: refused (too large)", "too_large")
        return done(f"Office file created: {name} ({size // 1024 + 1} KB). The owner can download it from /office-files/{name}")
    except Refused:
        return not_run(f"Office file: refused ({_REASON.get()})", "refused_input")
    except Exception:  # never raises; a partly written file can remain
        logger.warning("office file failed")
        return unknown("Office file: failed", "outcome_unknown")


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _cleanup_build_dir(directory):
    """Remove a build's private temporary directory without surfacing cleanup errors."""
    try:
        directory.cleanup()
    except OSError:
        logger.warning("office file temporary build cleanup failed")
