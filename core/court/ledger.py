"""The case file and the evidence ledger of the AI court (stage C1, tables in db/schema.sql, rules in docs/ai-court.md).

Every function returns a plain dict with "ok" and never raises (a database problem is {"ok": False, "error": "database"}; the
error text is not kept). Every query names the tenant (`tenant_id = ragleap_tenant()`) as well as relying on row-level security.
Rules the ledger enforces itself:
- evidence and claims are only ever added: nothing here updates or deletes them, and a case that has a verdict (or is closed) takes no more;
- an evidence item keeps the SHA-256 of its content, so a later change in the database is found by verify_integrity();
- a claim cites evidence by its short id (E1, E2 ...); a citation of an id that does not exist is refused; a claim with no evidence is
  stored as "unsupported" and an assumption is stored as "assumption", and neither can support a verdict;
- a verdict of "proven" or "likely" needs at least one supported claim and evidence cited that exists; "not proven" and "cannot decide" do not.
"""
import hashlib
import json
import uuid

from core.court import locators
from core.court.tokens import VERDICTS

KINDS = ("document", "web", "audio", "image", "video", "record", "other")
RELIABILITY = ("primary_record", "official_report", "reputable_report", "forum", "unknown")
MAX_TITLE = 200
MAX_TEXT = 5000
MAX_SOURCE = 500
MAX_CONTENT = 1_000_000
MAX_BUDGET = 10_000_000
MAX_NAME = 100
MAX_REFS = 200
MAX_LIST = 500


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _connect():
    from core import document_store
    return document_store._connect()


def _uuid(value):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, AttributeError, TypeError):
        return None


def _text(value, limit, name, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value) > limit:
        return None, _fail("bad_" + name)
    if required and not value.strip():
        return None, _fail("bad_" + name)
    return value, None


def _ref_ok(ref, letter):
    # ASCII digits only, no leading zero: str.isdigit() accepts superscripts and int() raises on them (a figure that must never raise)
    return isinstance(ref, str) and 1 < len(ref) <= 12 and ref[0] == letter and ref[1] != "0" and all(c in "0123456789" for c in ref[1:])


def _run(work):
    """Run work(cursor) in one transaction. Returns its result, or {"ok": False, "error": "database"} on any database problem."""
    try:
        conn = _connect()
    except Exception:
        return _fail("database")
    try:
        with conn.cursor() as cur:
            result = work(cur)
        if isinstance(result, dict) and not result.get("ok"):
            conn.rollback()
        else:
            conn.commit()
        return result
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return _fail("database")
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _case_row(cur, case_id, lock=False):
    cur.execute("SELECT id, title, question, rules_of_proof, status, token_budget, created_by, created_at FROM court_cases "
                "WHERE id = %s AND tenant_id = ragleap_tenant()" + (" FOR UPDATE" if lock else ""), (case_id,))
    r = cur.fetchone()
    if not r:
        return None
    return {"id": str(r[0]), "title": r[1], "question": r[2], "rules_of_proof": r[3], "status": r[4], "token_budget": r[5],
            "created_by": r[6], "created_at": r[7].isoformat()}


# ---------------------------------------------------------------- cases

def create_case(title, question, rules_of_proof="", token_budget=0, created_by=""):
    title, err = _text(title, MAX_TITLE, "title", True)
    if err:
        return err
    question, err = _text(question, MAX_TEXT, "question", True)
    if err:
        return err
    rules, err = _text(rules_of_proof, MAX_TEXT, "rules")
    if err:
        return err
    who, err = _text(created_by, MAX_NAME, "created_by")
    if err:
        return err
    if isinstance(token_budget, bool) or not isinstance(token_budget, int) or not 0 <= token_budget <= MAX_BUDGET:
        return _fail("bad_budget")

    def work(cur):
        cur.execute("INSERT INTO court_cases (title, question, rules_of_proof, token_budget, created_by) VALUES (%s, %s, %s, %s, %s) RETURNING id",
                    (title.strip(), question, rules, token_budget, who))
        return {"ok": True, "case": _case_row(cur, str(cur.fetchone()[0]))}
    return _run(work)


def get_case(case_id):
    cid = _uuid(case_id)
    if not cid:
        return _fail("bad_id")

    def work(cur):
        case = _case_row(cur, cid)
        return {"ok": True, "case": case} if case else _fail("not_found")
    return _run(work)


def list_cases(limit=50):
    limit = max(1, min(int(limit) if isinstance(limit, int) and not isinstance(limit, bool) else 50, MAX_LIST))

    def work(cur):
        cur.execute("SELECT id FROM court_cases WHERE tenant_id = ragleap_tenant() ORDER BY created_at DESC, id LIMIT %s", (limit,))
        return {"ok": True, "cases": [_case_row(cur, str(r[0])) for r in cur.fetchall()]}
    return _run(work)


def close_case(case_id):
    """Close a case without a verdict (no more evidence or claims). A case that already has a verdict stays decided."""
    cid = _uuid(case_id)
    if not cid:
        return _fail("bad_id")

    def work(cur):
        case = _case_row(cur, cid, lock=True)
        if not case:
            return _fail("not_found")
        if case["status"] != "open":
            return _fail("case_not_open", status=case["status"])
        cur.execute("UPDATE court_cases SET status = 'closed' WHERE id = %s AND tenant_id = ragleap_tenant()", (cid,))
        return {"ok": True, "status": "closed"}
    return _run(work)


# ---------------------------------------------------------------- evidence

def add_evidence(case_id, content, kind="document", source="", reliability="unknown", added_by="", locator_bounds=None):
    """Add an item to an open case. Its short id (E1, E2 ...) is given here. The same content twice in one case is refused with the
    id it already has. `locator_bounds` is optional trusted, already-admitted geometry for typed citation locators."""
    cid = _uuid(case_id)
    if not cid:
        return _fail("bad_id")
    if not isinstance(content, str) or not content.strip() or len(content) > MAX_CONTENT:
        return _fail("bad_content")
    if kind not in KINDS:
        return _fail("bad_kind")
    if reliability not in RELIABILITY:
        return _fail("bad_reliability")
    bounds_json = None
    bounds_digest = None
    if locator_bounds is not None:
        normalized = locators.normalize_bounds(locator_bounds)
        if not normalized["ok"]:
            return normalized
        bounds_json = json.dumps(normalized["bounds"], sort_keys=True, separators=(",", ":"))
        bounds_digest = hashlib.sha256(bounds_json.encode("utf-8")).hexdigest()
    source, err = _text(source, MAX_SOURCE, "source")
    if err:
        return err
    who, err = _text(added_by, MAX_NAME, "added_by")
    if err:
        return err
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()

    def work(cur):
        case = _case_row(cur, cid, lock=True)
        if not case:
            return _fail("not_found")
        if case["status"] != "open":
            return _fail("case_not_open", status=case["status"])
        cur.execute("SELECT ref FROM court_evidence WHERE case_id = %s AND tenant_id = ragleap_tenant() AND content_sha256 = %s", (cid, digest))
        same = cur.fetchone()
        if same:
            return _fail("duplicate_evidence", ref=same[0])
        cur.execute("SELECT COALESCE(MAX(substr(ref, 2)::int), 0) + 1 FROM court_evidence WHERE case_id = %s AND tenant_id = ragleap_tenant()", (cid,))
        ref = "E%d" % cur.fetchone()[0]
        cur.execute("INSERT INTO court_evidence (case_id, ref, kind, source, content_sha256, reliability, content, added_by, locator_bounds, locator_bounds_sha256) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)",
                    (cid, ref, kind, source, digest, reliability, content, who, bounds_json, bounds_digest))
        return {"ok": True, "ref": ref, "sha256": digest}
    return _run(work)


def _evidence_dict(row, with_content):
    d = {"ref": row[0], "kind": row[1], "source": row[2], "sha256": row[3], "reliability": row[4], "added_by": row[5], "added_at": row[6].isoformat(),
         "length": row[8], "locator_bounds": row[9]}
    if with_content:
        d["content"] = row[7]
    return d


def list_evidence(case_id, include_content=False):
    cid = _uuid(case_id)
    if not cid:
        return _fail("bad_id")

    def work(cur):
        if not _case_row(cur, cid):
            return _fail("not_found")
        cur.execute("SELECT ref, kind, source, content_sha256, reliability, added_by, added_at, content, length(content), locator_bounds FROM court_evidence "
                    "WHERE case_id = %s AND tenant_id = ragleap_tenant() ORDER BY substr(ref, 2)::int", (cid,))
        return {"ok": True, "evidence": [_evidence_dict(r, bool(include_content)) for r in cur.fetchall()]}
    return _run(work)


def evidence_bounds(case_id, refs):
    """The trusted, admitted locator geometry for the requested evidence refs."""
    cid = _uuid(case_id)
    if not cid or not isinstance(refs, (list, tuple)) or len(refs) > MAX_REFS or not all(_ref_ok(r, "E") for r in refs):
        return _fail("bad_refs")

    def work(cur):
        if not _case_row(cur, cid):
            return _fail("not_found")
        cur.execute("SELECT ref, locator_bounds FROM court_evidence WHERE case_id = %s AND tenant_id = ragleap_tenant() AND ref = ANY(%s)",
                    (cid, list(refs)))
        return {"ok": True, "bounds": {ref: bounds for ref, bounds in cur.fetchall()}}
    return _run(work)


def evidence_texts(case_id, refs):
    """{ref: content} for the cited items that exist: what tokens.build_context() takes. Unknown ids are left out."""
    cid = _uuid(case_id)
    if not cid or not isinstance(refs, (list, tuple)) or len(refs) > MAX_REFS or not all(_ref_ok(r, "E") for r in refs):
        return _fail("bad_refs")

    def work(cur):
        cur.execute("SELECT ref, content FROM court_evidence WHERE case_id = %s AND tenant_id = ragleap_tenant() AND ref = ANY(%s)", (cid, list(refs)))
        return {"ok": True, "texts": {r[0]: r[1] for r in cur.fetchall()}}
    return _run(work)


def verify_integrity(case_id):
    """Recompute the content and admitted-geometry hashes for each evidence item."""
    cid = _uuid(case_id)
    if not cid:
        return _fail("bad_id")

    def work(cur):
        if not _case_row(cur, cid):
            return _fail("not_found")
        cur.execute("SELECT ref, content, content_sha256, locator_bounds, locator_bounds_sha256 FROM court_evidence "
                    "WHERE case_id = %s AND tenant_id = ragleap_tenant() ORDER BY substr(ref, 2)::int", (cid,))
        rows = cur.fetchall()
        bad = []
        for ref, content, digest, bounds, bounds_digest in rows:
            content_intact = hashlib.sha256(content.encode("utf-8")).hexdigest() == digest
            if bounds is None:
                bounds_intact = bounds_digest is None
            else:
                normalized = locators.normalize_bounds(bounds)
                canonical = json.dumps(bounds, sort_keys=True, separators=(",", ":")) if normalized["ok"] else None
                bounds_intact = (canonical is not None and normalized["bounds"] == bounds and type(bounds_digest) is str
                                 and hashlib.sha256(canonical.encode("utf-8")).hexdigest() == bounds_digest)
            if not content_intact or not bounds_intact:
                bad.append(ref)
        return {"ok": True, "intact": not bad, "checked": len(rows), "changed": bad}
    return _run(work)


# ---------------------------------------------------------------- claims

def add_claim(case_id, text, evidence_refs=(), agent="", role="", assumption=False, evidence_locators=None):
    """Add a claim to an open case. Status: "assumption" if marked so; else "supported" if it cites evidence; else "unsupported".
    A citation of an id that does not exist in this case refuses the whole claim.
    Court code must call proof.admit_claim instead: calling this directly skips the proof rules (figures, quotes, calculations)."""
    cid = _uuid(case_id)
    if not cid:
        return _fail("bad_id")
    text, err = _text(text, MAX_TEXT, "claim", True)
    if err:
        return err
    agent, err = _text(agent, MAX_NAME, "agent")
    if err:
        return err
    role, err = _text(role, MAX_NAME, "role")
    if err:
        return err
    if not isinstance(assumption, bool):
        return _fail("bad_assumption")
    if not isinstance(evidence_refs, (list, tuple)) or len(evidence_refs) > MAX_REFS or not all(_ref_ok(r, "E") for r in evidence_refs):
        return _fail("bad_refs")
    refs = sorted(set(evidence_refs), key=lambda r: int(r[1:]))
    if evidence_locators is None:
        evidence_locators = {}
    if (type(evidence_locators) is not dict or len(evidence_locators) > MAX_REFS
            or not all(_ref_ok(ref, "E") and ref in refs for ref in evidence_locators)):
        return _fail("bad_locators")

    def work(cur):
        case = _case_row(cur, cid, lock=True)
        if not case:
            return _fail("not_found")
        if case["status"] != "open":
            return _fail("case_not_open", status=case["status"])
        ids = {}
        if refs:
            # (the tenant filter is a second guard: the case was already found under it)
            cur.execute("SELECT ref, id, locator_bounds FROM court_evidence WHERE case_id = %s AND tenant_id = ragleap_tenant() AND ref = ANY(%s)", (cid, refs))
            found = cur.fetchall()
            ids = {r[0]: r[1] for r in found}
            bounds = {r[0]: r[2] for r in found}
            unknown = [r for r in refs if r not in ids]
            if unknown:
                return _fail("unknown_evidence", unknown=unknown)
            for ref, locator in evidence_locators.items():
                checked = locators.validate_locator(locator, bounds.get(ref))
                if not checked["ok"]:
                    return _fail(checked["error"], ref=ref)
        status = "assumption" if assumption else ("supported" if refs else "unsupported")
        cur.execute("SELECT COALESCE(MAX(substr(ref, 2)::int), 0) + 1 FROM court_claims WHERE case_id = %s AND tenant_id = ragleap_tenant()", (cid,))
        ref = "C%d" % cur.fetchone()[0]
        cur.execute("INSERT INTO court_claims (case_id, ref, agent, role, text, status) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                    (cid, ref, agent, role, text, status))
        claim_id = cur.fetchone()[0]
        for r in refs:
            stored_locator = json.dumps(evidence_locators[r], separators=(",", ":")) if r in evidence_locators else None
            cur.execute("INSERT INTO court_claim_evidence (claim_id, evidence_id, locator) VALUES (%s, %s, %s::jsonb)",
                        (claim_id, ids[r], stored_locator))
        return {"ok": True, "ref": ref, "status": status, "evidence": refs}
    return _run(work)


def list_claims(case_id):
    cid = _uuid(case_id)
    if not cid:
        return _fail("bad_id")

    def work(cur):
        if not _case_row(cur, cid):
            return _fail("not_found")
        cur.execute("SELECT c.ref, c.agent, c.role, c.text, c.status, c.created_at, "
                    "COALESCE(array_agg(e.ref ORDER BY substr(e.ref, 2)::int) FILTER (WHERE e.ref IS NOT NULL), '{}'), "
                    "COALESCE(jsonb_object_agg(e.ref, ce.locator) FILTER (WHERE e.ref IS NOT NULL AND ce.locator IS NOT NULL), '{}'::jsonb) "
                    "FROM court_claims c LEFT JOIN court_claim_evidence ce ON ce.claim_id = c.id LEFT JOIN court_evidence e ON e.id = ce.evidence_id "
                    "WHERE c.case_id = %s AND c.tenant_id = ragleap_tenant() GROUP BY c.id ORDER BY substr(c.ref, 2)::int", (cid,))
        return {"ok": True, "claims": [{"ref": r[0], "agent": r[1], "role": r[2], "text": r[3], "status": r[4], "created_at": r[5].isoformat(),
                                        "evidence": list(r[6]), "evidence_locators": dict(r[7] or {})} for r in cur.fetchall()]}
    return _run(work)


# ---------------------------------------------------------------- verdict

def record_verdict(case_id, verdict, summary="", votes=(), dissent=(), evidence_refs=(), *, after_write=None):
    """Record the verdict of an open case and mark it decided. "proven" and "likely" need at least one supported claim and at least one
    cited evidence id that exists in the case; otherwise the only honest verdicts are "not proven" and "cannot decide".
    Court code must call proof.admit_verdict instead: calling this directly skips the proof rules (bench, basis, changed evidence).
    `after_write` is a step of the caller in the same transaction: it is called with the open cursor once the verdict is written and the
    case is marked decided. If it raises, or returns a dict that is not ok (which is then the answer), nothing is saved."""
    cid = _uuid(case_id)
    if not cid:
        return _fail("bad_id")
    if verdict not in VERDICTS:
        return _fail("bad_verdict")
    summary, err = _text(summary, MAX_TEXT, "summary")
    if err:
        return err
    for value in (votes, dissent):
        if not isinstance(value, (list, tuple)) or len(value) > MAX_REFS:
            return _fail("bad_votes")
        try:
            json.dumps(list(value))
        except (TypeError, ValueError):
            return _fail("bad_votes")
    if not isinstance(evidence_refs, (list, tuple)) or len(evidence_refs) > MAX_REFS or not all(_ref_ok(r, "E") for r in evidence_refs):
        return _fail("bad_refs")
    refs = sorted(set(evidence_refs), key=lambda r: int(r[1:]))

    def work(cur):
        case = _case_row(cur, cid, lock=True)
        if not case:
            return _fail("not_found")
        if case["status"] != "open":
            return _fail("case_not_open", status=case["status"])
        if refs:
            cur.execute("SELECT count(*) FROM court_evidence WHERE case_id = %s AND tenant_id = ragleap_tenant() AND ref = ANY(%s)", (cid, refs))
            if cur.fetchone()[0] != len(refs):
                return _fail("unknown_evidence")
        if verdict in ("proven", "likely"):
            cur.execute("SELECT count(*) FROM court_claims WHERE case_id = %s AND tenant_id = ragleap_tenant() AND status = 'supported'", (cid,))
            if not refs or cur.fetchone()[0] == 0:
                return _fail("verdict_needs_evidence")
        cur.execute("INSERT INTO court_verdicts (case_id, verdict, summary, votes, dissent, evidence_refs) VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb)",
                    (cid, verdict, summary, json.dumps(list(votes)), json.dumps(list(dissent)), json.dumps(refs)))
        # The tenant filter here is a second guard: the case row was already found under it and is locked.
        cur.execute("UPDATE court_cases SET status = 'decided' WHERE id = %s AND tenant_id = ragleap_tenant()", (cid,))
        if after_write is not None:
            step = after_write(cur)
            if isinstance(step, dict) and not step.get("ok"):
                return step
        return {"ok": True, "verdict": verdict, "evidence": refs}
    return _run(work)


def case_file(case_id):
    """The whole case as plain data (evidence without its text): the case, evidence, claims and verdict. What a human report is made from."""
    cid = _uuid(case_id)
    if not cid:
        return _fail("bad_id")
    case, evidence, claims = get_case(cid), list_evidence(cid), list_claims(cid)
    for part in (case, evidence, claims):
        if not part["ok"]:
            return part

    def work(cur):
        cur.execute("SELECT verdict, summary, votes, dissent, evidence_refs, created_at FROM court_verdicts WHERE case_id = %s AND tenant_id = ragleap_tenant()", (cid,))
        r = cur.fetchone()
        return {"ok": True, "verdict": None if not r else {"verdict": r[0], "summary": r[1], "votes": r[2], "dissent": r[3], "evidence": r[4], "at": r[5].isoformat()}}
    v = _run(work)
    if not v["ok"]:
        return v
    return {"ok": True, "case": case["case"], "evidence": evidence["evidence"], "claims": claims["claims"], "verdict": v["verdict"]}
