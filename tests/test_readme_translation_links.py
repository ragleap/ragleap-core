"""Every relative link in the translated READMEs (readmes/*.md) points at a tracked file or directory.

A link is resolved against the file's own directory, so a link copied from the root README.md
("core/...") is dead in readmes/ unless it is adjusted, and GitHub paths are case-sensitive
("../readme.md" is not "../README.md"). A link that leaves the repository ("../../issues") is a 404 on
the GitHub Pages site, which publishes readmes/ too, and from readmes/ it is a 404 on github.com as
well, so it is dead; so is a link that starts with "/", which on the Pages project site points outside
it (test_pages_jekyll_safe.py applies the same rule to the root pages). The files and paths come from
`git ls-files`, so the check is case-sensitive on every operating system.
"""
import os
import posixpath
import re
import subprocess
from urllib.parse import unquote

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# A backtick fence's info string holds no backtick, so "```code``` text" is inline code, not a fence.
FENCE = re.compile(r"^ {0,3}(`{3,}(?!.*`)|~{3,})")
INLINE = re.compile(r"\]\(\s*<?([^)\s>]*)")
REFERENCE = re.compile(r"^ {0,3}\[[^\]^][^\]]*\]:\s*<?([^\s>]+)")  # "[^1]: ..." is a footnote, not a link
HTML = re.compile(r"""\b(?:href|src)\s*=\s*(?:["']([^"']*)["']|([^\s>"']+))""", re.IGNORECASE)
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
OUTSIDE = ("leaves the repository, so it is a 404 on GitHub Pages; "
           "use a full https://github.com/ragleap/ragleap-core/... link")
MISSING = "no tracked file or directory"


def _tracked_files():
    """Return the repository's tracked paths, spelled exactly as git stores them, and why listing failed."""
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True).stdout
        names = out.decode("utf-8", "surrogateescape").split("\0")
    except subprocess.CalledProcessError as exc:
        return set(), "git ls-files failed: " + exc.stderr.decode("utf-8", "replace").strip()
    except OSError as exc:
        return set(), "git ls-files could not run: %s" % exc
    return {p for p in names if p}, None


def _tracked_dirs(files):
    """Return every directory that holds a tracked file, the repository root as "."."""
    dirs = {"."}
    for path in files:
        parent = posixpath.dirname(path)
        while parent:
            dirs.add(parent)
            parent = posixpath.dirname(parent)
    return dirs


TRACKED, GIT_ERROR = _tracked_files()
TRACKED_DIRS = _tracked_dirs(TRACKED)
READMES = sorted(p for p in TRACKED if posixpath.dirname(p) == "readmes" and p.endswith(".md"))


def _link_targets(text):
    """Yield (line number, target) for every link, image, reference definition and href/src outside fenced code."""
    fence = None
    for number, line in enumerate(text.split("\n"), 1):
        opened = FENCE.match(line)
        if fence:
            if opened and opened.group(1)[0] == fence[0] and len(opened.group(1)) >= len(fence) \
                    and not line.strip().strip(fence[0]):
                fence = None
            continue
        if opened:
            fence = opened.group(1)
            continue
        for pattern in (INLINE, REFERENCE, HTML):
            for match in pattern.finditer(line):
                yield number, match.group(match.lastindex)


def _dead_reason(source, target):
    """Return why a link target in the tracked file `source` is dead, or None when it resolves."""
    if not target or target.startswith(("#", "//")) or SCHEME.match(target):
        return None
    path = unquote(target.split("#", 1)[0].split("?", 1)[0])
    if not path:
        return None
    if path.startswith("/"):
        return OUTSIDE
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(source), path))
    if resolved == ".." or resolved.startswith("../"):
        return OUTSIDE
    if resolved not in TRACKED and resolved not in TRACKED_DIRS:
        return MISSING
    return None


def test_the_translated_readmes_are_found():
    assert GIT_ERROR is None, GIT_ERROR
    assert READMES, "git ls-files lists no readmes/*.md"


@pytest.mark.parametrize("readme", READMES)
def test_every_relative_link_in_a_translated_readme_resolves(readme):
    with open(os.path.join(ROOT, readme), encoding="utf-8") as f:
        text = f.read()
    dead = []
    for number, target in _link_targets(text):
        reason = _dead_reason(readme, target)
        if reason:
            dead.append("%s:%d: %s (%s)" % (readme, number, target, reason))
    assert dead == [], "dead links:\n" + "\n".join(dead)
