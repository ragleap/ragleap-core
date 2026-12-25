"""The conformance kit how-to (docs/conformance-kit.md) matches the code: its example runs and prints what the doc shows,
and every check of the kit is described there. AI-assisted (#1204)."""
import contextlib
import io
import pathlib
import re

from ragleap_physical.conformance import CHECKS

DOC = pathlib.Path(__file__).resolve().parents[1] / "docs" / "conformance-kit.md"


def _text():
    return DOC.read_text(encoding="utf-8")  # a missing doc fails the test on purpose


def test_the_example_runs_and_prints_exactly_what_the_doc_shows():
    examples = re.findall(r"```python\n(.*?)```\n```text\n(.*?)```", _text(), re.S)
    assert len(examples) == 1
    code, expected = examples[0]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(compile(code, DOC.name, "exec"), {"__name__": "doc_example"})
    assert out.getvalue() == expected


def test_every_check_is_described():
    text = _text()
    for invariant, name, _scope, _check in CHECKS:
        assert f"- `{invariant}.{name}`:" in text, f"{invariant}.{name} is not described"


def test_the_doc_states_its_limits_label_and_versions():
    text = _text()
    for phrase in ("simulation only", "AI-assisted", "real hardware", "unverified", "not a safety certification",
                   "Python 3.12.13", "Python 3.10.20", "tests/test_conformance_kit_breaks.py"):
        assert phrase.lower() in text.lower(), phrase
    assert not re.search("[–—]", text), "the doc has an en or em dash"
