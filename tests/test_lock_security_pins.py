"""Pins in requirements.lock (what the Docker image installs) that must stay at or above a patched version."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent


def pinned(name):
    for line in (ROOT / "requirements.lock").read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r"%s==([0-9][0-9A-Za-z.]*)" % re.escape(name), line.strip())
        if m:
            return tuple(int(p) for p in re.findall(r"\d+", m.group(1))[:3])
    return None


def test_soupsieve_is_at_a_patched_version():
    # Dependabot alerts on the ragleap-rag lock file: versions before 4.0.0 have a slow-down (denial of service) in
    # selector matching (fixed in 4.0.0), and versions up to 2.9.2 another one (fixed in 2.10.0).
    v = pinned("soupsieve")
    assert v is not None and v >= (4, 0, 0), "soupsieve in requirements.lock must be 4.0.0 or newer, found %s" % (v,)


def test_the_packages_with_fixes_found_by_the_image_scan_are_at_fixed_versions():
    # Trivy on the published image (first run of the publish workflow) reported these as fixable: certifi (critical),
    # oauthlib, pyasn1 and pypdf (high). The minimum is the first fixed version.
    for name, minimum in (("certifi", (2026, 10, 18)), ("oauthlib", (4, 0, 1)), ("pyasn1", (0, 6, 5)), ("pypdf", (7, 2, 0)), ("zeep", (5, 0, 0))):
        v = pinned(name)
        assert v is not None and v >= minimum, "%s in requirements.lock must be %s or newer, found %s" % (name, minimum, v)


def test_the_requirement_list_does_not_allow_an_affected_pypdf():
    # pypdf before 7.2.0 can use very large amounts of memory on a crafted PDF (GHSA-vxwm-8m4v-3m2w).
    text = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert re.search(r"^pypdf>=7\.2\.0$", text, re.M)

def test_setuptools_is_pinned_to_a_release_with_fixed_bundled_copies():
    # The base image ships setuptools 79.0.1, which bundles jaraco.context 5.3.0 and wheel 0.45.1; the image scan flags both.
    # 81.0.0 is the first release that bundles the fixed copies and still has pkg_resources (82 and later drop it).
    v = pinned("setuptools")
    assert v is not None and v >= (81, 0, 0), "setuptools in requirements.lock must be 81.0.0 or newer, found %s" % (v,)
def test_the_packages_found_by_pip_audit_in_december_2026_are_at_fixed_versions():
    # pip-audit on requirements.lock (2026-12-05) reported these. Dependabot does not watch the root lock file.
    # The minimum is the first fixed version. Exposure was low (no zone-file parsing, the HTML cleaner and the
    # trace-context propagator are not used by our code, setuptools is a build-time tool).
    for name, minimum in (("dnspython", (2, 9, 2)), ("lxml_html_clean", (0, 4, 7)), ("opentelemetry-api", (1, 45, 2)), ("setuptools", (84, 1, 0))):
        v = pinned(name)
        assert v is not None and v >= minimum, "%s in requirements.lock must be %s or newer, found %s" % (name, minimum, v)


def test_a_lock_audit_workflow_checks_the_app_image_lock_file():
    wf = (ROOT / ".github" / "workflows" / "lock-audit.yml").read_text(encoding="utf-8")
    assert "pip-audit" in wf and "requirements.lock" in wf and "schedule:" in wf


def test_the_app_does_not_use_pillow_imagemath():
    # The lock audit ignores CVE-2026-137940 (no fixed Pillow release). That is only right while this holds.
    for folder in ("core", "channels", "sandbox", "scripts"):
        for source in (ROOT / folder).rglob("*.py"):
            assert "ImageMath" not in source.read_text(encoding="utf-8"), source
