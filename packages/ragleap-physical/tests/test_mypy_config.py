"""The type-checking set-up exists: a ``[tool.mypy]`` section in pyproject.toml and a CI job that runs the pinned mypy.

This guards the configuration, not the types: whether mypy reports an error is decided by the CI job itself. The job is the file
``.github/workflows/ragleap-physical-mypy.yml`` of the repository; it is not part of an sdist, so that part is skipped when the file is not there."""
import re
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parent.parent
WORKFLOW = PACKAGE.parent.parent / ".github" / "workflows" / "ragleap-physical-mypy.yml"


def _mypy_section():
    text = (PACKAGE / "pyproject.toml").read_text(encoding="utf-8").replace("\r\n", "\n")
    m = re.search(r"^\[tool\.mypy\]\n(.*?)(?=^\[|\Z)", text, re.S | re.M)
    assert m, "pyproject.toml has no [tool.mypy] section"
    return m.group(1)


def test_the_mypy_section_sets_the_target_python_and_the_checked_files():
    section = _mypy_section()
    assert re.search(r'^python_version\s*=\s*"3\.10"\s*$', section, re.M), "the target Python of mypy is not 3.10"
    assert re.search(r'^files\s*=\s*\["src/ragleap_physical"\]\s*$', section, re.M), "mypy does not check src/ragleap_physical"
    assert re.search(r"^ignore_missing_imports\s*=\s*true\s*$", section, re.M), "ignore_missing_imports is not set"
    assert not re.search(r"^strict\s*=\s*true\s*$", section, re.M), "the section says strict: the claims in the changelog say default mode"


@pytest.mark.skipif(not WORKFLOW.exists(), reason="the repository's workflow file is not part of an sdist")
def test_the_ci_job_installs_the_pinned_mypy_and_runs_it_without_strict():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert re.search(r'mypy==2\.4\.1', text), "the CI job does not pin mypy 2.4.1"
    assert re.search(r"^\s+mypy\s*$", text, re.M), "the CI job does not run mypy with the configuration of pyproject.toml"
    assert "--strict" not in text, "the CI job runs mypy --strict"


def test_the_mypy_configuration_and_the_pinned_ci_job_exist():
    # the two tests above, named once so that a ledger row can point at one test
    test_the_mypy_section_sets_the_target_python_and_the_checked_files()
    if WORKFLOW.exists():
        test_the_ci_job_installs_the_pinned_mypy_and_runs_it_without_strict()
