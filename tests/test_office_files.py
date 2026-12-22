"""#729: office file generator. Caps, formula escape, uuid names, folder limits, time cap, name checks, typed results."""
import concurrent.futures
import contextvars
import json
import os
import threading
import time

import pytest

from core import autonomy
from core import office_files as of
from core.action_result import REASONS, ActionResult


@pytest.fixture(autouse=True)
def _on(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_FILES_ENABLED", "true")
    monkeypatch.setenv("OFFICE_FILES_DIR", str(tmp_path / "out"))
    return tmp_path / "out"


def _j(obj):
    """Compact JSON: the spec cap is 3500 characters, so the cap tests must not hit the size limit first."""
    return json.dumps(obj, separators=(",", ":"))


def _docx(**kw):
    return _j({"kind": "docx", "title": "T", "blocks": [{"type": "paragraph", "text": "hello"}], **kw})


def _xlsx(rows):
    return _j({"kind": "xlsx", "sheets": [{"name": "S", "rows": rows}]})


def _pptx(n=1, bullets=("a",)):
    return _j({"kind": "pptx", "slides": [{"title": "s", "bullets": list(bullets)}] * n})


def _name(result):
    return result.split("created: ")[1].split(" ")[0]


def test_off_by_default(monkeypatch):
    monkeypatch.delenv("OFFICE_FILES_ENABLED")
    assert "not enabled" in of.create_office_file(_docx())


def test_docx_is_built_and_named_by_uuid(_on):
    r = of.create_office_file(_docx())
    name = _name(r)
    assert of.NAME_RE.fullmatch(name) and name.endswith(".docx")
    import docx
    d = docx.Document(of.resolve(name))
    assert "hello" in [p.text for p in d.paragraphs]


def test_xlsx_never_creates_a_formula():
    rows = [["=1+1", "+SUM(A1)", "-2+3", "@cmd", "\t=1", "fine"]]
    name = _name(of.create_office_file(_xlsx(rows)))
    import openpyxl
    ws = openpyxl.load_workbook(of.resolve(name)).active
    for cell in ws[1]:
        assert cell.data_type != "f"
    assert ws["A1"].value == "=1+1"


def test_pptx_slide_count():
    name = _name(of.create_office_file(_pptx(3)))
    import pptx
    assert len(pptx.Presentation(of.resolve(name)).slides) == 3


@pytest.mark.parametrize("spec,why", [
    (_xlsx([["a"]] * (of.MAX_ROWS + 1)), "rows"),
    (_xlsx([["a"] * (of.MAX_COLS + 1)]), "columns"),
    (_pptx(of.MAX_SLIDES + 1), "slides"),
    (_pptx(1, ["b"] * (of.MAX_BULLETS + 1)), "bullets"),
    (_docx(blocks=[{"type": "paragraph", "text": "x" * (of.MAX_STRING + 1)}]), "string"),
    (_docx(blocks=[{"type": "table", "rows": [["a"]]}] * (of.MAX_TABLES + 1)), "tables"),
    (_j({"kind": "xlsx", "sheets": [{"name": "s", "rows": [["a"]]}] * (of.MAX_SHEETS + 1)}), "sheets"),
    ("{" + " " * of.MAX_SPEC_CHARS + "}", "spec size"),
    (_j({"kind": "exe"}), "kind"),
    ("not json", "json"),
])
def test_caps_refuse(spec, why, _on):
    assert "refused" in of.create_office_file(spec), why
    assert not _on.exists() or not os.listdir(_on)   # nothing was built


def test_each_cap_is_what_refuses_not_the_size_limit(monkeypatch):
    """The caps are checked with specs under the size limit, so a MISSED mutation of a cap shows up."""
    for spec in (_xlsx([["a"]] * (of.MAX_ROWS + 1)), _xlsx([["a"] * (of.MAX_COLS + 1)]), _pptx(of.MAX_SLIDES + 1)):
        assert len(spec) < of.MAX_SPEC_CHARS
    assert "more than 500 rows" in of.create_office_file(_xlsx([["a"]] * (of.MAX_ROWS + 1)))
    assert "more than 20 columns" in of.create_office_file(_xlsx([["a"] * (of.MAX_COLS + 1)]))
    assert "more than 30 slides" in of.create_office_file(_pptx(of.MAX_SLIDES + 1))


def test_the_block_cap_works_when_the_spec_cap_is_raised(monkeypatch):
    # With a 3500 character spec a block cannot reach 200 (a block needs about 28 characters), so this cap is a second
    # line of defence. It is tested by raising the spec cap.
    monkeypatch.setattr(of, "MAX_SPEC_CHARS", 10 ** 6)
    assert "more than 200 blocks" in of.create_office_file(_docx(blocks=[{"type": "paragraph", "text": "x"}] * (of.MAX_BLOCKS + 1)))


def test_a_cell_that_is_a_list_is_refused():
    assert "refused" in of.create_office_file(_xlsx([[["a"]]]))


def test_a_link_is_plain_text_only():
    name = _name(of.create_office_file(_docx(blocks=[{"type": "paragraph", "text": "see http://example.com"}])))
    import zipfile
    z = zipfile.ZipFile(of.resolve(name))
    assert "hyperlink" not in z.read("word/document.xml").decode()
    assert not any(n.startswith("word/media/") for n in z.namelist())


def test_resolve_accepts_only_our_names(_on):
    name = _name(of.create_office_file(_docx()))
    assert of.resolve(name)
    for bad in ["../" + name, name + "/..", "x.docx", name.upper(), "/etc/passwd", name.replace(".docx", ".exe"), None, 5]:
        assert of.resolve(bad) is None


def test_a_symlink_out_of_the_folder_is_not_served(_on):
    of.out_dir()
    link = _on / ("b" * 32 + ".docx")
    os.symlink("/etc/hostname", link)
    assert of.resolve("b" * 32 + ".docx") is None


def test_the_refusal_text_is_a_fixed_reason():
    r = of.create_office_file(_j({"kind": "docx", "blocks": [{"type": "paragraph", "text": "x" * (of.MAX_STRING + 1)}]}))
    assert r == "Office file: refused (text is longer than 2000 characters)"


def test_file_name_is_never_chosen_by_the_spec():
    r = of.create_office_file(_docx(name="../../evil", filename="x.docx", path="/tmp/x"))
    assert "evil" not in r and of.NAME_RE.fullmatch(_name(r))


def test_old_files_are_deleted(_on):
    name = _name(of.create_office_file(_docx()))
    p = of.resolve(name)
    old = time.time() - of.MAX_AGE_SECONDS - 10
    os.utime(p, (old, old))
    assert of.cleanup() == 1 and of.resolve(name) is None


def test_recent_files_are_kept():
    name = _name(of.create_office_file(_docx()))
    assert of.cleanup() == 0 and of.resolve(name)


def test_folder_total_cap(monkeypatch):
    _name(of.create_office_file(_docx()))
    monkeypatch.setattr(of, "MAX_TOTAL_BYTES", 10)
    assert "folder is full" in of.create_office_file(_docx())


def test_file_size_cap_removes_the_file(monkeypatch, _on):
    monkeypatch.setattr(of, "MAX_FILE_BYTES", 10)
    assert "too large" in of.create_office_file(_docx())
    assert not [n for n in os.listdir(_on) if of.NAME_RE.fullmatch(n)]


def test_time_cap(monkeypatch, _on):
    def slow(spec, path):
        time.sleep(1.0)
    monkeypatch.setitem(of._BUILDERS, "docx", slow)
    monkeypatch.setattr(of, "TIME_CAP_SECONDS", 0.05)
    assert "too long" in of.create_office_file(_docx())


def test_never_raises(monkeypatch):
    def boom(spec, path):
        raise RuntimeError("x")
    monkeypatch.setitem(of._BUILDERS, "docx", boom)
    assert of.create_office_file(_docx()) == "Office file: failed"


def test_output_folder_is_not_an_ingest_or_access_root(monkeypatch):
    monkeypatch.delenv("OFFICE_FILES_DIR")
    d = of.out_dir()
    import tempfile
    assert d.startswith(tempfile.gettempdir())
    for var in ("INGEST_DIR", "WATCH_DIR", "FOLDER_INGEST_DIR", "SANDBOX_GRANTS_FILE"):
        val = os.environ.get(var, "")
        assert not val or not d.startswith(val)


# ---- every result is typed: the gate reads the outcome, never the text ----

def _built(out):
    return out.exists() and [n for n in os.listdir(out) if of.NAME_RE.fullmatch(n)]


def _check(r, effect, reason, out):
    assert isinstance(r, ActionResult)
    assert (r.effect, autonomy.result_failed(r)) == (effect, reason)
    assert reason is None or reason in REASONS
    if effect == "not_run":
        assert not _built(out)   # not_run promises that no file was left in the folder


def _slow(monkeypatch):
    monkeypatch.setitem(of._BUILDERS, "docx", lambda spec, path: time.sleep(0.5))
    monkeypatch.setattr(of, "TIME_CAP_SECONDS", 0.05)


def _boom(spec, path):
    raise RuntimeError("x")


def _refused_without_a_reason(monkeypatch):
    def refuse(content):
        raise of.Refused()
    monkeypatch.setattr(of, "_REASON", contextvars.ContextVar("office_refusal_reason", default="not accepted"))
    monkeypatch.setattr(of, "parse_spec", refuse)


# name, setup, effect, reason, text (None: the success text, checked against the file)
PATHS = [
    ("flag off", lambda mp: mp.delenv("OFFICE_FILES_ENABLED"), "not_run", "not_enabled", "Office file: refused (not enabled)"),
    ("refusal with the default reason", _refused_without_a_reason, "not_run", "refused_input", "Office file: refused (not accepted)"),
    ("folder full", lambda mp: mp.setattr(of, "MAX_TOTAL_BYTES", 0), "not_run", "folder_full",
     "Office file: refused (the folder is full; files are deleted after 7 days)"),
    ("no safe path", lambda mp: mp.setattr(of, "_safe_path", lambda name: None), "not_run", "unsafe_path", "Office file: failed"),
    ("time cap", _slow, "unknown", "timed_out", "Office file: refused (took too long)"),
    ("file too large", lambda mp: mp.setattr(of, "MAX_FILE_BYTES", 10), "not_run", "too_large", "Office file: refused (too large)"),
    ("folder too large after the build", lambda mp: mp.setattr(of, "MAX_TOTAL_BYTES", 1), "not_run", "too_large",
     "Office file: refused (too large)"),
    ("build error", lambda mp: mp.setitem(of._BUILDERS, "docx", _boom), "unknown", "outcome_unknown", "Office file: failed"),
    ("success", lambda mp: None, "done", None, None),
]


@pytest.mark.parametrize("name,setup,effect,reason,text", PATHS, ids=[p[0] for p in PATHS])
def test_each_return_path_has_one_typed_outcome(monkeypatch, _on, name, setup, effect, reason, text):
    setup(monkeypatch)
    r = of.create_office_file(_docx())
    _check(r, effect, reason, _on)
    if text is None:
        made = _name(r)
        size = os.path.getsize(of.resolve(made))
        text = f"Office file created: {made} ({size // 1024 + 1} KB). The owner can download it from /office-files/{made}"
    assert r == text


def test_timed_out_build_is_never_published_and_temp_is_cleaned(monkeypatch, _on):
    started, release, before, pools, build_paths = (
        threading.Event(), threading.Event(), [], [], [])

    def half_written(spec, path):
        started.set()
        release.wait(10)
        with open(path, "wb") as f:
            f.write(b"PK")
        build_paths.append(path)

    class Pool(concurrent.futures.ThreadPoolExecutor):
        def submit(self, *args):
            pools.append(self)
            fut = super().submit(*args)
            assert started.wait(10)
            before.extend(os.listdir(_on))
            return fut

    monkeypatch.setitem(of._BUILDERS, "docx", half_written)
    monkeypatch.setattr(of.concurrent.futures, "ThreadPoolExecutor", Pool)
    monkeypatch.setattr(of, "TIME_CAP_SECONDS", 0)
    try:
        r = of.create_office_file(_docx())
        _check(r, "unknown", "timed_out", _on)
        assert before == []
        assert os.listdir(_on) == []   # the timed-out worker writes only to temporary storage
    finally:
        release.set()
        for pool in pools:
            pool.shutdown()   # waits for the worker thread
    assert build_paths and not os.path.exists(build_paths[0])
    assert os.listdir(_on) == []


def test_completed_build_is_published_without_staging_files(monkeypatch, _on):
    def write_file(spec, path):
        with open(path, "wb") as f:
            f.write(b"complete")

    monkeypatch.setitem(of._BUILDERS, "docx", write_file)
    r = of.create_office_file(_docx())

    _check(r, "done", None, _on)
    name = _name(r)
    assert of.resolve(name)
    assert os.listdir(_on) == [name]


def test_oversized_build_is_never_published(monkeypatch, _on):
    def write_file(spec, path):
        with open(path, "wb") as f:
            f.write(b"too large")

    monkeypatch.setitem(of._BUILDERS, "docx", write_file)
    monkeypatch.setattr(of, "MAX_FILE_BYTES", 4)
    r = of.create_office_file(_docx())

    _check(r, "not_run", "too_large", _on)
    assert not _on.exists() or os.listdir(_on) == []


_CHART = {"type": "sales_chart", "labels": ["2024"], "values": ["1.00"]}

# name, spec, the fixed reason in the text, caps to change first; together they reach every _refuse in parse_spec
REFUSALS = [
    ("empty", "  ", "empty", {}),
    ("spec too long", "{" + " " * of.MAX_SPEC_CHARS + "}", "the spec is longer than 3500 characters", {}),
    ("not JSON", "not json", "the spec is not valid JSON", {}),
    ("not an object", "[]", "the spec must be a JSON object", {}),
    ("unknown kind", _j({"kind": "exe"}), "kind must be docx, xlsx or pptx", {}),
    ("title not text", _docx(title=["x"]), "the title must be plain text", {}),
    ("text too long", _docx(blocks=[{"type": "paragraph", "text": "x" * (of.MAX_STRING + 1)}]), "text is longer than 2000 characters", {}),
    ("docx without blocks", _j({"kind": "docx"}), "a docx needs a list of blocks", {}),
    ("too many blocks", _docx(blocks=[{"type": "paragraph", "text": "x"}] * (of.MAX_BLOCKS + 1)), "more than 200 blocks",
     {"MAX_SPEC_CHARS": 10 ** 6}),
    ("block not an object", _docx(blocks=["x"]), "each block must be an object", {}),
    ("heading level", _docx(blocks=[{"type": "heading", "level": 4, "text": "h"}]), "heading level must be 1, 2 or 3", {}),
    ("bullets not a list", _docx(blocks=[{"type": "bullets", "items": "x"}]), "bullets need a list of items", {}),
    ("too many tables", _docx(blocks=[{"type": "table", "rows": [["a"]]}] * (of.MAX_TABLES + 1)), "more than 10 tables", {}),
    ("two charts", _docx(blocks=[_CHART, _CHART]), "at most one sales chart", {}),
    ("chart with another key", _docx(blocks=[{**_CHART, "url": "x"}]), "invalid sales chart", {}),
    ("chart value not a sum", _docx(blocks=[{**_CHART, "values": ["1"]}]), "invalid sales chart", {}),
    ("unknown block type", _docx(blocks=[{"type": "image"}]), "block type must be heading, paragraph, bullets, table or sales_chart", {}),
    ("table without rows", _docx(blocks=[{"type": "table", "rows": []}]), "table needs a list of rows", {}),
    ("too many rows", _xlsx([["a"]] * (of.MAX_ROWS + 1)), "a sheet has more than 500 rows", {}),
    ("row not a list", _xlsx(["a"]), "each row of a sheet must be a list", {}),
    ("too many columns", _xlsx([["a"] * (of.MAX_COLS + 1)]), "a sheet has more than 20 columns", {}),
    ("xlsx without sheets", _j({"kind": "xlsx"}), "an xlsx needs a list of sheets", {}),
    ("too many sheets", _j({"kind": "xlsx", "sheets": [{"name": "s", "rows": [["a"]]}] * (of.MAX_SHEETS + 1)}), "more than 10 sheets", {}),
    ("sheet not an object", _j({"kind": "xlsx", "sheets": ["s"]}), "each sheet must be an object", {}),
    ("pptx without slides", _j({"kind": "pptx"}), "a pptx needs a list of slides", {}),
    ("too many slides", _pptx(of.MAX_SLIDES + 1), "more than 30 slides", {}),
    ("slide not an object", _j({"kind": "pptx", "slides": ["s"]}), "each slide must be an object", {}),
    ("too many bullets", _pptx(1, ["b"] * (of.MAX_BULLETS + 1)), "a slide has at most 12 bullets", {}),
]


@pytest.mark.parametrize("name,spec,why,caps", REFUSALS, ids=[r[0] for r in REFUSALS])
def test_each_spec_refusal_is_typed_as_not_run(monkeypatch, _on, name, spec, why, caps):
    for cap, value in caps.items():
        monkeypatch.setattr(of, cap, value)
    r = of.create_office_file(spec)
    _check(r, "not_run", "refused_input", _on)
    assert r == f"Office file: refused ({why})"
