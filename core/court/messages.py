"""Typed, compact messages between the agents of the AI court (stage "messages", issue #1880).

Why not a hidden agent-to-agent language: separate hosted models exchange tokens, not internal states, and a hidden channel would
make the reasoning unreadable, which is the opposite of what a court needs. Instead every message is a small typed record that
machines read fast, that carries ids and hashes instead of long prose or whole documents (the main token saving), and that a human
can read when asked "why". Every accepted message gets a digest, so the proof log (#1882) can chain it. The kind "question" belongs to
the cross-examination (core/court/crossexam.py, #2058).

Plain code: no network, no files, no model, no regular expression on untrusted text. Functions return dicts with "ok" and never raise.
"""
import hashlib
import json

from core.court.tokens import VERDICTS

KINDS = ("claim", "evidence_request", "check_result", "objection", "vote", "question")
FIELDS = ("v", "case", "seq", "from", "to", "kind", "claim", "evidence", "evidence_hash", "text", "tokens", "ask")
REQUIRED = ("v", "case", "seq", "from", "to", "kind")
ASKS = ("why", "where", "what", "when", "who", "how", "how much", "what if", "what else")
VERSION = 1
MAX_TEXT = 500
MAX_NAME = 60
MAX_EVIDENCE = 50
MAX_WIRE = 6000
HEX = "0123456789abcdef"
DIGITS = "0123456789"
NAME_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_."


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _estimate(text) -> int:
    n = len(text) if isinstance(text, str) else 0
    return (n + 3) // 4 if n else 0


def _name_ok(s) -> bool:
    return isinstance(s, str) and 0 < len(s) <= MAX_NAME and all(c in NAME_CHARS for c in s)


def _case_ok(s) -> bool:
    """A case id is the lower-case text form of a UUID (8-4-4-4-12), checked by hand."""
    return isinstance(s, str) and len(s) == 36 and all((c == "-") if i in (8, 13, 18, 23) else (c in HEX) for i, c in enumerate(s))


def _ref_ok(s, letter) -> bool:
    # ASCII digits only, no leading zero, so no str.isdigit() or int() on text that could hold other scripts (superscripts raise in int()).
    return isinstance(s, str) and 1 < len(s) <= 12 and s[0] == letter and s[1] != "0" and all(c in DIGITS for c in s[1:])


def evidence_hash(hashes) -> str:
    """One fingerprint for the evidence a message relies on: the SHA-256 of the item hashes (as stored in the ledger) in order of id."""
    return hashlib.sha256("\n".join(hashes).encode("utf-8")).hexdigest()


def canonical(msg) -> str:
    """The one way a message is written down: sorted keys, no spaces. The digest is taken over this."""
    return json.dumps({k: msg[k] for k in sorted(msg) if k != "digest"}, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def digest(msg) -> str:
    return hashlib.sha256(canonical(msg).encode("utf-8")).hexdigest()


def validate(msg) -> dict:
    """Check a message. Unknown fields, wrong types, bad ids and oversize text are refused with a code."""
    if not isinstance(msg, dict):
        return _fail("not_a_message")
    extra = sorted(k for k in msg if k not in FIELDS and k != "digest")
    if extra:
        return _fail("unknown_field", fields=[str(k)[:30] for k in extra[:5]])
    for k in REQUIRED:
        if k not in msg:
            return _fail("missing_field", field=k)
    if msg["v"] != VERSION or isinstance(msg["v"], bool):
        return _fail("bad_version")
    if not _case_ok(msg["case"]):
        return _fail("bad_case")
    if isinstance(msg["seq"], bool) or not isinstance(msg["seq"], int) or msg["seq"] < 1:
        return _fail("bad_seq")
    if not _name_ok(msg["from"]) or not _name_ok(msg["to"]):
        return _fail("bad_name")
    if msg["kind"] not in KINDS:
        return _fail("bad_kind")
    if "claim" in msg and not _ref_ok(msg["claim"], "C"):
        return _fail("bad_claim_ref")
    ev = msg.get("evidence", [])
    if not isinstance(ev, list) or len(ev) > MAX_EVIDENCE or not all(_ref_ok(r, "E") for r in ev) or len(set(ev)) != len(ev):
        return _fail("bad_evidence_refs")
    h = msg.get("evidence_hash")
    if h is not None and not (isinstance(h, str) and len(h) == 64 and all(c in HEX for c in h)):
        return _fail("bad_evidence_hash")
    text = msg.get("text", "")
    if not isinstance(text, str) or len(text) > MAX_TEXT or any(ord(c) < 32 and c not in "\n\t" for c in text):
        return _fail("bad_text")
    tokens = msg.get("tokens")
    if tokens is not None and (isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0):
        return _fail("bad_tokens")
    if msg["kind"] == "claim" and "claim" not in msg:
        return _fail("claim_needs_ref")
    if msg["kind"] == "vote" and msg.get("text") not in VERDICTS:
        return _fail("vote_needs_verdict")
    if msg["kind"] == "evidence_request" and not msg.get("text", "").strip():
        return _fail("request_needs_text")
    if msg["kind"] == "question":
        if type(msg.get("ask")) is not str or msg["ask"] not in ASKS:
            return _fail("bad_ask")
        if "claim" not in msg:
            return _fail("question_needs_claim")
    elif "ask" in msg:
        return _fail("bad_ask")
    if tokens is not None and tokens != _estimate(canonical({k: v for k, v in msg.items() if k != "tokens"})):
        return _fail("tokens_mismatch")
    if "digest" in msg and msg["digest"] != digest(msg):
        return _fail("digest_mismatch")
    return {"ok": True}


def make(case, seq, sender, to, kind, claim=None, evidence=(), evidence_hash_value=None, text="", ask=None) -> dict:
    """Build a valid message with its token count and digest, or {"ok": False, "error": code}."""
    if ask is not None and type(ask) is not str:
        return _fail("bad_ask")
    msg = {"v": VERSION, "case": case, "seq": seq, "from": sender, "to": to, "kind": kind}
    if claim is not None:
        msg["claim"] = claim
    if evidence:
        msg["evidence"] = list(evidence)
    if evidence_hash_value is not None:
        msg["evidence_hash"] = evidence_hash_value
    if text:
        msg["text"] = text
    if ask is not None:
        msg["ask"] = ask
    checked = validate(msg)         # first: a value that is not text or a number (a function, bytes) is refused here, before anything is written as JSON
    if not checked["ok"]:
        return checked
    msg["tokens"] = _estimate(canonical(msg))
    msg["digest"] = digest(msg)
    return {"ok": True, "message": msg}


def to_wire(msg) -> dict:
    """The compact text form that goes between agents (and into the log)."""
    checked = validate(msg)
    if not checked["ok"]:
        return checked
    wire = canonical(msg)
    wire = wire[:-1] + ',"digest":"%s"}' % (msg["digest"] if "digest" in msg else digest(msg))
    return {"ok": True, "wire": wire} if len(wire) <= MAX_WIRE else _fail("too_big")


def from_wire(wire) -> dict:
    """Read and check a message that arrived as text. Anything that is not exactly a valid message is refused."""
    if not isinstance(wire, str) or len(wire) > MAX_WIRE:
        return _fail("too_big")
    try:
        msg = json.loads(wire)
    except (ValueError, RecursionError):  # RecursionError: deep nesting on Python 3.11 (the image); 3.12 parses it, so no test can tell on 3.12
        return _fail("not_json")
    checked = validate(msg)
    if not checked["ok"]:
        return checked
    if "tokens" not in msg:
        return _fail("tokens_missing")
    if "digest" not in msg:
        return _fail("digest_missing")
    return {"ok": True, "message": msg}
