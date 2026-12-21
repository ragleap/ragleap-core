"""Model selection, fallback order and key pool bookkeeping (#2080 part 1, part of #2079).

Plain code, standard library only: no network, no model call, no secrets. Keys appear only as REFERENCE NAMES; the caller
turns a name into a key. Model names, the capability table, profiles and fallback rules are data passed in. The clock is
passed in. Functions return a dict with "ok" and a refusal is {"ok": False, "error": code}.
"""
import re

VERSION = 1
MAX_ITEMS = 100
ERRORS = ("rate_limit", "auth", "timeout", "outage", "bad_output", "refusal")
ACTIONS = ("other_key", "other_model", "other_profile")
_NAME = re.compile(r"[a-z0-9][a-z0-9_.:-]{0,47}", re.ASCII)
_MODEL_KEYS = {"provider", "model", "family", "context_window", "tool_use", "reasoning", "cost", "latency", "local",
               "needs_key", "entered"}
_TOP_KEYS = {"version", "models", "profiles", "tasks", "rules", "fallback_profiles", "cooldown_seconds"}


def _fail(code, **more):
    return {"ok": False, "error": code, **more}


def _name(value):
    return isinstance(value, str) and _NAME.fullmatch(value) is not None


def _names(value):
    return isinstance(value, list) and len(value) <= MAX_ITEMS and all(map(_name, value)) and len(set(value)) == len(value)


def _number(value, low, high):
    return type(value) is int and low <= value <= high


def _table(value):
    return isinstance(value, dict) and len(value) <= MAX_ITEMS and all(map(_name, value))


def validate_config(config):
    """Check the whole configuration. Returns {"ok": True} or a refusal naming the first bad part (never its value)."""
    def bad(where):
        return _fail("bad_config", where=where)
    if not isinstance(config, dict) or set(config) - _TOP_KEYS or config.get("version") != VERSION:
        return bad("top")
    models, profiles = config.get("models"), config.get("profiles", {})
    tasks, rules = config.get("tasks"), config.get("rules", {})
    if not _table(models) or not models:
        return bad("models")
    for mid, m in models.items():
        if not (isinstance(m, dict) and set(m) == _MODEL_KEYS and _name(m["provider"]) and _name(m["family"])
                and isinstance(m["model"], str) and 0 < len(m["model"]) <= 200
                and _number(m["context_window"], 1, 10**9) and all(_number(m[k], 1, 3) for k in ("reasoning", "cost", "latency"))
                and all(type(m[k]) is bool for k in ("tool_use", "local", "needs_key"))
                and isinstance(m["entered"], str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", m["entered"])):
            return bad("models." + mid)
    if not _table(profiles):
        return bad("profiles")
    for pname, entries in profiles.items():
        if not (isinstance(entries, list) and 0 < len(entries) <= MAX_ITEMS):
            return bad("profiles." + pname)
        for e in entries:
            if not (isinstance(e, dict) and not set(e) - {"model", "keys"} and isinstance(e.get("model"), str)
                    and e["model"] in models and ("keys" not in e or _names(e["keys"]))):
                return bad("profiles." + pname)
    if not _table(tasks) or not tasks:
        return bad("tasks")
    for tname, t in tasks.items():
        if not (isinstance(t, dict) and not set(t) - {"profile", "min_reasoning", "tool_use", "no_model"}
                and ("profile" not in t or _name(t["profile"])) and _number(t.get("min_reasoning", 1), 1, 3)
                and type(t.get("tool_use", False)) is bool and type(t.get("no_model", False)) is bool):
            return bad("tasks." + tname)
    if not (isinstance(rules, dict) and not set(rules) - set(ERRORS)
            and all(isinstance(a, list) and all(x in ACTIONS for x in a) for a in rules.values())):
        return bad("rules")
    fallback = config.get("fallback_profiles", [])
    if not (_names(fallback) and all(p in profiles for p in fallback)):
        return bad("fallback_profiles")
    if not _number(config.get("cooldown_seconds", 60), 1, 86400):
        return bad("cooldown_seconds")
    return {"ok": True}


def _valid_tenant(tenant):
    return (isinstance(tenant, dict) and _names(tenant.get("models")) and _table(tenant.get("keys", {}))
            and all(map(_names, tenant.get("keys", {}).values())))


def record(health, provider, key_ref, outcome, now, cooldown_seconds):
    """A NEW health table after one call. outcome is "ok" or an error class. An auth error marks the key bad; a rate limit
    cools it down; other errors only remember when it failed."""
    if outcome != "ok" and outcome not in ERRORS:
        raise ValueError("unknown outcome")
    out = {k: dict(v) for k, v in health.items()}
    if key_ref is None or outcome in ("bad_output", "refusal"):
        return out                                  # not the key's fault
    entry = out.setdefault(provider + "/" + key_ref, {"bad": False, "failed_at": None, "until": None})
    if outcome == "ok":
        entry["until"] = None
        return out
    entry["failed_at"] = now
    if outcome == "auth":
        entry["bad"] = True
    elif outcome == "rate_limit":
        entry["until"] = now + cooldown_seconds
    return out


def bad_keys(health):
    """The keys to report to the operator, as provider/reference names."""
    return sorted(k for k, v in health.items() if v["bad"])


def _keys(health, provider, refs, now):
    """Usable keys, never-failed first, then the one that failed longest ago."""
    usable = []
    for position, ref in enumerate(refs):
        h = health.get(provider + "/" + ref)
        if h and (h["bad"] or (h["until"] is not None and now < h["until"])):
            continue
        failed = h["failed_at"] if h else None
        usable.append((failed is not None, failed or 0, position, ref))
    return [u[-1] for u in sorted(usable)]


def candidates(config, task, tenant, health, now, profile=None, local_only=False, avoid_family=None):
    """The ordered list of (profile, model, key reference) that may be used for this task, with the reason."""
    checked = validate_config(config)
    if not checked["ok"]:
        return checked
    if not isinstance(task, str) or task not in config["tasks"]:
        return _fail("unknown_task")
    if not _valid_tenant(tenant) or type(local_only) is not bool:
        return _fail("bad_request")
    spec = config["tasks"][task]
    if spec.get("no_model"):
        return {"ok": True, "candidates": [], "no_model": True, "reason": "this task is done by code, not by a model"}
    models, profiles = config["models"], config.get("profiles", {})
    wanted = profile if profile is not None else spec.get("profile")
    if profile is not None and (not isinstance(profile, str) or profile not in profiles):
        return _fail("unknown_profile")
    if wanted in profiles:
        chain = [wanted] + [p for p in config.get("fallback_profiles", []) if p != wanted]
        groups = [(p, profiles[p]) for p in chain]
        why = ("profile chosen by the user" if profile is not None else "profile set for this task")
    else:                                           # auto: cheapest and fastest model that meets the needs
        order = sorted(models, key=lambda i: (models[i]["cost"], models[i]["latency"], i))
        groups = [("auto", [{"model": i} for i in order])]
        why = "automatic: cheapest and fastest model that meets the task needs"
    out, seen = [], set()
    for pname, entries in groups:
        for e in entries:
            mid = e["model"]
            m = models[mid]
            if mid not in tenant["models"] or (local_only and not m["local"]):
                continue
            # a profile the user named is obeyed; capability needs apply to every other choice
            if profile is None and (m["reasoning"] < spec.get("min_reasoning", 1) or (spec.get("tool_use") and not m["tool_use"])):
                continue
            if m["needs_key"]:
                own = tenant.get("keys", {}).get(m["provider"], [])
                refs = _keys(health, m["provider"], [r for r in own if "keys" not in e or r in e["keys"]], now)
            else:
                refs = [None]
            for ref in refs:
                if (mid, ref) not in seen:
                    seen.add((mid, ref))
                    out.append({"profile": pname, "model_id": mid, "provider": m["provider"], "model": m["model"],
                                "family": m["family"], "key_ref": ref})
    if not out:
        return _fail("no_usable_model")
    if avoid_family is not None and any(c["family"] != avoid_family for c in out):
        out.sort(key=lambda c: c["family"] == avoid_family)         # stable: a preference, not a ban
        why += "; a different model family is preferred for this check"
    return {"ok": True, "candidates": out, "no_model": False, "reason": why}


def next_choice(config, choices, failed, error, tried):
    """After `failed` ended with `error`, the next of `choices` the rule table allows. `tried` lists (model_id, key_ref)
    already used. The order of the rule's actions is the order they are tried."""
    if error not in ERRORS:
        return _fail("unknown_error")
    used = {tuple(t) for t in tried} | {(failed["model_id"], failed["key_ref"])}
    left = [c for c in choices if (c["model_id"], c["key_ref"]) not in used]
    if error in ("rate_limit", "auth"):             # that key just failed: do not use it again with another model
        left = [c for c in left if failed["key_ref"] is None
                or (c["provider"], c["key_ref"]) != (failed["provider"], failed["key_ref"])]
    match = {"other_key": lambda c: c["model_id"] == failed["model_id"],
             "other_model": lambda c: c["profile"] == failed["profile"] and c["model_id"] != failed["model_id"],
             "other_profile": lambda c: c["profile"] != failed["profile"]}
    for action in config.get("rules", {}).get(error, []):
        for c in left:
            if match[action](c):
                return {"ok": True, "choice": c, "action": action}
    return _fail("no_fallback")
