"""docs/court-run.md names only functions that exist, and says that the loop is not built."""
import importlib
import pathlib
import re

PAGE = (pathlib.Path(__file__).resolve().parents[1] / "docs" / "court-run.md").read_text(encoding="utf-8")
MODULES = "run|packages|hypothesis_proposals|critic_proposals|registry|rods|packages|proof|prooflog|crossexam|strategies|closure|package_flow|orchestrator"


def test_every_named_function_exists():
    names = re.findall(r"`(%s)\.([a-z_]+)`" % MODULES, PAGE)
    assert len(names) >= 14
    for module, function in names:
        assert callable(getattr(importlib.import_module("core.court." + module), function, None)), (module, function)


def test_the_page_says_what_is_not_connected():
    assert "nothing calls it" in PAGE and "It does **not** yet use" in PAGE


def test_2511_ac11_the_page_and_the_module_describe_a_rounded_result():
    from core.court import forensics, run
    for text in (PAGE, run.__doc__):
        for phrase in ("(rounded)", "%d places" % forensics.MAX_PLACES):
            assert phrase in " ".join(text.split()), phrase
    assert "33.333333333333 (rounded)" in PAGE and "compared with the exact value" in PAGE
