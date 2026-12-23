"""The proof log of the AI court (#1882, table court_log in db/schema.sql, rules in docs/ai-court.md).

A case's log is a chain of records: each record holds the SHA-256 of the one before it, so a record that is changed, removed from the middle or
put in the wrong place breaks the chain and verify() says where. append, read, verify, log_gate_result and report return a plain dict with
"ok" and never raise (a database problem is {"ok": False, "error": "database"}). One known limit: a payload nested thousands of levels deep,
which append cannot write but someone writing to the table directly could, may still make read and report raise on some Python versions.
replay returns a dict of counts and never raises. canonical
and record_digest return text, and canonical raises ValueError or TypeError for a value that JSON cannot hold. Every query names the tenant,
as in the ledger.

What the chain does and does not show: it shows that the records were not changed after they were written, unless someone who controls the
database recomputes every digest after the change. The last records can only be shown to be missing against a head digest (and a length) that
was written down somewhere else, for example in the report or in an export: pass them to verify(). The log is not proof that a record is true.

Records are only added by this code: nothing here updates or deletes a record (erasing a tenant removes them through the foreign key).
A payload is a small JSON object kept as the exact text that was hashed. It must hold ids, hashes and short results, never secrets or whole
documents (at most 20000 characters).
"""
import hashlib
import json
import unicodedata
from datetime import datetime, timezone

from core.court import hypotheses, ledger

VERSION = 1
GENESIS = "0" * 64
KINDS = ("case", "evidence", "message", "check", "refusal", "budget", "spawn", "vote", "verdict", "human", "note")
MAX_PAYLOAD = 20_000
MAX_AGENT = 100
MAX_READ = 1000
MAX_DEPTH = 8
MAX_NAMED = 50                      # how many items a note or a claim line of the report names before it gives only the total
GRADE_KEYS = ("event", "evidence", "sha256", "source", "information", "previous", "by_kind", "by")      # of the record grades.set_grade writes
HEX = "0123456789abcdef"
WITHHELD = "[withheld: this text uses wording the report does not print]"
UNSEEN = "(no visible character)"
# removed from every text the report prints, besides the categories Cc (controls) and Cs (surrogates): the bidi marks, embeddings, overrides
# and isolates, the zero-width space, the byte order mark and the soft hyphen. The zero-width joiner and non-joiner stay (emoji, some scripts).
REMOVED = frozenset("\u200b\u200e\u200f\u061c\ufeff\u00ad" + "".join(map(chr, range(0x202A, 0x202F))) + "".join(map(chr, range(0x2066, 0x206A))))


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


def _prepare(kind, agent, payload, tokens):
    """Every check of one record, before any database call: ((kind, agent, payload text, tokens), None) or (None, the refusal)."""
    if kind not in KINDS:
        return None, _fail("bad_kind")
    who, err = ledger._text(agent, MAX_AGENT, "agent")
    if err:
        return None, err
    if isinstance(tokens, bool) or not isinstance(tokens, int) or not 0 <= tokens <= ledger.MAX_BUDGET:
        return None, _fail("bad_tokens")
    if payload is None:
        payload = {}
    if not isinstance(payload, dict) or not _shallow(payload):
        return None, _fail("bad_payload")
    try:
        text = canonical(payload)
    except (TypeError, ValueError):
        return None, _fail("bad_payload")
    if len(text) > MAX_PAYLOAD:
        return None, _fail("payload_too_big")
    return (kind, who, text, tokens), None


def _write(cur, cid, items):
    """Add prepared records to the case's log in one transaction: the case row is locked once (two writers wait in a line, so seq has no
    gaps), the last record is read once, and each record points to the one written before it."""
    if not ledger._case_row(cur, cid, lock=True):
        return _fail("not_found")
    cur.execute("SELECT seq, digest FROM court_log WHERE case_id = %s AND tenant_id = ragleap_tenant() ORDER BY seq DESC LIMIT 1", (cid,))
    last = cur.fetchone()
    seq, prev = (last[0], last[1]) if last else (0, GENESIS)
    written = []
    for kind, who, text, tokens in items:
        seq += 1
        now = datetime.now(timezone.utc)
        digest = record_digest(prev, cid, seq, kind, who, text, tokens, _stamp(now))
        cur.execute("INSERT INTO court_log (case_id, seq, prev_digest, digest, kind, agent, payload, tokens, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (cid, seq, prev, digest, kind, who, text, tokens, now))
        written.append({"seq": seq, "digest": digest})
        prev = digest
    return {"ok": True, "records": written}


def append(case_id, kind, agent="", payload=None, tokens=0, cur=None) -> dict:
    """Add one record to the case's log (any case, also a decided or closed one: later sign-offs belong in the log).
    With `cur`, the open cursor of a transaction of the caller, the record is written on that cursor: append then opens no connection and
    does not commit. After an answer that is not ok the owner of the transaction must roll back (after a database error PostgreSQL takes no
    more statements in it)."""
    cid = ledger._uuid(case_id)
    if not cid:
        return _fail("bad_id")
    item, err = _prepare(kind, agent, payload, tokens)
    if err:
        return err
    if cur is None:
        done = ledger._run(lambda own: _write(own, cid, [item]))
    else:
        try:
            done = _write(cur, cid, [item])
        except Exception:
            done = _fail("database")
    if not done["ok"]:
        return done
    return {"ok": True, "seq": done["records"][0]["seq"], "digest": done["records"][0]["digest"]}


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


def _chain(cid, rows) -> dict:
    """The chain check over rows already read (pure code): {"ok": True, "length", "head"} or the chain_broken refusal."""
    prev = GENESIS
    for n, row in enumerate(rows, start=1):
        seq, row_prev, digest, kind, agent, text, tokens, created = row
        if seq != n:                                           # (rows come in ascending order of a unique number, so a wrong seq is always a larger one)
            return _fail("chain_broken", seq=n, problem="gap")
        if row_prev != prev:
            return _fail("chain_broken", seq=n, problem="prev")
        if digest != record_digest(prev, cid, seq, kind, agent, text, tokens, _stamp(created)):
            return _fail("chain_broken", seq=n, problem="digest")
        prev = digest
    return {"ok": True, "length": len(rows), "head": prev}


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
    chain = _chain(cid, got["rows"])
    if not chain["ok"]:
        return chain
    if expected_length is not None and expected_length != chain["length"]:
        return _fail("length_mismatch", length=chain["length"], expected=expected_length)
    if expected_head is not None and expected_head != chain["head"]:
        return _fail("head_mismatch", head=chain["head"])
    return chain


# ---------------------------------------------------------------- what the court's gates say, for the log

def log_gate_result(case_id, agent, subject, result) -> dict:
    """Write down what proof.admit_claim or proof.admit_verdict answered: one "check" record for each check that ran, or one "refusal" record
    with the violation codes. `subject` names what was checked (for example "C3" or "verdict"). The records of one result are written in one
    transaction, after every one of them was checked, so they are all written or none is. A result whose "checks" or "violations" is there
    but is not a list is refused with bad_result."""
    cid = ledger._uuid(case_id)
    if not cid:
        return _fail("bad_id")
    if not isinstance(result, dict):
        return _fail("bad_result")
    subject = subject if isinstance(subject, str) and len(subject) <= 100 else ""
    found = result.get("checks") if result.get("ok") else result.get("violations")
    if found is not None and not isinstance(found, (list, tuple)):
        return _fail("bad_result")
    if result.get("ok"):
        todo = [("check", {"checker": str(c.get("kind", ""))[:60], "subject": subject, "ok": True, "detail": {k: v for k, v in c.items() if k != "kind"}})
                for c in (found or []) if isinstance(c, dict)]
        if not todo:
            todo = [("check", {"checker": "none", "subject": subject, "ok": True, "detail": {}})]
    else:
        codes = [str(v.get("code", ""))[:60] for v in (found or []) if isinstance(v, dict)] or [str(result.get("error", "unknown"))[:60]]
        todo = [("refusal", {"gate": "proof", "subject": subject, "codes": codes[:50]})]
    items = []
    for kind, payload in todo:
        item, err = _prepare(kind, agent, payload, 0)
        if err:
            return err
        items.append(item)
    done = ledger._run(lambda cur: _write(cur, cid, items))
    if not done["ok"]:
        return done
    return {"ok": True, "seqs": [r["seq"] for r in done["records"]]}


# ---------------------------------------------------------------- replay and the report

def _codes(value) -> list:
    """Refusal codes as a list of text: a list as it is (at most 50, each at most 60 characters), one text as a list of one, anything else as none."""
    if isinstance(value, str):
        value = [value]
    return [str(x)[:60] for x in value[:50]] if isinstance(value, list) else []


def replay(records) -> dict:
    """What happened, from a list of records returned by read() (pure code: no database). Counts, tokens, refusals, checks, votes and the verdict.
    It never raises: a record that is not a dict is skipped, a kind that is not text is counted as "unknown", refusal codes come back as a list
    of text and a verdict basis that is not a list as an empty list."""
    by_kind, tokens, refusals, checks, votes, verdict, agents, missing = {}, 0, [], [], [], None, set(), []
    for r in records if isinstance(records, list) else []:
        if not isinstance(r, dict):
            continue
        kind, payload = r.get("kind"), r.get("payload")
        kind = kind if isinstance(kind, str) else "unknown"
        p = payload if isinstance(payload, dict) else {}
        by_kind[kind] = by_kind.get(kind, 0) + 1
        tokens += r.get("tokens") if isinstance(r.get("tokens"), int) else 0
        if isinstance(r.get("agent"), str) and r["agent"]:
            agents.add(r["agent"])
        if kind == "refusal":
            refusals.append({"seq": r.get("seq"), "gate": p.get("gate", ""), "subject": p.get("subject", ""), "codes": _codes(p.get("codes"))})
        elif kind == "check":
            checks.append({"seq": r.get("seq"), "checker": p.get("checker", ""), "subject": p.get("subject", ""), "ok": p.get("ok") is True})
        elif kind == "vote":
            votes.append({"seq": r.get("seq"), "judge": p.get("judge", r.get("agent", "")), "verdict": p.get("verdict", ""), "reason": p.get("reason", "")})
        elif kind == "verdict":
            basis = p.get("basis")
            verdict = {"seq": r.get("seq"), "verdict": p.get("verdict", ""), "basis": basis if isinstance(basis, list) else []}
        if isinstance(p.get("missing"), list):
            missing.extend(str(m)[:300] for m in p["missing"][:50])
    return {"records": sum(by_kind.values()), "by_kind": by_kind, "tokens": tokens, "agents": sorted(agents),
            "refusals": refusals, "checks": checks, "votes": votes, "verdict": verdict, "missing": missing}


def _clean(text) -> str:
    """The text on one line: white space becomes one space, and control characters, surrogates, bidi controls, the zero-width space, the
    byte order mark and the soft hyphen are removed."""
    return " ".join("".join(c for c in str(text) if c.isspace() or not (c in REMOVED or unicodedata.category(c) in ("Cc", "Cs"))).split())


def _line(text, width=300):
    """One line of at most `width` characters, cleaned by _clean (before the cut, so removed characters do not count)."""
    return _clean(text)[:width]


def _guilt(text) -> bool:
    """True when the text contains "guilt" in any case or width. Accents and other combining marks (Mn, Me) and every format character (Cf) are
    ignored here, also the joiners that _clean keeps; the printed text keeps them. A keyword check for one English word family: look-alike
    letters from other alphabets are not caught."""
    seen = "".join(c for c in unicodedata.normalize("NFKD", _clean(text)) if unicodedata.category(c) not in ("Mn", "Me", "Cf"))
    return "guilt" in seen.casefold()


def _strings(value) -> list:
    """Every text inside a JSON value (keys and values), found without recursion."""
    found, stack = [], [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            found.append(item)
        elif isinstance(item, dict):
            stack.extend(list(item.keys()) + list(item.values()))
        elif isinstance(item, (list, tuple)):
            stack.extend(item)
    return found


def _json(value) -> str:
    """A JSON value of the case file table as one text (non-ASCII kept as it is, so the wording check and _line see the characters)."""
    return json.dumps(value, sort_keys=True, default=str, ensure_ascii=False)


def _entries(value) -> list:
    """A JSON value of the case file table as a list of entries: a list as it is, None as no entry, anything else as one entry."""
    return [] if value is None else value if isinstance(value, list) else [value]


def _word(value):
    """A verdict word when it is one of the four results, else None."""
    return value if isinstance(value, str) and value in ledger.VERDICTS else None


NOT_ONE_OF_THE_FOUR = "a value that is not one of the four results"


def _result(state, table, chain_ok) -> dict:
    """The result the report shows: the last verdict record of the log when it holds one of the four results, else the case file table's
    result with a note that the chain does not cover it. The table's result is compared with the log's. With a broken chain the
    log's result is still the one shown, but nothing says that the log vouches for it. "notes" come before the result line, "says" after it."""
    rec, count = state["verdict"], state["by_kind"].get("verdict", 0)
    log_word = _word(rec["verdict"]) if rec else None
    table_word = _word(table.get("verdict")) if table else None
    out = {"result": None, "source": None, "mismatch": False, "warning": None, "notes": [], "says": []}
    if count > 1:
        out["notes"].append("The log holds %d verdict records; the last one %s." % (count, "is shown" if log_word else "does not hold one of the four results"))
    if rec and not log_word:
        out["mismatch"] = True
        out["notes"].append("Log record %s is a verdict record that does not hold one of the four results." % _line(rec["seq"], 20))
    if log_word:
        out.update(result=log_word, source="log")
        out["says"].append(("Source: log record %s, covered by the chain." if chain_ok else
                            "Source: log record %s. The chain is broken, so the log does not vouch for this record.") % _line(rec["seq"], 20))
        if table is None:
            out["says"].append("The case file table holds no result.")
        elif table_word == log_word:
            out["says"].append("The case file table says the same.")
        else:
            out["mismatch"] = True
            out["warning"] = ("WARNING: THE CASE FILE TABLE AND THE LOG DISAGREE ABOUT THE RESULT. Table: %s. Log record %s: %s. %s"
                              % (table_word or NOT_ONE_OF_THE_FOUR, _line(rec["seq"], 20), log_word,
                                 "The log's result is shown below." if chain_ok else "The chain is broken, so neither is confirmed by the log."))
    elif table_word:
        out.update(result=table_word, source="case_file")
        out["says"].append("Source: the case file table only. No %sverdict record is in the log, so the chain does not cover this result." % ("usable " if rec else ""))
    elif table is not None:
        out["notes"].append("The case file table holds %s." % NOT_ONE_OF_THE_FOUR)
    return out


def _grade_records(records) -> dict:
    """{record number: payload} of the grades in the log, in order. A record counts only when it has exactly the form grades.set_grade writes."""
    from core.court import grades                # here and not at the top: grades imports this module
    out = {}
    for r in records:
        p = r["payload"]
        if r["kind"] != "human" or r["tokens"] != 0 or not isinstance(p, dict) or set(p) != set(GRADE_KEYS):
            continue
        old, new = p["previous"], hypotheses._grade(p)
        if p["event"] != "grade" or not ledger._ref_ok(p["evidence"], "E") or not _hex64(p["sha256"]) or not new:
            continue
        if old is not None and (not hypotheses._grade(old) or len(old) != 2 or old == new):
            continue
        if p["by_kind"] == grades.KIND and isinstance(p["by"], str) and grades._person(p["by"]) == p["by"] == r["agent"]:
            out[r["seq"]] = p
    return out


def _grade_seq(grade):
    """The number of the log record a grade of the table names, or None when it holds no usable number."""
    seq = grade.get("log_seq") if isinstance(grade, dict) else None
    return seq if type(seq) is int and seq >= 1 else None


def _backed(ref, grade, logged) -> bool:
    """True when the log record a grade names is the record of that grade: the same item, the same two values and the same giver."""
    p = logged.get(_grade_seq(grade))
    return p is not None and p["evidence"] == ref and all(p[k] == grade.get(k) for k in ("source", "information", "by_kind", "by"))


def _first(items) -> str:
    """At most MAX_NAMED of the items as one text, with the total when some are left out."""
    return ", ".join(items[:MAX_NAMED]) + (" (%d items)" % len(items) if len(items) > MAX_NAMED else "")


def _item_line(ref, grade, last, logged, say) -> str:
    """The GRADES line of one item. `last` is the number of the last grade record of the log for the item, None when there is none. When it is
    not the record the table names, the line states the difference and not its cause (a grade given between the two reads looks the same)."""
    if grade is None:
        return "--  not graded" + (" in the table, BUT LOG RECORD %d HOLDS A GRADE" % last if last else "")
    if not hypotheses._grade(grade):
        return "--  the grade in the table cannot be read" + (", BUT LOG RECORD %d HOLDS A GRADE" % last if last else "")
    line, seq = "%s%d  by %s" % (grade["source"], grade["information"], say(grade.get("by"), ledger.MAX_NAME)), _grade_seq(grade)
    if seq is None:
        return line + ", WITHOUT A USABLE LOG RECORD NUMBER" + (": LOG RECORD %d HOLDS A GRADE" % last if last else "")
    line += ", log record %d" % seq
    if logged is None:
        return line
    if last and last > seq:
        return line + ": LOG RECORD %d HOLDS A LATER GRADE" % last
    return line + (", matches its log record" if _backed(ref, grade, logged) else ": DOES NOT MATCH LOG RECORD %d" % seq)


def _grade_lines(f, grades, logged, say) -> list:
    """The GRADES section: a line for each item of the case file and a line for each claim. `grades` is None when they could not be read. A grade
    is table data; it is compared with `logged`, the grades of the log, which is None when the chain is broken."""
    if grades is None:
        return ["GRADES: could not be read. No grade is shown; this does not mean that no item is graded."]
    refs = [e["ref"] for e in f["evidence"]]
    last = {p["evidence"]: seq for seq, p in (logged or {}).items()}
    out = ["GRADES (%d of %d items graded; from the grades table, not covered by the log chain; a grade is an input given under a name%s)"
           % (sum(1 for ref in refs if hypotheses._grade(grades.get(ref))), len(refs),
              "" if logged is not None else "; the chain is broken, so no grade is compared with its log record")]
    others = ["%s (record %d)" % (ref, last[ref]) for ref in sorted(set(last) - set(refs), key=lambda r: (len(r), r))]
    elsewhere = ["  The log holds grades of items the case file does not hold: %s." % _first(others)] if others else []
    if not any(ref in grades or ref in last for ref in refs):
        return out + ["  no item is graded, so no claim has a grade"] + elsewhere
    lines = [_item_line(ref, grades.get(ref), last.get(ref), logged, say) for ref in refs]
    out += ["  %s  %s" % (say(ref, 20), line) for ref, line in zip(refs, lines)]
    if logged is not None and not all(line == "--  not graded" or line.endswith(", matches its log record") for line in lines):
        out.append("  The claim lines and the matrix below use the grades of the table, also for the items marked above.")
    out += elsewhere
    for c in f["claims"]:
        r = hypotheses.claim_grade(c["evidence"], grades)
        if not r["ok"]:
            line = "the grade cannot be worked out"
        elif not r["cited"]:
            line = "no grade; cites no evidence"
        elif r["ungraded"]:
            line = "no grade; not graded: " + _first(r["ungraded"])
        else:
            line = "weakest source %s (%s), weakest information %d (%s)" % (r["source"], _first(r["source_items"]),
                                                                           r["information"], _first(r["information_items"]))
        out.append("  %s: %s" % (say(c["ref"], 20), line))
    return out


def _matrix_lines(f, grades, logged, found, verdict, say) -> list:
    """The COMPETING HYPOTHESES section, from the answer of hypotheses.recorded_matrix: the last matrix record of the log, as hypotheses.render
    lays it out, after the notes on what the marks could not know. A last record that cannot be read is named and nothing is shown for it.
    `logged` is None when the chain is broken: the notes about order then rest on the record numbers only, and say so."""
    title = "COMPETING HYPOTHESES"
    if not found["count"]:
        return [title, "  no matrix record is in the log"]
    seq = found["seq"]
    numbers = ", ".join(str(n) for n in found["seqs"])
    several = "  The log holds %d matrix records (records %s); the last one %%s." % (found["count"], numbers)
    if found["problem"]:
        out = [title, "  Log record %s is a matrix record that cannot be read (%s). No matrix is shown; an earlier matrix record is not used."
               % (seq, found["problem"])]
        return out + ([several % "cannot be read, so no matrix is shown"] if found["count"] > 1 else [])
    chain = "covered by the chain" if logged is not None else "the chain is broken, so the log does not vouch for this record"
    out = ["%s (log record %d, marks given under the name %s; %s)" % (title, seq, say(found["by"], hypotheses.MAX_NAME), chain),
           "  The marks are inputs. The code cannot check the name or that a mark is right. Grades are from the grades table, as of this report.",
           "  The hypotheses exist only in this record."]
    if found["count"] > 1:
        out.append(several % "is shown")
    held, refs = [e["ref"] for e in f["evidence"]], found["evidence"]
    by_number = ", by the record numbers, which the log does not vouch for"
    later = []
    for ref in refs:
        n = _grade_seq((grades or {}).get(ref))
        if n and n > seq and (logged is None or _backed(ref, grades[ref], logged)):
            later.append("%s (record %d)" % (ref, n))
    if later:
        out.append("  Graded or regraded after this matrix was recorded%s: %s.%s"
                   % ((by_number, _first(later), "") if logged is None else ("", _first(later), " The marks were made before these grades.")))
    absent = [r for r in held if r not in refs]
    if absent:
        out.append("  Not in the matrix: %s (%d item%s of the case file)."
                   % (", ".join(say(r, 20) for r in absent[:MAX_NAMED]), len(absent), "" if len(absent) == 1 else "s"))
    unknown = [r for r in refs if r not in held]
    if unknown:
        out.append("  NOT IN THE CASE FILE: %s. The matrix names items this case does not hold; their marks still count below." % _first(unknown))
    if verdict and _word(verdict["verdict"]) and verdict["seq"] < seq:
        out.append("  This matrix was recorded after the verdict record (record %d)%s."
                   % (verdict["seq"], by_number if logged is None else ". The verdict did not rest on it"))
    compared = hypotheses.compare(found["hypotheses"], refs, found["cells"], grades)
    if grades is None or not compared["ok"]:         # a row of the table is no grade: the marks are shown all the same
        out.append("  Grades could not be read; -- below does not mean not graded.")
        compared = hypotheses.compare(found["hypotheses"], refs, found["cells"])
    return out + [("  " + line).rstrip() for line in hypotheses._layout(compared, lambda text: say(text, hypotheses.MAX_TEXT))]


def report(case_id) -> dict:
    """A plain-language report a person can read: the question, the evidence, the claims, what was checked and by which checker, what was
    refused, the votes and any dissent, the result, what is missing, and the state of the log. The result is one of the four results, worded
    about the evidence.

    The log is read once (one statement, so one snapshot): the length, the head, the result and the votes all describe the records that were
    read. The case file is read just before the log; its evidence, claims, summary and votes are table data that the chain does not cover,
    and the report says so. A table result that differs from the log's is flagged in capitals and the log's is shown. Besides "text",
    "length" and "head" the answer holds "chain_ok", "result", "result_source" ("log", "case_file" or None) and "mismatch".

    The grades of the evidence and of each claim come from the grades table, read before the log. The chain does not cover them; with an
    unbroken chain each grade is compared with the log record it names and with the last grade record of the log for that item. A line says
    when the log holds a later grade than the table, or a grade the table does not have: the table was changed, or the grade was given
    between the two reads (then a second report no longer says so). The claim lines use the grades of the table all the same. Another line
    names the items that have a grade in the log and are not in the case file. When the grades cannot be read the report says so and "grades_read" is
    False.

    The matrix of competing hypotheses comes from the log: the last matrix record (core/court/hypotheses.py). When that one cannot be read no
    matrix is shown, and an earlier one is not used. Notes say what the marks could not know: a grade given later, an item left out, a verdict
    before the matrix. With a broken chain the notes about order rest on the record numbers only, and say so. "matrix_seq" is the number of
    the record shown (else None) and "matrix_records" how many there are.

    When the chain is broken, "chain_ok" is False and "length" and "head" are None. The log then vouches for none of its records, and "result"
    must not be relied on.

    Wording: a stored text that contains "guilt" (after NFKD and case folding, with control characters, format characters and combining marks
    ignored) is not printed; the report shows "[withheld: this text uses wording the report does not print]" instead and counts it in "withheld". The case
    title and question are exempt (they ask, they do not state). This is a keyword check for one English word family: it does
    not know who is named, other words, other languages and look-alike letters from other alphabets pass, and it does not make a report fit to publish (#1841, human sign-off).
    Control characters and the format characters in REMOVED are removed from every stored text, also the title and the question."""
    cid = ledger._uuid(case_id)
    if not cid:
        return _fail("bad_id")
    from core.court import grades                # here and not at the top: grades imports this module
    f = ledger.case_file(cid)
    if not f["ok"]:
        return f
    given = grades.current(cid)                  # before the log, so the log record of every grade is among the records read
    held = {e["ref"] for e in f["evidence"]}     # an item added after the case file was read is not in this report, and neither is its grade
    graded = {ref: g for ref, g in given["grades"].items() if ref in held} if given["ok"] else None
    got = _rows(cid, 0, 0)
    if not got["ok"]:
        return got
    chain = _chain(cid, got["rows"])
    records = [_record(r) for r in got["rows"]]
    state = replay(records)
    case, v = f["case"], f["verdict"] if isinstance(f["verdict"], dict) else None
    res = _result(state, v, chain["ok"])
    withheld = 0

    def say(text, width=300, raw=None):
        """A stored text as printed: cleaned by _line, or the withheld line when it, or a text inside the JSON value it was made from, uses the word."""
        nonlocal withheld
        if any(_guilt(t) for t in [text] + _strings(text if raw is None else raw)):
            withheld += 1
            return WITHHELD
        return _line(text, width)

    def shown(text, width):
        """say() for the two sections below: a text of which nothing can be seen (only spaces and format characters) is said to be one."""
        line = say(text, width)
        return UNSEEN if all(c.isspace() or unicodedata.category(c) == "Cf" for c in line) else line

    out = ["AI COURT REPORT: " + _line(case["title"], 200), "",
           "Question: " + _line(case["question"], 1000), "Case status: " + say(case["status"], 60), ""]
    if chain["ok"]:
        out += ["LOG: %d records, head %s. The chain is consistent with itself." % (chain["length"], chain["head"]),
                "  This shows that no record in the middle was changed, removed or moved. It does not show that the last records are all there, "
                "or that the whole chain was not rewritten: for that, compare this head and length with a copy kept outside the database."]
    else:
        out += ["LOG: THE CHAIN IS BROKEN at record %s (%s). Do not rely on this report." % (chain.get("seq"), chain.get("problem"))]
    out += [res["warning"]] if res["warning"] else []
    log_end = len(out)
    out += ["", "EVIDENCE (%d items, from the case file, not covered by the log chain; the text is in the case file, the report shows its fingerprint)" % len(f["evidence"])]
    out += ["  %s  %s, %s, source: %s, sha256 %s" % (say(e["ref"], 20), say(e["kind"], 60), say(e["reliability"], 60), say(e["source"] or "not stated", 120),
                                                     say(e["sha256"], 64)) for e in f["evidence"]]
    out += ["", "CLAIMS (%d, from the case file, not covered by the log chain)" % len(f["claims"])]
    for c in f["claims"]:
        out.append("  %s [%s] by %s: %s  (evidence: %s)" % (say(c["ref"], 20), say(c["status"], 60), say(c["agent"] or "unknown", 100), say(c["text"]),
                                                          say(", ".join(str(x) for x in c["evidence"]) or "none", 300)))
    logged = _grade_records(records) if chain["ok"] else None
    out += [""] + _grade_lines(f, graded, logged, shown)
    matrix = hypotheses.recorded_matrix(records)
    out += [""] + _matrix_lines(f, graded, logged, matrix, state["verdict"], shown)
    out += ["", "WHAT WAS CHECKED (%d checks)" % len(state["checks"])]
    out += ["  record %s: %s on %s: %s" % (say(c["seq"], 20), say(c["checker"], 60), say(c["subject"] or "-", 100), "passed" if c["ok"] else "did not pass")
            for c in state["checks"]] or ["  none recorded"]
    out += ["", "WHAT WAS REFUSED (%d)" % len(state["refusals"])]
    out += ["  record %s: %s refused %s: %s" % (say(r["seq"], 20), say(r["gate"] or "gate", 60), say(r["subject"] or "-", 100), say(", ".join(r["codes"]) or "no codes recorded", 500))
            for r in state["refusals"]] or ["  nothing was refused"]
    out += ["", "VOTES AND DISSENT", "  From the log (%s):" % ("covered by the chain" if chain["ok"] else "the chain is broken")]
    for x in state["votes"]:
        word = _word(x["verdict"])
        differs = " (differs from the result)" if res["source"] == "log" and word != res["result"] else ""
        out.append("    record %s: %s voted %s%s: %s" % (say(x["seq"], 20), say(x["judge"] or "unknown", 100), word or NOT_ONE_OF_THE_FOUR, differs,
                                                       say(x["reason"] or "no reason given")))
    out += [] if state["votes"] else ["    no vote records in the log"]
    out += ["  From the case file table (not covered by the chain):"]
    out += ["    vote: " + say(_json(x), raw=x) for x in (_entries(v["votes"]) if v else [])] or ["    no votes recorded in the case file"]
    out += ["    dissent: " + say(_json(x), raw=x) for x in (_entries(v["dissent"]) if v else [])]
    out += ["", "RESULT"]
    out += ["  " + res["warning"]] if res["warning"] else []
    out += ["  " + line for line in res["notes"]]
    if res["result"]:
        out += ["  On the evidence in this case file the result is: " + res["result"] + "."] + ["  " + line for line in res["says"]]
        if v:
            out += ["  Summary (from the case file, not covered by the log chain): " + say(v["summary"], 1000) if v.get("summary") else "  No summary was written."]
        out += ["  This describes the evidence. It is not a finding about the guilt of any person."]
    else:
        out += ["  No result has been recorded. The case is not decided."]
    out += ["", "WHAT IS MISSING"]
    out += ["  " + say(m) for m in state["missing"]] or ["  nothing was recorded as missing" + ("; with a result of 'cannot decide' that usually means the list was not written down"
                                                                                                if res["result"] == "cannot decide" else "")]
    out += ["", "TOKENS USED (as logged): %d" % state["tokens"],
            "This report is a record of how the case was handled. It is a research aid and not a finding of fact."]
    if withheld:
        out.insert(log_end, "  1 text was withheld because of its wording." if withheld == 1 else "  %d texts were withheld because of their wording." % withheld)
    return {"ok": True, "text": "\n".join(out) + "\n", "length": chain.get("length"), "head": chain.get("head"),
            "chain_ok": chain["ok"], "result": res["result"], "result_source": res["source"], "mismatch": res["mismatch"], "withheld": withheld,
            "matrix_seq": None if matrix["problem"] else matrix["seq"], "matrix_records": matrix["count"], "grades_read": graded is not None}
