"""AI court domain profiles (#2198, part of the nth agentic system #2079, the registry #2085 and any-subject mode #2001): what a job in a field
may produce, what is never done automatically, who must sign off, the hard limits and the words a result may never use.

A profile is DATA reviewed in a pull request; this module names no field, subject, organisation or model, and it is not advice of any kind.
Hard limits are set outside the model: the caller supplies the platform ceilings, and a profile may only tighten a ceiling, never raise it.

Plain code, standard library only, no model, no network, no database, no clock and no randomness. Every function returns a dict with "ok"
and never raises; a refusal is {"ok": False, "error": code}. Outside values are checked by exact type before they are compared, hashed or
sorted, so caller keys of mixed types are never sorted.
"""
import re
import unicodedata

VERSION = 1
MAX_ROLES = 20
MAX_KINDS = 50
MAX_NEVER = 50
MAX_LIMITS = 50
MAX_FORBIDDEN = 200
MAX_PHRASE = 80
MAX_TEXT = 100_000
MAX_SIGNOFFS = 20
MAX_KEEP_DAYS = 3650
MAX_VALUE = 10 ** 15
MAX_NAME = 80
FIELDS = ("version", "id", "name", "roles", "outputs", "never_automatic", "limits", "data", "forbidden")
DATA_FIELDS = ("private", "keep_days", "share_outside")
_ID = re.compile(r"[a-z][a-z0-9_-]{0,39}", re.ASCII)
_LISTS = (list, tuple)


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _is_id(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _whole(value, low, high):
    return type(value) is int and low <= value <= high


def _text(value, high):
    return type(value) is str and bool(value.strip()) and len(value) <= high and value.isprintable()


def _ids(value, high):
    """A sorted list of distinct ids, or a refusal code. Every item is checked to be text before it is hashed or sorted."""
    if type(value) not in _LISTS:
        return None, "bad"
    if len(value) > high:
        return None, "too_big"
    if not all(_is_id(v) for v in value) or len(set(value)) != len(value):
        return None, "bad"
    return sorted(value), None


def _fold(text):
    """NFKC, lower case folded, invisible format characters removed and runs of white space collapsed to one space."""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    return " ".join(text.split())


def _word_char(c):
    return c.isalnum() or c == "_"


def _unwrap(profile):
    if type(profile) is dict and profile.get("ok") is True and type(profile.get("profile")) is dict:
        return profile["profile"]
    return profile


def _roles_and_outputs(profile):
    roles, why = _ids(profile["roles"], MAX_ROLES)
    if why:
        return None, None, _fail("too_big", what="roles", limit=MAX_ROLES) if why == "too_big" else _fail("bad_roles")
    raw = profile["outputs"]
    if type(raw) is not dict or not raw:
        return None, None, _fail("bad_outputs")
    if len(raw) > MAX_KINDS:
        return None, None, _fail("too_big", what="outputs", limit=MAX_KINDS)
    if not all(_is_id(k) for k in raw):
        return None, None, _fail("bad_outputs")
    outputs = {}
    for kind in sorted(raw):
        need, why = _ids(raw[kind], MAX_ROLES)
        if why:
            return None, None, _fail("bad_outputs", kind=kind)
        lacking = [r for r in need if r not in roles]
        if lacking:
            return None, None, _fail("unknown_role", kind=kind, role=lacking[0])
        outputs[kind] = need
    return roles, outputs, None


def _never(profile, outputs):
    never, why = _ids(profile["never_automatic"], MAX_NEVER)
    if why:
        return None, _fail("too_big", what="never_automatic", limit=MAX_NEVER) if why == "too_big" else _fail("bad_never_automatic")
    for action in never:
        if action in outputs and not outputs[action]:
            return None, _fail("empty_signoff", kind=action)
    return never, None


def _numbers(raw, code, what):
    """A dictionary from limit name to a whole number from 0 to MAX_VALUE, keyed in sorted order, or a refusal."""
    if type(raw) is not dict:
        return None, _fail(code)
    if len(raw) > MAX_LIMITS:
        return None, _fail("too_big", what=what, limit=MAX_LIMITS)
    if not all(_is_id(k) for k in raw):
        return None, _fail(code)
    out = {}
    for name in sorted(raw):
        if not _whole(raw[name], 0, MAX_VALUE):
            return None, _fail(code, limit=name)
        out[name] = raw[name]
    return out, None


def _data(raw):
    if type(raw) is not dict or not all(type(k) is str and k in DATA_FIELDS for k in raw) or len(raw) != len(DATA_FIELDS):
        return None, _fail("bad_data")
    if type(raw["private"]) is not bool or type(raw["share_outside"]) is not bool or not _whole(raw["keep_days"], 0, MAX_KEEP_DAYS):
        return None, _fail("bad_data")
    return {k: raw[k] for k in DATA_FIELDS}, None


def _forbidden(raw):
    """The phrases in their folded form, sorted, or a refusal."""
    if type(raw) not in _LISTS:
        return None, _fail("bad_forbidden")
    if len(raw) > MAX_FORBIDDEN:
        return None, _fail("too_big", what="forbidden", limit=MAX_FORBIDDEN)
    seen = []
    for index, phrase in enumerate(raw):
        if not _text(phrase, MAX_TEXT):
            return None, _fail("bad_forbidden", index=index)
        folded = _fold(phrase)
        if not folded or len(folded) > MAX_PHRASE or not any(_word_char(c) for c in folded) or folded in seen:
            return None, _fail("bad_forbidden", index=index)
        seen.append(folded)
    return sorted(seen), None


def _shape(profile):
    """The profile in its normal form, checked for its format and the rules between fields but not against the ceilings."""
    profile = _unwrap(profile)
    if type(profile) is not dict:
        return None, _fail("bad_profile")
    for key in profile:
        if type(key) is not str or key not in FIELDS:
            return None, _fail("unknown_field", field=key[:40] if type(key) is str else "?")
    for key in FIELDS:
        if key not in profile:
            return None, _fail("missing_field", field=key)
    if type(profile["version"]) is not int or profile["version"] != VERSION:
        return None, _fail("bad_version")
    if not _is_id(profile["id"]):
        return None, _fail("bad_id")
    if not _text(profile["name"], MAX_NAME):
        return None, _fail("bad_name")
    roles, outputs, err = _roles_and_outputs(profile)
    if err:
        return None, err
    never, err = _never(profile, outputs)
    if err:
        return None, err
    limits, err = _numbers(profile["limits"], "bad_limits", "limits")
    if err:
        return None, err
    data, err = _data(profile["data"])
    if err:
        return None, err
    forbidden, err = _forbidden(profile["forbidden"])
    if err:
        return None, err
    return {"version": VERSION, "id": profile["id"], "name": profile["name"], "roles": roles, "outputs": outputs, "never_automatic": never,
            "limits": limits, "data": data, "forbidden": forbidden}, None


def _checked(profile, ceilings):
    """The normal profile and the ceilings, with every profile limit at or under its ceiling, or a refusal."""
    shaped, err = _shape(profile)
    if err:
        return None, None, err
    ceil, err = _numbers(ceilings, "bad_ceilings", "ceilings")
    if err:
        return None, None, err
    for name, value in shaped["limits"].items():
        if name not in ceil:
            return None, None, _fail("unknown_limit", limit=name)
        if not value <= ceil[name]:
            return None, None, _fail("lifts_hard_limit", limit=name, value=value, ceiling=ceil[name])
    return shaped, ceil, None


def validate_profile(profile, ceilings):
    """Check a domain profile: its format, the rules between its fields, and every hard limit against the platform ceiling the caller
    supplies. A limit above its ceiling is refused with `lifts_hard_limit` naming the limit; a limit with no ceiling with `unknown_limit`.
    Answers {"ok": True, "profile": {...}} in a normal form. `profile` may also be the answer of an earlier call."""
    shaped, _, err = _checked(profile, ceilings)
    if err:
        return err
    return {"ok": True, "profile": shaped}


SCREEN = "The forbidden word check is a screen, not a guarantee: a person still reads a result before it leaves the court."


def _find(text, phrase):
    """True when the folded phrase is in the folded text as whole words: no letter, digit or `_` right before or after it."""
    start = text.find(phrase)
    while start != -1:
        end = start + len(phrase)
        if (start == 0 or not _word_char(text[start - 1])) and (end == len(text) or not _word_char(text[end])):
            return True
        start = text.find(phrase, start + 1)
    return False


def _signoffs(value, roles):
    if type(value) not in (list, tuple, set, frozenset):
        return None, _fail("bad_signoffs")
    if len(value) > MAX_SIGNOFFS:
        return None, _fail("too_big", what="signoffs", limit=MAX_SIGNOFFS)
    if not all(_is_id(v) for v in value):
        return None, _fail("bad_signoffs")
    signed = sorted(set(value))
    unknown = [r for r in signed if r not in roles]
    if unknown:
        return None, _fail("unknown_role", role=unknown[0])
    return signed, None


def check_output(profile, output_kind, text, signoffs):
    """Check one result before it leaves the court: the output kind must be allowed (`output_not_allowed`), the text must hold no forbidden
    phrase (`forbidden_word`, case-insensitive and whole words only) and every role the kind needs must have signed off (`missing_signoff`).
    The word check is a screen, not a guarantee. No ceilings are given here, so the hard limits are not checked: load a profile once with
    `validate_profile`; its answer is taken here too."""
    shaped, err = _shape(profile)
    if err:
        return err
    if not _is_id(output_kind):
        return _fail("bad_kind")
    if type(text) is not str:
        return _fail("bad_text")
    if len(text) > MAX_TEXT:
        return _fail("too_big", what="text", limit=MAX_TEXT)
    signed, err = _signoffs(signoffs, shaped["roles"])
    if err:
        return err
    if output_kind not in shaped["outputs"]:
        return _fail("output_not_allowed", kind=output_kind)
    folded = _fold(text)
    for phrase in shaped["forbidden"]:
        if _find(folded, phrase):
            return _fail("forbidden_word", kind=output_kind, phrase=phrase)
    missing = [r for r in shaped["outputs"][output_kind] if r not in signed]
    if missing:
        return _fail("missing_signoff", kind=output_kind, missing=missing)
    return {"ok": True, "kind": output_kind, "signed": shaped["outputs"][output_kind], "screen": SCREEN}


def effective_limits(profile, ceilings):
    """The hard limits that apply under a profile: for every ceiling, the lower of the profile's limit and the ceiling, or the ceiling itself
    when the profile sets none. Never higher than a ceiling. A profile that lifts a limit is refused, not cut down, so the attempt is seen.
    `tightened` names the limits the profile set below their ceiling."""
    shaped, ceil, err = _checked(profile, ceilings)
    if err:
        return err
    out, tightened = {}, []
    for name, top in ceil.items():
        value = min(shaped["limits"].get(name, top), top)
        if value < top:
            tightened.append(name)
        out[name] = value
    return {"ok": True, "limits": out, "tightened": tightened}
