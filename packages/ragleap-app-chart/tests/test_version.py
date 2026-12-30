import re
from pathlib import Path

import ragleap_app_chart


def test_version_matches_pyproject():
    pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
    match = re.search(r'^version = "([^"]+)"', pyproject.read_text(encoding="utf-8"), re.MULTILINE)
    assert match, "no version line found in pyproject.toml"
    assert ragleap_app_chart.__version__ == match.group(1)


def test_readme_status_matches_chart_version():
    package_root = Path(__file__).resolve().parent.parent
    chart = package_root / "helm" / "ragleap-app-chart" / "Chart.yaml"
    chart_match = re.search(
        r"^version:\s*([0-9]+\.[0-9]+\.[0-9]+)\s*$",
        chart.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert chart_match, "Chart.yaml has no chart version"
    readme = (package_root / "README.md").read_text(encoding="utf-8")
    assert f"v{chart_match.group(1)} published on PyPI." in readme
