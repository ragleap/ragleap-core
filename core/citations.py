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
_HEADING = re.compile(r"^[\s#*_>\-]*sources?[\s:*_]*$", re.IGNORECASE)
_LISTED = re.compile(r"^[\s>*\-]*\[?S(\d{1,3})\]?\s*[.:)\]\-]?\s+\S", re.IGNORECASE)


def enabled() -> bool:
    return os.environ.get("RESEARCH_ENABLED", "").strip().lower() == "true"


def check(text):
    """None for empty or oversized text, else {"ok", "cited", "listed", "problems"} where every problem is a fixed text."""
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        return None
    lines = text.splitlines()
    heading = None
    for i, line in enumerate(lines):
        if _HEADING.match(line):
            heading = i                      # the LAST Sources heading is the list
    body = "\n".join(lines if heading is None else lines[:heading])
    cited = sorted({int(n) for n in _MARK.findall(body)})
    listed = sorted({int(m.group(1)) for line in ([] if heading is None else lines[heading + 1:])
                     for m in [_LISTED.match(line)] if m})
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
