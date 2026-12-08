#!/usr/bin/env python3
"""Deliberate breaks of the parsers, to show that the parser fuzzing harness is not blind. Standard library only. Simulation only.

It works on a COPY of the package (never on the folder it is given): it runs the fuzzer once on the unbroken copy (every target must give exit code 0 and no
new finding), then breaks ONE thing at a time and runs the fuzzer on the target that owns it. A row is CAUGHT when the fuzzer reports a plain-data finding that is
not in KNOWN_FINDINGS (or a control fails); it is MISSED otherwise. A row marked "equivalent" is one where a second guard is expected to refuse the same input:
a miss there is reported, and it is not counted against the harness. Every old text must occur exactly once in its file, or the row is not run.

  python benchmarks/breakcheck_fuzz_parsers.py --base <package folder> [--seeds 1 2] [--rows text] [--check-anchors] [--json out.json]

Exit code: 0 all rows that were expected to be caught were caught, 1 one was missed, 2 a row could not be run (its target is not clean when unbroken, or an anchor is wrong)."""
import argparse
import json
import os
import shutil
import subprocess
import sys

ADAPTERS = "src/ragleap_physical/adapters/"
MT, CSV, FEED, OBS = ADAPTERS + "mtconnect.py", ADAPTERS + "csv_replay.py", ADAPTERS + "message_feed.py", "src/ragleap_physical/observation.py"
SCRATCH = "/tmp/breakcheck_scratch"


def lines_rows(target, path, err, with_quote_row):
    """The same breaks of the shared text reader (_lines) in the CSV adapter and in the message-feed adapter."""
    bytes_cap = ('    if isinstance(data, (bytes, bytearray)):\n        if len(data) > max_bytes:\n            raise %s("the data is larger than %%d bytes" %% max_bytes)\n        try:' % err,
                 '    if isinstance(data, (bytes, bytearray)):\n        try:')
    before_fix = '        if len(data) > max_bytes or len(data.encode("utf-8")) > max_bytes:\n            raise %s("the data is larger than %%d bytes" %% max_bytes)\n        text = data' % err
    after_fix = ('        if len(data) > max_bytes:\n            raise %s("the data is larger than %%d bytes" %% max_bytes)\n        try:\n            size = len(data.encode("utf-8"))\n'
                 '        except UnicodeEncodeError:  # a lone surrogate: Python\'s own error would carry the whole text in its arguments\n'
                 '            raise %s("the data is not valid text") from None\n        if size > max_bytes:\n            raise %s("the data is larger than %%d bytes" %% max_bytes)\n        text = data' % (err, err, err))
    str_cap = ((before_fix, after_fix), '        text = data')  # either form of the text reader: before and after text with a lone surrogate was refused with the adapter's own error
    rows = [
        (target + ": byte cap on bytes removed", path, bytes_cap[0], bytes_cap[1], target, {"invariant", "memory", "hang"}, False),
        (target + ": byte cap on text removed", path, str_cap[0], str_cap[1], target, {"invariant", "memory", "hang"}, False),
        (target + ": printable-ASCII guard removed", path, '    if _BAD_TEXT_RE.search(text):\n        raise %s("the data holds a character that is not printable ASCII")' % err, "    pass", target, {"invariant", "untyped"}, False),
        (target + ": lone carriage return guard removed", path, '    if _LONE_CR_RE.search(text):\n        raise %s("a carriage return must be followed by a line feed")' % err, "    pass", target, {"invariant", "untyped"}, False),
        (target + ": line cap removed", path, '    if any(len(line) > MAX_LINE_CHARS for line in lines):\n        raise %s("a line is longer than %%d characters" %% MAX_LINE_CHARS)' % err, "    pass", target, {"invariant", "untyped", "memory", "hang"}, True),
        (target + ": typed error replaced by ValueError", path, 'raise %s("the data is not UTF-8") from None' % err, 'raise ValueError("the data is not UTF-8") from None', target, {"untyped"}, False),
        (target + ": error message built from the input", path, 'raise %s("the data holds a character that is not printable ASCII")' % err,
         'raise %s("the data holds a character that is not printable ASCII: %%s" %% text)' % err, target, {"leak", "long_message"}, False),
    ]
    if with_quote_row:
        rows.append((target + ": quoted-field guard removed", path, '    if \'"\' in text:\n        raise %s("quoted fields are not accepted")' % err, "    pass", target, {"invariant", "untyped"}, False))
    return rows


ROWS = [
    ("mtconnect: lone surrogate not caught", MT, '    try:\n        size = len(text.encode("utf-8"))\n    except UnicodeEncodeError:\n        raise StreamError("document is not valid text") from None',
     '    size = len(text.encode("utf-8"))', "mtconnect", {"untyped"}, False),
    ("mtconnect: DTD guard removed", MT, '    if _BAD_MARKUP.search(text):\n        raise StreamError("document has markup that is not accepted (DTD or entity)")', "    pass", "mtconnect", {"invariant"}, False),
    ("mtconnect: byte cap removed", MT, '    if size > max_bytes:\n        raise StreamError("document is too large")', "    pass", "mtconnect", {"invariant", "memory", "hang"}, False),
    ("mtconnect: element cap removed", MT, '    if sum(1 for _ in root.iter()) > MAX_ELEMENTS:\n        raise StreamError("document has too many elements")', "    pass", "mtconnect", {"invariant"}, False),
    ("mtconnect: typed error replaced by ValueError", MT, 'raise StreamError("document is not UTF-8") from None', 'raise ValueError("document is not UTF-8") from None', "mtconnect", {"untyped"}, False),
    ("mtconnect: XML error not caught", MT, '    except ET.ParseError:\n        raise StreamError("document is not well-formed XML") from None', "    except ZeroDivisionError:\n        raise", "mtconnect", {"untyped"}, False),
    ("mtconnect: number pattern loosened", MT, '_NUM_RE = re.compile(r"^-?[0-9]+(?:\\.[0-9]+)?(?:[eE][+-]?[0-9]+)?\\Z")', '_NUM_RE = re.compile(r"^.*\\Z")', "mtconnect", {"untyped"}, False),
    ("mtconnect: finite check removed", MT, "    return v if math.isfinite(v) else None", "    return v", "mtconnect", {"invariant"}, False),
    ("mtconnect: error message built from the input", MT, 'raise StreamError("creationTime must look like 2026-10-28T10:00:00.000Z")',
     'raise StreamError("creationTime must look like 2026-10-28T10:00:00.000Z, got %s" % (text,))', "mtconnect", {"leak", "long_message"}, False),
    ("mtconnect: impossible date not caught", MT, '    except ValueError:\n        raise StreamError("creationTime is not a real date") from None', "    except ZeroDivisionError:\n        raise", "mtconnect", {"untyped"}, False),
] + lines_rows("csv", CSV, "CsvError", True) + lines_rows("feed", FEED, "FeedError", False) + [
    ("observation: finite check removed", OBS, '    if not math.isfinite(number):\n        raise ValidationError(f"{what} is not finite")', "    pass", "observation", {"invariant", "untyped"}, False),
    ("observation: bool accepted as a number", OBS, "    if isinstance(value, bool) or not isinstance(value, (int, float)):", "    if not isinstance(value, (int, float)):", "observation", {"invariant"}, False),
    ("observation: huge integer not caught", OBS, '    except OverflowError:  # an integer too large for a float\n        raise ValidationError(f"{what} is too large") from None',
     "    except ZeroDivisionError:\n        raise", "observation", {"untyped"}, False),
    ("observation: identifier checked with match", OBS, "ID_RE.fullmatch(value):  # fullmatch", "ID_RE.match(value):  # fullmatch", "observation", {"invariant"}, False),
    ("observation: unit not checked against the list", OBS, "    if not isinstance(value, str) or value not in UNITS:", "    if not isinstance(value, str):", "observation", {"invariant"}, False),
    ("observation: typed error replaced by ValueError", OBS, '        raise ValidationError(f"{what} is not a safe identifier")', '        raise ValueError(f"{what} is not a safe identifier")', "observation", {"untyped"}, False),
]


def run_fuzz(scratch, target, seeds, json_path):
    env = dict(os.environ, PYTHONPATH=os.path.join(scratch, "src"), PYTHONDONTWRITEBYTECODE="1")
    cmd = [sys.executable, "benchmarks/fuzz_parsers.py", "--tier", "default", "--seeds"] + [str(s) for s in seeds] + ["--targets", target, "--json", json_path]
    try:
        p = subprocess.run(cmd, cwd=scratch, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    except subprocess.TimeoutExpired:
        return 124, None
    try:
        with open(json_path, encoding="utf-8") as fh:
            return p.returncode, json.load(fh)
    except (OSError, ValueError):
        return p.returncode, None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True, help="the package folder (the one that holds src/ and benchmarks/)")
    ap.add_argument("--seeds", nargs="+", type=int, default=[1, 2])
    ap.add_argument("--rows", default="", help="only rows whose name contains this text")
    ap.add_argument("--check-anchors", action="store_true", help="only check that every old text occurs exactly once")
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    base = os.path.abspath(a.base)
    rows = [r for r in ROWS if a.rows in r[0]]
    problems = []
    for name, rel, old, new, target, kinds, equivalent in rows:
        text = open(os.path.join(base, rel), encoding="utf-8").read()
        counts = [text.count(o) for o in (old if isinstance(old, tuple) else (old,))]
        if counts.count(1) != 1 or sum(counts) != 1:
            problems.append((name, counts))
            print("ANCHOR PROBLEM  %-58s old text occurs %s times in %s (it must be exactly once, in one form)" % (name, counts, rel))
    if a.check_anchors or problems:
        print("anchors: %d rows, %d problems" % (len(rows), len(problems)))
        return 2 if problems else 0
    if os.path.exists(SCRATCH):
        shutil.rmtree(SCRATCH)
    shutil.copytree(base, SCRATCH, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".pytest_cache", "*.egg-info", "build", "dist"))
    print("scratch copy of %s (the folder given is never edited)" % base)
    clean = {}
    for target in sorted({r[4] for r in rows}):
        rc, rep = run_fuzz(SCRATCH, target, a.seeds, "/tmp/breakcheck_control.json")
        ok = rc == 0 and rep is not None and not rep["new_findings"]
        clean[target] = ok
        print("control (unbroken) %-12s exit %d %s" % (target, rc, "OK" if ok else "NOT CLEAN: %s" % (rep["new_findings"] if rep else "no report")))
    if not any(clean.values()):
        print("STOP: the unbroken copy is not clean for any target, so a break could not be told from what is already there")
        return 2
    results, missed, not_run = [], 0, 0
    for name, rel, old, new, target, kinds, equivalent in rows:
        if not clean[target]:
            not_run += 1
            results.append({"row": name, "target": target, "expected": sorted(kinds), "found": [], "verdict": "NOT RUN", "equivalent_expected": equivalent})
            print("%-62s %-24s (the unbroken copy is not clean for %s)" % (name, "NOT RUN", target))
            continue
        path = os.path.join(SCRATCH, rel)
        original = open(path, encoding="utf-8").read()
        old_text = next(o for o in (old if isinstance(old, tuple) else (old,)) if original.count(o) == 1)
        open(path, "w", encoding="utf-8").write(original.replace(old_text, new))
        try:
            rc, rep = run_fuzz(SCRATCH, target, a.seeds, "/tmp/breakcheck_row.json")
        finally:
            open(path, "w", encoding="utf-8").write(original)
        if rep is None:
            verdict, got = "NO REPORT", []
        elif rc == 2 and not rep["controls_ok"]:
            verdict, got = "CAUGHT (a control failed)", ["control"]
        else:
            got = sorted({f["kind"] for f in rep["findings"] if f["threat"] == "plain-data" and not f["known"]})
            verdict = ("CAUGHT" if set(got) & kinds else ("CAUGHT (other class)" if got else "MISSED"))
        if verdict == "MISSED" and not equivalent:
            missed += 1
        if verdict == "NO REPORT":
            missed += 1
        results.append({"row": name, "target": target, "expected": sorted(kinds), "found": got, "verdict": verdict, "equivalent_expected": equivalent})
        print("%-62s %-24s found %s%s" % (name, verdict, got, "  [equivalent expected: a second guard refuses the same input]" if equivalent and verdict == "MISSED" else ""))
    print("rows %d | caught %d | missed %d (not counting rows expected to be equivalent) | not run %d" % (len(rows), sum(1 for r in results if r["verdict"].startswith("CAUGHT")), missed, not_run))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(results, fh, indent=1)
    return 2 if not_run else (1 if missed else 0)


if __name__ == "__main__":
    sys.exit(main())
