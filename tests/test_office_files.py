"""#729: office file generator. Caps, formula escape, uuid names, folder limits, time cap, name checks."""
import json
import os
import time

import pytest

from core import office_files as of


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
