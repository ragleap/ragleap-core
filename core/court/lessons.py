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
import json
import math
import re
from datetime import datetime, timezone

from core.court import ciphers, prooflog, registry, rods, strategies

VERSION = 1
GENESIS = prooflog.GENESIS
KINDS = ("strategy_entry", "registry_entry")
TARGETS = {"strategy_entry": ("strategies",), "registry_entry": ("registry.templates",)}
PROTECTED = ("safety_rules", "permissions", "approval_gate", "rods_limits", "proof_gates", "execution_logic", "registry.checkers",
             "registry.packs", "registry.limits", "registry.generic")
TEMPLATE_FIELDS = ("name", "fields", "tags", "evidence_types", "expected")
PROTECTED_FIELDS = ("role", "accept", "checkers", "packs", "token_cap", "level", "model_profile", "limits", "per_claim") + tuple(rods.DEFAULTS)
FIELDS = ("id", "kind", "target", "change", "provenance", "version", "hash")
PROVENANCE_FIELDS = ("origin", "evidence", "summary", "works", "fails", "at")
VALIDATION_FIELDS = ("lesson_id", "lesson_hash", "instance", "by", "at", "checks", "before", "after")
APPROVAL_FIELDS = ("lesson_id", "lesson_hash", "by", "at", "decision", "reason")
DECISIONS = ("adopt", "rollback")
ACTIONS = ("adopt", "rollback", "quarantine")
PATTERNS = ("email", "api_key", "iban", "card", "ip", "phone", "path")
PRIVATE_CODES = tuple("private_" + p for p in PATTERNS)
LESSON_CODES = ("bad_lesson", "unknown_field", "missing_field", "too_big", "bad_id", "bad_kind", "protected_target", "bad_target", "bad_change",
                "bad_provenance", "bad_version", "bad_hash")
GATE_CODES = ("no_validation", "bad_validation", "validation_mismatch", "not_local", "validation_failed", "no_improvement", "no_approval",
              "bad_approval", "not_a_person", "approval_mismatch", "wrong_decision", "approval_before_validation", "stale_version", "entry_moved", "entry_taken",
              "out_of_order")
CALLER_REASONS = ("received", "lowered_result", "reported")     # quarantine reasons a caller may give besides the refusal codes
REASONS = LESSON_CODES + PRIVATE_CODES + GATE_CODES + CALLER_REASONS
CHAIN_PROBLEMS = ("bad_seq", "bad_prev", "digest_mismatch", "bad_record", "out_of_order", "head_mismatch")
CHAIN_NOTE = ("The chain shows that no record was changed, removed from the middle or moved after it was written, unless whoever holds the "
              "state recomputed every digest. Records removed from the end show only against a head digest kept somewhere else.")
SCREEN_NOTE = ("This is a screen, not a guarantee: it looks for text shaped like emails, phone numbers, IBANs, card numbers, keys, IP "
               "addresses and home folder paths. Private content in another shape passes it.")
MAX_LESSON = 20_000             # characters of one lesson written as canonical JSON, as a proof log payload
MAX_CHAIN = 1000
ROLLBACK_ROOM = 100             # the last places of a chain, kept for rollbacks
MAX_DEPTH = 8
MAX_NODES = 10_000
MAX_INT = 10 ** 19              # whole numbers up to 19 digits, so a card number written as a number is still screened
MAX_TEXT = 400
MAX_EVIDENCE = 20
MAX_CHECKS = 50
MAX_CASES = 100_000
MAX_VERSION = 1_000_000
_ID = re.compile(r"[a-z][a-z0-9_-]{0,39}", re.ASCII)
_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}", re.ASCII)
_ACTOR = re.compile(r"[A-Za-z0-9_.@:-]{1,64}", re.ASCII)
_PERSON = re.compile(r"person:[A-Za-z0-9_.@-]{1,57}", re.ASCII)
_HEX64 = re.compile(r"[0-9a-f]{64}", re.ASCII)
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
    return key if type(key) is str and _KEY.fullmatch(key) and _private(key) is None else "?"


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


# ---------------------------------------------------------------- the state: a hash chain of adoptions, rollbacks and quarantines

def empty_state():
    """A new, empty lesson state: {"version": 1, "chain": []}. The caller keeps it; every change returns a new one."""
    return {"ok": True, "state": {"version": VERSION, "chain": []}}


def _digest(record):
    return _sha(prooflog.canonical({k: v for k, v in record.items() if k != "digest"}))


def _links(recs):
    """The first break in the chain: seq, the previous digest and the record's own digest. [] when every link holds."""
    prev = GENESIS
    for index, rec in enumerate(recs):
        if not _whole(rec.get("seq"), index + 1, index + 1):
            return [{"code": "bad_seq", "seq": index + 1}]
        if rec.get("prev") != prev:
            return [{"code": "bad_prev", "seq": index + 1}]
        if rec.get("digest") != _digest(rec):
            return [{"code": "digest_mismatch", "seq": index + 1}]
        prev = rec["digest"]
    return []


def _sound(rec, stacks):
    """True when one record of an intact chain makes sense where it stands: an adoption holds a valid lesson with the validation and the
    approval the gate asks for, and a rollback names the version adopted then with a person's approval."""
    action, lid = rec.get("action"), rec.get("lesson_id")
    if action == "adopt":
        made = validate_lesson(rec.get("lesson"))
        if not made["ok"] or made["lesson"] != rec["lesson"] or lid != made["lesson"]["id"] or rec.get("version") != made["lesson"]["version"]:
            return False
        checked, err = _validation(rec.get("validation"), made["lesson"])
        approved, err2 = _approval(rec.get("approval"), lid, made["lesson"]["hash"], "adopt")
        return not err and not err2 and checked == rec["validation"] and approved == rec["approval"] and approved["at"] == rec.get("at")
    if action == "rollback":
        if type(lid) is not str or not stacks.get(lid):
            return False
        current = stacks[lid][-1]["lesson"]
        approved, err = _approval(rec.get("approval"), lid, current["hash"], "rollback")
        return not err and approved == rec["approval"] and approved["at"] == rec.get("at") and rec.get("from_hash") == current["hash"]
    reason, digest = rec.get("reason"), rec.get("lesson_hash")
    return ((lid is None or (type(lid) is str and _ID.fullmatch(lid) is not None and _private(lid) is None)) and type(reason) is str and reason in REASONS
            and (digest is None or (type(digest) is str and _HEX64.fullmatch(digest) is not None)))


def _replay(recs):
    """Read an intact chain from the start: the adopted versions of each lesson (a stack, newest last), the quarantined lessons, the latest
    time and the first record that does not make sense. Every record is checked again, so a forged record cannot slip in."""
    stacks, quarantined, last = {}, [], None
    for rec in recs:
        seq, action, at = rec["seq"], rec.get("action"), rec.get("at")
        moment = _when(at)
        if (at is not None and moment is None) or type(action) is not str or action not in ACTIONS or (action != "quarantine" and moment is None):
            return stacks, quarantined, last, [{"code": "bad_record", "seq": seq}]
        if moment is not None:
            if last is not None and moment < last:
                return stacks, quarantined, last, [{"code": "out_of_order", "seq": seq}]
            last = moment
        if not _sound(rec, stacks):
            return stacks, quarantined, last, [{"code": "bad_record", "seq": seq}]
        if action == "adopt":
            stacks.setdefault(rec["lesson_id"], []).append({"seq": seq, "lesson": rec["lesson"]})
        elif action == "rollback":
            stacks[rec["lesson_id"]].pop()
        else:
            quarantined.append({"seq": seq, "lesson_id": rec["lesson_id"], "reason": rec["reason"]})
    return stacks, quarantined, last, []


def _load(state):
    """A fresh copy of the records of a state (the caller's value is never changed) and what the chain says, or the refusal."""
    if type(state) is dict and all(type(k) is str for k in state) and state.get("ok") is True and type(state.get("state")) is dict:
        state = state["state"]
    if type(state) is not dict or not all(type(k) is str for k in state) or set(state) != {"version", "chain"}:
        return None, _fail("bad_state")
    if not _whole(state["version"], VERSION, VERSION) or type(state["chain"]) is not list:
        return None, _fail("bad_state")
    if len(state["chain"]) > MAX_CHAIN:
        return None, _fail("too_big", what="chain", limit=MAX_CHAIN)
    recs = []
    for rec in state["chain"]:
        text = _canon(rec) if type(rec) is dict and _plain(rec, 3 * MAX_NODES) else None
        if text is None:
            return None, _fail("bad_state")
        recs.append(json.loads(text))
    problems = _links(recs)
    stacks, quarantined, last = {}, [], None
    if not problems:
        stacks, quarantined, last, problems = _replay(recs)
    return {"recs": recs, "problems": problems, "stacks": stacks, "quarantined": quarantined, "last": last}, None


def _intact(state):
    loaded, err = _load(state)
    if err:
        return None, err
    if loaded["problems"]:
        return None, _fail("broken_chain", problems=loaded["problems"])
    return loaded, None


def _append(loaded, record, room=ROLLBACK_ROOM):
    """A new state: the fresh copy of the records and one more, linked to the last. Only a rollback may use the last ROLLBACK_ROOM places,
    so a chain filled with adoptions and quarantines can still be rolled back."""
    recs = loaded["recs"]
    if len(recs) >= MAX_CHAIN - room:
        return None, _fail("too_big", what="chain", limit=MAX_CHAIN - room)
    record = dict(record, seq=len(recs) + 1, prev=recs[-1]["digest"] if recs else GENESIS)
    record["digest"] = _digest(record)
    return {"version": VERSION, "chain": recs + [record]}, record


def _active(loaded):
    return {lid: stack[-1]["lesson"] for lid, stack in loaded["stacks"].items() if stack}


def _later(loaded, moment):
    return loaded["last"] is None or moment >= loaded["last"]


def _number(value):
    return (type(value) is int and -MAX_INT <= value <= MAX_INT) or (type(value) is float and math.isfinite(value))


def _checks(value):
    """The checks of a validation record (name, cases run, cases failed), in the given order, or None."""
    if type(value) is not list or not 1 <= len(value) <= MAX_CHECKS:
        return None
    out, names = [], set()
    for check in value:
        if type(check) is not dict or set(check) != {"name", "cases", "failed"}:
            return None
        name, cases, failed = check["name"], check["cases"], check["failed"]
        if type(name) is not str or not _REF.fullmatch(name) or name in names or not _whole(cases, 1, MAX_CASES) or not _whole(failed, 0, cases):
            return None
        names.add(name)
        out.append({"name": name, "cases": cases, "failed": failed})
    return out


def _validation(value, lesson):
    """The local validation record of one lesson in a normal form, or the refusal. It must name the lesson and its hash, come from this
    instance (not from the lesson's origin), have no failed case, and measure a result that went up."""
    if value is None:
        return None, _fail("no_validation")
    if type(value) is not dict or not all(type(k) is str and k in VALIDATION_FIELDS for k in value) or len(value) != len(VALIDATION_FIELDS):
        return None, _fail("bad_validation")
    if not _plain(value):
        return None, _fail("bad_validation")
    if value["lesson_id"] != lesson["id"] or value["lesson_hash"] != lesson["hash"]:
        return None, _fail("validation_mismatch")
    instance, by, at, checks = value["instance"], value["by"], _when(value["at"]), _checks(value["checks"])
    if type(instance) is not str or not _REF.fullmatch(instance) or type(by) is not str or not _ACTOR.fullmatch(by) or at is None or checks is None:
        return None, _fail("bad_validation")
    if not _number(value["before"]) or not _number(value["after"]):
        return None, _fail("bad_validation")
    if instance == lesson["provenance"]["origin"]:
        return None, _fail("not_local")
    if any(c["failed"] for c in checks):
        return None, _fail("validation_failed", failed=[c["name"] for c in checks if c["failed"]][:MAX_CHECKS])
    if not value["after"] > value["before"]:
        return None, _fail("no_improvement")
    return {"lesson_id": lesson["id"], "lesson_hash": lesson["hash"], "instance": instance, "by": by, "at": _stamp(at), "checks": checks,
            "before": value["before"], "after": value["after"]}, None


def _approval(value, lesson_id, lesson_hash, decision):
    """A person's approval of one action on one version of one lesson, in a normal form, or the refusal. The approver is a `person:` id."""
    if value is None:
        return None, _fail("no_approval")
    if type(value) is not dict or not all(type(k) is str and k in APPROVAL_FIELDS for k in value) or not _plain(value):
        return None, _fail("bad_approval")
    if any(k not in value for k in APPROVAL_FIELDS[:5]):
        return None, _fail("bad_approval")
    by, at, said = value["by"], _when(value["at"]), value["decision"]
    if type(by) is not str or not _ACTOR.fullmatch(by) or at is None or type(said) is not str or said not in DECISIONS:
        return None, _fail("bad_approval")
    if not _PERSON.fullmatch(by):
        return None, _fail("not_a_person")
    if said != decision:
        return None, _fail("wrong_decision")
    if value["lesson_id"] != lesson_id or value["lesson_hash"] != lesson_hash:
        return None, _fail("approval_mismatch")
    if ("reason" in value or decision == "rollback") and not _text(value.get("reason"), MAX_TEXT):
        return None, _fail("bad_approval")
    out = {"lesson_id": lesson_id, "lesson_hash": lesson_hash, "by": by, "at": _stamp(at), "decision": said}
    if "reason" in value:
        out["reason"] = value["reason"]
    return out, None


def _quarantine_record(lesson, reason, moment):
    """A quarantine record holds the lesson id, a hash and the reason, never the lesson's content. An id that looks private is not kept, and
    a lesson that fails the private screen keeps no hash either: a hash of short private text can be guessed back."""
    lid, digest = None, None
    if type(lesson) is dict and all(type(k) is str for k in lesson):
        if type(lesson.get("id")) is str and _ID.fullmatch(lesson["id"]) and _private(lesson["id"]) is None:
            lid = lesson["id"]
        if screen_private(lesson)["ok"]:
            digest = _sha(prooflog.canonical(lesson))
    return {"action": "quarantine", "lesson_id": lid, "lesson_hash": digest, "reason": reason, "at": _stamp(moment) if moment else None}


def _held(loaded, lesson, refusal):
    """The refusal of adopt, with the new state in which the lesson is quarantined with the refusal code as its reason. The record has no
    time: a time written in a refused validation or approval is not trusted, and a time far ahead would block every later record."""
    new, _ = _append(loaded, _quarantine_record(lesson, refusal["error"], None))
    return dict(refusal, state=new) if new else refusal


def quarantine(state, lesson, reason, at=None):
    """Record a lesson as quarantined with its reason (a refusal code, or `received`, `lowered_result` or `reported`), at the time `at`
    (ISO with a time zone) or with no time. The lesson's content is never stored. Returns the new state; the given state is not changed."""
    loaded, err = _intact(state)
    if err:
        return err
    if type(reason) is not str or reason not in REASONS:
        return _fail("bad_reason")
    moment = _when(at)
    if at is not None and moment is None:
        return _fail("bad_time")
    if moment is not None and not _later(loaded, moment):
        return _fail("out_of_order")
    new, record = _append(loaded, _quarantine_record(lesson, reason, moment))
    return {"ok": True, "state": new, "record": record} if new else record


def _gate(loaded, lesson, validation, approval):
    """Every check of an adoption after the lesson itself: (validation, approval, the version it replaces, None) or (..., the refusal)."""
    screened = screen_private({k: v for k, v in lesson.items() if k != "hash"})      # the hash was just made here: its digits are not text
    if not screened["ok"]:
        return None, None, None, screened
    checked, err = _validation(validation, lesson)
    if err:
        return None, None, None, err
    approved, err = _approval(approval, lesson["id"], lesson["hash"], "adopt")
    if err:
        return None, None, None, err
    if _when(approved["at"]) < _when(checked["at"]):
        return None, None, None, _fail("approval_before_validation")
    active = _active(loaded)
    current = active.get(lesson["id"])
    if current is not None and lesson["version"] <= current["version"]:
        return None, None, None, _fail("stale_version", current=current["version"])
    where = (lesson["kind"], lesson["target"], lesson["change"]["entry_id"])
    if current is not None and (current["kind"], current["target"], current["change"]["entry_id"]) != where:
        return None, None, None, _fail("entry_moved")
    for other_id, other in active.items():
        if other_id != lesson["id"] and other["target"] == lesson["target"] and other["change"]["entry_id"] == lesson["change"]["entry_id"]:
            return None, None, None, _fail("entry_taken", by=other_id)
    if not _later(loaded, _when(approved["at"])):
        return None, None, None, _fail("out_of_order")
    return checked, approved, current["version"] if current else None, None


def adopt(state, lesson, validation, approval):
    """Adopt one lesson at its version. It needs a valid lesson that passes the private screen, a passing local validation record for this
    lesson and hash, and the approval of a named person for this lesson and hash. Where the lesson came from is never read for the decision.
    Returns {"ok": True, "state": new state, "record": the adoption record}. A refusal of the lesson carries `state`: the new state in which
    it is quarantined with the refusal code. A state that is not intact is refused with `broken_chain` and nothing is added."""
    loaded, err = _intact(state)
    if err:
        return err
    made, err = _lesson(lesson, False)
    if err:
        return _held(loaded, lesson, err)
    checked, approved, replaces, err = _gate(loaded, made, validation, approval)
    if err:
        return _held(loaded, lesson, err)
    record = {"action": "adopt", "lesson_id": made["id"], "version": made["version"], "lesson": made, "validation": checked,
              "approval": approved, "replaces": replaces, "at": approved["at"]}
    new, record = _append(loaded, record)
    if new is None:
        return record
    return {"ok": True, "state": new, "record": record, "adopted": {"lesson_id": made["id"], "version": made["version"], "hash": made["hash"]}}


def _summary(rec):
    out = {k: rec.get(k) for k in ("seq", "action", "lesson_id", "at", "digest")}
    for key in ("version", "reason", "from_version", "restored_version"):
        if key in rec:
            out[key] = rec[key]
    return out


def history(state, head=None):
    """The chain of a state, checked: every record's seq, link and digest, then what the records say in order. With `head` (the digest of
    the last record, kept somewhere else) records removed from the end are found too. Returns "intact", the problems (the first break),
    a summary of every record, and, when intact, the lessons adopted now and the lessons quarantined."""
    loaded, err = _load(state)
    if err:
        return err
    if head is not None and (type(head) is not str or not _HEX64.fullmatch(head)):
        return _fail("bad_head")
    recs, problems = loaded["recs"], list(loaded["problems"])
    last = recs[-1]["digest"] if recs and type(recs[-1].get("digest")) is str else GENESIS
    if head is not None and not problems and last != head:
        problems.append({"code": "head_mismatch", "seq": len(recs)})
    intact = not problems
    active = []
    if intact:
        tops = sorted((stack[-1]["seq"], lid) for lid, stack in loaded["stacks"].items() if stack)
        for seq, lid in tops:
            lesson = loaded["stacks"][lid][-1]["lesson"]
            active.append({"lesson_id": lid, "version": lesson["version"], "hash": lesson["hash"], "kind": lesson["kind"],
                           "target": lesson["target"], "entry_id": lesson["change"]["entry_id"], "seq": seq})
    says = [CHAIN_NOTE]
    if not intact:
        says.insert(0, f"The chain is broken at record {problems[0]['seq']} ({problems[0]['code']}): nothing from there on can be trusted, "
                       "so no adopted lesson is shown.")
    return {"ok": True, "intact": intact, "problems": problems, "length": len(recs), "head": last, "records": [_summary(r) for r in recs],
            "active": active, "quarantined": loaded["quarantined"] if intact else [], "says": says}


def rollback(state, lesson_id, approval):
    """Roll back the adopted version of one lesson, with the approval of a named person for this lesson, its current hash and a reason.
    The version before it is restored (or none, when it was the first), a rollback record is added and every earlier record stays, so the
    trace is kept. A state that is not intact is refused with `broken_chain`."""
    loaded, err = _intact(state)
    if err:
        return err
    if type(lesson_id) is not str or not _ID.fullmatch(lesson_id):
        return _fail("bad_id")
    stack = loaded["stacks"].get(lesson_id)
    if not stack:
        return _fail("not_adopted")
    current = stack[-1]["lesson"]
    approved, err = _approval(approval, lesson_id, current["hash"], "rollback")
    if err:
        return err
    if not _later(loaded, _when(approved["at"])):
        return _fail("out_of_order")
    before = stack[-2]["lesson"] if len(stack) > 1 else None
    record = {"action": "rollback", "lesson_id": lesson_id, "from_version": current["version"], "from_hash": current["hash"],
              "restored_version": before["version"] if before else None, "restored_hash": before["hash"] if before else None,
              "approval": approved, "at": approved["at"]}
    new, record = _append(loaded, record, room=0)
    if new is None:
        return record
    restored = {"lesson_id": lesson_id, "version": before["version"], "hash": before["hash"]} if before else None
    return {"ok": True, "state": new, "record": record, "restored": restored}
