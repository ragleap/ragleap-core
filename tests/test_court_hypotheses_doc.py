"""docs/court-hypotheses.md says what core/court/hypotheses.py and core/court/grades.py do: functions, error codes, limits, scales and the table."""
import ast
import inspect
import pathlib
import re
import sys

from core.court import grades as R
from core.court import hypotheses as H

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import tenant_inventory as inv  # noqa: E402

TABLE = "court_evidence_grades"
CODES_H = ["bad_hypotheses", "needs_two_hypotheses", "duplicate_hypothesis", "bad_evidence_refs", "bad_cells", "unknown_cell", "missing_cell",
           "bad_mark", "bad_grades", "bad_grade", "bad_by", "matrix_too_big", "bad_record", "bad_records"]
CODES_R = ["bad_id", "bad_ref", "bad_source", "bad_information", "bad_person", "not_found", "case_not_open", "unknown_evidence", "same_grade"]
SOURCE = {"A": "completely reliable", "B": "usually reliable", "C": "fairly reliable", "D": "not usually reliable", "E": "unreliable",
          "F": "reliability cannot be judged"}
INFORMATION = {1: "confirmed by other sources", 2: "probably true", 3: "possibly true", 4: "doubtful", 5: "improbable", 6: "truth cannot be judged"}
COLUMNS = ["id", "case_id", "evidence_id", "source_reliability", "information_credibility", "graded_by_kind", "graded_by", "log_seq", "created_at"]


def _doc():
    return (ROOT / "docs" / "court-hypotheses.md").read_text(encoding="utf-8")


def _plain(text):
    return re.sub(r"\s+", " ", text.replace("`", "")).lower()


def _sentences(text):
    return re.split(r"(?<=[.!?])\s+", _plain(text))


def _says(*parts):
    return any(all(p.lower() in s for p in parts) for s in _sentences(_doc()))


def _public(module):
    return sorted(n for n, f in inspect.getmembers(module, inspect.isfunction) if not n.startswith("_") and f.__module__ == module.__name__)


def _codes_written(module):
    """The codes a module writes itself: the first argument of a call to a *_fail helper and the value of an "error" key in a dict literal."""
    tree = ast.parse(inspect.getsource(module))
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
            name = n.func.id if isinstance(n.func, ast.Name) else n.func.attr if isinstance(n.func, ast.Attribute) else ""
            if name.endswith("_fail"):
                out.add(n.args[0].value)
        if isinstance(n, ast.Dict):
            for k, v in zip(n.keys, n.values):
                if isinstance(k, ast.Constant) and k.value == "error" and isinstance(v, ast.Constant) and isinstance(v.value, str):
                    out.add(v.value)
    return out


def _literals(module):
    tree = ast.parse(inspect.getsource(module))
    return {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def _ints(module):
    return {v for k, v in vars(module).items() if k.isupper() and type(v) is int}


def test_no_jekyll_tags():
    doc = _doc()
    assert "{{" not in doc and "{%" not in doc


def test_every_public_function_has_its_own_heading():
    assert _public(H) == ["claim_grade", "compare", "matrix_entry", "recorded_matrix", "render"]
    assert _public(R) == ["current", "set_grade"]
    headings = [h[3:].strip().strip("`").split("(")[0] for h in _doc().splitlines() if h.startswith("## ")]
    for name in _public(H) + _public(R):
        assert name in headings, name


def test_every_error_code_is_in_the_code_and_in_the_page():
    doc = _doc()
    for module, codes in ((H, CODES_H), (R, CODES_R)):
        literals = _literals(module)
        for code in codes:
            assert code in literals, (module.__name__, code)
            assert ("`%s`" % code) in doc, code
        assert _codes_written(module) <= set(codes), (module.__name__, _codes_written(module) - set(codes))
    assert "`database`" in doc


def test_every_code_in_the_error_list_of_the_page_is_a_code_of_a_module():
    lines = _doc().splitlines()
    known = set(CODES_H) | set(CODES_R) | {"database"} | set(_public(H)) | set(_public(R))
    found, inside, level = set(), False, 0
    sections = 0
    for line in lines:
        m = re.match(r"(#+) ", line)
        if m:
            if inside and len(m.group(1)) <= level:
                inside = False
            if "error" in line.lower():
                inside, level, sections = True, len(m.group(1)), sections + 1
            continue
        if inside:
            found |= {t for t in re.findall(r"`([a-z][a-z0-9_]*)`", line) if "_" in t or t == "database"}
    assert sections >= 1 and found
    assert found <= known, found - known
    assert set(CODES_H) | set(CODES_R) <= found


def test_the_limits_in_the_page_are_the_limits_in_the_code():
    assert {10, 200, 500} <= _ints(H)
    assert (H.MAX_NAME, H.MAX_RECORD) == (100, 20000)
    src = inspect.getsource(R)
    assert "MAX_NAME" in src or 100 in _ints(R)
    page = _plain(_doc())
    for text in ("2 to 10 hypotheses", "200 evidence ids", "500 characters", "100 characters", "20000 characters"):
        assert text in page, text


def test_the_meanings_of_the_grades_are_the_ones_in_the_code():
    assert H.SOURCE == tuple(SOURCE) and H.INFORMATION == tuple(INFORMATION)
    src = _plain(inspect.getsource(H))
    lines = [_plain(line) for line in _doc().splitlines()]
    for grade, meaning in list(SOURCE.items()) + list(INFORMATION.items()):
        assert meaning in src, meaning
        assert [line for line in lines if meaning in line and re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % str(grade).lower(), line)], (grade, meaning)


def test_the_page_says_what_the_code_does_not_do():
    doc = _doc()
    for parts in [("grade is an input",),
                  ("only a name", "cannot check"),
                  ("reliability", "not a grade"),
                  ("never combined",),
                  ("diagnostic", "not all the same"),
                  ("count", "contradictions"),
                  ("not weighted by grades",),
                  ("ranking", "not a result"),
                  ("verdict", "does not read", "grades", "matrix"),
                  ("grade", "decided", "closed", "refused"),
                  ("rules", "not built yet")]:
        assert _says(*parts), parts
    assert "-- AI court, stage C1c" in doc


def test_matrix_ac43_the_page_says_where_the_matrix_is_kept_and_what_the_report_shows():
    for parts in [("matrix", "one", "note", "proof log"),
                  ("record", "does not hold", "grades"),
                  ("report", "last matrix record", "does not go back", "earlier"),
                  ("20000 characters", "refused", "not cut"),
                  ("marks", "given under a name"),
                  ("anyone who can add a log record", "matrix"),
                  ("hypotheses", "exist only in", "record")]:
        assert _says(*parts), parts
    for parts in [("matrix is not stored",), ("prooflog.report", "does not print"), ("exists only in the answer",), ("no check that compares grade rows",)]:
        assert not _says(*parts), parts


def test_matrix_the_page_says_that_a_chain_rewritten_as_a_whole_is_not_found():
    for parts in [("rewritten as a whole", "chain", "does not show"), ("head and the length", "copy kept outside the database"),
                  ("compares each item", "last grade record", "log")]:
        assert _says(*parts), parts


def test_matrix_ac43_the_status_line_says_who_uses_the_two_modules():
    status = _plain(next(line for line in _doc().splitlines() if line.startswith("Status:")))
    assert "prooflog.report reads both" in status and "no court run calls" in status and "yet" in status
    assert "nothing calls it yet" not in _plain(_doc())


def _create_block():
    text = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
    m = re.search(r"CREATE TABLE IF NOT EXISTS %s \((.*?)\n\);" % TABLE, text, re.S)
    assert m, "no CREATE TABLE block"
    return text, m.group(1)


def test_the_columns_in_the_page_are_the_columns_of_the_table():
    text, body = _create_block()
    cols = [line.split()[0] for line in body.strip().splitlines() if line.split() and line.split()[0] not in ("UNIQUE", "FOREIGN", "PRIMARY", "CHECK", "CONSTRAINT")]
    assert cols == COLUMNS
    assert ("ALTER TABLE %s ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();" % TABLE) in text
    assert "FOREIGN KEY (case_id, log_seq) REFERENCES court_log (case_id, seq) ON DELETE CASCADE" in body and "UNIQUE (case_id, log_seq)" in body
    assert "graded_by_kind IN ('person', 'rule')" in body
    doc = _doc()
    for col in COLUMNS + ["tenant_id"]:
        assert ("`%s`" % col) in doc, col
    assert text.index("-- AI court, stage C1c") > text.index("CREATE TABLE IF NOT EXISTS court_log")


def test_the_table_is_a_tenant_table_with_row_level_security():
    assert inv.TABLES[TABLE] == {"scope": "tenant", "widen": []}
    on = (ROOT / "db" / "tenant_rls.sql").read_text(encoding="utf-8")
    for line in ("ALTER TABLE %s ENABLE ROW LEVEL SECURITY;" % TABLE, "ALTER TABLE %s FORCE ROW LEVEL SECURITY;" % TABLE,
                 "DROP POLICY IF EXISTS ragleap_tenant_isolation ON %s;" % TABLE,
                 "CREATE POLICY ragleap_tenant_isolation ON %s FOR ALL USING (tenant_id = ragleap_tenant()) WITH CHECK (tenant_id = ragleap_tenant());" % TABLE):
        assert line in on.splitlines(), line
    off = (ROOT / "db" / "tenant_rls_off.sql").read_text(encoding="utf-8")
    for line in ("DROP POLICY IF EXISTS ragleap_tenant_isolation ON %s;" % TABLE, "ALTER TABLE %s NO FORCE ROW LEVEL SECURITY;" % TABLE,
                 "ALTER TABLE %s DISABLE ROW LEVEL SECURITY;" % TABLE):
        assert line in off.splitlines(), line


SKIP = {"tests", "node_modules", "venv", "site-packages", "__pycache__"}


def _naming(root):
    """Python files outside tests/ that contain the table name, as paths relative to root."""
    out = []
    for path in sorted(pathlib.Path(root).rglob("*.py")):
        rel = path.relative_to(root)
        if any(p in SKIP or p.startswith(".") for p in rel.parts[:-1]):
            continue
        if TABLE in path.read_text(encoding="utf-8", errors="replace"):
            out.append(rel.as_posix())
    return out


def test_only_the_grade_module_names_the_table(tmp_path):
    for rel, text in (("core/court/grades.py", TABLE), ("core/other.py", "x = 'SELECT 1 FROM %s'" % TABLE), ("tests/test_x.py", TABLE),
                      ("core/clean.py", "court_evidence"), ("core/deep/er/more.py", "# " + TABLE), (".hidden/x.py", TABLE)):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    assert _naming(tmp_path) == ["core/court/grades.py", "core/deep/er/more.py", "core/other.py"]        # the finder catches a file that does
    assert _naming(ROOT) == ["core/court/grades.py", "scripts/tenant_inventory.py"]
