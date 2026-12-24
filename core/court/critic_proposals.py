"""Boundary for a critic's proposed questions (#2289); not a critic model or a run loop.

The caller has already selected a critic, checked its budget and supplied only the
claims and evidence that the critic is allowed to see. Accept bounded proposals
from its (untrusted) output through the existing cross-examination question gate.
The caller is still responsible for logging accepted entries in order.
"""
from core.court import crossexam, messages

MAX_BATCH = 20
REQUIRED = frozenset(("claim", "ask", "text"))
ALLOWED = REQUIRED | {"evidence_ref"}


def _fail(code):
    return {"ok": False, "error": code}


def _shape(proposal):
    if type(proposal) is not dict or len(proposal) not in (3, 4):
        return False
    if any(type(key) is not str for key in proposal):
        return False
    if not REQUIRED <= proposal.keys() <= ALLOWED:
        return False
    if not all(type(proposal[key]) is str for key in REQUIRED):
        return False
    if "evidence_ref" in proposal and type(proposal["evidence_ref"]) is not str:
        return False
    return (0 < len(proposal["text"]) <= messages.MAX_TEXT
            and bool(proposal["text"].strip()))


def accept_questions(records, claims, evidence, proposals, *, case, seq, critic,
                     role, to, limit):
    """Validate a batch of critic-proposed questions without writing anything.

    `limit` is the trusted caller's remaining question allowance for this turn.
    The proposed output cannot choose the case, sequence, sender, role, recipient
    or limits. Return accepted question ids, rejected candidate indices/codes and
    entries the caller must append in order. An accepted question is a request
    for scrutiny, not evidence that a flaw exists.
    """
    if type(limit) is not int or not 0 <= limit <= MAX_BATCH:
        return _fail("bad_limit")
    if type(proposals) is not list:
        return _fail("bad_proposals")
    if len(proposals) > limit:
        return _fail("too_many_proposals")
    if type(role) is not str or role != crossexam.ROLE_CRITIC:
        return _fail("not_a_critic")
    if type(case) is not str or not messages._case_ok(case):
        return _fail("bad_case")
    if any(type(name) is not str or not messages._name_ok(name) for name in (critic, to)):
        return _fail("bad_name")
    if type(seq) is not int or not 1 <= seq <= crossexam.MAX_SEQ - max(0, len(proposals) - 1):
        return _fail("bad_seq")
    state = crossexam.state(records)
    if not state["ok"]:
        return state
    if state["closed"]:
        return _fail("closed")
    if not state["round"]:
        return _fail("round_not_started")
    if len(records) + len(proposals) > crossexam.MAX_RECORDS:
        return _fail("too_many_records")

    accepted, refused, entries = [], [], []
    for index, proposal in enumerate(proposals):
        if not _shape(proposal):
            refused.append({"index": index, "error": "bad_proposal"})
            continue
        result = crossexam.ask(
            records + entries, claims, evidence, case=case, seq=seq + len(entries),
            critic=critic, role=role, to=to, **proposal,
        )
        if not result["ok"]:
            refused.append({"index": index, "error": result["error"]})
            continue
        accepted.append({"index": index, "question": result["question"]})
        entries.extend(result["entries"])
    return {"ok": True, "accepted": accepted, "refused": refused, "entries": entries}
