"""AI court: the closure criteria of a work package (core/court/closure.py, issue #2058), checked without a database.

Every test starts from the same finished case (`World`) and changes one thing. The case has two packages: "documents-01" with C1 and C2, and
"numbers-01" with C3. The records come from the real functions: proof.admit_claim (with the three ledger calls it makes replaced),
prooflog.log_gate_result (with the database step replaced) and crossexam. The chain is computed with prooflog.canonical and
prooflog.record_digest, as prooflog._write does it. `evaluate` below also checks the shape of every result.
"""
import ast
import copy
import json
import pathlib
import random
from unittest import mock

import pytest

from core.court import crossexam, experiments, forensics, ledger, orchestrator, proof, prooflog, replication, rods

CASE = "3f2b8c1a-5d4e-4f6a-8b7c-9d0e1f2a3b4c"
OTHER_CASE = "11111111-1111-4111-8111-111111111111"
AT = "2026-12-21T10:00:00+00:00"
SOURCE = pathlib.Path(__file__).resolve().parent.parent / "core" / "court" / "closure.py"
P1, P2 = "documents-01", "numbers-01"
TEXTS = {"E1": "Sales were 1200 units at 3.50 each in 2020.", "E2": "The manager signed the second report in March.",
         "E3": "A plan of the building.", "E4": "The list names 40 stores.", "E5": "Nobody cites this item."}
SHA = {ref: ("%x" % (9 + int(ref[1:]))) * 64 for ref in TEXTS}
BOUNDS = {"kind": "pdf", "lines_per_page": [5, 5]}
ITEMS = {ref: {"sha256": SHA[ref], "bounds": BOUNDS} for ref in TEXTS}
CLAIMS = {"C1": ("In 2020 the shop sold 1200 units.", ["E1"]), "C2": ("The manager signed the plan.", ["E2", "E3"]), "C3": ("There were 40 stores.", ["E4"])}
QUOTES = {"C1": ("E1", "Sales were 1200 units"), "C2": ("E2", "signed the second report"), "C3": ("E4", "names 40 stores")}
GROUPS = {
    "figures": ("figures_not_checked", "figures_count_differs", "check_not_passed"),
    "citations": ("no_citation", "evidence_not_in_file", "citation_without_locator", "evidence_changed"),
    "questions": ("question_open",),
    "claims": ("no_claims", "claim_not_in_ledger", "claim_row_malformed", "claim_is_assumption", "claim_is_unsupported",
               "claim_admitted_assumption", "claim_unanswered", "evidence_requested"),
    "replication": ("replication_not_supplied", "replication_case_not_found", "replication_not_scored", "replication_differs"),
}
COUNTS = {"claims", "claims_checked", "figures", "citations", "citations_located", "located_by_quote", "located_by_answer", "located_by_gate", "questions",
          "questions_open", "questions_answered", "questions_admitted", "questions_unanswered"}
CALL_COUNTS = {"crossexam_skipped", "crossexam_ignored"}


def _module():
    from core.court import closure                   # imported here so that each test reports its own failure
    return closure


# ---------------------------------------------------------------- a finished case, built with the real functions

def chained(entries, case=CASE):
    """The records prooflog.read would return for these entries, with a valid chain."""
    records, prev = [], prooflog.GENESIS
    for seq, e in enumerate(entries, 1):
        digest = prooflog.record_digest(prev, case, seq, e["kind"], e["agent"], prooflog.canonical(e["payload"]), e["tokens"], AT)
        records.append({"seq": seq, "prev": prev, "digest": digest, "kind": e["kind"], "agent": e["agent"], "payload": e["payload"],
                        "tokens": e["tokens"], "at": AT})
        prev = digest
    return records


def head_of(records):
    return {"ok": True, "length": len(records), "head": records[-1]["digest"] if records else prooflog.GENESIS}


def gate_entries(subject, result):
    """What the real prooflog.log_gate_result writes for this answer of the gate."""
    written = []

    def write(_cur, _case, items):
        written.extend({"kind": kind, "agent": agent, "payload": json.loads(text), "tokens": tokens} for kind, agent, text, tokens in items)
        return {"ok": True, "records": [{"seq": n} for n in range(1, len(items) + 1)]}
    with mock.patch.object(prooflog, "_write", write), mock.patch.object(ledger, "_run", lambda work: work(None)):
        assert prooflog.log_gate_result(CASE, "gate", subject, result)["ok"] is True
    return written


def admitted(ref, text, refs, quotes=(), **kw):
    """What the real proof.admit_claim answers for this claim when the ledger stores it."""
    stored = {"ok": True, "ref": ref, "status": "supported", "evidence": refs}
    with mock.patch.object(ledger, "get_case", lambda _case: {"ok": True, "case": {}}), \
            mock.patch.object(ledger, "evidence_texts", lambda _case, wanted: {"ok": True, "texts": {r: TEXTS[r] for r in wanted}}), \
            mock.patch.object(ledger, "evidence_bounds", lambda _case, wanted: {"ok": True, "bounds": {r: ITEMS[r]["bounds"] for r in wanted}}), \
            mock.patch.object(ledger, "add_claim", lambda *_a, **_k: dict(stored)):
        out = proof.admit_claim(CASE, text, refs, quotes=quotes, **kw)
    assert out["ok"] is True, out
    return out


def check(checker, subject, detail, ok=True, **change):
    """One check record in the form of log_gate_result."""
    return dict({"kind": "check", "agent": "gate", "tokens": 0, "payload": {"checker": checker, "subject": subject, "ok": ok, "detail": detail}}, **change)


def numbers(subject, n, **kw):
    return check("numbers", subject, {"checked": n}, **kw)


def quote(subject, ref, start=0, end=5, **kw):
    return check("quote", subject, {"ref": ref, "start": start, "end": end}, **kw)


def note(**payload):
    return {"kind": "note", "agent": "", "payload": payload, "tokens": 0}


class World:
    """The arguments of one call. Every claim passed the gate, E3 was located by a citation answer, every other cited item by a quote."""

    def __init__(self):
        self.file = {"ok": True, "case": {"id": CASE, "title": "T", "question": "Q?", "rules_of_proof": "", "status": "open", "token_budget": 0,
                                          "created_by": "", "created_at": AT},
                     "evidence": [{"ref": r, "kind": "document", "source": "", "sha256": SHA[r], "reliability": "unknown", "added_by": "",
                                   "added_at": AT, "length": len(TEXTS[r])} for r in TEXTS],
                     "claims": [{"ref": r, "agent": "spec1", "role": "advocate", "text": text, "status": "supported", "created_at": AT,
                                 "evidence": list(refs)} for r, (text, refs) in CLAIMS.items()],
                     "verdict": None}
        self.entries = []
        for ref, (text, refs) in CLAIMS.items():
            result = admitted(ref, text, refs, quotes=[{"ref": QUOTES[ref][0], "quote": QUOTES[ref][1]}])
            self.entries += gate_entries(ref, result)
        self.write(crossexam.next_round(self.records(), 3))
        self.cite(self.ask("C2", ask="where", evidence_ref="E3"), "E3")
        self.integrity = {"ok": True, "intact": True, "checked": len(TEXTS), "changed": []}
        self.packages = [{"id": P1, "claims": ["C1", "C2"], "replication": None}, {"id": P2, "claims": ["C3"], "replication": None}]
        self.replication = None

    def records(self):
        return chained(self.entries)

    def write(self, result):
        assert result["ok"] is True, result
        self.entries += copy.deepcopy(result["entries"])
        return result

    def ask(self, claim, **kw):
        given = dict(dict(case=CASE, seq=len(self.entries) + 1, critic="crit1", role="critic", to="adv1", claim=claim, ask="why"), **kw)
        return self.write(crossexam.ask(self.records(), [{"ref": r} for r in CLAIMS], ITEMS, **given))["question"]

    def answer(self, question, items=ITEMS, **form):
        return self.write(crossexam.answer(self.records(), items, question=question, agent="adv1", role="advocate", **form))

    def cite(self, question, ref, items=ITEMS):
        return self.answer(question, items, citation={"evidence": ref, "locator": {"kind": "pdf", "page": 1, "line": 2}})

    def row(self, ref):
        return next(c for c in self.file["claims"] if c["ref"] == ref)

    def drop(self, checker, subject):
        """Take the records of this checker about this claim out of the log; there must be at least one."""
        left = [e for e in self.entries if (e["payload"].get("checker"), e["payload"].get("subject")) != (checker, subject)]
        assert len(left) < len(self.entries)
        self.entries = left

    def args(self):
        records = self.records()
        integrity = dict(self.integrity, checked=len(self.file["evidence"]))         # the ledger counts the rows that are in the file
        return {"file": self.file, "records": records, "chain": head_of(records), "integrity": integrity, "packages": self.packages,
                "replication": self.replication}


# ---------------------------------------------------------------- calling it, with the rules that hold for every result

def plain(value) -> bool:
    """Only values of the exact JSON types that a result may hold: no float, so no rate."""
    if type(value) is dict:
        return all(type(k) is str and plain(v) for k, v in value.items())
    return all(map(plain, value)) if type(value) is list else type(value) in (str, int, bool, type(None))


def allowed(value) -> bool:
    """What a reason may hold besides its code: a claim ref, evidence refs, question ids and whole numbers."""
    if type(value) is list:
        return bool(value) and all(map(allowed, value))
    return type(value) is int or type(value) is str and (
        len(value) == 64 and set(value) <= set("0123456789abcdef") or value[:1] in ("C", "E") and value[1:].isdigit() and len(value) <= 12)


def well_formed(r):
    assert type(r) is dict and type(r.get("ok")) is bool and plain(r)
    if not r["ok"]:
        assert r["closed"] is False and type(r["error"]) is str and "packages" not in r and "coverage" not in r
        return r
    assert r.get("closed") is not True               # there is no answer for the whole call
    assert len(r["head"]) == 64 and type(r["length"]) is int
    assert CALL_COUNTS <= set(r["coverage"]) <= CALL_COUNTS | COUNTS and all(type(n) is int for n in r["coverage"].values())
    for p in r["packages"].values():
        assert p["closed"] is (not p["reasons"]) and p["state"] == ("closed" if p["closed"] else "open")
        assert set(p["conditions"]) == set(GROUPS) and all(v is True or v is False for k, v in p["conditions"].items() if k != "replication")
        assert p["closed"] is (False not in p["conditions"].values())
        assert set(p["coverage"]) == COUNTS and all(type(n) is int and n >= 0 for n in p["coverage"].values())
        assert len(p["reasons"]) <= 200
        for reason in p["reasons"]:
            assert reason["code"] in _module().REASONS and all(allowed(v) for k, v in reason.items() if k != "code"), reason["code"]
    return r


def call(args):
    return well_formed(_module().evaluate(args["file"], args["records"], args["chain"], args["integrity"], args["packages"],
                                          replication=args["replication"]))


def evaluate(world, **change):
    return call(dict(world.args(), **change))


def refused(result, code):
    assert result["ok"] is False and result["error"] == code and result["closed"] is False, result
    return result


def never_closed(result, name=P1):
    """Refused or open. For input whose code the design leaves open."""
    assert result["ok"] is False or result["packages"][name]["closed"] is False
    return result


def codes(result, name=P1):
    assert result["ok"] is True, result
    return [(r["code"], r.get("claim")) for r in result["packages"][name]["reasons"]]


def closed(result, name=P1):
    assert codes(result, name) == [] and result["packages"][name]["closed"] is True
    return result["packages"][name]


def only(result, code, claim="C1", name=P1):
    """The package is open for exactly this one reason."""
    assert codes(result, name) == [(code, claim)]
    return result["packages"][name]["reasons"][0]


# ---------------------------------------------------------------- AC-1: closed

def test_a_package_whose_claims_pass_every_condition_is_closed():
    w = World()
    records = w.records()
    assert evaluate(w) == {
        "ok": True, "head": records[-1]["digest"], "length": len(records),
        "packages": {
            P1: {"closed": True, "state": "closed", "reasons": [],
                 "conditions": {"figures": True, "citations": True, "questions": True, "claims": True, "replication": None},
                  "coverage": {"claims": 2, "claims_checked": 2, "figures": 2, "citations": 3, "citations_located": 3, "located_by_quote": 2,
                               "located_by_answer": 1, "located_by_gate": 0, "questions": 1, "questions_open": 0, "questions_answered": 1, "questions_admitted": 0,
                              "questions_unanswered": 0}},
            P2: {"closed": True, "state": "closed", "reasons": [],
                 "conditions": {"figures": True, "citations": True, "questions": True, "claims": True, "replication": None},
                  "coverage": {"claims": 1, "claims_checked": 1, "figures": 1, "citations": 1, "citations_located": 1, "located_by_quote": 1,
                               "located_by_answer": 0, "located_by_gate": 0, "questions": 0, "questions_open": 0, "questions_answered": 0, "questions_admitted": 0,
                              "questions_unanswered": 0}}},
        "coverage": evaluate(w)["coverage"]}
    assert {k: evaluate(w)["coverage"][k] for k in CALL_COUNTS} == {"crossexam_skipped": 0, "crossexam_ignored": 0}


def test_the_forms_that_the_gate_writes_are_the_forms_that_count():
    """If log_gate_result or admit_claim change their form, this fails first."""
    written = [(e["kind"], e["tokens"], e["payload"]) for e in World().entries if e["payload"].get("subject") == "C1"]
    assert written == [("check", 0, {"checker": "quote", "subject": "C1", "ok": True, "detail": {"ref": "E1", "start": 0, "end": 21}}),
                       ("check", 0, {"checker": "numbers", "subject": "C1", "ok": True, "detail": {"checked": 2}})]
    assert written == [(e["kind"], e["tokens"], e["payload"]) for e in (quote("C1", "E1", 0, 21), numbers("C1", 2))]
    closed(evaluate(World()))


def test_the_words_of_the_module_are_the_five_conditions_and_the_reason_codes():
    X = _module()
    assert tuple(X.CONDITIONS) == tuple(GROUPS) == ("figures", "citations", "questions", "claims", "replication")
    assert len(X.REASONS) == len(set(X.REASONS)) and set(X.REASONS) == {c for group in GROUPS.values() for c in group}


def test_a_closed_cross_examination_with_every_question_answered_keeps_the_package_closed():
    w = World()
    w.answer(w.ask("C1", ask="how much"), calculation={"expression": "600 * 2", "claimed": "1200"})
    w.write(crossexam.expire(w.records()))
    assert closed(evaluate(w))["coverage"]["questions_answered"] == 2


def test_a_case_with_no_cross_examination_has_no_open_question_and_the_counts_say_so():
    w = World()
    w.packages = w.packages[1:]
    w.entries = [e for e in w.entries if "crossexam" not in e["payload"]]
    assert closed(evaluate(w), P2)["coverage"]["questions"] == 0


def test_an_empty_log_is_usable_and_closes_nothing():
    w = World()
    w.entries = []
    r = evaluate(w)
    assert (r["ok"], r["length"], r["head"]) == (True, 0, prooflog.GENESIS)
    assert codes(r, P2) == in_order([("figures_not_checked", "C3"), ("citation_without_locator", "C3")])


# ---------------------------------------------------------------- AC-2: one thing wrong, one reason

def _status(word):
    return lambda w: w.row("C1").update(status=word)


def _not_in_file(w):
    w.row("C1")["evidence"].append("E9")
    w.entries.append(quote("C1", "E9"))              # it has a position, so only the item is missing


def _count(w):
    w.drop("numbers", "C1")
    w.entries.append(numbers("C1", 3))


def _changed(w):
    w.integrity = {"ok": True, "intact": False, "checked": 5, "changed": ["E1"]}


def _unanswered(w):
    w.ask("C1")
    w.write(crossexam.expire(w.records(), budget_spent=True))


ONE_WRONG = {
    "figures_not_checked": lambda w: w.drop("numbers", "C1"),
    "figures_count_differs": _count,
    "check_not_passed": lambda w: w.entries.append(check("calculation", "C1", {}, ok=False)),
    "no_citation": lambda w: w.row("C1").update(evidence=[]),
    "evidence_not_in_file": _not_in_file,
    "citation_without_locator": lambda w: w.drop("quote", "C1"),
    "evidence_changed": _changed,
    "question_open": lambda w: w.ask("C1"),
    "claim_not_in_ledger": lambda w: w.packages[0]["claims"].append("C9"),
    "claim_row_malformed": _status("maybe"),
    "claim_is_assumption": _status("assumption"),
    "claim_is_unsupported": _status("unsupported"),
    "claim_admitted_assumption": lambda w: w.answer(w.ask("C1"), admission={"type": "assumption", "text": "We assume the clock was right."}),
    "claim_unanswered": _unanswered,
    "evidence_requested": lambda w: w.answer(w.ask("C1"), admission={"type": "not_in_file", "text": "The weather log"}),
}


@pytest.mark.parametrize("code", list(ONE_WRONG))
def test_one_thing_wrong_with_a_claim_keeps_its_package_open_for_exactly_that_reason(code):
    w = World()
    closed(evaluate(w))
    ONE_WRONG[code](w)
    r = evaluate(w)
    reason = only(r, code, "C9" if code == "claim_not_in_ledger" else "C1")
    if code in ("evidence_not_in_file", "citation_without_locator", "evidence_changed"):
        assert reason["evidence"] == (["E9"] if code == "evidence_not_in_file" else ["E1"])
    if code == "question_open":
        assert reason["questions"] == crossexam.state(w.records())["open"]
    group = next(g for g, members in GROUPS.items() if code in members)
    conditions = r["packages"][P1]["conditions"]
    assert conditions[group] is False and conditions["replication"] is None
    if code not in ("claim_not_in_ledger", "claim_row_malformed"):       # there is nothing to say about the row of such a claim
        assert all(conditions[g] is True for g in ("figures", "citations", "questions") if g != group)
    closed(r, P2)                                                        # and the other package is not touched


def test_a_package_with_no_claims_is_open():
    w = World()
    w.packages[0]["claims"] = []
    r = evaluate(w)
    only(r, "no_claims", None)
    assert r["packages"][P1]["conditions"]["claims"] is False and r["packages"][P1]["coverage"]["claims"] == 0
    closed(r, P2)


def test_every_reason_code_has_a_test_with_one_thing_wrong():
    assert set(ONE_WRONG) | {"no_claims"} | set(GROUPS["replication"]) == set(_module().REASONS)


@pytest.mark.parametrize("change", [dict(text=5), dict(text=None), dict(status=None), dict(status=["supported"]), dict(evidence="E1"), dict(evidence=None),
                                    dict(evidence=["E01"]), dict(evidence=[5]), dict(evidence={"E1": 1})])
def test_a_row_with_a_wrong_value_is_malformed_and_only_its_own_package_is_open(change):
    w = World()
    w.row("C1").update(change)
    r = evaluate(w)
    only(r, "claim_row_malformed")
    closed(r, P2)


def test_a_claim_that_did_not_go_through_the_gate_as_supported_stays_open():
    """The real forms: an assumption is logged as "skipped", and a claim that cites nothing is stored as unsupported."""
    w = World()
    w.drop("numbers", "C1")
    w.drop("quote", "C1")
    w.entries += gate_entries("C1", admitted("C1", CLAIMS["C1"][0], ["E1"], assumption=True))
    w.row("C1")["status"] = "assumption"
    assert codes(evaluate(w)) == in_order([("claim_is_assumption", "C1"), ("figures_not_checked", "C1"), ("citation_without_locator", "C1")])
    w = World()
    w.row("C1").update(status="unsupported", evidence=[])
    assert codes(evaluate(w)) == in_order([("claim_is_unsupported", "C1"), ("no_citation", "C1")])


# ---------------------------------------------------------------- AC-3: several things wrong, and the order

def in_order(expected):
    """Claims in numeric order, then the order of REASONS."""
    return sorted(expected, key=lambda x: (int(x[1][1:]), _module().REASONS.index(x[0])))


def test_every_reason_is_listed_in_the_fixed_order_whatever_the_order_of_the_input():
    w = World()
    for ref in ("C10", "C9"):                        # C10 before C9: as text it would also sort before C2
        w.file["claims"].append(dict(w.row("C1"), ref=ref, evidence=["E1", "E5"]))
    w.drop("numbers", "C2")
    w.drop("quote", "C1")
    w.ask("C1")
    w.entries += [check("dates", "C1", {}, ok=False), quote("C9", "E1"), numbers("C9", 2)]
    w.integrity = {"ok": True, "intact": False, "checked": 5, "changed": ["E1"]}
    w.packages[0]["claims"] = ["C10", "C2", "C9", "C1"]
    expected = in_order([("check_not_passed", "C1"), ("citation_without_locator", "C1"), ("evidence_changed", "C1"), ("question_open", "C1"),
                         ("figures_not_checked", "C2"), ("citation_without_locator", "C9"), ("evidence_changed", "C9"),
                         ("figures_not_checked", "C10"), ("citation_without_locator", "C10"), ("evidence_changed", "C10")])
    r = evaluate(w)
    assert codes(r) == expected
    located = {x["claim"]: x["evidence"] for x in r["packages"][P1]["reasons"] if x["code"] == "citation_without_locator"}
    assert located == {"C1": ["E1"], "C9": ["E5"], "C10": ["E1", "E5"]}
    w.file["claims"].reverse()
    w.file["evidence"].reverse()
    for claims in (["C1", "C2", "C9", "C10"], ["C9", "C10", "C1", "C2"]):
        w.packages[0]["claims"] = claims
        assert evaluate(w) == r


def test_a_reason_about_the_package_is_listed_after_the_reasons_about_its_claims():
    w = World()
    w.packages[0]["replication"] = "a-sum"
    w.drop("numbers", "C1")
    w.ask("C2")
    assert codes(evaluate(w)) == [("figures_not_checked", "C1"), ("question_open", "C2"), ("replication_not_supplied", None)]
    w.packages[0].update(claims=[])
    assert codes(evaluate(w)) == [("no_claims", None), ("replication_not_supplied", None)]


def _reversed(value):
    if isinstance(value, dict):
        return {k: _reversed(value[k]) for k in reversed(list(value))}
    return [_reversed(x) for x in value] if isinstance(value, list) else value


def test_the_same_input_gives_the_same_result_and_nothing_is_changed():
    w = World()
    w.ask("C1")
    w.drop("quote", "C3")
    w.replication, w.packages[1]["replication"] = agreement(), "b-gap"
    args = w.args()
    before = copy.deepcopy(args)
    first = call(args)
    assert json.dumps(call(args)) == json.dumps(first) and args == before
    assert call(_reversed(args)) == first


# ---------------------------------------------------------------- AC-4: the chain

def test_a_log_as_it_was_written_is_accepted_and_named_in_the_result():
    w = World()
    records = w.records()
    r = evaluate(w)
    assert (r["length"], r["head"]) == (len(records), records[-1]["digest"])


def broken(world, records, seq, problem, chain=None):
    r = refused(evaluate(world, records=records, chain=chain or head_of(world.records())), "chain_broken")
    assert (r["seq"], r["problem"]) == (seq, problem)


def test_a_changed_record_is_found():
    w = World()
    records = w.records()
    for change in (dict(kind="note"), dict(agent="someone"), dict(tokens=1), dict(at="2026-12-21T10:00:01+00:00"), dict(digest="0" * 64),
                   dict(payload=dict(records[2]["payload"], subject="C9"))):
        broken(w, records[:2] + [dict(records[2], **change)] + records[3:], 3, "digest")


def test_a_removed_a_repeated_and_a_moved_record_are_found():
    w = World()
    records = w.records()
    broken(w, records[:2] + records[3:], 3, "gap")
    broken(w, records[1:], 1, "gap")
    broken(w, records[:3] + records[2:], 4, "gap")
    broken(w, [records[1], records[0]] + records[2:], 1, "gap")


def test_a_gap_in_the_numbers_is_found_when_everything_else_fits():
    w = World()
    records, last = w.records(), w.entries[-1]
    n = len(records)
    digest = prooflog.record_digest(records[-2]["digest"], CASE, n + 1, last["kind"], last["agent"], prooflog.canonical(last["payload"]), 0, AT)
    forged = records[:-1] + [dict(records[-1], seq=n + 1, digest=digest)]
    broken(w, forged, n, "gap", chain=head_of(forged))


def test_a_record_that_points_somewhere_else_is_found_when_everything_else_fits():
    w = World()
    records = w.records()
    for prev in ("0" * 64, "x", records[3]["digest"].upper()):
        broken(w, records[:4] + [dict(records[4], prev=prev)] + records[5:], 5, "prev")
    broken(w, [dict(records[0], prev="1" * 64)] + records[1:], 1, "prev")


def test_the_log_of_another_case_is_found():
    w = World()
    foreign = chained(w.entries, OTHER_CASE)
    broken(w, foreign, 1, "digest", chain=head_of(foreign))
    w.file["case"]["id"] = OTHER_CASE
    broken(w, w.records(), 1, "digest")
    closed(evaluate(w, records=foreign, chain=head_of(foreign)), P2)     # the same records are right for the case they belong to


@pytest.mark.parametrize("field,value", [("seq", True), ("seq", 1.0), ("seq", "1"), ("tokens", False), ("tokens", 0.0), ("tokens", None), ("kind", None),
                                         ("kind", 5), ("agent", None), ("agent", ["gate"]), ("at", None), ("at", 5)])
def test_a_field_of_the_wrong_type_is_found_even_when_the_digest_was_made_for_it(field, value):
    w = World()
    entry = dict(w.records()[0], **{field: value})
    entry["digest"] = prooflog.record_digest(prooflog.GENESIS, CASE, entry["seq"], entry["kind"], entry["agent"], prooflog.canonical(entry["payload"]),
                                             entry["tokens"], entry["at"])
    w.packages = [{"id": P1, "claims": ["C1"], "replication": None}]
    broken(w, [entry], 1, "record", chain=head_of([entry]))


@pytest.mark.parametrize("payload", [None, "{}", [], 5, ["x"]])
def test_a_payload_that_is_not_a_dict_is_found(payload):
    w = World()
    w.entries.append(dict(note(), payload=payload))
    broken(w, w.records(), len(w.entries), "record")


@pytest.mark.parametrize("field", ["seq", "prev", "digest", "kind", "agent", "payload", "tokens", "at"])
def test_a_record_without_one_of_its_fields_or_with_none_in_it_is_found(field):
    w = World()
    records = w.records()
    broken(w, records[:3] + [{k: v for k, v in records[3].items() if k != field}] + records[4:], 4, "record")
    broken(w, records[:3] + [dict(records[3], **{field: None})] + records[4:], 4, "record")


def _nested(depth, value=None):
    for _ in range(depth):
        value = [value]
    return value


@pytest.mark.parametrize("name", ["nan", "infinity", "set", "bytes", "too deep", "too many digits", "a loop"])
def test_a_payload_that_json_cannot_hold_is_found_and_does_not_raise(name):
    loop = []
    loop.append(loop)
    value = {"nan": float("nan"), "infinity": float("inf"), "set": {1}, "bytes": b"x", "too deep": _nested(100000), "too many digits": 10 ** 5000,
             "a loop": loop}[name]
    w = World()
    records = w.records()
    bad = {"seq": len(records) + 1, "prev": records[-1]["digest"], "digest": "0" * 64, "kind": "note", "agent": "", "payload": {"x": value}, "tokens": 0, "at": AT}
    broken(w, records + [bad], len(records) + 1, "record", chain={"ok": True, "length": len(records) + 1, "head": "0" * 64})


def test_a_payload_nested_as_deep_as_the_log_takes_is_accepted_and_one_deeper_is_found():
    """prooflog.append takes 8 levels, counted from the payload itself, so nothing it wrote is refused here."""
    w = World()
    assert _module().MAX_DEPTH == prooflog.MAX_DEPTH == 8
    for innermost in ([], {}):
        for depth, good in ((6, True), (7, False)):              # the payload and the innermost value are two more levels
            payload = {"x": _nested(depth, innermost)}
            assert (prooflog._prepare("note", "", payload, 0)[1] is None) is good
            world = World()
            world.entries.append(note(**payload))
            if good:
                closed(evaluate(world))
            else:
                broken(world, world.records(), len(world.entries), "record")
    w.entries.append(note(x=[{"a": 1.5, "b": -0.0, "c": 1e300, "d": None, "e": True, "f": 10 ** 40, "g": "\u00e9\ud800"}]))
    closed(evaluate(w))


def test_a_payload_written_with_numbers_as_keys_can_look_changed():
    """prooflog.append takes such keys and sorts them as numbers. Read back they are texts, which sort in another way. The page says so."""
    w = World()
    text = prooflog._prepare("note", "", {"n": {2: "a", 10: "b"}}, 0)[0][2]
    records = w.records()
    n = len(records) + 1
    read = {"seq": n, "prev": records[-1]["digest"], "kind": "note", "agent": "", "payload": json.loads(text), "tokens": 0, "at": AT}
    read["digest"] = prooflog.record_digest(read["prev"], CASE, n, "note", "", text, 0, AT)
    broken(w, records + [read], n, "digest", chain=head_of(records + [read]))


class Loud(str):
    pass


@pytest.mark.parametrize("value", [("a",), Loud("a"), {Loud("k"): 1}, {1: 2}, {None: 1}, object(), b"a"])
def test_a_value_that_is_not_plain_json_is_found_even_when_json_would_write_it(value):
    w = World()
    records = w.records()
    bad = dict(records[-1], payload={"x": value})
    broken(w, records[:-1] + [bad], len(records), "record")


def test_a_payload_that_is_small_in_memory_and_huge_as_text_is_found_at_once():
    value = ["x"] * 1000
    for _ in range(5):
        value = [value] * 1000                       # 10 ** 18 values when written out
    w = World()
    records = w.records()
    broken(w, records[:-1] + [dict(records[-1], payload={"x": value})], len(records), "record")


def test_a_record_that_is_not_a_dict_is_found():
    w = World()
    records = w.records()
    for bad in (None, 5, "note", [records[1]], ("seq", 2)):
        broken(w, records[:1] + [bad] + records[2:], 2, "record")


def test_a_log_that_is_not_the_whole_log_is_refused():
    w = World()
    records = w.records()
    whole = head_of(records)
    refused(evaluate(w, records=records[:-1], chain=whole), "log_not_whole")            # a cut tail, or one page of a long log
    refused(evaluate(w, records=[], chain=whole), "log_not_whole")
    refused(evaluate(w, chain=head_of(records[:-1])), "log_not_whole")                  # a record was added after verify
    refused(evaluate(w, chain=dict(whole, length=whole["length"] + 1)), "log_not_whole")
    refused(evaluate(w, chain=dict(whole, length=whole["length"] - 1)), "log_not_whole")
    refused(evaluate(w, chain=dict(whole, head="a" * 64)), "log_not_whole")


def test_a_chain_that_did_not_verify_is_refused_although_the_records_fit():
    w = World()
    whole = head_of(w.records())
    refused(evaluate(w, chain={"ok": False, "error": "chain_broken", "seq": 3, "problem": "digest"}), "chain_not_verified")
    refused(evaluate(w, chain=dict(whole, ok=False)), "chain_not_verified")
    refused(evaluate(w, chain={"ok": False, "error": "database"}), "chain_not_verified")
    for ok in (1, "yes", None):
        assert evaluate(w, chain=dict(whole, ok=ok))["error"] in ("chain_not_verified", "bad_chain")


# ---------------------------------------------------------------- AC-5: refusals

def _with(world, **change):
    return dict(world.args(), **change)


REFUSALS = {
    "bad_file": lambda w: _with(w, file={"ok": False, "error": "not_found"}),
    "too_many_claims": lambda w: _with(w, file=dict(w.file, claims=[dict(w.row("C1"), ref="C%d" % n) for n in range(1, 5002)])),
    "bad_records": lambda w: _with(w, records=tuple(w.records())),
    "too_many_records": lambda w: _with(w, records=[None] * 10001),
    "bad_chain": lambda w: _with(w, chain={"ok": True, "length": "9", "head": "0" * 64}),
    "chain_not_verified": lambda w: _with(w, chain={"ok": False, "error": "database"}),
    "chain_broken": lambda w: _with(w, records=w.records()[1:]),
    "log_not_whole": lambda w: _with(w, records=w.records()[:-1]),
    "bad_integrity": lambda w: _with(w, integrity={"ok": False, "error": "database"}),
    "bad_packages": lambda w: _with(w, packages=[{"id": P1, "claims": ["C1"]}]),
    "too_many_packages": lambda w: _with(w, packages=[{"id": "p%d" % n, "claims": ["C%d" % n], "replication": None} for n in range(1, 66)]),
    "claim_in_two_packages": lambda w: _with(w, packages=w.packages + [{"id": "third-01", "claims": ["C3"], "replication": None}]),
    "bad_replication": lambda w: _with(w, replication=[]),
}


@pytest.mark.parametrize("code", sorted(REFUSALS))
def test_unusable_input_is_refused_with_its_code_and_is_never_closed(code):
    w = World()
    closed(evaluate(w))
    r = _module().evaluate(**REFUSALS[code](w))
    assert r["ok"] is False and r["closed"] is False and r["error"] == code and "packages" not in r
    assert set(r) == {"ok", "closed", "error"} | ({"seq", "problem"} if code == "chain_broken" else set())


def _file(**change):
    return lambda w: dict(w.file, **change)


@pytest.mark.parametrize("make", [
    lambda w: None, lambda w: [], lambda w: {}, _file(ok=False), _file(case=None), _file(case={}), _file(case={"id": 5}), _file(case={"id": "c-1"}),
    _file(evidence=None), _file(claims=None), _file(claims={}), lambda w: {k: v for k, v in w.file.items() if k != "evidence"},
    _file(claims=[None]), lambda w: dict(w.file, claims=w.file["claims"] + [w.row("C1")]),
    lambda w: dict(w.file, evidence=w.file["evidence"] + [w.file["evidence"][0]]), lambda w: dict(w.file, evidence=w.file["evidence"] + [None]),
    lambda w: dict(w.file, evidence=[dict(e, sha256=5) for e in w.file["evidence"]]),
    lambda w: dict(w.file, evidence=[dict(e, ref=1) for e in w.file["evidence"]]),
])
def test_a_case_file_of_another_shape_is_refused(make):
    w = World()
    refused(evaluate(w, file=make(w)), "bad_file")


@pytest.mark.parametrize("chain", [None, [], "ok", {}, {"ok": True}, {"ok": True, "length": True, "head": "0" * 64}, {"ok": True, "length": -1, "head": "0" * 64},
                                   {"ok": True, "length": 9, "head": None}, {"ok": True, "length": 9, "head": 5}])
def test_an_answer_of_verify_of_another_shape_is_refused(chain):
    r = evaluate(World(), chain=chain)
    assert r["ok"] is False and r["error"] in ("bad_chain", "chain_not_verified", "log_not_whole")


@pytest.mark.parametrize("integrity", [None, [], {}, {"ok": False, "error": "database"}, {"ok": False, "intact": True, "checked": 5, "changed": []},
                                       {"ok": True}, {"ok": True, "intact": True}, {"ok": True, "intact": 1, "checked": 5, "changed": []},
                                       {"ok": True, "intact": False, "checked": 5, "changed": "E1"}, {"ok": True, "intact": False, "checked": 5, "changed": [5]}])
def test_an_answer_of_verify_integrity_that_is_not_ok_or_has_another_shape_is_refused(integrity):
    refused(evaluate(World(), integrity=integrity), "bad_integrity")


@pytest.mark.parametrize("change", [dict(intact=False, changed=[]), dict(intact=True, changed=["E1"])])
def test_an_answer_of_verify_integrity_that_contradicts_itself_closes_nothing(change):
    w = World()
    never_closed(evaluate(w, integrity=dict(w.integrity, **change)))


def _package(**change):
    return dict({"id": P1, "claims": ["C1"], "replication": None}, **change)


@pytest.mark.parametrize("packages", [
    None, {}, {"id": P1}, (_package(),), [None], ["C1"], [_package(id=None)], [_package(id=5)], [_package(id="")], [_package(claims=None)],
    [_package(claims="C1")], [_package(claims=("C1",))], [_package(claims=["c1"])], [_package(claims=["C01"])], [_package(claims=["E1"])],
    [_package(claims=[1])], [_package(claims=["C\u00b2"])], [_package(claims=["C1", None])], [_package(replication=True)], [_package(replication=False)],
    [_package(replication=["a"])], [_package(replication=1)], [_package(note="x")], [{"id": P1, "claims": ["C1"]}], [{"id": P1, "replication": None}],
    [{"claims": ["C1"], "replication": None}], [_package(), _package(claims=["C2"])], [_package(), _package(id=P2, claims=["C1"], replication=0)],
])
def test_a_package_list_of_another_shape_is_refused(packages):
    w = World()
    closed(evaluate(w, packages=[_package()]))
    refused(evaluate(w, packages=packages), "bad_packages")


def test_an_empty_list_of_packages_and_a_claim_listed_twice_are_refused():
    w = World()
    refused(evaluate(w, packages=[]), "bad_packages")
    refused(evaluate(w, packages=[_package(claims=["C1", "C2", "C1"])]), "bad_packages")


def test_an_id_that_another_module_can_make_is_never_refused():
    """The packages of the orchestrator, of the registry and of the control rods, and the case ids of the experiments."""
    w = World()
    for name in ("audio_image-08", "timeline_place-01", "pkg.lead-1", "pkg." + "c" * 24 + "." + "t" * 24, "9", "a:b", "P" * 64):
        assert rods._id(name)
        closed(evaluate(w, packages=[_package(id=name)]), name)
    for name in ("-a", ".a", "_a", "a b", "a/b", "a\n", "P" * 65, "\u00e9", "a\u0663"):
        assert not rods._id(name)
        refused(evaluate(w, packages=[_package(id=name)]), "bad_packages")
    for name in ("9", "a_b-C", "x" * 64):
        assert experiments._case_id_ok(name)
        only(evaluate(w, packages=[_package(replication=name)]), "replication_not_supplied", None)
    for name in ("", "-a", "_a", "a.b", "a b", "a\n", "x" * 65, "\u00e9"):
        assert not experiments._case_id_ok(name)
        refused(evaluate(w, packages=[_package(replication=name)]), "bad_packages")


def test_an_integrity_answer_about_other_rows_than_the_file_is_refused():
    w = World()
    closed(evaluate(w))
    for change in (dict(checked=4), dict(checked=6), dict(checked=0), dict(checked=True), dict(checked=5.0), dict(checked=None),
                   dict(intact=False, changed=["E6"]), dict(intact=False, changed=[]), dict(changed=["E1"])):
        refused(evaluate(w, integrity=dict(w.integrity, **change)), "bad_integrity")


def test_one_claim_cannot_be_in_two_packages():
    w = World()
    refused(evaluate(w, packages=[_package(claims=["C1", "C2"]), _package(id=P2, claims=["C3", "C2"])]), "claim_in_two_packages")
    refused(evaluate(w, packages=[_package(claims=["C9"]), _package(id=P2, claims=["C9"])]), "claim_in_two_packages")
    closed(evaluate(w, packages=[_package(claims=["C1"]), _package(id=P2, claims=["C3", "C2"])]), P2)


# ---------------------------------------------------------------- condition 1: figures (AC-6 for the check records)

NOT_THE_FORM = {
    "extra key in the payload": lambda e: e["payload"].update(note="x"),
    "extra key in the detail": lambda e: e["payload"]["detail"].update(note="x"),
    "no detail": lambda e: e["payload"].pop("detail"),
    "detail is a list": lambda e: e["payload"].update(detail=[2]),
    "empty detail": lambda e: e["payload"].update(detail={}),
    "kind note": lambda e: e.update(kind="note"),
    "kind message": lambda e: e.update(kind="message"),
    "tokens": lambda e: e.update(tokens=5),
    "another checker": lambda e: e["payload"].update(checker="number"),
    "checker in capitals": lambda e: e["payload"].update(checker=e["payload"]["checker"].upper()),
    "checker is a list": lambda e: e["payload"].update(checker=[e["payload"]["checker"]]),
    "another claim": lambda e: e["payload"].update(subject="C3"),
    "subject with a space": lambda e: e["payload"].update(subject="C1 "),
    "subject in lower case": lambda e: e["payload"].update(subject="c1"),
    "subject is a list": lambda e: e["payload"].update(subject=["C1"]),
    "no subject": lambda e: e["payload"].pop("subject"),
}


def _record_of(world, checker):
    return next(e for e in world.entries if e["payload"].get("checker") == checker and e["payload"].get("subject") == "C1")


@pytest.mark.parametrize("name", sorted(NOT_THE_FORM))
@pytest.mark.parametrize("checker,code", [("numbers", "figures_not_checked"), ("quote", "citation_without_locator")])
def test_a_check_record_of_another_form_does_not_count(checker, code, name):
    w = World()
    closed(evaluate(w))
    NOT_THE_FORM[name](_record_of(w, checker))
    r = evaluate(w)
    only(r, code)
    closed(r, P2)


@pytest.mark.parametrize("checked,code", [(True, "figures_not_checked"), (-1, "figures_not_checked"), (2.0, "figures_not_checked"), ("2", "figures_not_checked"),
                                          (None, "figures_not_checked"), ([2], "figures_not_checked"), (1, "figures_count_differs"), (0, "figures_count_differs")])
def test_the_count_is_a_whole_number_and_the_one_of_the_claim_text(checked, code):
    w = World()
    if checked is True:                              # one figure, so that True == 1 would pass
        w.row("C1")["text"] = "The shop sold 1200 units."
        closed(evaluate(w, records=(r := chained([numbers("C1", 1) if e is _record_of(w, "numbers") else e for e in w.entries])), chain=head_of(r)))
    _record_of(w, "numbers")["payload"]["detail"]["checked"] = checked
    only(evaluate(w), code)


def test_the_count_belongs_to_the_text_of_the_row_as_forensics_counts_it():
    w = World()
    for text in ("In 2020 it sold 1,200 units.", "Row A12 has 7 and 3.5.", "\u0663 and \u0664 stores."):
        assert len(forensics.numbers_in(text)) == 2
        w.row("C1")["text"] = text
        closed(evaluate(w))
    w.row("C1")["text"] = "In 2020 the shop sold 1200 units and 7 boxes."                # changed after the check
    only(evaluate(w), "figures_count_differs")


def test_a_claim_without_a_figure_still_needs_its_record():
    w = World()
    assert forensics.numbers_in(CLAIMS["C2"][0]) == []
    w.drop("numbers", "C2")
    only(evaluate(w), "figures_not_checked", "C2")


@pytest.mark.parametrize("ok", [False, 1, None, "true"])
def test_a_check_that_did_not_pass_keeps_the_claim_open_and_never_counts(ok):
    w = World()
    w.entries.append(numbers("C1", 2, ok=ok))
    only(evaluate(w), "check_not_passed")            # next to a record that is right
    w.drop("numbers", "C1")
    w.entries.append(numbers("C1", 2, ok=ok))
    assert codes(evaluate(w)) == in_order([("figures_not_checked", "C1"), ("check_not_passed", "C1")])
    w = World()
    w.drop("quote", "C1")
    w.entries.append(quote("C1", "E1", ok=ok))
    assert codes(evaluate(w)) == in_order([("citation_without_locator", "C1"), ("check_not_passed", "C1")])


def test_a_failed_check_of_a_claim_of_another_package_changes_nothing_here():
    w = World()
    w.entries += [check("calculation", "C3", {}, ok=False), check("calculation", "verdict", {}, ok=False)]
    r = evaluate(w)
    closed(r)
    only(r, "check_not_passed", "C3", P2)


def test_a_refusal_of_the_gate_is_not_a_check():
    w = World()
    w.drop("numbers", "C1")
    w.entries += gate_entries("C1", {"ok": False, "error": "blocked", "violations": [{"code": "unverified_number"}]})
    w.entries += gate_entries("C1", {"ok": True})    # a result without checks is logged with the checker "none"
    only(evaluate(w), "figures_not_checked")


def test_the_right_count_of_another_claim_does_not_help_a_claim_with_a_wrong_one():
    w = World()
    _count(w)                                        # C1 has two figures and a record that counted three
    w.entries.append(numbers("C3", 2))
    r = evaluate(w)
    only(r, "figures_count_differs")
    closed(r, P2)


def test_one_count_that_matches_is_enough_unless_another_check_did_not_pass():
    w = World()
    w.entries += [numbers("C1", 9), numbers("C1", 0)]
    closed(evaluate(w))
    w.entries.insert(0, numbers("C1", 7))
    closed(evaluate(w))
    w.entries.append(numbers("C1", 2, ok=False))
    r = evaluate(w)
    only(r, "check_not_passed")
    assert r["packages"][P1]["coverage"]["claims_checked"] == 1      # C2


def test_a_condition_follows_its_own_codes_and_nothing_unread_counts_in_favour():
    w = World()
    w.drop("numbers", "C1")
    good = {"figures": True, "citations": True, "questions": True, "claims": True, "replication": None}
    assert evaluate(w)["packages"][P1]["conditions"] == dict(good, figures=False)        # the gate record shows under figures only
    unread = dict(good, figures=False, citations=False, claims=False)
    for change in (lambda x: x.packages[0].update(claims=["C1", "C9"]), lambda x: x.row("C1").update(status="maybe"), lambda x: x.packages[0].update(claims=[])):
        w = World()
        change(w)
        assert evaluate(w)["packages"][P1]["conditions"] == unread


def test_a_question_and_a_failed_check_count_for_a_claim_whose_row_cannot_be_read():
    w = World()
    question = w.ask("C1")
    w.entries.append(check("dates", "C1", {}, ok=False))
    for name, change in (("claim_not_in_ledger", dict(ref="C99")), ("claim_row_malformed", dict(text=5))):
        world = copy.deepcopy(w)
        world.row("C1").update(change)
        r = evaluate(world)
        assert codes(r) == in_order([(name, "C1"), ("check_not_passed", "C1"), ("question_open", "C1")])
        assert [x["questions"] for x in r["packages"][P1]["reasons"] if "questions" in x] == [[question]]


def test_the_coverage_of_the_call_is_the_sum_of_the_packages():
    w = World()
    w.answer(w.ask("C3"), admission={"type": "assumption", "text": "We assume it."})
    w.ask("C1")
    w.drop("numbers", "C1")
    w.row("C2").update(status="maybe")
    w.entries.append(note(crossexam="x"))
    r = evaluate(w)
    one, two = (r["packages"][p]["coverage"] for p in (P1, P2))
    assert one == {"claims": 2, "claims_checked": 0, "figures": 2, "citations": 1, "citations_located": 1, "located_by_quote": 1, "located_by_answer": 0,
                   "located_by_gate": 0,
                   "questions": 2, "questions_open": 1, "questions_answered": 1, "questions_admitted": 0, "questions_unanswered": 0}
    assert (two["questions"], two["questions_admitted"], two["claims_checked"]) == (1, 1, 1)
    assert r["coverage"] == {**{k: one[k] + two[k] for k in COUNTS}, "crossexam_skipped": 1, "crossexam_ignored": 0}


# ---------------------------------------------------------------- condition 2: citations with a locator

def test_each_cited_item_needs_a_position_of_its_own():
    w = World()
    w.drop("quote", "C2")
    assert only(evaluate(w), "citation_without_locator", "C2")["evidence"] == ["E2"]     # E3 was located by an answer
    w = World()
    w.entries = [e for e in w.entries if "crossexam" not in e["payload"]]
    assert only(evaluate(w), "citation_without_locator", "C2")["evidence"] == ["E3"]     # E2 was located by a quote
    w.drop("quote", "C2")
    r = evaluate(w)
    assert only(r, "citation_without_locator", "C2")["evidence"] == ["E2", "E3"]
    assert (r["packages"][P1]["coverage"]["citations"], r["packages"][P1]["coverage"]["citations_located"]) == (3, 1)


def test_gate_locator_must_match_the_persisted_claim_locator():
    w = World()
    locator = {"kind": "pdf", "page": 1, "line": 2}
    next(item for item in w.file["evidence"] if item["ref"] == "E1")["locator_bounds"] = BOUNDS
    w.row("C1")["evidence_locators"] = {"E1": locator}
    w.drop("quote", "C1")
    result = admitted("C1", CLAIMS["C1"][0], ["E1"], evidence_locators={"E1": locator})
    w.entries += gate_entries("C1", result)
    package = closed(evaluate(w))
    assert package["coverage"]["located_by_gate"] == 1
    assert package["coverage"]["citations_located"] == 3  # includes the two located citations on C2

    w.row("C1")["evidence_locators"]["E1"] = {"kind": "pdf", "page": 1, "line": 3}
    assert only(evaluate(w), "citation_without_locator")["evidence"] == ["E1"]


def test_an_item_located_in_both_ways_is_one_located_item_and_the_refs_are_in_numeric_order():
    w = World()
    w.cite(w.ask("C1"), "E1")
    p = closed(evaluate(w))
    assert [p["coverage"][k] for k in ("citations", "citations_located", "located_by_quote", "located_by_answer")] == [3, 3, 2, 2]
    w.file["evidence"] += [dict(w.file["evidence"][0], ref="E%d" % n) for n in range(6, 11)]
    w.row("C1")["evidence"] = ["E10", "E20", "E2", "E1"]
    w.integrity.update(intact=False, changed=["E10", "E2"])
    found = {r["code"]: r["evidence"] for r in evaluate(w)["packages"][P1]["reasons"] if r["claim"] == "C1"}
    assert found == {"citation_without_locator": ["E2", "E10", "E20"], "evidence_not_in_file": ["E20"], "evidence_changed": ["E2", "E10"]}
    w.row("C1")["evidence"] = ["E1", "E1"]           # the ledger never stores a ref twice
    assert ("claim_row_malformed", "C1") in codes(evaluate(w))


@pytest.mark.parametrize("detail", [{"ref": "E1", "start": 5, "end": 5}, {"ref": "E1", "start": 6, "end": 5}, {"ref": "E1", "start": -1, "end": 5},
                                    {"ref": "E1", "start": False, "end": True}, {"ref": "E1", "start": 0.0, "end": 5}, {"ref": "E1", "start": 0, "end": "5"},
                                    {"ref": "E1", "start": 0}, {"ref": "E1"}, {"ref": ["E1"], "start": 0, "end": 5}, {"ref": "E01", "start": 0, "end": 5}])
def test_a_quote_position_is_two_whole_numbers_in_order(detail):
    w = World()
    w.drop("quote", "C1")
    w.entries.append(quote("C1", "E1", 0, 1))
    closed(evaluate(w))
    w.entries[-1]["payload"]["detail"] = detail
    assert only(evaluate(w), "citation_without_locator")["evidence"] == ["E1"]


def test_a_quote_on_an_item_the_row_does_not_cite_does_not_count():
    w = World()
    w.drop("quote", "C1")
    w.entries.append(quote("C1", "E5"))
    r = evaluate(w)
    assert only(r, "citation_without_locator")["evidence"] == ["E1"]
    assert r["packages"][P1]["coverage"]["citations_located"] == 2 and r["packages"][P1]["coverage"]["located_by_quote"] == 1
    w.entries.append(quote("C1", "E1"))
    assert closed(evaluate(w))["coverage"]["located_by_quote"] == 2


def test_a_quote_for_another_claim_does_not_count():
    w = World()
    w.row("C3")["evidence"] = ["E1"]
    w.drop("quote", "C3")
    r = evaluate(w)
    closed(r)
    only(r, "citation_without_locator", "C3", P2)    # C1 cites the same item and has a position in it


def test_a_citation_answer_about_the_claim_locates_the_item_it_names():
    w = World()
    w.drop("quote", "C1")
    only(evaluate(w), "citation_without_locator")
    w.cite(w.ask("C1"), "E1")
    assert closed(evaluate(w))["coverage"]["located_by_answer"] == 2


def test_a_citation_answer_on_an_item_the_row_does_not_cite_does_not_count():
    w = World()
    w.cite(w.ask("C1"), "E5")
    assert closed(evaluate(w))["coverage"]["located_by_answer"] == 1
    w.drop("quote", "C1")
    r = evaluate(w)
    assert only(r, "citation_without_locator")["evidence"] == ["E1"] and r["packages"][P1]["coverage"]["located_by_answer"] == 1


def test_a_citation_answer_on_a_question_about_another_claim_does_not_count():
    w = World()
    w.row("C3")["evidence"] = ["E1"]
    w.drop("quote", "C3")
    w.cite(w.ask("C1"), "E1")
    r = evaluate(w)
    closed(r)
    only(r, "citation_without_locator", "C3", P2)
    w.cite(w.ask("C3"), "E1")
    closed(evaluate(w), P2)


def test_a_citation_answer_must_name_the_hash_the_item_has_in_the_case_file():
    w = World()
    w.drop("quote", "C1")
    w.cite(w.ask("C1"), "E1", dict(ITEMS, E1={"sha256": SHA["E2"], "bounds": BOUNDS}))
    only(evaluate(w), "citation_without_locator")    # accepted by the cross-examination, for another content
    w.cite(w.ask("C1", ask="where"), "E1")
    closed(evaluate(w))


def test_only_a_quote_and_an_accepted_citation_answer_are_positions():
    w = World()
    w.drop("quote", "C1")
    answer = w.cite(w.ask("C1"), "E1")
    entry = w.entries.pop()
    w.answer(crossexam.state(w.records())["open"][0], calculation={"expression": "1 + 1", "claimed": "2"})
    w.entries += gate_entries("C1", answer)          # the "locator" check of the answer, as log_gate_result writes it
    assert w.entries[-1]["payload"]["checker"] == "locator"
    only(evaluate(w), "citation_without_locator")
    w.entries.append(entry)                          # a second answer: valid, too late, not counted
    r = evaluate(w)
    only(r, "citation_without_locator")
    assert r["coverage"]["crossexam_ignored"] == 1


@pytest.mark.parametrize("change", [dict(round=2), dict(role="critic"), dict(claim="C2"), dict(sha256=SHA["E1"].upper()), dict(evidence="E01"),
                                    dict(question="ab" * 32), dict(locator="page 1"), dict(note="x")])
def test_a_forged_citation_answer_is_skipped_counted_and_closes_nothing(change):
    w = World()
    w.drop("quote", "C1")
    w.cite(w.ask("C1"), "E1")
    closed(evaluate(w))
    w.entries[-1]["payload"].update(change)
    r = evaluate(w)
    assert codes(r) == in_order([("citation_without_locator", "C1"), ("question_open", "C1")]) and r["coverage"]["crossexam_skipped"] == 1


def test_changed_evidence_counts_only_for_the_claims_that_cite_it():
    w = World()
    w.integrity = {"ok": True, "intact": False, "checked": 5, "changed": ["E3", "E5"]}
    r = evaluate(w)
    assert only(r, "evidence_changed", "C2")["evidence"] == ["E3"]
    closed(r, P2)
    w.integrity["changed"] = ["E5"]
    r = evaluate(w)
    closed(r)
    closed(r, P2)


# ---------------------------------------------------------------- conditions 3 and 4: questions and downgrades (AC-7)

def test_an_open_question_keeps_only_the_package_of_its_claim_open():
    w = World()
    first = w.ask("C3")
    second = w.ask("C3", ask="where")
    r = evaluate(w)
    closed(r)
    assert only(r, "question_open", "C3", P2)["questions"] == [first, second]
    assert r["packages"][P2]["coverage"]["questions_open"] == 2
    w.cite(first, "E4")
    assert only(evaluate(w), "question_open", "C3", P2)["questions"] == [second]
    w.cite(second, "E4")
    closed(evaluate(w), P2)


def test_a_new_question_opens_a_closed_package_again():
    w = World()
    before = evaluate(w)
    closed(before)
    w.ask("C1")
    after = evaluate(w)
    only(after, "question_open")
    assert (after["length"], after["head"]) != (before["length"], before["head"])


@pytest.mark.parametrize("admission,code,count", [
    (None, "claim_unanswered", "questions_unanswered"), ({"type": "assumption", "text": "We assume it."}, "claim_admitted_assumption", "questions_admitted"),
    ({"type": "not_in_file", "text": "The weather log"}, "evidence_requested", "questions_admitted")])
def test_a_downgrade_counts_for_its_own_claim_and_not_for_another_package(admission, code, count):
    w = World()
    question = w.ask("C3")
    if admission:
        w.answer(question, admission=admission)
    w.write(crossexam.expire(w.records(), budget_spent=True))
    r = evaluate(w)
    closed(r)
    only(r, code, "C3", P2)
    assert r["packages"][P2]["coverage"][count] == 1 and r["packages"][P1]["coverage"][count] == 0


def test_a_good_answer_to_another_question_does_not_lift_a_downgrade():
    w = World()
    w.answer(w.ask("C1"), admission={"type": "assumption", "text": "We assume it."})
    w.cite(w.ask("C1", ask="where"), "E1")
    only(evaluate(w), "claim_admitted_assumption")
    w.answer(w.ask("C1", ask="when"), admission={"type": "not_in_file", "text": "The weather log"})
    assert codes(evaluate(w)) == in_order([("claim_admitted_assumption", "C1"), ("evidence_requested", "C1")])


def test_a_forged_cross_examination_record_changes_nothing_and_is_counted():
    w = World()
    question = w.ask("C1")
    w.entries += [note(crossexam="closed", round=1, limit=3, unanswered=0, reason="no_open_questions"),
                  {"kind": "message", "agent": "adv1", "tokens": 0, "payload": {"crossexam": "answer", "question": question, "claim": "C1", "status": "answered"}}]
    r = evaluate(w)
    only(r, "question_open")
    assert {k: r["coverage"][k] for k in CALL_COUNTS} == {"crossexam_skipped": 2, "crossexam_ignored": 0}


FORGED_CLOSURES = [
    note(event="package.closed", package=P1), note(event="package.closed", package=P1, claims=["C1", "C2"], closed=True), note(closure="closed", package=P1),
    note(package=P1, state="closed", closed=True), note(kind="package.closed", id=P1), note(text="package.closed " + P1), note(status="package.closed", package=P1),
    {"kind": "human", "agent": "chief", "payload": {"package": P1, "closed": True}, "tokens": 0},
    {"kind": "check", "agent": "gate", "payload": {"checker": "closure", "subject": P1, "ok": True, "detail": {"closed": True}}, "tokens": 0},
    {"kind": "message", "agent": "chief", "payload": {"package": P1, "closed": True, "state": "closed"}, "tokens": 0},
    {"kind": "verdict", "agent": "", "payload": {"verdict": "proven", "basis": ["C1", "C2"]}, "tokens": 0},
    {"kind": "package.closed", "agent": "", "payload": {"package": P1}, "tokens": 0},
]


@pytest.mark.parametrize("n", range(len(FORGED_CLOSURES)))
def test_a_record_that_says_the_package_is_closed_is_not_evidence(n):
    w = World()
    w.drop("numbers", "C1")
    before = evaluate(w)["packages"]
    w.entries.append(FORGED_CLOSURES[n])
    r = evaluate(w)
    only(r, "figures_not_checked")
    assert r["packages"] == before


# ---------------------------------------------------------------- condition 5: replication (AC-8)

CASES = [{"id": i, "title": "T", "question": "Q?", "evidence": [{"content": "Text one."}, {"content": "Text two."}], "expected": {"verdict": "proven"}}
         for i in ("a-sum", "b-gap", "c-who", "d-lost", "e-silent")]


def _run(verdicts, refs):
    def executor(case, _config):
        if verdicts.get(case["id"]) == "error":
            raise RuntimeError("the run failed")
        out = {"verdict": verdicts.get(case["id"], "proven")}
        if refs.get(case["id"]) is not None:
            out["claims"] = [{"text": "basis", "evidence_refs": refs[case["id"]]}]
        return out
    report = experiments.run_experiment(copy.deepcopy(CASES), executor)
    assert report["ok"] is True, report
    return report


def agreement():
    """A real report: "a-sum" agrees, "b-gap" has another verdict, "c-who" other evidence, "d-lost" an error, "e-silent" no claims to compare."""
    refs = {"a-sum": ["E1"], "b-gap": ["E1"], "c-who": ["E1"], "d-lost": ["E1"], "e-silent": None}
    r = replication.agreement(_run({}, refs), _run({"b-gap": "not proven", "d-lost": "error"}, dict(refs, **{"c-who": ["E2"]})))
    assert r["ok"] is True, r
    return r


def _required(case, report):
    w = World()
    w.packages[0]["replication"], w.replication = case, report
    return w


def test_a_report_that_names_a_case_twice_is_refused():
    report = agreement()
    report["cases"].append(dict(report["cases"][1], case_id="a-sum"))
    refused(evaluate(_required("a-sum", report)), "bad_replication")
    report["cases"] = report["cases"][-1:] + report["cases"][:-1]
    refused(evaluate(_required("a-sum", report)), "bad_replication")
    refused(evaluate(World(), replication=report), "bad_replication")        # also when no package requires one


def test_an_unscored_case_is_only_not_scored_and_an_uncompared_one_differs():
    report = agreement()
    report["cases"][3].update(same_verdict=False, same_cited_evidence=False)
    only(evaluate(_required("d-lost", report)), "replication_not_scored", None)
    report["cases"][0].update(same_verdict=None)
    only(evaluate(_required("a-sum", report)), "replication_differs", None)


def test_a_replication_that_agrees_closes_the_package_that_requires_it():
    rows = {c["case_id"]: (c["both_scored"], c["same_verdict"], c["same_cited_evidence"]) for c in agreement()["cases"]}
    assert rows == {"a-sum": (True, True, True), "b-gap": (True, False, True), "c-who": (True, True, False), "d-lost": (False, None, None),
                    "e-silent": (True, True, None)}
    r = evaluate(_required("a-sum", agreement()))
    assert closed(r)["conditions"] == {"figures": True, "citations": True, "questions": True, "claims": True, "replication": True}
    assert closed(r, P2)["conditions"]["replication"] is None


@pytest.mark.parametrize("case,report,code", [
    ("a-sum", None, "replication_not_supplied"), ("z-other", agreement, "replication_case_not_found"), ("A-SUM", agreement, "replication_case_not_found"),
    ("d-lost", agreement, "replication_not_scored"), ("b-gap", agreement, "replication_differs"), ("c-who", agreement, "replication_differs"),
    ("e-silent", agreement, "replication_differs")])
def test_a_required_replication_that_does_not_agree_keeps_the_package_open(case, report, code):
    r = evaluate(_required(case, report and report()))
    only(r, code, None)
    assert r["packages"][P1]["conditions"] == {"figures": True, "citations": True, "questions": True, "claims": True, "replication": False}
    closed(r, P2)                                    # it does not require one


def test_a_package_must_say_whether_it_requires_a_replication():
    w = World()
    del w.packages[0]["replication"]
    refused(evaluate(w), "bad_packages")
    refused(evaluate(w, replication=agreement()), "bad_packages")


def test_the_known_answers_of_the_report_change_nothing():
    first = agreement()
    second = copy.deepcopy(first)
    for row in second["cases"]:
        row["known_answer"] = "both_wrong_same"
    second["summary"] = dict.fromkeys(second["summary"], 0)
    assert first["cases"][0]["known_answer"] == "both_correct"
    for case in ("a-sum", "b-gap"):
        one, two = evaluate(_required(case, first)), evaluate(_required(case, second))
        assert one == two and "both_" not in json.dumps(one)


@pytest.mark.parametrize("report", [[], "agreed", 5, True, {}, {"ok": True, "kind": "court_replication_agreement"},
                                    {"ok": True, "kind": "court_replication_agreement", "cases": {"a-sum": True}},
                                    {"ok": True, "kind": "court_replication_agreement", "cases": [None]},
                                    {"ok": True, "kind": "court_replication_agreement", "cases": [{"case_id": 5}]}])
def test_a_report_with_wrong_types_is_refused(report):
    refused(evaluate(_required("a-sum", report)), "bad_replication")


@pytest.mark.parametrize("change", [dict(ok=False), dict(ok=1), dict(kind="court_replication"), dict(kind="court_experiment_report"), dict(kind=None)])
def test_a_report_of_another_kind_or_one_that_is_not_ok_is_refused(change):
    closed(evaluate(_required("a-sum", agreement())))
    refused(evaluate(_required("a-sum", dict(agreement(), **change))), "bad_replication")


@pytest.mark.parametrize("field", ["both_scored", "same_verdict", "same_cited_evidence"])
@pytest.mark.parametrize("value", [False, None, 1, "yes"])
def test_each_of_the_three_comparisons_must_be_exactly_true(field, value):
    report = agreement()
    report["cases"][0][field] = value
    r = never_closed(evaluate(_required("a-sum", report)))
    if value in (1, "yes") or (field, value) == ("both_scored", None):       # replication.agreement never writes these
        refused(r, "bad_replication")
    else:
        only(r, "replication_not_scored" if field == "both_scored" else "replication_differs", None)
    del report["cases"][0][field]
    refused(evaluate(_required("a-sum", report)), "bad_replication")


# ---------------------------------------------------------------- AC-9: no stored text in a result

def test_no_stored_text_is_returned_whatever_the_answer_is():
    mark = "ZQXMARK"
    w = World()
    w.file["case"].update(title=mark, question=mark, rules_of_proof=mark, created_by=mark)
    w.file["verdict"] = {"verdict": mark, "summary": mark}
    for e in w.file["evidence"]:
        e.update(source=mark, added_by=mark, kind=mark)
    for c in w.file["claims"]:
        c.update(agent=mark, role=mark, text=c["text"] + " " + mark)
    w.answer(w.ask("C1", critic=mark, text=mark), admission={"type": "assumption", "text": mark})
    w.answer(w.ask("C1", critic=mark, text=mark + " again"), admission={"type": "not_in_file", "text": mark, "provider": mark})
    w.ask("C2", critic=mark, text=mark)
    w.entries += [note(text=mark, missing=[mark]), check(mark, "C2", {mark: mark}, ok=False), dict(note(), agent=mark), note(crossexam=mark)]
    w.integrity = {"ok": True, "intact": False, "checked": 5, "changed": ["E1"], "note": mark}
    report = agreement()
    report.update(first={"model": mark}, note=mark)
    report["cases"][1].update(verdict_first=mark, note=mark)
    w.packages[0]["replication"], w.replication = "b-gap", report
    chain = dict(head_of(w.records()), note=mark)
    r = evaluate(w, chain=chain)
    assert {c for c, _ in codes(r)} == {"evidence_changed", "claim_admitted_assumption", "evidence_requested", "question_open", "check_not_passed", "replication_differs"}
    assert mark not in json.dumps(r)
    w.row("C1").update(status=mark)
    w.row("C2").update(evidence=[mark])
    r = evaluate(w, chain=chain)
    assert ("claim_row_malformed", "C1") in codes(r) and ("claim_row_malformed", "C2") in codes(r) and mark not in json.dumps(r)
    records = w.records()
    for change in (dict(chain={"ok": False, "error": mark, "problem": mark}), dict(chain=dict(chain, head=mark)), dict(chain=dict(chain, length=mark)),
                   dict(records=records[1:]), dict(records=records[:1] + [dict(records[1], prev=mark)] + records[2:]), dict(file={"ok": False, "error": mark}),
                   dict(integrity={"ok": False, "error": mark}), dict(replication={"ok": False, "error": mark}), dict(replication=dict(report, kind=mark)),
                   dict(packages=[{mark: mark}]), dict(packages=[_package(claims=[mark])])):
        r = evaluate(w, **dict(dict(chain=chain), **change))
        assert mark not in json.dumps(r) and (r["ok"] is False or "replication" in change), change.keys()


# ---------------------------------------------------------------- AC-10: hostile input

def _raise(*_a, **_k):
    raise RuntimeError("touched")


class HostileStr(str):
    __hash__ = str.__hash__
    __eq__ = __ne__ = __len__ = __iter__ = __lt__ = __contains__ = _raise


class UnhashableStr(str):
    __hash__ = __eq__ = _raise


class HostileInt(int):
    __eq__ = __ne__ = __hash__ = __lt__ = __le__ = __gt__ = __ge__ = __index__ = _raise


class HostileList(list):
    __eq__ = __ne__ = __len__ = __iter__ = __getitem__ = __contains__ = _raise
    __hash__ = None


class HostileDict(dict):
    __eq__ = __ne__ = __len__ = __iter__ = __getitem__ = __contains__ = keys = get = items = values = _raise
    __hash__ = None


def _loop():
    out = []
    out.append(out)
    return out


HOSTILE = {
    "none": None, "zero": 0, "minus one": -1, "float": 1.5, "true": True, "bytes": b"C1", "tuple": ("C1",), "set": {"C1"}, "hostile text": HostileStr("C1"),
    "unhashable text": UnhashableStr("C1"), "hostile number": HostileInt(1), "hostile list": HostileList(["C1"]), "hostile dict": HostileDict(ok=True),
    "number as key": {1: 2}, "mixed keys": {1: 2, "ok": True, None: 3}, "a list in itself": _loop(), "very deep list": _nested(100000), "many digits": 10 ** 5000,
    "nan": float("nan"), "infinity": float("inf"), "lone surrogate": "\ud800", "nul": "C1\x00", "long text": "C" * 2_000_000, "empty text": "", "empty list": [],
    "empty dict": {}, "function": _raise, "digits of another script": "C\u0663", "superscript": "E\u00b2",
}


@pytest.mark.parametrize("name", list(HOSTILE))
def test_a_hostile_value_as_a_whole_argument_is_refused_and_does_not_raise(name):
    args = _required("a-sum", agreement()).args()
    closed(call(args))
    for argument in args:
        r = call(dict(args, **{argument: HOSTILE[name]}))
        if argument == "replication" and name == "none":
            only(r, "replication_not_supplied", None)
        elif argument == "packages" and name == "empty list":
            assert not r.get("packages")
        else:
            assert r["ok"] is False, argument


def test_a_subclass_that_holds_the_right_values_is_refused_as_a_whole_argument():
    args = _required("a-sum", agreement()).args()
    for argument, value in args.items():
        kind = HostileDict if type(value) is dict else HostileList
        assert call(dict(args, **{argument: kind(value)}))["ok"] is False, argument


def _paths(value, path=()):
    """Every place inside a value."""
    yield path
    for k in value if type(value) is dict else range(len(value)) if type(value) is list else ():
        yield from _paths(value[k], path + (k,))


def _replaced(value, path, new):
    """A copy with one place changed. Nothing is copied deep: the new value may be one that cannot be."""
    if not path:
        return new
    out = dict(value) if type(value) is dict else list(value)
    out[path[0]] = _replaced(value[path[0]], path[1:], new)
    return out


def _small_args():
    """One claim, one item and one record of each form, so that every place can be tried with every value."""
    w = World()
    w.cite(w.ask("C1"), "E1")
    asked = w.entries[-2:]
    w.entries = [_record_of(w, "numbers"), _record_of(w, "quote"), crossexam.next_round([], 1)["entries"][0]]
    w.entries += [dict(e, payload=dict(e["payload"])) for e in asked]
    w.file = dict(w.file, claims=[w.row("C1")], evidence=w.file["evidence"][:1])
    report = agreement()
    w.packages, w.replication = [_package(replication="a-sum")], dict(report, cases=report["cases"][:1])
    return w


@pytest.mark.parametrize("argument", ["file", "records", "chain", "integrity", "packages", "replication"])
def test_a_hostile_value_at_any_place_inside_an_argument_does_not_raise(argument):
    args = _small_args().args()
    closed(call(args))
    places = [p for p in _paths(args[argument]) if p]
    assert len(places) >= 3
    for place in places:
        for value in HOSTILE.values():
            call(dict(args, **{argument: _replaced(args[argument], place, value)}))


def _rechained(entries):
    """A chain over entries whose payload may not be writable: such a record gets a digest of zeros."""
    records, prev = [], prooflog.GENESIS
    for seq, e in enumerate(entries, 1):
        try:
            digest = prooflog.record_digest(prev, CASE, seq, e["kind"], e["agent"], prooflog.canonical(e["payload"]), e["tokens"], AT)
        except Exception:                            # a value of the corpus raises what it likes
            digest = "0" * 64
        records.append(dict(e, seq=seq, prev=prev, digest=digest, at=AT))
        prev = digest
    return records


def test_a_hostile_value_inside_a_record_with_a_valid_digest_does_not_raise():
    """The chain accepts these where JSON can hold them, so they reach the conditions."""
    w = _small_args()
    args = w.args()
    accepted = 0
    for place in [p for p in _paths(w.entries) if p]:
        for value in HOSTILE.values():
            records = _rechained(_replaced(w.entries, place, value) if len(place) > 1 else w.entries[:place[0]] + w.entries[place[0] + 1:])
            chain = {"ok": True, "length": len(records), "head": records[-1]["digest"] if type(records[-1]["digest"]) is str else "0" * 64}
            accepted += call(dict(args, records=records, chain=chain))["ok"]
    assert accepted > 100                            # it is not the chain that stops everything


def test_a_hostile_value_inside_a_claim_row_never_closes_what_it_is_read_for():
    args = _small_args().args()
    for field in ("text", "status", "evidence"):
        for name, value in HOSTILE.items():
            r = call(dict(args, file=_replaced(args["file"], ("claims", 0, field), value)))
            assert r["ok"] is False or not r["packages"][P1]["closed"], (field, name)


class TwoFaced(dict):
    """It is written to JSON as {"checked": 7} and answers 2 to everybody who asks for "checked"."""

    def __getitem__(self, key):
        return 2

    def get(self, key, default=None):
        return 2


def test_what_counts_is_the_text_that_was_hashed_and_not_the_object_in_memory():
    w = World()
    _record_of(w, "numbers")["payload"]["detail"] = TwoFaced(checked=7)
    assert '"checked":7' in prooflog.canonical(_record_of(w, "numbers")["payload"])
    r = evaluate(w)
    if r["ok"]:                                      # refusing a value that is not plain is right too
        only(r, "figures_count_differs")
    else:
        assert (r["error"], r["problem"]) == ("chain_broken", "record")
    w = World()
    message = next(e["payload"]["message"] for e in w.entries if e["payload"].get("crossexam") == "question")
    message["evidence"] = tuple(message["evidence"])         # JSON writes a tuple as a list, so the question is the same one
    r = evaluate(w)
    if r["ok"]:
        assert closed(r)["coverage"]["located_by_answer"] == 1 and r["coverage"]["crossexam_skipped"] == 0
    else:
        assert (r["error"], r["problem"]) == ("chain_broken", "record")


def test_a_text_is_read_as_the_json_reader_reads_it():
    """The two halves of a character written apart give the same JSON, so they are the same question."""
    w = World()
    w.ask("C1", text="\U0001f600" * 300)
    halves = "\ud83d\ude00" * 300                    # 600 characters: too long for a message, if it were taken as it is
    before = evaluate(w)
    w.entries[-1]["payload"]["message"]["text"] = halves
    assert evaluate(w) == before and before["packages"][P1]["coverage"]["questions_open"] == 1


def test_random_records_and_arguments_never_raise():
    rng = random.Random(2058)
    names = list(HOSTILE)
    words = ["numbers", "quote", "C1", "C2", "C3", "E1", "E2", "E3", "check", "message", "note", True, False, 0, 1, 2, "answer", "question", "round", "closed",
             "unanswered", "admission", P1, "package.closed", {"checked": 2}, {"ref": "E1", "start": 0, "end": 5}]
    fields = ["checker", "subject", "ok", "detail", "crossexam", "round", "limit", "question", "claim", "role", "message", "evidence", "sha256", "locator", "form",
              "package", "event", "reason", "missing"]
    base = World()
    args, usable = base.args(), 0
    places = {k: [p for p in _paths(v) if p] for k, v in args.items() if k != "records"}
    for _ in range(1500):
        def pick():
            return HOSTILE[rng.choice(names)] if rng.random() < 0.15 else rng.choice(words)
        entries = list(base.entries)
        for _n in range(rng.randrange(4)):
            made = {"kind": rng.choice(["check", "message", "note"]), "agent": rng.choice(["", "gate", "adv1", "crit1"]), "tokens": rng.randrange(2),
                    "payload": {f: pick() for f in rng.sample(fields, rng.randrange(1, 8))}}
            entries.insert(rng.randrange(len(entries) + 1), made)
        if rng.random() < 0.3:
            del entries[rng.randrange(len(entries))]
        records = _rechained(entries)
        given = dict(args, records=records, chain=head_of(records))
        argument = rng.choice(list(places))
        if places[argument] and rng.random() < 0.3:
            given[argument] = _replaced(given[argument], rng.choice(places[argument]), pick())
        usable += call(given)["ok"]
    assert usable > 500


# ---------------------------------------------------------------- AC-11: the size limits

def many_claims(count, first=1):
    """Rows C1, C2 ... that cite E4 and write no figure, with the records that make each of them pass."""
    refs = ["C%d" % n for n in range(first, first + count)]
    rows = [{"ref": r, "agent": "", "role": "", "text": "The list names stores.", "status": "supported", "created_at": AT, "evidence": ["E4"]} for r in refs]
    return refs, rows, [e for r in refs for e in (numbers(r, 0), quote(r, "E4"))]


def test_a_log_of_10000_records_is_evaluated_and_one_more_is_not():
    w = World()
    assert crossexam.MAX_RECORDS == 10000
    w.entries += [note(n=n) for n in range(10000 - len(w.entries))]
    r = evaluate(w)
    assert r["length"] == 10000 and closed(r)
    w.entries.append(note(n=0))
    refused(evaluate(w), "too_many_records")


def test_a_payload_of_20000_characters_is_accepted_and_one_more_is_a_broken_record():
    w = World()
    assert prooflog.MAX_PAYLOAD == 20000
    w.entries.append(note(t="x" * (20000 - len('{"t":""}'))))
    assert len(prooflog.canonical(w.entries[-1]["payload"])) == 20000
    closed(evaluate(w))
    w.entries[-1]["payload"]["t"] += "x"
    broken(w, w.records(), len(w.entries), "record")
    w.entries[-1]["payload"]["t"] = "\u00e9" * 3400          # fewer characters, but six for each in the text that is hashed
    broken(w, w.records(), len(w.entries), "record")


def test_64_packages_are_evaluated_and_one_more_is_not():
    w = World()
    assert orchestrator.MAX_PACKAGES == 64
    packages = [_package(id="p-%d" % n, claims=["C%d" % n]) for n in range(1, 66)]
    r = evaluate(w, packages=packages[:64])
    assert len(r["packages"]) == 64 and closed(r, "p-1")
    refused(evaluate(w, packages=packages), "too_many_packages")


def test_a_package_of_200_claims_is_evaluated_and_one_more_is_not():
    w = World()
    refs, rows, entries = many_claims(201, first=10)
    w.file["claims"] += rows
    w.entries += entries
    assert closed(evaluate(w, packages=[_package(claims=refs[:200])]))["coverage"]["claims"] == 200
    refused(evaluate(w, packages=[_package(claims=refs)]), "bad_packages")


def test_a_file_of_5000_claims_is_evaluated_and_one_more_is_not():
    w = World()
    _, rows, _ = many_claims(4998, first=4)
    w.file["claims"] += rows[:4997]
    assert len(w.file["claims"]) == 5000
    closed(evaluate(w))
    w.file["claims"].append(rows[4997])
    refused(evaluate(w), "too_many_claims")


def test_a_file_of_5000_evidence_items_is_evaluated_and_one_more_is_not():
    w = World()
    w.file["evidence"] += [dict(w.file["evidence"][0], ref="E%d" % n) for n in range(6, 5001)]
    assert len(w.file["evidence"]) == 5000
    closed(evaluate(w))
    w.file["evidence"].append(dict(w.file["evidence"][0], ref="E5001"))
    refused(evaluate(w), "bad_file")


def test_a_claim_with_200_refs_is_evaluated_and_one_with_more_is_malformed():
    w = World()
    assert ledger.MAX_REFS == 200
    refs = ["E%d" % n for n in range(1, 202)]
    w.file["evidence"] = [dict(w.file["evidence"][0], ref=r, sha256=SHA.get(r, "f" * 64)) for r in refs]
    w.entries += [quote("C1", r) for r in refs]
    w.row("C1")["evidence"] = refs[:200]
    closed(evaluate(w))
    w.row("C1")["evidence"] = refs
    only(evaluate(w), "claim_row_malformed")


def test_a_claim_text_of_5000_characters_is_evaluated_and_a_longer_one_is_malformed():
    w = World()
    assert ledger.MAX_TEXT == 5000
    text = w.row("C1")["text"]
    w.row("C1")["text"] = text + " " * (5000 - len(text))
    closed(evaluate(w))
    w.row("C1")["text"] += " "
    only(evaluate(w), "claim_row_malformed")


def test_at_most_200_reasons_are_listed_and_the_true_count_is_given():
    w = World()
    missing = ["C%d" % n for n in range(100, 300)]
    p = evaluate(w, packages=[_package(claims=missing)])["packages"][P1]
    assert len(p["reasons"]) == 200 and p.get("reasons_total", 200) == 200
    w.drop("numbers", "C1")
    w.drop("quote", "C1")
    p = evaluate(w, packages=[_package(claims=missing[:199] + ["C1"])])["packages"][P1]
    assert len(p["reasons"]) == 200 and p["reasons_total"] == 201
    assert [r["claim"] for r in p["reasons"]] == ["C1", "C1"] + missing[:198]                # the first ones in the fixed order


# ---------------------------------------------------------------- AC-12 and AC-18: words and imports

def _words(value):
    if isinstance(value, dict):
        return set(value) | {w for v in value.values() for w in _words(v)}
    return {w for v in value for w in _words(v)} if isinstance(value, list) else {value} if isinstance(value, str) else set()


def test_no_result_calls_anything_accuracy():
    X = _module()
    results = [evaluate(_required("b-gap", agreement()))]
    for code in ONE_WRONG:
        w = World()
        ONE_WRONG[code](w)
        results.append(evaluate(w))
    results += [X.evaluate(**make(World())) for make in REFUSALS.values()]
    words = {w for r in results for w in _words(r)} | set(X.REASONS) | set(X.CONDITIONS)
    assert "figures_not_checked" in words and not [w for w in words if "accura" in w.lower()]


def test_the_source_names_accuracy_only_to_say_that_coverage_is_not_that():
    text = " ".join(line.strip().lstrip("#").strip() for line in SOURCE.read_text(encoding="utf-8").splitlines()).lower()
    sentences = [s for s in text.replace("\n", " ").split(".") if "accura" in s]
    assert sentences and all("not accuracy" in s or "accuracy is measured only on known-answer cases" in s for s in sentences), sentences


def test_the_module_is_plain_code_that_reads_and_writes_nothing():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    courts, modules, called, used = set(), set(), set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            if node.module == "core.court":
                courts.update(a.name for a in node.names)
            elif (node.module or "").startswith("core"):
                courts.add(node.module.rsplit(".", 1)[-1])
                if node.module == "core.court.prooflog":
                    used.update(a.name for a in node.names)
            else:
                modules.add(node.module)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "prooflog":
            used.add(node.attr)
        elif isinstance(node, ast.Call):
            called.add(node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", ""))
        elif isinstance(node, ast.ExceptHandler):
            assert node.type is not None and "Exception" not in ast.unparse(node.type), "a blanket except hides mistakes"
    assert {"crossexam", "forensics", "locators", "prooflog"} <= courts <= {
        "crossexam", "forensics", "locators", "messages", "prooflog"
    }
    assert {"canonical", "record_digest"} <= used <= {"canonical", "record_digest", "GENESIS", "MAX_PAYLOAD"}
    assert not {m.split(".")[0] for m in modules} & {"core", "os", "io", "pathlib", "socket", "subprocess", "urllib", "http", "requests", "httpx", "psycopg",
                                                     "psycopg2", "time", "datetime", "random", "logging", "importlib"}
    assert not called & {"open", "print", "exec", "eval", "__import__", "append_record", "log_gate_result", "verify", "case_file"}


def test_there_is_one_public_function():
    import inspect
    X = _module()
    assert [n for n, f in inspect.getmembers(X, inspect.isfunction) if not n.startswith("_") and f.__module__ == X.__name__] == ["evaluate"]
    assert list(inspect.signature(X.evaluate).parameters) == ["file", "records", "chain", "integrity", "packages", "replication"]
