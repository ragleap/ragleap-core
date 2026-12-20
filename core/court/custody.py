"""Custody records for copies of evidence (issue #1848, first slice).

The ledger keeps each original with its sha256, who added it and when, and `ledger.verify_integrity` re-checks
it. This module covers what happens after: every copy made from an original or from another copy (a transcript,
a translation, a crop, a redaction) is recorded with its parent, the operation, who made it, when, the tool and
the copy's own sha256. `verify_chain` checks that record and says plainly which checks ran and which could not.

Plain code: no network, no database, no files and no model. Nothing calls it yet. Every function returns a
dictionary with `ok` and never raises on bad input. A check reports what the records show, never that a piece
of evidence is genuine or not; the manipulation checks for media and documents are not part of this slice.
"""
import hashlib
import re
from datetime import datetime

from core.court import ledger

OPERATIONS = ("copy", "transcribe", "translate", "crop", "redact", "convert", "extract", "other")
MAX_COPIES = ledger.MAX_LIST

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_EVIDENCE_REF = re.compile(r"^E[1-9][0-9]{0,5}$")
_COPY_ID = re.compile(r"^C[1-9][0-9]{0,5}$")
_COPY_FIELDS = {"id", "parent", "operation", "actor", "at", "tool", "sha256", "note"}


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def digest(content):
    """The sha256 the ledger uses for a piece of text (UTF-8), or None if `content` is not text that UTF-8 can write (never raises)."""
    try:
        return hashlib.sha256(content.encode("utf-8")).hexdigest()
    except (AttributeError, UnicodeError):
        return None


def _time(value):
    """An aware datetime from an ISO 8601 string, or None. A time without a zone is refused: it cannot be ordered."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def _name(value, limit, required):
    if value is None and not required:
        return True
    return isinstance(value, str) and (bool(value.strip()) or not required) and len(value) <= limit


def _check_original(original):
    if not isinstance(original, dict) or not isinstance(original.get("ref"), str) or not _EVIDENCE_REF.match(original["ref"]):
        return None
    if not isinstance(original.get("sha256"), str) or not _HEX64.match(original["sha256"]):
        return None
    at = _time(original.get("added_at"))
    if at is None:
        return None
    return {"ref": original["ref"], "sha256": original["sha256"], "at": at}


def _check_copy(item):
    """The copy normalised, or a failure dict."""
    if not isinstance(item, dict):
        return _fail("bad_copy")
    unknown = set(item) - _COPY_FIELDS
    if unknown:
        return _fail("unknown_field", field=min(unknown, key=lambda k: (not isinstance(k, str), repr(k))))
    if not isinstance(item.get("id"), str) or not _COPY_ID.match(item["id"]):
        return _fail("bad_copy_id")
    parent = item.get("parent")
    if not isinstance(parent, str) or not (_EVIDENCE_REF.match(parent) or _COPY_ID.match(parent)):
        return _fail("bad_parent", id=item["id"])
    if item.get("operation") not in OPERATIONS:
        return _fail("bad_operation", id=item["id"])
    if not _name(item.get("actor"), ledger.MAX_NAME, True):
        return _fail("bad_actor", id=item["id"])
    if not _name(item.get("tool"), ledger.MAX_SOURCE, False) or not _name(item.get("note"), ledger.MAX_TEXT, False):
        return _fail("bad_text", id=item["id"])
    if not isinstance(item.get("sha256"), str) or not _HEX64.match(item["sha256"]):
        return _fail("bad_sha256", id=item["id"])
    at = _time(item.get("at"))
    if at is None:
        return _fail("bad_time", id=item["id"])
    return {"ok": True, "id": item["id"], "parent": parent, "operation": item["operation"], "sha256": item["sha256"], "at": at}


def _check_copies(copies):
    if not isinstance(copies, (list, tuple)) or len(copies) > MAX_COPIES:
        return _fail("bad_copies")
    checked, seen = [], set()
    for item in copies:
        one = _check_copy(item)
        if not one["ok"]:
            return one
        if one["id"] in seen:
            return _fail("duplicate_copy_id", id=one["id"])
        seen.add(one["id"])
        checked.append(one)
    return {"ok": True, "copies": checked}


def verify_chain(original, copies, contents=None):
    """Check the custody record of one original and its copies, in the order they were recorded.

    `original` is a ledger evidence entry (`ref`, `sha256`, `added_at`; other fields are ignored). `copies` is
    the list of copy records. `contents` optionally maps an id (`E1`, `C2`) to its text so its hash can be
    re-computed; an id without content is listed under `checks_not_run`, never counted as passed. Malformed input
    is refused with an error code; a record that is well formed but inconsistent comes back with `intact: false`
    and the problems found."""
    root = _check_original(original)
    if root is None:
        return _fail("bad_original")
    checked = _check_copies(copies)
    if not checked["ok"]:
        return checked
    if contents is None:
        contents = {}
    if not isinstance(contents, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in contents.items()):
        return _fail("bad_contents")

    problems, times, hashes = [], {root["ref"]: root["at"]}, {root["ref"]: root["sha256"]}
    all_ids = {root["ref"]} | {c["id"] for c in checked["copies"]}
    for item in checked["copies"]:
        parent = item["parent"]
        if parent not in all_ids:
            problems.append({"code": "unknown_parent", "item": item["id"], "parent": parent})
        elif parent not in times:
            problems.append({"code": "parent_not_earlier", "item": item["id"], "parent": parent})
        elif item["at"] < times[parent]:
            problems.append({"code": "dated_before_parent", "item": item["id"], "parent": parent})
        times[item["id"]] = item["at"]
        hashes[item["id"]] = item["sha256"]

    checks_run, checks_not_run = ["structure", "parents", "time_order"], []
    for item_id in [root["ref"]] + [c["id"] for c in checked["copies"]]:
        check = "hash:" + item_id
        if item_id not in contents:
            checks_not_run.append({"check": check, "reason": "no content supplied for " + item_id})
            continue
        checks_run.append(check)
        if digest(contents[item_id]) != hashes[item_id]:
            problems.append({"code": "hash_mismatch", "item": item_id})

    return {"ok": True, "kind": "court_custody_check", "original": root["ref"], "copies": len(checked["copies"]),
            "intact": not problems, "fully_checked": not checks_not_run,
            "problems": problems, "checks_run": checks_run, "checks_not_run": checks_not_run}


def lineage(copies, copy_id):
    """The path from a copy back to its original, with the operations applied along the way (newest first)."""
    checked = _check_copies(copies)
    if not checked["ok"]:
        return checked
    by_id = {c["id"]: c for c in checked["copies"]}
    if not isinstance(copy_id, str) or copy_id not in by_id:
        return _fail("unknown_copy")
    path, operations, current = [copy_id], [], copy_id
    while current in by_id:
        item = by_id[current]
        operations.append(item["operation"])
        current = item["parent"]
        if current in path:
            return _fail("cycle", id=current)
        path.append(current)
    if not _EVIDENCE_REF.match(current):
        return _fail("unknown_parent", parent=current)
    return {"ok": True, "path": path, "operations": operations}
