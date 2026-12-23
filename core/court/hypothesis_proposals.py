"""Validate new, unverified hypotheses and their proposed falsification tests (#2290).

Candidates are data from a caller, not proof, permission, executable actions or
strategy registrations. This module has no runner, model, network or file access.
"""
import unicodedata

MAX_PROPOSALS = 10
MAX_KNOWN = 200
MAX_TEXT = 500
KINDS = ("explanation", "method")
FIELDS = ("kind", "text", "test", "refuted_if")


def _fail(code):
    return {"ok": False, "error": code}


def _text(value):
    return (type(value) is str and 0 < len(value) <= MAX_TEXT
            and value.isprintable() and bool(value.strip()))


def _key(text):
    # A lexical duplicate check only, not equivalence of meaning or novelty.
    return unicodedata.normalize("NFC", " ".join(text.casefold().split()))


def validate_proposals(proposals, known_texts):
    """Check a batch against the caller's listed ideas, returning only hypotheses.

    Each record needs a candidate kind and text, a proposed test, and the outcome
    that would refute it. An empty batch is valid: nothing new was proposed.
    Reject the entire batch on malformed or duplicate input. No text is executed,
    no existing input is changed, and no proof gate is called or bypassed.
    """
    if (type(known_texts) is not list or len(known_texts) > MAX_KNOWN
            or not all(_text(value) for value in known_texts)):
        return _fail("bad_known_texts")
    if type(proposals) is not list or len(proposals) > MAX_PROPOSALS:
        return _fail("bad_proposals")
    known = {_key(value) for value in known_texts}
    seen, result = set(), []
    for item in proposals:
        if (type(item) is not dict or len(item) != len(FIELDS)
                or not all(type(key) is str and key in FIELDS for key in item)):
            return _fail("bad_proposal")
        if type(item["kind"]) is not str or item["kind"] not in KINDS:
            return _fail("bad_kind")
        if not all(_text(item[field]) for field in FIELDS[1:]):
            return _fail("bad_text")
        key = _key(item["text"])
        if key in known:
            return _fail("already_listed")
        if key in seen:
            return _fail("duplicate_proposal")
        seen.add(key)
        result.append({**{field: item[field] for field in FIELDS}, "status": "hypothesis"})
    return {"ok": True, "proposals": result}
