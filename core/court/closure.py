"""Closure criteria for the AI court (issue #2058, docs/court-closure.md): is a work package closed or open, and for which reasons.

A package is closed only when five conditions hold for every claim in it: the figures were checked, each cited item has a recorded position,
no question is open, the claims passed the gate and still count, and a replication agrees where one is required. A condition holds only when a
record shows it: a record that is missing, malformed or of another form never counts in favour.

Plain code over what the caller read: the case file, the whole proof log (#1882) and the list of claims of each package. No database, no
network, no files, no model, no clock, and nothing is written. The chain of the log is computed again before anything is read out of it, and
the payloads are then read from the exact text that was hashed. evaluate returns a dict with "ok" and never raises. Outside values are compared
by exact type (type(x) is str), as in crossexam.py. No stored text is returned, only codes, refs, question ids, counts and the package ids.

Closed does not mean true. Coverage counts say what was checked and cited. They are not accuracy. Accuracy is measured only on known-answer
cases.
"""
import json

from core.court import crossexam, forensics, locators, messages, prooflog

MAX_PACKAGES = 64               # as in the plan of the orchestrator
MAX_CLAIMS = 200                # in one package
MAX_ROWS = 5000                 # claims, and evidence items, in the case file
MAX_REFS = 200                  # evidence refs in one claim, as in the ledger
MAX_CLAIM_TEXT = 5000           # as in the ledger
MAX_DEPTH = 8                   # nesting of a payload, as prooflog.append accepts it
MAX_REASONS = 200               # listed for one package
MAX_ID = 64
ID_START = "".join(c for c in messages.NAME_CHARS if c.isalnum())
STATUSES = ("supported", "assumption", "unsupported")
AGREEMENT = "court_replication_agreement"
CODES = {
    "figures": ("figures_not_checked", "figures_count_differs", "check_not_passed"),
    "citations": ("no_citation", "evidence_not_in_file", "citation_without_locator", "evidence_changed"),
    "questions": ("question_open",),
    "claims": ("no_claims", "claim_not_in_ledger", "claim_row_malformed", "claim_is_assumption", "claim_is_unsupported",
               "claim_admitted_assumption", "claim_unanswered", "evidence_requested"),
    "replication": ("replication_not_supplied", "replication_case_not_found", "replication_not_scored", "replication_differs"),
}
CONDITIONS = tuple(CODES)
REASONS = tuple(code for codes in CODES.values() for code in codes)
UNREAD = {"no_claims", "claim_not_in_ledger", "claim_row_malformed"}         # no text and no citation was read, so nothing shows that they are right
COUNTS = ("claims", "claims_checked", "figures", "citations", "citations_located", "located_by_quote", "located_by_answer", "located_by_gate", "questions",
          "questions_open", "questions_answered", "questions_admitted", "questions_unanswered")


def _fail(code, **more):
    out = {"ok": False, "closed": False, "error": code}
    out.update(more)
    return out


def _ref(value, letter) -> bool:
    return type(value) is str and messages._ref_ok(value, letter)


def _id(value, others) -> bool:
    """An id that starts with a letter or a digit and holds only those and the characters in `others`."""
    return type(value) is str and 0 < len(value) <= MAX_ID and value[0] in ID_START and all(c in ID_START or c in others for c in value)


def _number(ref) -> int:
    return int(ref[1:])


# ---------------------------------------------------------------- the inputs: (what was read, None) or (None, the refusal)

def _by_ref(rows, letter):
    """The rows by their ref, or None when one is no row or two have the same ref."""
    if not all(crossexam._dict(row) and _ref(row.get("ref"), letter) for row in rows):
        return None
    found = {row["ref"]: row for row in rows}
    return found if len(found) == len(rows) else None


def _read_file(file):
    if not crossexam._dict(file) or file.get("ok") is not True or not crossexam._dict(file.get("case")):
        return None, _fail("bad_file")
    case, evidence, claims = file["case"].get("id"), file.get("evidence"), file.get("claims")
    if type(case) is not str or not messages._case_ok(case) or type(evidence) is not list or type(claims) is not list or len(evidence) > MAX_ROWS:
        return None, _fail("bad_file")
    if len(claims) > MAX_ROWS:
        return None, _fail("too_many_claims")
    items, rows = _by_ref(evidence, "E"), _by_ref(claims, "C")
    if items is None or rows is None or not all(crossexam._hash_ok(item.get("sha256")) for item in items.values()):
        return None, _fail("bad_file")
    bounds = {}
    for ref, item in items.items():
        raw = item.get("locator_bounds")
        if raw is not None:
            normalized = locators.normalize_bounds(raw)
            if not normalized["ok"] or normalized["bounds"] != raw:
                return None, _fail("bad_file")
        bounds[ref] = raw
    return (case, {ref: item["sha256"] for ref, item in items.items()}, bounds, rows), None


def _plain(value) -> bool:
    """Only plain JSON values, at most MAX_DEPTH deep, and not more of them than a payload has room for. Checked without recursion and before
    the value is written as JSON: each value needs at least one character there, so a small object that is huge as text is found at once."""
    stack, size = [(value, 1)], 0
    while stack:
        item, depth = stack.pop()
        kind = type(item)
        if kind is dict or kind is list:
            size += len(item)
            if depth > MAX_DEPTH or size > prooflog.MAX_PAYLOAD or kind is dict and not crossexam._dict(item):
                return False
            stack.extend((x, depth + 1) for x in (item.values() if kind is dict else item))
        elif not (item is None or kind is str or kind is int or kind is float or kind is bool):
            return False
    return True


def _payload_text(record):
    """The payload of a record as the text that was hashed, or None when the record does not have the form prooflog.read returns."""
    if (not crossexam._dict(record) or any(type(record.get(k)) is not str for k in ("prev", "digest", "kind", "agent", "at"))
            or type(record.get("seq")) is not int or not crossexam._whole(record.get("tokens"), 0, crossexam.MAX_SEQ)
            or type(record.get("payload")) is not dict or not _plain(record["payload"])):
        return None
    try:
        text = prooflog.canonical(record["payload"])
    except ValueError:                                           # nan, infinity, or a whole number of thousands of digits
        return None
    return text if len(text) <= prooflog.MAX_PAYLOAD else None


def _read_records(records, case, chain):
    """The records with their payloads read back from the hashed text, when they are the whole log that prooflog.verify saw."""
    if type(records) is not list:
        return None, _fail("bad_records")
    if len(records) > crossexam.MAX_RECORDS:
        return None, _fail("too_many_records")
    if not crossexam._dict(chain):
        return None, _fail("bad_chain")
    if chain.get("ok") is not True:
        return None, _fail("chain_not_verified")
    if not crossexam._whole(chain.get("length"), 0, crossexam.MAX_SEQ) or not crossexam._hash_ok(chain.get("head")):
        return None, _fail("bad_chain")
    read, prev = [], prooflog.GENESIS
    for n, record in enumerate(records, 1):
        text = _payload_text(record)
        if text is None:
            return None, _fail("chain_broken", seq=n, problem="record")
        if record["seq"] != n:
            return None, _fail("chain_broken", seq=n, problem="gap")
        if record["prev"] != prev:
            return None, _fail("chain_broken", seq=n, problem="prev")
        prev = prooflog.record_digest(prev, case, n, record["kind"], record["agent"], text, record["tokens"], record["at"])
        if record["digest"] != prev:
            return None, _fail("chain_broken", seq=n, problem="digest")
        read.append({"kind": record["kind"], "agent": record["agent"], "payload": json.loads(text), "tokens": record["tokens"]})
    if chain["length"] != len(records) or chain["head"] != prev:
        return None, _fail("log_not_whole")
    return read, None


def _read_integrity(integrity, evidence):
    """The refs of the changed items. An answer about other items than those in the case file is refused: the caller reads both again."""
    if not crossexam._dict(integrity) or integrity.get("ok") is not True:
        return None, _fail("bad_integrity")
    checked, changed = integrity.get("checked"), integrity.get("changed")
    if (type(checked) is not int or checked != len(evidence) or type(changed) is not list
            or not all(type(ref) is str and ref in evidence for ref in changed) or integrity.get("intact") is not (not changed)):
        return None, _fail("bad_integrity")
    return set(changed), None


def _package_ok(package) -> bool:
    if not crossexam._dict(package) or package.keys() != {"id", "claims", "replication"}:
        return False
    claims, wanted = package["claims"], package["replication"]
    return (_id(package["id"], "._:-") and type(claims) is list and len(claims) <= MAX_CLAIMS and all(_ref(c, "C") for c in claims)
            and len(set(claims)) == len(claims) and (wanted is None or _id(wanted, "_-")))


def _packages_problem(packages):
    if type(packages) is not list or not packages:
        return _fail("bad_packages")
    if len(packages) > MAX_PACKAGES:
        return _fail("too_many_packages")
    if not all(_package_ok(p) for p in packages) or len({p["id"] for p in packages}) != len(packages):
        return _fail("bad_packages")
    claims = [c for p in packages for c in p["claims"]]
    return _fail("claim_in_two_packages") if len(set(claims)) != len(claims) else None


def _read_replication(report):
    """The cases of an agreement report by id. What it says about known answers is not read."""
    if report is None:
        return None, None
    if (not crossexam._dict(report) or report.get("ok") is not True or type(report.get("kind")) is not str or report["kind"] != AGREEMENT
            or type(report.get("cases")) is not list):
        return None, _fail("bad_replication")
    found = {}
    for row in report["cases"]:
        if (not crossexam._dict(row) or not _id(row.get("case_id"), "_-") or row["case_id"] in found or type(row.get("both_scored")) is not bool
                or not all(k in row and (row[k] is None or type(row[k]) is bool) for k in ("same_verdict", "same_cited_evidence"))):
            return None, _fail("bad_replication")
        found[row["case_id"]] = row
    return found, None


# ---------------------------------------------------------------- the conditions

def _row_ok(row) -> bool:
    text, status, refs = row.get("text"), row.get("status"), row.get("evidence")
    positions = row.get("evidence_locators", {})
    return (type(text) is str and len(text) <= MAX_CLAIM_TEXT and type(status) is str and status in STATUSES and type(refs) is list
            and len(refs) <= MAX_REFS and all(_ref(r, "E") for r in refs) and len(set(refs)) == len(refs)
            and type(positions) is dict and len(positions) <= MAX_REFS and all(_ref(ref, "E") and ref in refs for ref in positions))


class _Case:
    """What the file and the log show about each claim."""

    def __init__(self, evidence, bounds, rows, changed, records):
        self.evidence, self.bounds, self.rows, self.changed = evidence, bounds, rows, changed
        self.counts, self.quotes, self.locator_checks, self.failed = {}, set(), set(), set()
        # claim: the counts of its number checks; (claim, item); (claim, item, canonical locator); claims
        for record in records:
            if record["kind"] == "check":
                self.take_check(record["payload"], record["tokens"])
        self.log = crossexam.state(records)
        self.questions, self.answers = {}, set()                 # claim: its questions; (claim, item, hash of the item)
        for q in self.log["questions"]:
            self.questions.setdefault(q["claim"], []).append(q)
            if q["id"] in self.log["cited"]:
                cited = self.log["cited"][q["id"]]
                self.answers.add((q["claim"], cited["evidence"], cited["sha256"]))

    def take_check(self, payload, tokens):
        """A check counts only in the form that prooflog.log_gate_result writes for an answer of the gate."""
        subject, checker, detail = (payload.get(k) for k in ("subject", "checker", "detail"))
        if type(subject) is not str:
            return
        if payload.get("ok") is not True:
            self.failed.add(subject)
        elif tokens == 0 and payload.keys() == {"checker", "subject", "ok", "detail"} and type(detail) is dict:
            if checker == "numbers" and detail.keys() == {"checked"} and crossexam._whole(detail["checked"], 0, crossexam.MAX_SEQ):
                self.counts.setdefault(subject, set()).add(detail["checked"])
            elif (checker == "quote" and detail.keys() == {"ref", "start", "end"} and type(detail["ref"]) is str
                    and crossexam._whole(detail["start"], 0, crossexam.MAX_SEQ)
                    and crossexam._whole(detail["end"], detail["start"] + 1, crossexam.MAX_SEQ)):
                self.quotes.add((subject, detail["ref"]))
            elif checker == "locator" and detail.keys() == {"ref", "locator"} and type(detail["ref"]) is str:
                ref, locator = detail["ref"], detail["locator"]
                checked = locators.validate_locator(locator, self.bounds.get(ref))
                if checked["ok"]:
                    encoded = json.dumps(checked["locator"], sort_keys=True, separators=(",", ":"))
                    self.locator_checks.add((subject, ref, encoded))

    def claim(self, ref, count) -> list:
        """Every reason that keeps this claim open, in the order of REASONS. What was seen is added to `count`."""
        row, found = self.rows.get(ref), {}
        if row is None:
            found["claim_not_in_ledger"] = {}
        elif not _row_ok(row):
            found["claim_row_malformed"] = {}
        else:
            self.take_row(ref, row, found, count)
        if ref in self.failed:
            found["check_not_passed"] = {}
        for q in self.questions.get(ref, []):
            count["questions"] += 1
            count["questions_" + q["status"]] += 1
            code = self.question_code(q)
            if code:
                found.setdefault(code, {"questions": []})["questions"].append(q["id"])
        count["claims"] += 1
        count["claims_checked"] += not found.keys() & (UNREAD | set(CODES["figures"]))
        return [{"code": code, "claim": ref, **found[code]} for code in REASONS if code in found]

    def take_row(self, ref, row, found, count):
        """The figures, the citations and the status of a claim, from its row in the case file."""
        figures, cited = len(forensics.numbers_in(row["text"])), sorted(row["evidence"], key=_number)
        if ref not in self.counts:
            found["figures_not_checked"] = {}
        elif figures not in self.counts[ref]:                    # the check was about another text
            found["figures_count_differs"] = {}
        quoted = {e for e in cited if (ref, e) in self.quotes}
        answered = {e for e in cited if (ref, e, self.evidence.get(e)) in self.answers}
        persisted = set()
        positions = row.get("evidence_locators", {})
        for evidence_ref in cited:
            locator = positions.get(evidence_ref)
            if locator is not None:
                checked = locators.validate_locator(locator, self.bounds.get(evidence_ref))
                if checked["ok"]:
                    encoded = json.dumps(checked["locator"], sort_keys=True, separators=(",", ":"))
                    if (ref, evidence_ref, encoded) in self.locator_checks:
                        persisted.add(evidence_ref)
        if not cited:
            found["no_citation"] = {}
        for code, refs in (("evidence_not_in_file", [e for e in cited if e not in self.evidence]),
                           ("citation_without_locator", [e for e in cited if e not in quoted | answered | persisted]),
                           ("evidence_changed", [e for e in cited if e in self.changed])):
            if refs:
                found[code] = {"evidence": refs}
        if row["status"] != "supported":
            found["claim_is_" + row["status"]] = {}
        for name, n in (("figures", figures), ("citations", len(cited)), ("citations_located", len(quoted | answered | persisted)),
                        ("located_by_quote", len(quoted)), ("located_by_answer", len(answered)), ("located_by_gate", len(persisted))):
            count[name] += n

    def question_code(self, question):
        """The reason a question gives, or None when it was answered."""
        if question["status"] == "admitted":
            effect = self.log["effects"].get(question["claim"], {"questions": []})
            return "claim_admitted_assumption" if question["id"] in effect["questions"] else "evidence_requested"
        return {"open": "question_open", "unanswered": "claim_unanswered"}.get(question["status"])


def _replication_code(wanted, report):
    """The reason a required replication gives, or None when it agrees."""
    if report is None:
        return "replication_not_supplied"
    if wanted not in report:
        return "replication_case_not_found"
    row = report[wanted]
    if not row["both_scored"]:
        return "replication_not_scored"
    return None if row["same_verdict"] is True and row["same_cited_evidence"] is True else "replication_differs"


def _package(case, package, report) -> dict:
    count = dict.fromkeys(COUNTS, 0)
    reasons = [reason for ref in sorted(package["claims"], key=_number) for reason in case.claim(ref, count)]
    if not package["claims"]:
        reasons.append({"code": "no_claims"})
    required = package["replication"] is not None
    code = _replication_code(package["replication"], report) if required else None
    if code:
        reasons.append({"code": code})
    codes = {reason["code"] for reason in reasons}
    conditions = {name: not codes & set(CODES[name]) for name in CONDITIONS}
    if codes & UNREAD:
        conditions.update(figures=False, citations=False)
    if not required:
        conditions["replication"] = None
    out = {"closed": not reasons, "state": "open" if reasons else "closed", "conditions": conditions, "reasons": reasons[:MAX_REASONS], "coverage": count}
    if len(reasons) > MAX_REASONS:
        out["reasons_total"] = len(reasons)
    return out


# ---------------------------------------------------------------- the public function

def evaluate(file, records, chain, integrity, packages, replication=None) -> dict:
    """Which packages are closed, and every reason why the others are open.
    - `file`: what ledger.case_file returned; `integrity`: what ledger.verify_integrity returned;
    - `records`: all records of the log, from prooflog.read page by page; `chain`: what prooflog.verify returned;
    - `packages`: [{"id": "documents-01", "claims": ["C1", "C4"], "replication": None}] from the trusted controller, where `replication` is
      None (not required) or the id of a case in the agreement report;
    - `replication`: what replication.agreement returned, or None.
    Input that cannot be used is refused with "ok" and "closed" both False. The answer is true for the "head" and "length" it names."""
    read, err = _read_file(file)
    if err:
        return err
    case, evidence, bounds, rows = read
    log, err = _read_records(records, case, chain)
    if err:
        return err
    changed, err = _read_integrity(integrity, evidence)
    if err:
        return err
    err = _packages_problem(packages)
    if err:
        return err
    report, err = _read_replication(replication)
    if err:
        return err
    seen = _Case(evidence, bounds, rows, changed, log)
    out = {p["id"]: _package(seen, p, report) for p in packages}
    coverage = {name: sum(p["coverage"][name] for p in out.values()) for name in COUNTS}
    coverage.update(crossexam_skipped=seen.log["skipped"], crossexam_ignored=seen.log["ignored"])
    return {"ok": True, "head": chain["head"], "length": len(log), "packages": out, "coverage": coverage}
