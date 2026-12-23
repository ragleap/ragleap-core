"""Evidence grades and the competing-hypotheses matrix of the AI court (#1926, rules in docs/court-hypotheses.md).

Two analyst techniques in checkable form. An evidence item has two grades, kept apart and never combined into one score: how reliable its
source is (A to F) and how credible the information is (1 to 6). A grade is an input from a person (core/court/grades.py keeps them); this
module only reads the grades it is given. A claim is no stronger than its weakest cited item, on each scale separately. In the matrix, a person
marks every evidence item consistent, inconsistent or neutral for every hypothesis. An item whose marks are not all the same is diagnostic. Each
hypothesis is counted by what contradicts it; the count is not weighted by grades and is not a result.

A matrix is kept as one record of the proof log (core/court/prooflog.py). matrix_entry() makes that record and the caller appends it;
recorded_matrix() finds the last one in the records of a case. The record comes back untrusted: it counts only when it is exactly the record
matrix_entry() makes for the same matrix.

Plain code: no database, network, files, clock, randomness or model, and nothing from the rest of the code base. The caller gives plain
data and the module never reads the ledger. Every function returns a dict with "ok" and never raises; a refusal is {"ok": False, "error": code}.
Ids are checked by hand (ASCII digits, no leading zero) and ordered by (length, text), so no int() runs on outside text.
"""
import json
import unicodedata

SOURCE = ("A", "B", "C", "D", "E", "F")
INFORMATION = (1, 2, 3, 4, 5, 6)
SOURCE_MEANING = {"A": "completely reliable", "B": "usually reliable", "C": "fairly reliable", "D": "not usually reliable", "E": "unreliable",
                  "F": "reliability cannot be judged"}
INFORMATION_MEANING = {1: "confirmed by other sources", 2: "probably true", 3: "possibly true", 4: "doubtful", 5: "improbable",
                       6: "truth cannot be judged"}
MARKS = ("consistent", "inconsistent", "neutral")
LETTERS = {"consistent": "C", "inconsistent": "I", "neutral": "N"}
MARK_OF = {letter: mark for mark, letter in LETTERS.items()}
MIN_HYPOTHESES = 2
MAX_HYPOTHESES = 10
MAX_EVIDENCE = 200
MAX_TEXT = 500
MAX_ID = 12
MAX_NAME = 100
MAX_RECORD = 20000                  # characters of canonical JSON in one record, the same as prooflog.MAX_PAYLOAD
MAX_SEQS = 50                       # how many record numbers recorded_matrix() lists
RECORD_VERSION = 1
RECORD_KEYS = ("hypotheses", "v", "list", "evidence", "marks")
DIGITS = "0123456789"
# refused in a hypothesis text and in the name on a matrix besides the categories Cc (controls), Cs (surrogates), Zl and Zp (line and paragraph separators):
# the bidi marks, embeddings, overrides and isolates
BIDI = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
LAST_LINE = "Marks and grades are inputs. Fewest contradictions does not mean true."


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _ref_ok(s, letter) -> bool:
    return type(s) is str and 1 < len(s) <= MAX_ID and s[0] == letter and s[1] != "0" and all(c in DIGITS for c in s[1:])


def _order(ref):
    """Numeric order of well-formed ids without int(): a shorter number is smaller, and at the same length the text order is the number order."""
    return (len(ref), ref)


def _text_ok(s, limit=MAX_TEXT) -> bool:
    if type(s) is not str or len(s) > limit or not s.strip():
        return False
    return not any(c in BIDI or unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in s)


def _hypotheses(raw):
    """(hypotheses in id order, None) or (None, the refusal)."""
    if type(raw) is not list or len(raw) > MAX_HYPOTHESES:
        return None, _fail("bad_hypotheses")
    for entry in raw:
        if type(entry) is not dict or len(entry) != 2 or "id" not in entry or "text" not in entry:
            return None, _fail("bad_hypotheses")
        if not _ref_ok(entry["id"], "H") or not _text_ok(entry["text"]):
            return None, _fail("bad_hypotheses")
    if len(raw) < MIN_HYPOTHESES:
        return None, _fail("needs_two_hypotheses")
    if len({e["id"] for e in raw}) != len(raw):
        return None, _fail("duplicate_hypothesis")
    return sorted(({"id": e["id"], "text": e["text"]} for e in raw), key=lambda e: _order(e["id"])), None


def _refs(raw, low):
    """Evidence ids in numeric order, or None: a list of low to MAX_EVIDENCE well-formed ids with no repeats."""
    if type(raw) is not list or not low <= len(raw) <= MAX_EVIDENCE or not all(_ref_ok(r, "E") for r in raw) or len(set(raw)) != len(raw):
        return None
    return sorted(raw, key=_order)


def _grade(entry):
    """The grade of one item as a new dict, None when ungraded, or False when the entry is not a grade."""
    if entry is None:
        return None
    if type(entry) is not dict or "source" not in entry or "information" not in entry:
        return False
    source, information = entry["source"], entry["information"]
    if type(source) is not str or source not in SOURCE or type(information) is not int or information not in INFORMATION:
        return False
    return {"source": source, "information": information}


def _grades(raw, refs, optional):
    """({ref: grade or None} for the listed ids, None) or (None, the refusal). Only the listed ids are looked up."""
    if raw is None and optional:
        return {r: None for r in refs}, None
    if type(raw) is not dict:
        return None, _fail("bad_grades")
    out = {}
    for ref in refs:
        g = _grade(raw.get(ref))
        if g is False:
            return None, _fail("bad_grade", evidence=ref)
        out[ref] = g
    return out, None


def _cells(raw, refs, hids):
    """None when every cell is there with a mark, or the refusal."""
    if type(raw) is not dict or len(raw) > len(refs):
        return _fail("bad_cells")
    for row in raw.values():
        if type(row) is not dict or len(row) > len(hids):
            return _fail("bad_cells")
    known_refs, known_hids = set(refs), set(hids)
    for key, row in raw.items():
        if type(key) is not str or key not in known_refs:
            return _fail("unknown_cell")
        for h in row:
            if type(h) is not str or h not in known_hids:
                return _fail("unknown_cell")
    for ref in refs:
        for h in hids:
            if ref not in raw or h not in raw[ref]:
                return _fail("missing_cell", evidence=ref, hypothesis=h)
    for ref in refs:
        for h in hids:
            mark = raw[ref][h]
            if type(mark) is not str or mark not in MARKS:
                return _fail("bad_mark", evidence=ref, hypothesis=h)
    return None


def compare(hypotheses, evidence, cells, grades=None) -> dict:
    """The whole matrix, the diagnostic items and the count of contradictions of each hypothesis. Every cell must be given: a missing cell is
    refused, never filled in. Grades are shown beside each item and change nothing else."""
    hs, err = _hypotheses(hypotheses)
    if err:
        return err
    refs = _refs(evidence, 1)
    if refs is None:
        return _fail("bad_evidence_refs")
    hids = [h["id"] for h in hs]
    err = _cells(cells, refs, hids)
    if err:
        return err
    graded, err = _grades(grades, refs, True)
    if err:
        return err
    rows = []
    for ref in refs:
        marks = {h: cells[ref][h] for h in hids}
        rows.append({"evidence": ref, "grade": graded[ref], "marks": marks, "diagnostic": len(set(marks.values())) > 1})
    counted = []
    for h in hids:
        against = [row["evidence"] for row in rows if row["marks"][h] == "inconsistent"]
        counted.append((len(against), h, against))
    counted.sort(key=lambda c: c[0])                  # stable: hids are in id order, so a tie keeps that order
    ranking = [{"hypothesis": h, "rank": 1 + sum(1 for o in counted if o[0] < n), "inconsistent": n, "contradicted_by": against}
               for n, h, against in counted]
    return {"ok": True, "hypotheses": hs, "matrix": rows,
            "diagnostic": [row["evidence"] for row in rows if row["diagnostic"]],
            "not_diagnostic": [row["evidence"] for row in rows if not row["diagnostic"]],
            "ranking": ranking, "least_contradicted": [r["hypothesis"] for r in ranking if r["rank"] == 1]}


def claim_grade(evidence_refs, grades) -> dict:
    """The grade of a claim: the weakest source grade and, separately, the weakest information grade among the cited items. F and 6 are the
    weakest, because an item that cannot be judged lends no strength. A claim citing an ungraded item has no grade."""
    refs = _refs(evidence_refs, 0)
    if refs is None:
        return _fail("bad_evidence_refs")
    graded, err = _grades(grades, refs, False)
    if err:
        return err
    out = {"ok": True, "cited": len(refs), "source": None, "information": None, "source_items": [], "information_items": [],
           "ungraded": [r for r in refs if graded[r] is None]}
    if not refs or out["ungraded"]:
        return out
    for key, scale, items in (("source", SOURCE, "source_items"), ("information", INFORMATION, "information_items")):
        weakest = max(scale.index(graded[r][key]) for r in refs)
        out[key] = scale[weakest]
        out[items] = [r for r in refs if graded[r][key] == scale[weakest]]
    return out


def _layout(compared, show) -> list:
    """The lines of render(), from an answer of compare(). `show` is applied to each hypothesis text (a report gives its own wording check)."""
    hids = [h["id"] for h in compared["hypotheses"]]
    wide_h = max(len(h) for h in hids)
    wide_e = max(len("Item"), max(len(row["evidence"]) for row in compared["matrix"]))
    lines = ["Hypotheses"]
    lines += ["%s  %s" % (h["id"].ljust(wide_h), show(h["text"])) for h in compared["hypotheses"]]
    lines += ["", "Matrix (C consistent, I inconsistent, N neutral, * diagnostic; grade -- means not graded)",
              ("%s  %s  %s" % ("Item".ljust(wide_e), "Grade", "  ".join(h.ljust(wide_h) for h in hids))).rstrip()]
    for row in compared["matrix"]:
        g = row["grade"]
        grade = "--" if g is None else "%s%d" % (g["source"], g["information"])
        marks = "  ".join(LETTERS[row["marks"][h]].ljust(wide_h) for h in hids)
        lines.append(("%s  %s  %s  %s" % (row["evidence"].ljust(wide_e), grade.ljust(5), marks, "*" if row["diagnostic"] else "")).rstrip())
    lines += ["", "Items marked inconsistent with each hypothesis, fewest first"]
    for x in compared["ranking"]:
        lines.append(("%s  %d inconsistent  %s" % (x["hypothesis"].ljust(wide_h), x["inconsistent"], ", ".join(x["contradicted_by"]))).rstrip())
    lines += ["", LAST_LINE]
    return lines


def render(hypotheses, evidence, cells, grades=None) -> dict:
    """The matrix as plain text for a person: a line for each hypothesis, a line for each item with its grade, one mark letter per hypothesis
    and * on a diagnostic item, then the count of contradictions of each hypothesis. A refusal of compare() comes back as it is. The hypothesis
    texts are printed as given: a report must pass them through its own wording check."""
    r = compare(hypotheses, evidence, cells, grades)
    if not r["ok"]:
        return r
    return {"ok": True, "text": "\n".join(_layout(r, lambda text: text))}


def matrix_entry(hypotheses, evidence, cells, by) -> dict:
    """The proof log record of a matrix whose marks were given under the name `by`: {"ok": True, "entries": [entry]}, to be written with
    prooflog.append(case_id, **entry). It writes nothing. What compare() refuses is refused with the same answer. A matrix that does not fit
    in one record is refused with matrix_too_big and never cut. The grades are not in the record: they have a history of their own."""
    r = compare(hypotheses, evidence, cells)
    if not r["ok"]:
        return r
    who = by.strip() if type(by) is str else None
    if not _text_ok(who, MAX_NAME):
        return _fail("bad_by")
    hids = [h["id"] for h in r["hypotheses"]]
    payload = {"hypotheses": "matrix", "v": RECORD_VERSION, "list": r["hypotheses"], "evidence": [row["evidence"] for row in r["matrix"]],
               "marks": ["".join(LETTERS[row["marks"][h]] for h in hids) for row in r["matrix"]]}
    size = len(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True))      # as prooflog.canonical writes it
    if size > MAX_RECORD:
        return _fail("matrix_too_big", size=size, limit=MAX_RECORD)
    return {"ok": True, "entries": [{"kind": "note", "agent": who, "payload": payload, "tokens": 0}]}


def _is_matrix(record) -> bool:
    payload = record.get("payload") if type(record) is dict else None
    mark = payload.get("hypotheses") if type(payload) is dict else None
    return type(mark) is str and mark == "matrix"


def _decode(record):
    """(what the record holds in the form compare() takes, None) or (None, the problem). The shapes are checked first; then the record must be
    exactly the entry matrix_entry() makes from what was read, so another order, an extra key or an unstripped name is refused too."""
    payload = record["payload"]
    if type(record.get("seq")) is not int or record["seq"] < 1 or type(record.get("tokens")) is not int or type(record.get("kind")) is not str:
        return None, "bad_record"
    if len(payload) != len(RECORD_KEYS) or not all(k in payload for k in RECORD_KEYS) or type(payload["v"]) is not int:
        return None, "bad_record"
    hs, err = _hypotheses(payload["list"])
    if err:
        return None, err["error"]
    refs, marks = payload["evidence"], payload["marks"]
    if _refs(refs, 1) is None:
        return None, "bad_evidence_refs"
    if type(marks) is not list or len(marks) != len(refs):
        return None, "bad_record"
    if not all(type(row) is str and len(row) == len(hs) and all(c in MARK_OF for c in row) for row in marks):
        return None, "bad_record"
    cells = {ref: {h["id"]: MARK_OF[c] for h, c in zip(hs, row)} for ref, row in zip(refs, marks)}
    made = matrix_entry(hs, refs, cells, record.get("agent"))
    if not made["ok"] or made["entries"] != [{k: record[k] for k in ("kind", "agent", "payload", "tokens")}]:
        return None, "bad_record"
    return {"by": record["agent"], "hypotheses": hs, "evidence": list(refs), "cells": cells}, None


def recorded_matrix(records) -> dict:
    """The last matrix record in a list of records as prooflog.read() returns them: "seq", "by", "hypotheses", "evidence" and "cells" (as
    compare() takes them), with the "count" of matrix records and the numbers of the last MAX_SEQS of them in "seqs". When the last one
    cannot be used, "problem" says why and there is no matrix: an earlier one is never used instead."""
    if type(records) is not list:
        return _fail("bad_records")
    found = [r for r in records if _is_matrix(r)]
    out = {"ok": True, "count": len(found), "seqs": [r["seq"] for r in found if type(r.get("seq")) is int][-MAX_SEQS:],
           "seq": None, "by": None, "problem": None, "hypotheses": None, "evidence": None, "cells": None}
    if not found:
        return out
    last = found[-1]
    out["seq"] = last["seq"] if type(last.get("seq")) is int else None
    matrix, out["problem"] = _decode(last)
    out.update(matrix or {})
    return out
