"""Cross-examination for the AI court (issue #2058, docs/court-crossexam.md): typed questions, checked answers, round limits and closing.

A critic asks a typed question about a claim. An advocate answers with exactly one of a citation with a locator, a calculation that checks
out, or an admission. When the cross-examination closes, the claim of a question that is still open counts as unsupported.

Nothing here writes: a function that accepts something returns "entries", and the caller puts them in the proof log (#1882) in order. What
happened is always worked out again from the records of the log. Those are untrusted, so for each one the entry this module would have written
is built from its checked values, and the record counts only if it is exactly that entry.

Plain code: no database, no network, no files, no model, no clock. Public functions return dicts with "ok" and never raise. Outside values are
compared by exact type (type(x) is str), because a subclass can bring its own comparison that raises.
"""
import ast

from core.court import forensics, locators, messages, tokens
from core.court.evidence_stop import MissingEvidence

MAX_ROUNDS = 10
MAX_QUESTIONS = 200
MAX_RECORDS = 10000
MAX_ITEMS = 200                 # claims, and evidence items, in one call (a claim cites at most as many in the ledger)
MAX_SEQ = 2 ** 53 - 1           # the largest whole number every JSON reader keeps exactly
ROLE_CRITIC = "critic"
ROLE_ADVOCATE = "advocate"
ADMISSIONS = ("assumption", "not_in_file")


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


# ---------------------------------------------------------------- checks of outside values

def _text(value) -> str:
    """The value when it is plain text, else "" (which no check below accepts as an id, a name or a word)."""
    return value if type(value) is str else ""


def _dict(value) -> bool:
    return type(value) is dict and all(type(k) is str for k in value)


def _whole(value, low, high) -> bool:
    return type(value) is int and low <= value <= high


def _hash_ok(value) -> bool:
    return type(value) is str and len(value) == 64 and all(c in messages.HEX for c in value)


def _note_ok(text) -> bool:
    return type(text) is str and len(text) <= messages.MAX_TEXT and not any(ord(c) < 32 and c not in "\n\t" for c in text)


def _same(value, expected) -> bool:
    """Equal, with the same types all the way down (True is not 1). It goes only as deep as `expected`, which this module built."""
    if type(value) is not type(expected):
        return False
    if type(expected) is dict:
        return _dict(value) and value.keys() == expected.keys() and all(_same(value[k], expected[k]) for k in expected)
    if type(expected) is list:
        return len(value) == len(expected) and all(_same(v, e) for v, e in zip(value, expected))
    return value == expected


def _claims_ok(claims) -> bool:
    return type(claims) is list and len(claims) <= MAX_ITEMS and all(_dict(c) and messages._ref_ok(_text(c.get("ref")), "C") for c in claims)


def _evidence_ok(evidence) -> bool:
    return _dict(evidence) and len(evidence) <= MAX_ITEMS and all(
        messages._ref_ok(ref, "E") and _dict(item) and item.keys() == {"sha256", "bounds"} and _hash_ok(item["sha256"])
        and (item["bounds"] is None or _dict(item["bounds"])) for ref, item in evidence.items())


# ---------------------------------------------------------------- the entries, for new ones and for checking recorded ones

def _entry(kind, agent, **payload) -> dict:
    return {"kind": kind, "agent": agent, "payload": payload, "tokens": 0}


def _round_entry(number, limit) -> dict:
    return _entry("note", "", crossexam="round", round=number, limit=limit)


def _question_entry(number, message) -> dict:
    return _entry("message", message["from"], crossexam="question", round=number, role=ROLE_CRITIC, message=message)


def _answer_entry(number, agent, question, fields) -> dict:
    return _entry("message", agent, crossexam="admission" if "type" in fields else "answer", round=number, role=ROLE_ADVOCATE,
                  question=question["id"], claim=question["claim"], **fields)


def _unanswered_entry(number, limit, question, reason) -> dict:
    return _entry("note", "", crossexam="unanswered", question=question["id"], claim=question["claim"], status="unsupported", round=number,
                  limit=limit, reason=reason)


def _closed_entry(number, limit, unanswered, reason) -> dict:
    return _entry("note", "", crossexam="closed", round=number, limit=limit, unanswered=unanswered, reason=reason)


def _question_message(case, seq, critic, to, claim, ask, text, ref) -> dict:
    """messages.make, given only plain values: it writes the message down as JSON before it checks it."""
    return messages.make(_text(case), seq if _whole(seq, 1, MAX_SEQ) else 0, _text(critic), _text(to), "question", claim=_text(claim),
                         evidence=() if ref is None else [_text(ref)], text=_text(text), ask=_text(ask))


def _question_key(message):
    """Two questions with the same key are the same question: case and white space of the text do not count."""
    return message["claim"], message["ask"], "".join(message.get("evidence", [])), " ".join(message.get("text", "").split()).lower()


# ---------------------------------------------------------------- the three forms: (the fields of the payload, None) or (None, the refusal)

def _citation(citation, evidence):
    if not _dict(citation) or citation.keys() != {"evidence", "locator"}:
        return None, _fail("answer_needs_form")
    ref = _text(citation["evidence"])
    if not messages._ref_ok(ref, "E"):
        return None, _fail("bad_evidence_ref")
    if ref not in evidence:
        return None, _fail("unknown_evidence")
    found = _locate(citation["locator"], evidence[ref]["bounds"])
    if not found["ok"]:
        return None, found
    return {"form": "citation", "evidence": ref, "sha256": evidence[ref]["sha256"], "locator": found["locator"]}, None


def _locate(locator, bounds) -> dict:
    """locators.validate_locator, which compares these values as they are, so anything but plain text in them is taken out first."""
    if bounds is not None:
        members = bounds.get("members")
        if (type(bounds.get("kind")) is not str or type(members) in (list, tuple, frozenset)
                and not all(type(m) is str for m in members)):
            bounds = None
    return locators.validate_locator(locator if _dict(locator) else None, bounds)


def _decimal_ok(text) -> bool:
    """The form of a result: a number of at most 400 characters, with a sign, a point and 12 decimal places at most."""
    return type(text) is str and 0 < len(text) <= forensics.MAX_NUMBER_TEXT + 14 and all(c in messages.DIGITS + "-." for c in text)


def _sum_problem(expression, claimed):
    """What is wrong with the two texts of a calculation before anything is computed, or None."""
    if type(expression) is not str or type(claimed) is not str:
        return "not_text"
    if len(expression) > forensics.MAX_EXPRESSION or len(claimed) > forensics.MAX_NUMBER_TEXT:
        return "too_long"
    if not expression.strip() or not claimed.strip():
        return "empty"
    return None


def _calculation(calculation):
    def invalid(detail):
        return None, _fail("calculation_invalid", detail=detail)
    if not _dict(calculation) or calculation.keys() != {"expression", "claimed"}:
        return invalid("bad_shape")
    expression, claimed = calculation["expression"], calculation["claimed"]
    problem = _sum_problem(expression, claimed)
    if problem:
        return invalid(problem)
    try:
        r = forensics.check_equation(expression, claimed)
    except (TypeError, ValueError):                              # it raises on a result of more than 400 characters
        return invalid("too_big")
    if r.get("error"):
        return invalid(r.get("detail", r["error"]))
    if not any(isinstance(n, (ast.BinOp, ast.Call)) for n in ast.walk(ast.parse(expression.strip(), mode="eval"))):
        return None, _fail("not_a_calculation")
    if not r["ok"]:
        return None, _fail("calculation_wrong", computed=r["left"])
    return {"form": "calculation", "expression": expression, "claimed": claimed, "result": r["left"]}, None


def _admission(admission, question_id):
    kind = _text(admission.get("type")) if _dict(admission) else ""
    if kind not in ADMISSIONS or not admission.keys() <= ({"type", "text", "provider"} if kind == "not_in_file" else {"type", "text"}):
        return None, _fail("bad_admission")
    text = _text(admission.get("text"))
    request = {"key": "crossexam." + question_id[:32], "description": text, "provider": _text(admission.get("provider", "unknown"))}
    try:
        MissingEvidence(**request)                               # an assumption follows the same rule for its text
    except ValueError:
        return None, _fail("bad_admission")
    if kind == "assumption":
        return {"type": kind, "text": text, "status": "assumption"}, None
    return {"type": kind, "text": text, "missing": [text], "request": request}, None


def _recorded_fields(payload, question_id):
    """The fields of a recorded answer when their form is right, or None. The bounds of a citation are not in the record, and a calculation
    is not computed again: a log full of slow ones would take many seconds."""
    if payload["crossexam"] == "admission":
        admission, request = {k: payload[k] for k in ("type", "text") if k in payload}, payload.get("request")
        if _dict(request) and "provider" in request:
            admission["provider"] = request["provider"]
        return _admission(admission, question_id)[0]
    if _text(payload.get("form")) == "calculation":
        fields = {"form": "calculation", **{k: payload.get(k) for k in ("expression", "claimed", "result")}}
        if _sum_problem(fields["expression"], fields["claimed"]) or not _decimal_ok(fields["result"]):
            return None
    else:
        ref, sha256, locator = _text(payload.get("evidence")), payload.get("sha256"), payload.get("locator")
        if not messages._ref_ok(ref, "E") or not _hash_ok(sha256) or _locate(locator, None)["error"] != "locator_bounds_unavailable":
            return None
        fields = {"form": "citation", "evidence": ref, "sha256": sha256, "locator": dict(locator)}
    if "text" in payload:
        if not _text(payload["text"]) or not _note_ok(payload["text"]):
            return None
        fields["text"] = payload["text"]
    return fields


# ---------------------------------------------------------------- what the records say

class _Replay:
    """The cross-examination so far. Each take_* method applies one record, or returns the name of the counter it belongs to."""

    def __init__(self, records):
        self.round, self.limit, self.reason = 0, None, None
        self.questions, self.first = {}, {}                      # id: the question as state() shows it; key: id of the first one like it
        self.askers, self.answerers = set(), set()
        self.downgraded, self.missing = {}, []                   # id of the question: the status its claim gets
        self.cited = {}                                          # id of the question: the item its citation names, and the hash of that item
        self.requests = []                                      # the structured missing-evidence requests that counted
        self.skipped = self.ignored = 0
        take = {"round": self.take_round, "question": self.take_question, "answer": self.take_answer, "admission": self.take_answer,
                "unanswered": self.take_unanswered, "closed": self.take_closed}
        for record in records:
            if not _dict(record) or not _text(record.get("kind")) or not _dict(record.get("payload")):
                self.skipped += 1
            elif "crossexam" in record["payload"]:               # any other record of the log is passed over
                apply = take.get(_text(record["payload"]["crossexam"]))
                outcome = apply(record, record["payload"]) if apply else "skipped"
                self.skipped += outcome == "skipped"
                self.ignored += outcome == "ignored"

    def open(self) -> list:
        return [q["id"] for q in self.questions.values() if q["status"] == "open"]

    def unanswered(self) -> int:
        return sum(q["status"] == "unanswered" for q in self.questions.values())

    @staticmethod
    def is_entry(record, entry) -> bool:
        return all(_same(record.get(k), entry[k]) for k in ("kind", "agent", "payload"))

    def take_round(self, record, payload):
        limit = payload.get("limit") if self.limit is None else self.limit
        if (self.reason or not _whole(limit, 1, MAX_ROUNDS) or self.round >= limit
                or not self.is_entry(record, _round_entry(self.round + 1, limit))):
            return "skipped"
        self.round, self.limit = self.round + 1, limit

    def take_question(self, record, payload):
        m = payload.get("message")
        if self.reason or not self.round or not _dict(m):
            return "skipped"
        refs = m.get("evidence")
        made = _question_message(m.get("case"), m.get("seq"), m.get("from"), m.get("to"), m.get("claim"), m.get("ask"), m.get("text"),
                                 refs[0] if type(refs) is list and len(refs) == 1 else None)
        if not made["ok"] or m.get("from") in self.answerers or not self.is_entry(record, _question_entry(self.round, made["message"])):
            return "skipped"
        message = made["message"]
        key = _question_key(message)
        if key in self.first or len(self.questions) >= MAX_QUESTIONS:
            return "ignored"
        self.first[key] = message["digest"]
        self.askers.add(message["from"])
        self.questions[message["digest"]] = {"id": message["digest"], "claim": message["claim"], "ask": message["ask"],
                                             "evidence": message.get("evidence", [None])[0], "from": message["from"], "round": self.round,
                                             "status": "open"}

    def take_answer(self, record, payload):
        question, agent = self.questions.get(_text(payload.get("question"))), _text(record.get("agent"))
        if question is None or not messages._name_ok(agent) or agent in self.askers:
            return "skipped"
        fields = _recorded_fields(payload, question["id"])
        if fields is None or not self.is_entry(record, _answer_entry(self.round, agent, question, fields)):
            return "skipped"
        if question["status"] != "open":
            return "ignored"
        question["status"] = "admitted" if "type" in fields else "answered"
        self.answerers.add(agent)
        if "status" in fields:
            self.downgraded[question["id"]] = fields["status"]
        if fields.get("form") == "citation":
            self.cited[question["id"]] = {"evidence": fields["evidence"], "sha256": fields["sha256"]}
        self.missing += fields.get("missing", [])
        if "request" in fields:
            self.requests.append(dict(fields["request"]))

    def take_unanswered(self, record, payload):
        question = self.questions.get(_text(payload.get("question")))
        reason = "round_limit" if self.round == self.limit else "budget"
        if question is None or not self.is_entry(record, _unanswered_entry(self.round, self.limit, question, reason)):
            return "skipped"
        if question["status"] != "open":
            return "ignored"
        question["status"] = "unanswered"
        self.downgraded[question["id"]] = "unsupported"

    def take_closed(self, record, payload):
        if self.reason or not self.round or self.open():
            return "skipped"
        unanswered = self.unanswered()
        reason = "round_limit" if self.round == self.limit else "budget" if unanswered else "no_open_questions"
        if not self.is_entry(record, _closed_entry(self.round, self.limit, unanswered, reason)):
            return "skipped"
        self.reason = reason

    def effects(self) -> dict:
        out = {}
        for q in self.questions.values():
            if q["id"] in self.downgraded:
                effect = out.setdefault(q["claim"], {"status": "assumption", "questions": []})
                effect["questions"].append(q["id"])
                if self.downgraded[q["id"]] == "unsupported":
                    effect["status"] = "unsupported"
        return out


def _replay(records):
    if type(records) is not list:
        return None, _fail("bad_records")
    if len(records) > MAX_RECORDS:
        return None, _fail("too_many_records")
    return _Replay(records), None


# ---------------------------------------------------------------- the public functions

def round_limit(budget, round_tokens) -> dict:
    """How many rounds the case can have: the smaller of the critics' and the advocates' token cap, divided by what one round may cost
    each side, and at most MAX_ROUNDS. Only the caps are read, so the answer does not change while tokens are used."""
    caps = vars(budget).get("role_caps") if type(budget) is tokens.Budget else None
    sides = [caps.get(role) for role in (ROLE_CRITIC, ROLE_ADVOCATE)] if _dict(caps) else [None]
    if not all(type(cap) is int and cap >= 0 for cap in sides):
        return _fail("bad_budget")
    if type(round_tokens) is not int or round_tokens < 1:
        return _fail("bad_round_tokens")
    return {"ok": True, "limit": min(MAX_ROUNDS, min(sides) // round_tokens)}


def state(records) -> dict:
    """What happened so far, from the records of the case's log in order. "effects" holds the claims that count as an assumption or as
    unsupported now, "cited" the item and the hash that each citation answer names, "skipped" counts malformed records and "ignored" valid
    ones that came too late to count."""
    log, err = _replay(records)
    if err:
        return err
    return {"ok": True, "round": log.round, "limit": log.limit, "closed": log.reason is not None, "reason": log.reason,
            "questions": list(log.questions.values()), "open": log.open(), "effects": log.effects(), "missing": log.missing,
            "cited": log.cited, "skipped": log.skipped, "ignored": log.ignored}


def missing_requests(records) -> dict:
    """Replay accepted missing-evidence admissions, keeping their key, exact description and provider hint.

    The caller must supply the complete verified log of one case. These are historical proposals, not permission to search,
    a list of outstanding requests after acquisition, or a verdict. Repeated, late and malformed admissions do not count.
    """
    log, err = _replay(records)
    if err:
        return err
    return {"ok": True, "requests": log.requests, "skipped": log.skipped, "ignored": log.ignored}


def next_round(records, limit) -> dict:
    """Start the next round. The first one fixes the limit for the case; questions that are still open carry over."""
    log, err = _replay(records)
    if err:
        return err
    if not _whole(limit, 0, MAX_ROUNDS):
        return _fail("bad_limit")
    if log.reason:
        return _fail("closed")
    if log.limit not in (None, limit):
        return _fail("limit_changed")
    if log.round >= limit:
        return _fail("round_limit")
    return {"ok": True, "round": log.round + 1, "entries": [_round_entry(log.round + 1, limit)]}


def ask(records, claims, evidence, *, case, seq, critic, role, to, claim, ask, text="", evidence_ref=None) -> dict:
    """Ask a typed question about a claim, and about one evidence item when `evidence_ref` is given. The id of the question is the digest
    of its message. A refusal by messages.make is passed on as it is."""
    log, err = _replay(records)
    if err:
        return err
    if log.reason:
        return _fail("closed")
    if not log.round:
        return _fail("round_not_started")
    if not _claims_ok(claims):
        return _fail("bad_claims")
    if not _evidence_ok(evidence):
        return _fail("bad_evidence")
    if _text(role) != ROLE_CRITIC or _text(critic) in log.answerers:
        return _fail("not_a_critic")
    if _text(claim) not in {c["ref"] for c in claims}:
        return _fail("unknown_claim")
    if evidence_ref is not None and not messages._ref_ok(_text(evidence_ref), "E"):
        return _fail("bad_evidence_ref")
    if evidence_ref is not None and evidence_ref not in evidence:
        return _fail("unknown_evidence")
    if type(text) is not str:
        return _fail("bad_text")
    made = _question_message(case, seq, critic, to, claim, ask, text, evidence_ref)
    if not made["ok"]:
        return made
    message = made["message"]
    first = log.first.get(_question_key(message))
    if first:
        return _fail("duplicate_question", question=first)
    if len(log.questions) >= MAX_QUESTIONS:
        return _fail("too_many_questions")
    return {"ok": True, "question": message["digest"], "round": log.round, "entries": [_question_entry(log.round, message)]}


def answer(records, evidence, *, question, agent, role, citation=None, calculation=None, admission=None, text="") -> dict:
    """Answer an open question with exactly one of:
    - `citation`: {"evidence": "E3", "locator": {...}}, checked against the bounds in `evidence`, which the trusted caller supplies;
    - `calculation`: {"expression": "1200 * 3.5", "claimed": "4200"}, checked for its arithmetic only;
    - `admission`: {"type": "assumption", "text": "..."} or {"type": "not_in_file", "text": "...", "provider": "..."}.
    `text` is a note next to a citation or a calculation; alone it is not an answer. After a refusal the question is still open."""
    log, err = _replay(records)
    if err:
        return err
    asked = log.questions.get(_text(question))
    if asked is None:
        return _fail("unknown_question")
    if log.reason:
        return _fail("late_answer")
    if asked["status"] != "open":
        return _fail("already_answered")
    if _text(role) != ROLE_ADVOCATE or not messages._name_ok(_text(agent)) or agent in log.askers:
        return _fail("answer_by_critic")
    if not _evidence_ok(evidence):
        return _fail("bad_evidence")
    forms = sum(form is not None for form in (citation, calculation, admission))
    if forms != 1:
        return _fail("one_form_only") if forms else _fail("answer_needs_form")
    if admission is not None:
        if type(text) is not str or text:
            return _fail("bad_admission")
        fields, err = _admission(admission, asked["id"])
    elif not _note_ok(text):
        return _fail("bad_text")
    else:
        fields, err = _citation(citation, evidence) if citation is not None else _calculation(calculation)
    if err:
        return err
    checks = []
    if citation is not None:
        checks = [{"kind": "locator", "ref": fields["evidence"], "locator": dict(fields["locator"])}]
    elif calculation is not None:
        checks = [{"kind": "calculation", **{k: fields[k] for k in ("expression", "claimed", "result")}}]
    if text:
        fields["text"] = text
    out = {"ok": True, "question": asked["id"], "claim": asked["claim"], "form": fields.get("form", "admission"),
           "status": "admitted" if admission is not None else "answered", "checks": checks,
           "entries": [_answer_entry(log.round, agent, asked, fields)]}
    if "request" in fields:
        out["request"] = dict(fields["request"])
    return out


def expire(records, budget_spent=False) -> dict:
    """Close the cross-examination: in the last round, or earlier when the caller says that the budget is spent or no question is open.
    The claim of each question that is still open counts as unsupported from then on. A closing that was cut off while its entries were
    written is finished by calling this again."""
    log, err = _replay(records)
    if err:
        return err
    if type(budget_spent) is not bool:
        return _fail("bad_budget_spent")
    if log.reason:
        return _fail("closed")
    if not log.round:
        return _fail("round_not_started")
    left, unanswered = [log.questions[i] for i in log.open()], log.unanswered()
    if log.round == log.limit:
        reason = "round_limit"
    elif unanswered or (left and budget_spent):
        reason = "budget"
    elif not left:
        reason = "no_open_questions"
    else:
        return _fail("rounds_left")
    return {"ok": True, "reason": reason, "unanswered": [q["id"] for q in left], "claims": list(dict.fromkeys(q["claim"] for q in left)),
            "entries": [_unanswered_entry(log.round, log.limit, q, reason) for q in left]
            + [_closed_entry(log.round, log.limit, unanswered + len(left), reason)]}
