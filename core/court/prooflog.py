"""The proof log of the AI court (#1882, table court_log in db/schema.sql, rules in docs/ai-court.md).

A case's log is a chain of records: each record holds the SHA-256 of the one before it, so a record that is changed, removed from the middle or
put in the wrong place breaks the chain and verify() says where. Every function returns a plain dict with "ok" and never raises (a database
problem is {"ok": False, "error": "database"}). Every query names the tenant, as in the ledger.

What the chain does and does not show: it shows that the records were not changed after they were written, unless someone who controls the
database recomputes every digest after the change. The last records can only be shown to be missing against a head digest (and a length) that
was written down somewhere else, for example in the report or in an export: pass them to verify(). The log is not proof that a record is true.

Records are only added by this code: nothing here updates or deletes a record (erasing a tenant removes them through the foreign key).
A payload is a small JSON object kept as the exact text that was hashed. It must hold ids, hashes and short results, never secrets or whole
documents (at most 20000 characters).
"""
import hashlib
import json
from datetime import datetime, timezone

from core.court import ledger

VERSION = 1
GENESIS = "0" * 64
KINDS = ("case", "evidence", "message", "check", "refusal", "budget", "spawn", "vote", "verdict", "human", "note")
MAX_PAYLOAD = 20_000
MAX_AGENT = 100
MAX_READ = 1000
MAX_DEPTH = 8
HEX = "0123456789abcdef"


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def canonical(value) -> str:
    """The one way a value is written down before it is hashed: sorted keys, no spaces, ASCII escapes, no NaN."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def record_digest(prev, case, seq, kind, agent, payload_text, tokens, at) -> str:
    """The digest of one record: the previous digest and every field of the record, including the exact payload text and the time."""
    body = {"v": VERSION, "prev": prev, "case": case, "seq": seq, "kind": kind, "agent": agent, "payload": payload_text, "tokens": tokens, "at": at}
    return hashlib.sha256(canonical(body).encode("ascii")).hexdigest()


def _shallow(value) -> bool:
    """True when lists and dicts inside the payload are nested at most MAX_DEPTH deep (checked without recursion)."""
    stack = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, (dict, list, tuple)):
            if depth > MAX_DEPTH:
                return False
            stack.extend((x, depth + 1) for x in (item.values() if isinstance(item, dict) else item))
    return True


def _hex64(value) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in HEX for c in value)


def _stamp(moment) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def append(case_id, kind, agent="", payload=None, tokens=0) -> dict:
    """Add one record to the case's log (any case, also a decided or closed one: the verdict and later sign-offs belong in the log)."""
    cid = ledger._uuid(case_id)
    if not cid:
        return _fail("bad_id")
    if kind not in KINDS:
        return _fail("bad_kind")
    who, err = ledger._text(agent, MAX_AGENT, "agent")
    if err:
        return err
    if isinstance(tokens, bool) or not isinstance(tokens, int) or not 0 <= tokens <= ledger.MAX_BUDGET:
        return _fail("bad_tokens")
    if payload is None:
        payload = {}
    if not isinstance(payload, dict) or not _shallow(payload):
        return _fail("bad_payload")
    try:
        text = canonical(payload)
    except (TypeError, ValueError):
        return _fail("bad_payload")
    if len(text) > MAX_PAYLOAD:
        return _fail("payload_too_big")

    def work(cur):
        if not ledger._case_row(cur, cid, lock=True):          # the lock on the case row puts two writers in a line, so seq has no gaps
            return _fail("not_found")
        cur.execute("SELECT seq, digest FROM court_log WHERE case_id = %s AND tenant_id = ragleap_tenant() ORDER BY seq DESC LIMIT 1", (cid,))
        last = cur.fetchone()
        seq, prev = (last[0] + 1, last[1]) if last else (1, GENESIS)
        now = datetime.now(timezone.utc)
        digest = record_digest(prev, cid, seq, kind, who, text, tokens, _stamp(now))
        cur.execute("INSERT INTO court_log (case_id, seq, prev_digest, digest, kind, agent, payload, tokens, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (cid, seq, prev, digest, kind, who, text, tokens, now))
        return {"ok": True, "seq": seq, "digest": digest}
    return ledger._run(work)


def _rows(cid, after, limit):
    def work(cur):
        cur.execute("SELECT seq, prev_digest, digest, kind, agent, payload, tokens, created_at FROM court_log "
                    "WHERE case_id = %s AND tenant_id = ragleap_tenant() AND seq > %s ORDER BY seq" + (" LIMIT %s" if limit else ""),
                    (cid, after, limit) if limit else (cid, after))
        return {"ok": True, "rows": cur.fetchall()}
    return ledger._run(work)


def _record(row) -> dict:
    try:
        payload = json.loads(row[5])
    except ValueError:
        payload = {"unreadable": True}
    return {"seq": row[0], "prev": row[1], "digest": row[2], "kind": row[3], "agent": row[4], "payload": payload, "tokens": row[6], "at": _stamp(row[7])}


def read(case_id, after=0, limit=200) -> dict:
    """The records of a case in order, from the record after `after`; at most `limit` (1 to 1000)."""
    cid = ledger._uuid(case_id)
    if not cid:
        return _fail("bad_id")
    if isinstance(after, bool) or not isinstance(after, int) or after < 0 or isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        return _fail("bad_range")
    got = _rows(cid, after, min(limit, MAX_READ))
    if not got["ok"]:
        return got
    return {"ok": True, "records": [_record(r) for r in got["rows"]]}


def verify(case_id, expected_head=None, expected_length=None) -> dict:
    """Recompute the whole chain. {"ok": True, "length", "head"} or {"ok": False, "error": "chain_broken", "seq", "problem"} where problem is
    "gap" (a record is missing or out of place), "prev" (it does not point to the one before) or "digest" (its content was changed).
    With expected_head and expected_length (written down elsewhere) a removed last record or a rewritten chain is found too."""
    cid = ledger._uuid(case_id)
    if not cid:
        return _fail("bad_id")
    if expected_head is not None and not _hex64(expected_head):
        return _fail("bad_head")
    if expected_length is not None and (isinstance(expected_length, bool) or not isinstance(expected_length, int) or expected_length < 0):
        return _fail("bad_length")
    got = _rows(cid, 0, 0)
    if not got["ok"]:
        return got
    prev = GENESIS
    for n, row in enumerate(got["rows"], start=1):
        seq, row_prev, digest, kind, agent, text, tokens, created = row
        if seq != n:                                           # (rows come in ascending order of a unique number, so a wrong seq is always a larger one)
            return _fail("chain_broken", seq=n, problem="gap")
        if row_prev != prev:
            return _fail("chain_broken", seq=n, problem="prev")
        if digest != record_digest(prev, cid, seq, kind, agent, text, tokens, _stamp(created)):
            return _fail("chain_broken", seq=n, problem="digest")
        prev = digest
    length = len(got["rows"])
    if expected_length is not None and expected_length != length:
        return _fail("length_mismatch", length=length, expected=expected_length)
    if expected_head is not None and expected_head != prev:
        return _fail("head_mismatch", head=prev)
    return {"ok": True, "length": length, "head": prev}


# ---------------------------------------------------------------- what the court's gates say, for the log

def log_gate_result(case_id, agent, subject, result) -> dict:
    """Write down what proof.admit_claim or proof.admit_verdict answered: one "check" record for each check that ran, or one "refusal" record
    with the violation codes. `subject` names what was checked (for example "C3" or "verdict")."""
    if not isinstance(result, dict):
        return _fail("bad_result")
    subject = subject if isinstance(subject, str) and len(subject) <= 100 else ""
    seqs = []
    if result.get("ok"):
        todo = [("check", {"checker": str(c.get("kind", ""))[:60], "subject": subject, "ok": True, "detail": {k: v for k, v in c.items() if k != "kind"}})
                for c in (result.get("checks") or []) if isinstance(c, dict)]
        if not todo:
            todo = [("check", {"checker": "none", "subject": subject, "ok": True, "detail": {}})]
    else:
        codes = [str(v.get("code", ""))[:60] for v in (result.get("violations") or []) if isinstance(v, dict)] or [str(result.get("error", "unknown"))[:60]]
        todo = [("refusal", {"gate": "proof", "subject": subject, "codes": codes[:50]})]
    for kind, payload in todo:
        done = append(case_id, kind, agent, payload)
        if not done["ok"]:
            return done
        seqs.append(done["seq"])
    return {"ok": True, "seqs": seqs}


# ---------------------------------------------------------------- replay and the report

def replay(records) -> dict:
    """What happened, from a list of records returned by read() (pure code: no database). Counts, tokens, refusals, checks, votes and the verdict."""
    by_kind, tokens, refusals, checks, votes, verdict, agents, missing = {}, 0, [], [], [], None, set(), []
    for r in records if isinstance(records, list) else []:
        if not isinstance(r, dict):
            continue
        kind = r.get("kind")
        p = r.get("payload") if isinstance(r.get("payload"), dict) else {}
        by_kind[kind] = by_kind.get(kind, 0) + 1
        tokens += r.get("tokens") if isinstance(r.get("tokens"), int) else 0
        if isinstance(r.get("agent"), str) and r["agent"]:
            agents.add(r["agent"])
        if kind == "refusal":
            refusals.append({"seq": r.get("seq"), "gate": p.get("gate", ""), "subject": p.get("subject", ""), "codes": p.get("codes", [])})
        elif kind == "check":
            checks.append({"seq": r.get("seq"), "checker": p.get("checker", ""), "subject": p.get("subject", ""), "ok": p.get("ok") is True})
        elif kind == "vote":
            votes.append({"seq": r.get("seq"), "judge": p.get("judge", r.get("agent", "")), "verdict": p.get("verdict", ""), "reason": p.get("reason", "")})
        elif kind == "verdict":
            verdict = {"seq": r.get("seq"), "verdict": p.get("verdict", ""), "basis": p.get("basis", [])}
        if isinstance(p.get("missing"), list):
            missing.extend(str(m)[:300] for m in p["missing"][:50])
    return {"records": sum(by_kind.values()), "by_kind": by_kind, "tokens": tokens, "agents": sorted(agents),
            "refusals": refusals, "checks": checks, "votes": votes, "verdict": verdict, "missing": missing}


def _line(text, width=300):
    return " ".join(str(text).split())[:width]


def report(case_id) -> dict:
    """A plain-language report a person can read: the question, the evidence, the claims, what was checked and by which checker, what was
    refused, the votes and any dissent, the result, what is missing, and the state of the log. The result is worded about the evidence and
    never says that a named person is guilty."""
    cid = ledger._uuid(case_id)
    if not cid:
        return _fail("bad_id")
    f = ledger.case_file(cid)
    if not f["ok"]:
        return f
    got = _rows(cid, 0, 0)
    if not got["ok"]:
        return got
    chain = verify(cid)
    if not chain["ok"] and chain.get("error") == "database":
        return chain
    state = replay([_record(r) for r in got["rows"]])
    case = f["case"]
    out = ["AI COURT REPORT: " + _line(case["title"], 200), "",
           "Question: " + _line(case["question"], 1000), "Case status: " + case["status"]]
    out += ["", "LOG: " + (("%d records, head %s, chain intact" % (chain["length"], chain["head"])) if chain["ok"]
                           else "THE CHAIN IS BROKEN at record %s (%s). Do not rely on this report." % (chain.get("seq"), chain.get("problem")))]
    out += ["", "EVIDENCE (%d items; the text is in the case file, the report shows its fingerprint)" % len(f["evidence"])]
    out += ["  %s  %s, %s, source: %s, sha256 %s" % (e["ref"], e["kind"], e["reliability"], _line(e["source"] or "not stated", 120), e["sha256"]) for e in f["evidence"]]
    out += ["", "CLAIMS (%d)" % len(f["claims"])]
    for c in f["claims"]:
        out.append("  %s [%s] by %s: %s  (evidence: %s)" % (c["ref"], c["status"], _line(c["agent"] or "unknown", 100), _line(c["text"]), ", ".join(c["evidence"]) or "none"))
    out += ["", "WHAT WAS CHECKED (%d checks)" % len(state["checks"])]
    out += ["  record %s: %s on %s: %s" % (c["seq"], _line(c["checker"], 60), _line(c["subject"] or "-", 100), "passed" if c["ok"] else "did not pass") for c in state["checks"]] or ["  none recorded"]
    out += ["", "WHAT WAS REFUSED (%d)" % len(state["refusals"])]
    out += ["  record %s: %s refused %s: %s" % (r["seq"], _line(r["gate"] or "gate", 60), _line(r["subject"] or "-", 100), _line(", ".join(str(x) for x in r["codes"]), 500)) for r in state["refusals"]] or ["  nothing was refused"]
    v = f["verdict"]
    out += ["", "VOTES AND DISSENT"]
    out += ["  vote: " + _line(json.dumps(x, sort_keys=True, default=str)) for x in (v["votes"] if v else [])] or ["  no votes recorded in the case file"]
    out += ["  dissent: " + _line(json.dumps(x, sort_keys=True, default=str)) for x in (v["dissent"] if v else [])]
    out += ["", "RESULT"]
    if v:                                                       # the table only holds the four verdict words
        out += ["  On the evidence in this case file the result is: " + v["verdict"] + ".", "  " + _line(v["summary"], 1000) if v["summary"] else "  No summary was written.",
                "  This describes the evidence. It is not a finding about the guilt of any person."]
    else:
        out += ["  No result has been recorded. The case is not decided."]
    out += ["", "WHAT IS MISSING"]
    out += ["  " + _line(m) for m in state["missing"]] or ["  nothing was recorded as missing" + ("; with a result of 'cannot decide' that usually means the list was not written down" if v and v["verdict"] == "cannot decide" else "")]
    out += ["", "TOKENS USED (as logged): %d" % state["tokens"],
            "This report is a record of how the case was handled. It is a research aid and not a finding of fact."]
    return {"ok": True, "text": "\n".join(out) + "\n", "length": chain.get("length"), "head": chain.get("head")}
