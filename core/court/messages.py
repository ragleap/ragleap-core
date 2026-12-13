"""Compact typed messages between court agents (the format of #1880, rules in docs/court-messages.md).

Plain code: no network, no database, no model of its own. A message carries ids and hashes, never a document, so the evidence text
does not travel between agents and every message is cheap to pass and possible to check. That is the token saving of stage C3
(core/court/tokens.py) and the input of the proof log (#1882).

A message has a sender, a receiver, a kind (claim, evidence_request, check_result, objection, vote), a claim id, the evidence ids it
relies on, the SHA-256 of each of those evidence items, a short text and a token count. Rules:
- a key that is not in the format is refused, so a document cannot be smuggled through an extra field;
- the token count is computed here from the message itself, never taken from the sender, and a message over MAX_MESSAGE_TOKENS is refused;
- the kinds have their own minimums: a claim needs a claim id and at least one evidence id with its hash, an objection needs the claim
  it objects to, a check_result needs a checker and a result, a vote needs one of the four verdicts, an evidence_request asks in text
  and carries no evidence (there is nothing to cite yet).

Every function returns a dict with "ok" and never raises. A message that breaks a rule comes back as {"ok": False, "error": code}.
"""
import hashlib
import json

from core.court.tokens import VERDICTS, estimate_tokens

KINDS = ("claim", "evidence_request", "check_result", "objection", "vote")
RESULTS = ("pass", "fail", "inconclusive")
FIELDS = ("sender", "receiver", "kind", "text", "claim", "evidence", "hashes", "checker", "result", "verdict", "tokens")
MAX_NAME = 40
MAX_TEXT = 400
MAX_EVIDENCE = 20
MAX_MESSAGE_TOKENS = 400
HASH_CHARS = 64
HEX = "0123456789abcdef"
KIND_MINIMUMS = {"claim": ("claim", "evidence", "text"), "objection": ("claim", "text"), "evidence_request": ("text",),
                 "check_result": ("checker", "result"), "vote": ("verdict",)}


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _name(value) -> bool:
    return isinstance(value, str) and 0 < len(value) <= MAX_NAME and value == value.strip() and all(c.isalnum() or c in "-_." for c in value)


def _ref(value, letter) -> bool:
    return (isinstance(value, str) and 1 < len(value) <= 12 and value[0] == letter and value[1:].isdigit()
            and value[1:] == str(int(value[1:])) and int(value[1:]) > 0)


def _hash(value) -> bool:
    return isinstance(value, str) and len(value) == HASH_CHARS and all(c in HEX for c in value)


def _body(message) -> dict:
    """The message as stored, without its token count and without empty fields (the count is computed over exactly this)."""
    return {k: message[k] for k in FIELDS if k != "tokens" and message.get(k) not in (None, "", (), [])}


def _json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def count(message) -> int:
    """Tokens one message costs to pass: the estimate of its compact JSON without the token count itself. 0 when it is not a dict."""
    if not isinstance(message, dict):
        return 0
    return estimate_tokens(_json(_body(message)))


def check(message) -> dict:
    """Validate a message and return it normalised: {"ok": True, "message": {...}} or {"ok": False, "error": code}.
    A message without a token count gets one; a message whose count does not match its content is refused, so a sender cannot
    understate what it costs."""
    if not isinstance(message, dict):
        return _fail("bad_message")
    unknown = sorted(k for k in message if k not in FIELDS)
    if unknown:
        return _fail("unknown_field", fields=unknown)
    sender, receiver = message.get("sender"), message.get("receiver")
    if not _name(sender):
        return _fail("bad_sender")
    if not _name(receiver):
        return _fail("bad_receiver")
    if sender == receiver:
        return _fail("self_message")
    kind = message.get("kind")
    if kind not in KINDS:
        return _fail("unknown_kind")
    text = message.get("text") or ""
    if not isinstance(text, str):
        return _fail("bad_text")
    if len(text) > MAX_TEXT:
        return _fail("text_too_long", limit=MAX_TEXT, length=len(text))
    claim = message.get("claim") or ""
    if claim and not _ref(claim, "C"):
        return _fail("bad_claim")
    evidence = message.get("evidence") or []
    if not isinstance(evidence, (list, tuple)) or not all(_ref(e, "E") for e in evidence):
        return _fail("bad_evidence")
    if len(evidence) > MAX_EVIDENCE:
        return _fail("too_many_evidence", limit=MAX_EVIDENCE)
    if len(set(evidence)) != len(evidence):
        return _fail("duplicate_evidence")
    hashes = message.get("hashes") or []
    if not isinstance(hashes, (list, tuple)) or not all(_hash(h) for h in hashes):
        return _fail("bad_hash", chars=HASH_CHARS)
    if len(hashes) != len(evidence):
        return _fail("hash_count", evidence=len(evidence), hashes=len(hashes))
    if kind == "evidence_request" and (evidence or hashes):
        return _fail("refs_not_allowed")             # an evidence_request has nothing to cite yet
    checker, result, verdict = message.get("checker") or "", message.get("result") or "", message.get("verdict") or ""
    if checker and not _name(checker):
        return _fail("bad_checker")
    if result and result not in RESULTS:
        return _fail("bad_result")
    if verdict and verdict not in VERDICTS:
        return _fail("bad_verdict")
    if kind == "check_result" and not (claim or evidence):
        return _fail("missing_ref")                  # a check result is about something
    for need in KIND_MINIMUMS[kind]:
        if not {"claim": claim, "evidence": evidence, "text": text.strip(), "checker": checker, "result": result, "verdict": verdict}[need]:
            return _fail("missing_" + need)
    normal = _body(message)
    normal["tokens"] = estimate_tokens(_json(normal))
    if "tokens" in message and message["tokens"] != normal["tokens"]:
        return _fail("tokens_mismatch", computed=normal["tokens"])
    if normal["tokens"] > MAX_MESSAGE_TOKENS:
        return _fail("message_too_long", tokens=normal["tokens"], limit=MAX_MESSAGE_TOKENS)
    return {"ok": True, "message": normal}


def make(sender, receiver, kind, text="", claim="", evidence=(), hashes=(), checker="", result="", verdict="") -> dict:
    """Build and check a message. Returns {"ok": True, "message": {...}} with its token count filled in, or {"ok": False, "error": code}."""
    return check({"sender": sender, "receiver": receiver, "kind": kind, "text": text, "claim": claim,
                  "evidence": list(evidence) if isinstance(evidence, (list, tuple)) else evidence,
                  "hashes": list(hashes) if isinstance(hashes, (list, tuple)) else hashes,
                  "checker": checker, "result": result, "verdict": verdict})


def digest(message) -> str:
    """The SHA-256 of a valid message, 64 hex characters, for the chain in the proof log. Empty when the message does not pass check()."""
    got = check(message)
    if not got["ok"]:
        return ""
    return hashlib.sha256(_json(got["message"]).encode("utf-8")).hexdigest()


def to_record(message) -> dict:
    """One row for the proof log (#1882): {"kind": "message", "hash": ..., "message": {...}}, or {"ok": False, "error": code}.
    The message is stored normalised, so the hash in the row is the hash of exactly what is stored."""
    got = check(message)
    if not got["ok"]:
        return got
    return {"ok": True, "record": {"kind": "message", "hash": hashlib.sha256(_json(got["message"]).encode("utf-8")).hexdigest(), "message": got["message"]}}


def render(message) -> str:
    """One readable line, so a person who asks "why" can read the answer: who sent what to whom, the claim and evidence ids it relies on,
    the checker's result or the judge's vote, then the short text. Empty when the message does not pass check()."""
    got = check(message)
    if not got["ok"]:
        return ""
    m = got["message"]
    parts = ["%s -> %s %s" % (m["sender"], m["receiver"], m["kind"])]
    if m.get("claim"):
        parts.append(m["claim"])
    if m.get("evidence"):
        parts.append("cites " + ",".join(m["evidence"]))
    if m.get("checker"):
        parts.append("checker %s %s" % (m["checker"], m.get("result", "")))
    if m.get("verdict"):
        parts.append("verdict " + m["verdict"])
    line = " ".join(parts)
    return line + (": " + m["text"] if m.get("text") else "")
