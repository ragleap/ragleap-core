"""The provider tables decide where prompts and API keys are sent."""
import ast
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def _table(path):
    # Read from the file, so the test does not depend on which copy of the package is installed.
    for node in ast.parse((ROOT / path).read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and node.targets[0].id == "PROVIDER_BASE_URLS":
            return ast.literal_eval(node.value)
    raise AssertionError(f"no PROVIDER_BASE_URLS in {path}")


CORE = _table("core/generation.py")
PACKAGE = _table("packages/ragleap-rag/src/ragleap/generation.py")


def test_every_provider_url_is_https_except_the_local_one():
    for name, url in CORE.items():
        if name == "custom":
            assert url is None
        elif name == "ollama":
            assert urlsplit(url).hostname == "localhost"
        else:
            assert urlsplit(url).scheme == "https", name


def test_the_package_table_sends_each_provider_to_the_same_url_as_the_app():
    assert set(PACKAGE) <= set(CORE)
    assert {name: CORE[name] for name in PACKAGE} == PACKAGE
