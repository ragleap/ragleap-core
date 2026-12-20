"""AI court strategy ladder (#2157, part of the nth agentic system #2079, the method #2058 and the registry #2085): when the court is stuck, try
a different method from the registry instead of the same one again.

Free to think, strict to claim. Choosing a new strategy needs no person's permission, but it changes nothing else: the control rods
(core/court/rods.py) still cap agents, tokens and time, a strategy can only use what is already registered, and an idea becomes a claim only
through the proof gates. A strategy makes hypotheses; it never replaces a check.

Strategies are registry DATA, never code: a new strategy is a pull request that adds a record. Plain code, standard library only, no model, no
network, no database, no clock and no randomness. The stuck signals and the strategies already tried are DERIVED from proof log records
(`prooflog.read(case_id)["records"]`), so a restart gives the same answer. Nothing here writes: an answer carries "entries" (one `note` record)
and the caller appends them to the log, as with crossexam.py. Every function returns a dict with "ok" and never raises; a refusal is
{"ok": False, "error": code}. Outside values are checked by exact type, and caller keys of mixed types are never sorted.
"""
import re

from core.court import crossexam, rods

VERSION = 1
MAX_RECORDS = rods.MAX_RECORDS
MAX_STRATEGIES = 100
MAX_NEEDS = 20                  # ids of one kind that one strategy needs
MAX_REGISTERED = 1000           # ids of one kind that are registered
MAX_USES = 3
MAX_NAME = 80
MAX_TEXT = 400
MAX_SHOWN = 20                  # items of one list in an answer or a note
MAX_TRIED = 50
MAX_CHECKED = 200               # live agents and packages whose progress is checked through the rods
MAX_DEPTH = 8                   # nesting of one record field, as in the proof log
MAX_NODES = 10_000              # values inside one record field
MAX_CUT = 300                   # characters of one recorded text that an answer repeats
REPEATED = 2                    # "cannot decide" verdicts that make the signal repeated_cannot_decide
COSTS = ("cheap", "medium", "expensive")
CHANGES = ("question", "split", "team", "evidence")
SIGNALS = ("no_gain", "failed_checks", "stop_splitting", "unanswered_at_limit", "repeated_cannot_decide")
NEED_KINDS = ("templates", "checkers", "packs", "model_profiles", "evidence_types")
STOPS = ("case_paused", "case_stopped", "fuse", "over_budget", "out_of_time")
SKIPS = ("needs_not_registered", "no_fit", "used_up", "tried_on_these_signals")
FIELDS = ("id", "name", "text", "changes", "cost", "needs", "fits", "max_uses")
REQUIRED = ("id", "name", "changes", "cost", "fits")
_ID = re.compile(r"[a-z][a-z0-9_-]{0,39}", re.ASCII)
_NEED = re.compile(r"[a-z0-9][a-z0-9_.-]{0,31}", re.ASCII)


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _whole(value, low, high):
    return type(value) is int and low <= value <= high


def _text(value, high):
    return type(value) is str and bool(value.strip()) and len(value) <= high and value.isprintable()


def _words(value, allowed):
    """A non-empty list of distinct words from `allowed`, in the order of `allowed`, or None."""
    if type(value) not in (list, tuple) or not value or len(value) > len(allowed):
        return None
    if not all(type(v) is str and v in allowed for v in value) or len(set(value)) != len(value):
        return None
    return [w for w in allowed if w in value]


def _ids(value, high):
    """A list of distinct need ids, sorted (they are all plain text by then), or None."""
    if type(value) not in (list, tuple, set, frozenset) or len(value) > high:
        return None
    if not all(type(v) is str and _NEED.fullmatch(v) for v in value) or len(set(value)) != len(value):
        return None
    return sorted(value)


def _registered(value):
    """kind -> set of ids that the deployment has registered, or None."""
    if type(value) is not dict or not all(type(k) is str and k in NEED_KINDS for k in value):
        return None
    out = {}
    for kind in NEED_KINDS:
        ids = _ids(value.get(kind, ()), MAX_REGISTERED)
        if ids is None:
            return None
        out[kind] = set(ids)
    return out


def _plain(value):
    """True for a value the proof log can hold (JSON types by exact type, text keys, at most MAX_DEPTH deep and MAX_NODES items), checked
    without recursion. A record field that is not plain is dropped before any other module reads it: the log never holds one."""
    stack, seen = [(value, 1)], 0
    while stack:
        item, depth = stack.pop()
        seen += 1
        if seen > MAX_NODES or (type(item) in (dict, list) and depth > MAX_DEPTH):
            return False
        if type(item) is dict:
            if not all(type(k) is str for k in item):
                return False
            stack.extend((v, depth + 1) for v in item.values())
        elif type(item) is list:
            stack.extend((v, depth + 1) for v in item)
        elif type(item) not in (str, int, float, bool) and item is not None:
            return False
    return True


def _records(records):
    if type(records) not in (list, tuple):
        return None, _fail("bad_records")
    if len(records) > MAX_RECORDS:
        return None, _fail("too_big", what="records", limit=MAX_RECORDS)
    if not all(type(r) is dict for r in records):
        return None, _fail("bad_records")
    return [{k: v for k, v in r.items() if type(k) is str and _plain(v)} for r in records], None


def _limits(value):
    """The rods limits, in the forms rods.py takes: None (the defaults), a plain dict, or the whole answer of rods.limits(). Only read here."""
    if value is None:
        return rods.limits()["limits"], None
    if type(value) is dict and value.get("ok") is True and type(value.get("limits")) is dict:
        value = value["limits"]
    if type(value) is not dict or not all(type(k) is str for k in value):
        return None, _fail("bad_limits")
    made = rods.limits(**value)
    return (made["limits"], None) if made["ok"] else (None, made)


def _payload(rec):
    pay = rec.get("payload")
    return pay if type(pay) is dict else {}


def _signals(recs, lim):
    """signal -> what shows it (agent names, package names, question ids or a count), read from the records only."""
    found = {s: [] for s in SIGNALS}
    state = rods.live_state(recs)
    agents = state["agents"] if state["ok"] else {}
    live = [n for n, a in agents.items() if a["status"] == "live"]
    unchecked = max(0, len(live) - MAX_CHECKED)
    for name in live[:MAX_CHECKED]:
        said = rods.check_progress(recs, name, lim)
        if said["ok"] and said["action"] == "stop" and said["reason"] in ("no_gain", "failed_checks"):
            found[said["reason"]].append(name)
    for rec in recs:
        pay = _payload(rec)
        who, why = pay.get("stop"), pay.get("reason")
        good = rec.get("kind") == "note" and type(who) is str and who in agents and type(why) is str and why in ("no_gain", "failed_checks")
        if good and who not in found[why]:
            found[why].append(who)
    packages = list(state["packages"]) if state["ok"] else []
    unchecked += max(0, len(packages) - MAX_CHECKED)
    for package in packages[:MAX_CHECKED]:
        said = rods.package_gain(recs, package, lim)
        if said["ok"] and said["action"] == "stop_splitting":
            found["stop_splitting"].append(package)
    cross = crossexam.state(recs)
    if cross["ok"] and cross["reason"] == "round_limit":
        found["unanswered_at_limit"] = [q["id"] for q in cross["questions"] if q["status"] == "unanswered"]
    undecided = sum(1 for r in recs if r.get("kind") == "verdict" and type(_payload(r).get("verdict")) is str and _payload(r)["verdict"] == "cannot decide")
    if undecided >= REPEATED:
        found["repeated_cannot_decide"] = [undecided]
    return found, unchecked


def stuck_signals(records, limits=None):
    """The stuck signals of a case, from its proof log records and nothing else: `no_gain` and `failed_checks` (the rods' progress rule for
    a live agent, or a `note` that stopped an agent for that reason), `stop_splitting` (the rods' package rule), `unanswered_at_limit` (a
    question of the cross-examination still unanswered when it closed at its round limit) and `repeated_cannot_decide` (at least two
    `verdict` records that say "cannot decide"). `limits` are the rods limits; they are only read."""
    recs, err = _records(records)
    if err:
        return err
    lim, err = _limits(limits)
    if err:
        return err
    found, unchecked = _signals(recs, lim)
    named = [s for s in SIGNALS if found[s]]
    return {"ok": True, "signals": named, "shown_by": {s: found[s][:MAX_SHOWN] for s in named}, "unchecked": unchecked}


def _missing(strategy, registered):
    return [f"{kind}:{i}" for kind in NEED_KINDS for i in strategy["needs"][kind] if i not in registered[kind]]


def validate_strategy(record, registered=None):
    """Check one strategy record and return it in a normal form: {"ok": True, "strategy": {...}}. With `registered` (kind -> ids the
    deployment has), a need that is not registered is refused with `unregistered_need`: a strategy cannot grant itself anything."""
    if type(record) is not dict:
        return _fail("bad_strategy")
    for key in record:
        if type(key) is not str or key not in FIELDS:
            return _fail("unknown_field", field=key[:40] if type(key) is str else "?")
    for key in REQUIRED:
        if key not in record:
            return _fail("missing_field", field=key)
    sid = record["id"]
    if type(sid) is not str or not _ID.fullmatch(sid):
        return _fail("bad_id")
    if not _text(record["name"], MAX_NAME):
        return _fail("bad_name", strategy=sid)
    if "text" in record and not _text(record["text"], MAX_TEXT):
        return _fail("bad_text", strategy=sid)
    changes, fits = _words(record["changes"], CHANGES), _words(record["fits"], SIGNALS)
    if changes is None:
        return _fail("bad_changes", strategy=sid)
    if type(record["cost"]) is not str or record["cost"] not in COSTS:
        return _fail("bad_cost", strategy=sid)
    if fits is None:
        return _fail("bad_fits", strategy=sid)
    raw = record.get("needs", {})
    if type(raw) is not dict or not all(type(k) is str and k in NEED_KINDS for k in raw):
        return _fail("bad_needs", strategy=sid)
    needs = {kind: _ids(raw.get(kind, ()), MAX_NEEDS) for kind in NEED_KINDS}
    if any(v is None for v in needs.values()):
        return _fail("bad_needs", strategy=sid)
    uses = record.get("max_uses", 1)
    if not _whole(uses, 1, MAX_USES):
        return _fail("bad_max_uses", strategy=sid)
    out = {"id": sid, "name": record["name"], "changes": changes, "cost": record["cost"], "needs": needs, "fits": fits, "max_uses": uses}
    if "text" in record:
        out["text"] = record["text"]
    if registered is not None:
        have = _registered(registered)
        if have is None:
            return _fail("bad_registered")
        lacking = _missing(out, have)
        if lacking:
            return _fail("unregistered_need", strategy=sid, need=lacking[0])
    return {"ok": True, "strategy": out}


def validate_registry(registry):
    """Check a registry of strategies: {"version": 1, "strategies": [record, ...]}. Returns the strategies in a normal form, sorted by id.
    A registry only describes; it holds no limit and no budget, and it grants nothing."""
    if type(registry) is not dict or not all(type(k) is str and k in ("version", "strategies") for k in registry):
        return _fail("bad_registry")
    if type(registry.get("version")) is not int or registry["version"] != VERSION:
        return _fail("bad_registry", where="version")
    raw = registry.get("strategies")
    if type(raw) not in (list, tuple) or not raw:
        return _fail("bad_registry", where="strategies")
    if len(raw) > MAX_STRATEGIES:
        return _fail("too_big", what="strategies", limit=MAX_STRATEGIES)
    found = {}
    for index, record in enumerate(raw):
        made = validate_strategy(record)
        if not made["ok"]:
            return _fail("bad_registry", where=f"strategies.{index}", reason=made)
        if made["strategy"]["id"] in found:
            return _fail("duplicate_strategy", strategy=made["strategy"]["id"])
        found[made["strategy"]["id"]] = made["strategy"]
    return {"ok": True, "registry": {"version": VERSION, "strategies": [found[k] for k in sorted(found)]}}

