"""
Citation check for research answers (#729, fourth part). The researcher role is told to put [S1], [S2] ... after each claim
and to end with a Sources list. check() looks at that shape only: are there citations, does every cited number appear in
the Sources list, is every listed source cited. It is plain text work with no model call and no network, and it CANNOT prove
that a source is real or that it says what the answer claims; a person still reads the sources. Opt-in: RESEARCH_ENABLED=true.
"""
import os
import re

MAX_TEXT = 20000

_MARK = re.compile(r"\[S(\d{1,3})\]")


def enabled() -> bool:
    return os.environ.get("RESEARCH_ENABLED", "").strip().lower() == "true"


def _is_heading(line):
    """A line that is only the word Sources, with markdown marks, spaces or a colon around it. No regex: no backtracking."""
    return line.strip(" \t#*_>-:").lower() in ("source", "sources")


def _listed_number(line):
    """The number of a Sources list line like "S1: title", "[S2] title", "- S3. title", or None. No regex."""
    s = line.lstrip(" \t>*-")
    if s[:1] == "[":
        s = s[1:]
    if s[:1] not in ("S", "s"):
        return None
    s = s[1:]
    digits = ""
    while s and s[0].isdigit() and len(digits) < 3:
        digits, s = digits + s[0], s[1:]
    if not digits:
        return None
    if s[:1] == "]":
        s = s[1:]
    if s[:1] in (" ", "\t", ".", ":", ")", "-") and s[1:].strip():
        return int(digits)
    return None


def check(text):
    """None for empty or oversized text, else {"ok", "cited", "listed", "problems"} where every problem is a fixed text."""
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        return None
    lines = text.splitlines()
    heading = None
    for i, line in enumerate(lines):
        if _is_heading(line):
            heading = i                      # the LAST Sources heading is the list
    body = "\n".join(lines if heading is None else lines[:heading])
    cited = sorted({int(n) for n in _MARK.findall(body)})
    listed = sorted({n for n in (_listed_number(line) for line in ([] if heading is None else lines[heading + 1:]))
                     if n is not None})
    problems = []
    if not cited:
        problems.append("The answer has no citations like [S1].")
    if heading is None:
        problems.append("There is no Sources list at the end.")
    elif not listed:
        problems.append("The Sources list has no numbered sources.")
    missing = [n for n in cited if n not in listed]
    if missing and heading is not None:
        problems.append("Cited but not listed: " + ", ".join(f"S{n}" for n in missing) + ".")
    unused = [n for n in listed if n not in cited]
    if unused:
        problems.append("Listed but never cited: " + ", ".join(f"S{n}" for n in unused) + ".")
    return {"ok": not problems, "cited": cited, "listed": listed, "problems": problems}
