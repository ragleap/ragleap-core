import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import ragleap_video  # noqa: E402


def test_version_matches_pyproject():
    m = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    assert m and m.group(1) == ragleap_video.__version__


def test_package_has_its_own_licence_file():
    assert (ROOT / "LICENSE").is_file()


def test_readme_says_planned_and_links_are_absolute():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "planned" in text.lower()
    for target in re.findall(r"\]\(([^)]+)\)", text):
        assert target.startswith("http"), target
