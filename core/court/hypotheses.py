"""Evidence grades and the competing-hypotheses matrix of the AI court (#1926, rules in docs/court-hypotheses.md).

Two analyst techniques in checkable form. An evidence item has two grades, kept apart and never combined into one score: how reliable its
source is (A to F) and how credible the information is (1 to 6). A grade is an input from a person (core/court/grades.py keeps them); this
module only reads the grades it is given. A claim is no stronger than its weakest cited item, on each scale separately. In the matrix, a person
marks every evidence item consistent, inconsistent or neutral for every hypothesis. An item whose marks are not all the same is diagnostic. Each
hypothesis is counted by what contradicts it; the count is not weighted by grades and is not a result.

Plain code: no database, network, files, clock, randomness or model, and nothing from the rest of the code base. The caller gives plain
data and the module never reads the ledger. Every function returns a dict with "ok" and never raises; a refusal is {"ok": False, "error": code}.
Ids are checked by hand (ASCII digits, no leading zero) and ordered by (length, text), so no int() runs on outside text.
"""
import unicodedata

SOURCE = ("A", "B", "C", "D", "E", "F")
INFORMATION = (1, 2, 3, 4, 5, 6)
SOURCE_MEANING = {"A": "completely reliable", "B": "usually reliable", "C": "fairly reliable", "D": "not usually reliable", "E": "unreliable",
                  "F": "reliability cannot be judged"}
INFORMATION_MEANING = {1: "confirmed by other sources", 2: "probably true", 3: "possibly true", 4: "doubtful", 5: "improbable",
                       6: "truth cannot be judged"}
MARKS = ("consistent", "inconsistent", "neutral")
LETTERS = {"consistent": "C", "inconsistent": "I", "neutral": "N"}
MIN_HYPOTHESES = 2
MAX_HYPOTHESES = 10
MAX_EVIDENCE = 200
MAX_TEXT = 500
MAX_ID = 12
DIGITS = "0123456789"
# refused in a hypothesis text besides the categories Cc (controls), Cs (surrogates), Zl and Zp (line and paragraph separators):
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


def _text_ok(s) -> bool:
    if type(s) is not str or len(s) > MAX_TEXT or not s.strip():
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


def render(hypotheses, evidence, cells, grades=None) -> dict:
    """The matrix as plain text for a person: a line for each hypothesis, a line for each item with its grade, one mark letter per hypothesis
    and * on a diagnostic item, then the count of contradictions of each hypothesis. A refusal of compare() comes back as it is. The hypothesis
    texts are printed as given: a report must pass them through its own wording check."""
    r = compare(hypotheses, evidence, cells, grades)
    if not r["ok"]:
        return r
    hids = [h["id"] for h in r["hypotheses"]]
    wide_h = max(len(h) for h in hids)
    wide_e = max(len("Item"), max(len(row["evidence"]) for row in r["matrix"]))
    lines = ["Hypotheses"]
    lines += ["%s  %s" % (h["id"].ljust(wide_h), h["text"]) for h in r["hypotheses"]]
    lines += ["", "Matrix (C consistent, I inconsistent, N neutral, * diagnostic; grade -- means not graded)",
              ("%s  %s  %s" % ("Item".ljust(wide_e), "Grade", "  ".join(h.ljust(wide_h) for h in hids))).rstrip()]
    for row in r["matrix"]:
        g = row["grade"]
        grade = "--" if g is None else "%s%d" % (g["source"], g["information"])
        marks = "  ".join(LETTERS[row["marks"][h]].ljust(wide_h) for h in hids)
        lines.append(("%s  %s  %s  %s" % (row["evidence"].ljust(wide_e), grade.ljust(5), marks, "*" if row["diagnostic"] else "")).rstrip())
    lines += ["", "Items marked inconsistent with each hypothesis, fewest first"]
    for x in r["ranking"]:
        lines.append(("%s  %d inconsistent  %s" % (x["hypothesis"].ljust(wide_h), x["inconsistent"], ", ".join(x["contradicted_by"]))).rstrip())
    lines += ["", LAST_LINE]
    return {"ok": True, "text": "\n".join(lines)}
