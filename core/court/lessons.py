"""Verified lessons, stage 0 (#2197, part of the nth agentic system #2079): a local lesson store with an adoption gate and rollback.

A lesson is DATA, never code or authority. It may add or change a strategy record (core/court/strategies.py, #2157) or the descriptive
fields of a registry template (core/court/registry.py, #2085). It can never touch the safety rules, permissions, the approval gate, the
control rods' limits, the proof gates or core execution logic: those stay deterministic and change only through reviewed code.

Stage 0 shares nothing: no network, no files, no model, no database, no clock and no randomness. Where a lesson came from is kept but never
trusted. Adoption needs a passing local validation record and the approval of a named person, and every adoption, rollback and quarantine is
a record in a hash chain held in a plain state value that the caller keeps. Times come from the records, never from a clock. Every function
returns a dict with "ok" and never raises; a refusal is {"ok": False, "error": code}. Outside values are checked by exact type, and caller
keys of mixed types are never sorted. Whether instances ever share lessons is Antony's decision and is not built.
"""
import hashlib
import ipaddress
import math
import re
from datetime import datetime, timezone

from core.court import ciphers, prooflog, registry, rods, strategies

VERSION = 1
KINDS = ("strategy_entry", "registry_entry")
TARGETS = {"strategy_entry": ("strategies",), "registry_entry": ("registry.templates",)}
PROTECTED = ("safety_rules", "permissions", "approval_gate", "rods_limits", "proof_gates", "execution_logic", "registry.checkers",
             "registry.packs", "registry.limits", "registry.generic")
TEMPLATE_FIELDS = ("name", "fields", "tags", "evidence_types", "expected")
PROTECTED_FIELDS = ("role", "accept", "checkers", "packs", "token_cap", "level", "model_profile", "limits", "per_claim") + tuple(rods.DEFAULTS)
FIELDS = ("id", "kind", "target", "change", "provenance", "version", "hash")
PROVENANCE_FIELDS = ("origin", "evidence", "summary", "works", "fails", "at")
PATTERNS = ("email", "api_key", "iban", "card", "ip", "phone", "path")
PRIVATE_CODES = tuple("private_" + p for p in PATTERNS)
SCREEN_NOTE = ("This is a screen, not a guarantee: it looks for text shaped like emails, phone numbers, IBANs, card numbers, keys, IP "
               "addresses and home folder paths. Private content in another shape passes it.")
MAX_LESSON = 20_000             # characters of one lesson written as canonical JSON, as a proof log payload
MAX_DEPTH = 8
MAX_NODES = 10_000
MAX_INT = 10 ** 19              # whole numbers up to 19 digits, so a card number written as a number is still screened
MAX_TEXT = 400
MAX_EVIDENCE = 20
MAX_VERSION = 1_000_000
_ID = re.compile(r"[a-z][a-z0-9_-]{0,39}", re.ASCII)
_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}", re.ASCII)
_KEY = re.compile(r"[A-Za-z0-9_]{1,40}", re.ASCII)
_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,8}\.[A-Za-z]{2,24}")
_KEY_PREFIX = re.compile(r"(?<![A-Za-z0-9])(?:sk-[A-Za-z0-9_-]{16,200}|sk_(?:live|test)_[A-Za-z0-9]{16,200}|gh[pousr]_[A-Za-z0-9]{20,200}"
                         r"|github_pat_[A-Za-z0-9_]{20,200}|xox[abposr]-[A-Za-z0-9-]{10,200}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,200}"
                         r"|glpat-[A-Za-z0-9_-]{20,200}|-----BEGIN [A-Z ]{0,20}PRIVATE KEY-----)")
_KEY_SAID = re.compile(r"(?i)(?:api[_-]?key|secret|passw(?:or)?d|access[_-]?token|auth[_-]?token)[\"']?\s{0,3}[:=]\s{0,3}[\"']?[^\s\"']{8,}"
                       r"|(?i:bearer)\s{1,3}[A-Za-z0-9._~+/-]{12,}")
_KEY_LONG = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{32,256}(?![A-Za-z0-9_-])")
_IBAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}[0-9]{2}(?:[A-Z0-9]{11,30}|(?: [A-Z0-9]{4}){2,7}(?: [A-Z0-9]{1,4})?)(?![A-Za-z0-9])")
_CARD = re.compile(r"(?<![0-9])[0-9](?:[ -]?[0-9]){12,18}(?![0-9])")
_IPV4 = re.compile(r"(?<![0-9.])[0-9]{1,3}(?:\.[0-9]{1,3}){3}(?![0-9])")
_IPV6 = re.compile(r"(?<![0-9A-Za-z:])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?![0-9A-Za-z:])")
_PHONE = re.compile(r"(?<![\w+])\+?[0-9](?:[ ().-]{0,2}[0-9]){8,14}(?![\w])")
_PATH = re.compile(r"/(?:Users|home)/[^/\\\s]{1,64}|(?:[A-Za-z]:)?\\{1,2}[Uu][Ss][Ee][Rr][Ss]\\{1,2}[^/\\\s]{1,64}")


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _whole(value, low, high):
    return type(value) is int and low <= value <= high


def _text(value, high):
    return type(value) is str and bool(value.strip()) and len(value) <= high and value.isprintable()


def _plain(value, nodes=MAX_NODES):
    """True for a JSON value by exact type: text keys, at most MAX_DEPTH deep and `nodes` values, whole numbers within MAX_INT and finite
    floats. Checked without recursion, so nothing here can raise on deep or odd values."""
    stack, seen = [(value, 1)], 0
    while stack:
        item, depth = stack.pop()
        seen += 1
        kind = type(item)
        if seen > nodes or (kind in (dict, list) and depth > MAX_DEPTH):
            return False
        if kind is dict:
            if not all(type(k) is str for k in item):
                return False
            stack.extend((v, depth + 1) for v in item.values())
        elif kind is list:
            stack.extend((v, depth + 1) for v in item)
        elif kind is int:
            if not -MAX_INT <= item <= MAX_INT:
                return False
        elif kind is float:
            if not math.isfinite(item):
                return False
        elif kind not in (str, bool) and item is not None:
            return False
    return True


def _canon(value):
    """The canonical JSON text of a plain value (the proof log's form), or None."""
    try:
        return prooflog.canonical(value)
    except (TypeError, ValueError, RecursionError):
        return None


def _sha(text):
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _when(value):
    """An aware ISO time as UTC, or None. Nothing here reads a clock."""
    if type(value) is not str or len(value) > 40:
        return None
    try:
        moment = datetime.fromisoformat(value)
        return moment.astimezone(timezone.utc) if moment.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def _stamp(moment):
    return moment.isoformat()


def _field(key):
    """A field name that is safe to repeat in an answer: never the text of a key that could hold private content."""
    return key if type(key) is str and _KEY.fullmatch(key) else "?"


def _items(value, pattern, high, empty=False):
    """A sorted list of distinct ids that match `pattern`, or None."""
    if type(value) is not list or len(value) > high or (not value and not empty):
        return None
    if not all(type(v) is str and pattern.fullmatch(v) for v in value) or len(set(value)) != len(value):
        return None
    return sorted(value)


def _template(entry):
    """The descriptive fields of a registry template that a lesson may change, in a normal form, or None."""
    if not entry or not all(k in TEMPLATE_FIELDS for k in entry):
        return None
    out = {}
    for key in TEMPLATE_FIELDS:
        if key not in entry:
            continue
        value = entry[key]
        if key in ("name", "expected"):
            ok = _text(value, 80 if key == "name" else registry.MAX_TEXT)
        else:
            value = _items(value, registry._TAG, registry.MAX_ITEMS, empty=key != "fields")
            ok = value is not None
        if not ok:
            return None
        out[key] = value
    return out


def _change(kind, change):
    """The change of a lesson in a normal form: ({"entry_id", "entry"}, None) or (None, the refusal)."""
    if type(change) is not dict or set(change) != {"entry_id", "entry"} or type(change["entry"]) is not dict:
        return None, _fail("bad_change")
    entry, eid = change["entry"], change["entry_id"]
    for key in entry:
        if key in PROTECTED_FIELDS:
            return None, _fail("protected_target", field=key)
    if kind == "strategy_entry":
        made = strategies.validate_strategy(entry)
        if not made["ok"]:
            return None, _fail("bad_change", reason=made["error"])
        if type(eid) is not str or eid != made["strategy"]["id"]:
            return None, _fail("bad_change", reason="entry_id")
        return {"entry_id": eid, "entry": made["strategy"]}, None
    if type(eid) is not str or not registry._NAME.fullmatch(eid):
        return None, _fail("bad_change", reason="entry_id")
    made = _template(entry)
    if made is None:
        return None, _fail("bad_change", reason="template")
    return {"entry_id": eid, "entry": made}, None


def _provenance(value):
    """Where a lesson came from, in a normal form, or None. It holds no trust, no reputation and no signature: nothing here reads them."""
    if type(value) is not dict or not all(k in PROVENANCE_FIELDS for k in value):
        return None
    origin = value.get("origin")
    evidence = _items(value.get("evidence"), _REF, MAX_EVIDENCE)
    if type(origin) is not str or not _REF.fullmatch(origin) or evidence is None:
        return None
    out = {"origin": origin, "evidence": evidence}
    for key in ("summary", "works", "fails"):
        if key in value:
            if not _text(value[key], MAX_TEXT):
                return None
            out[key] = value[key]
    if "at" in value:
        at = _when(value["at"])
        if at is None:
            return None
        out["at"] = _stamp(at)
    return out


def _lesson(lesson, sealing):
    """Every check of one lesson: ({normal form}, None) or (None, the refusal). With `sealing` the hash is made, not checked."""
    if type(lesson) is not dict:
        return None, _fail("bad_lesson")
    for key in lesson:
        if type(key) is not str or key not in FIELDS:
            return None, _fail("unknown_field", field=_field(key))
    for key in FIELDS:
        if key not in lesson and not (sealing and key == "hash"):
            return None, _fail("missing_field", field=key)
    if not _plain(lesson):
        return None, _fail("bad_lesson")
    text = _canon(lesson)
    if text is None:
        return None, _fail("bad_lesson")
    if len(text) > MAX_LESSON:
        return None, _fail("too_big", what="lesson", limit=MAX_LESSON)
    if type(lesson["id"]) is not str or not _ID.fullmatch(lesson["id"]):
        return None, _fail("bad_id")
    kind, target = lesson["kind"], lesson["target"]
    if type(target) is str and target in PROTECTED:
        return None, _fail("protected_target", target=target)
    if type(kind) is not str or kind not in KINDS:
        return None, _fail("bad_kind")
    if type(target) is not str or target not in TARGETS[kind]:
        return None, _fail("bad_target")
    change, err = _change(kind, lesson["change"])
    if err:
        return None, err
    provenance = _provenance(lesson["provenance"])
    if provenance is None:
        return None, _fail("bad_provenance")
    if not _whole(lesson["version"], 1, MAX_VERSION):
        return None, _fail("bad_version")
    out = {"id": lesson["id"], "kind": kind, "target": target, "change": change, "provenance": provenance, "version": lesson["version"]}
    digest = _sha(prooflog.canonical(out))
    if not sealing and lesson["hash"] != digest:
        return None, _fail("bad_hash")
    out["hash"] = digest
    return out, None


def validate_lesson(lesson):
    """Check one lesson record and give it back in a normal form: {"ok": True, "lesson": {...}}. A protected target, or a change that names
    a protected field, is refused with `protected_target`; a hash that is not the hash of the normal form is refused with `bad_hash`."""
    out, err = _lesson(lesson, False)
    return err if err else {"ok": True, "lesson": out}


def seal(lesson):
    """The lesson in its normal form with its hash: the SHA-256 of the canonical JSON of every other field. A `hash` given is replaced."""
    if type(lesson) is dict and all(type(k) is str for k in lesson) and "hash" in lesson:
        lesson = {k: v for k, v in lesson.items() if k != "hash"}
    out, err = _lesson(lesson, True)
    return err if err else {"ok": True, "lesson": out}


def _iban(text):
    for found in _IBAN.finditer(text):
        parts = found.group().split(" ")
        for end in range(len(parts), 0, -1):
            joined = "".join(parts[:end])
            if len(joined) >= 15 and ciphers.check_digit(joined, "iban").get("valid") is True:
                return True
    return False


def _card(text):
    return any(ciphers.check_digit(m.group(), "luhn").get("valid") is True for m in _CARD.finditer(text))


def _ip(text):
    for pattern in (_IPV4, _IPV6):
        for found in pattern.finditer(text):
            try:
                ipaddress.ip_address(found.group())
                return True
            except ValueError:
                continue
    return False


def _key(text):
    if _KEY_PREFIX.search(text) or _KEY_SAID.search(text):
        return True
    for found in _KEY_LONG.finditer(text):
        word = found.group()
        if any(c.isupper() for c in word) and any(c.islower() for c in word) and any(c.isdigit() for c in word):
            return True
    return False


_FINDERS = {"email": lambda t: _EMAIL.search(t) is not None, "api_key": _key, "iban": _iban, "card": _card, "ip": _ip,
            "phone": lambda t: _PHONE.search(t) is not None, "path": lambda t: _PATH.search(t) is not None}


def _private(text):
    """The first pattern kind that `text` shows, in the order of PATTERNS, or None."""
    for kind in PATTERNS:
        if _FINDERS[kind](text):
            return kind
    return None


def screen_private(lesson):
    """Refuse a lesson whose text looks private: every key and every text value, and every whole number of 9 or more digits, is screened for
    emails, API keys and other secrets, IBANs (ISO 7064 check), card numbers (Luhn check), IP addresses, phone numbers and home folder paths.
    A hit is refused with `private_<kind>` and the path of the field (never the text). This is a screen, not a guarantee."""
    if type(lesson) is not dict or not _plain(lesson):
        return _fail("bad_lesson")
    text = _canon(lesson)
    if text is None:
        return _fail("bad_lesson")
    if len(text) > MAX_LESSON:
        return _fail("too_big", what="lesson", limit=MAX_LESSON)
    stack = [(lesson, "")]
    while stack:
        item, where = stack.pop()
        found, kind = None, type(item)
        if kind is dict:
            for key in item:
                found = found or _private(key)
            stack.extend((v, f"{where}.{_field(k)}".lstrip(".")) for k, v in reversed(list(item.items())))
        elif kind is list:
            stack.extend((v, f"{where}.{i}".lstrip(".")) for i, v in reversed(list(enumerate(item))))
        elif kind is str:
            found = _private(item)
        elif kind is int and len(str(abs(item))) >= 9:
            found = _private(str(item))
        if found:
            return _fail(PRIVATE_CODES[PATTERNS.index(found)], pattern=found, where=where or "lesson")
    return {"ok": True, "clean": True, "checked": list(PATTERNS), "note": SCREEN_NOTE}


