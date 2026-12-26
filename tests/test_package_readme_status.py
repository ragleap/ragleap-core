import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _pyproject_version(package: str) -> str:
    text = (ROOT / "packages" / package / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
    assert match, f"{package} has no version in pyproject.toml"
    return match.group(1)


def _status_version(package: str) -> str:
    text = (ROOT / "packages" / package / "README.md").read_text(encoding="utf-8")
    match = re.search(r"<!-- AUTO-STATS:START -->(.*?)<!-- AUTO-STATS:END -->", text, re.DOTALL)
    assert match, f"{package} README has no AUTO-STATS block"
    version = re.search(r"\bCurrent:\s*v([0-9]+\.[0-9]+\.[0-9]+)\b", match.group(1))
    assert version, f"{package} README status has no current version"
    return version.group(1)


def test_graph_readme_status_matches_package_version():
    assert _status_version("ragleap-graph") == _pyproject_version("ragleap-graph")


def test_rag_readme_status_matches_package_version():
    assert _status_version("ragleap-rag") == _pyproject_version("ragleap-rag")


def test_app_chart_readme_status_matches_chart_version():
    chart = (ROOT / "packages/ragleap-app-chart/helm/ragleap-app-chart/Chart.yaml").read_text(encoding="utf-8")
    match = re.search(r"^version:\s*([0-9]+\.[0-9]+\.[0-9]+)\s*$", chart, re.MULTILINE)
    assert match, "app chart has no version in Chart.yaml"
    readme = (ROOT / "packages/ragleap-app-chart/README.md").read_text(encoding="utf-8")
    assert f"v{match.group(1)} published on PyPI." in readme
