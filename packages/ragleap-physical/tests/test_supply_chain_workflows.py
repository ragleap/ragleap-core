"""The two supply-chain workflows (SBOM and reproducible-build check) keep their promises in text: every action is pinned to a commit, the permissions are
read-only, no secret is used, the tools are pinned, the SBOM job checks the wheel's requirements and the build job compares the hashes of two builds.
The workflow files are part of the repository, not of an sdist, so the tests are skipped when the files are not there. Standard library and pytest only."""
import re
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parent.parent
WORKFLOWS = PACKAGE.parent.parent / ".github" / "workflows"
SBOM = WORKFLOWS / "ragleap-physical-sbom.yml"
BUILD = WORKFLOWS / "ragleap-physical-reproducible-build.yml"

pytestmark = pytest.mark.skipif(not (SBOM.exists() and BUILD.exists()), reason="the repository's workflow files are not part of an sdist")


def text(path):
    return path.read_text(encoding="utf-8")


def test_every_action_in_the_new_workflows_is_pinned_to_a_commit():
    for path in (SBOM, BUILD):
        uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)", text(path), re.M)
        assert uses, "no action found in " + path.name
        for u in uses:
            assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", u), "%s: %s is not pinned to a full commit" % (path.name, u)


def test_the_new_workflows_are_read_only_and_use_no_secret():
    for path in (SBOM, BUILD):
        t = text(path)
        assert re.search(r"^permissions:\n  contents: read$", t, re.M), path.name + ": the permissions are not read-only"
        assert not re.search(r":\s*write\b", t), path.name + ": a write permission"
        assert "secrets." not in t, path.name + ": a secret is used"
        assert "pull_request_target" not in t, path.name + ": pull_request_target"


def test_the_sbom_workflow_pins_its_tools_and_checks_the_requirements():
    t = text(SBOM)
    assert "build==1.6.1" in t and "cyclonedx-bom==9.0.0" in t, "the tools are not pinned"
    assert "@latest" not in t
    assert "--output-reproducible" in t, "the SBOM would carry a timestamp and a serial number"
    assert "Requires-Dist" in t and "extra ==" in t, "the wheel's requirements outside the extras are not checked"


def test_the_reproducible_build_workflow_compares_two_builds():
    t = text(BUILD)
    assert "build==1.6.1" in t, "the tool is not pinned"
    assert "touch -d" in t, "the two copies do not have different file times"
    assert "sha256sum" in t, "the files are not hashed"
    assert "diff /tmp/rb/hashes1 /tmp/rb/hashes2" in t, "the two lists of hashes are not compared"
