"""AI court registry and team plan (#2085, part of the nth agentic system #2079): the team is proposed from DATA, never from code.

Plain code, standard library only, no model, no network, no database. There is no list of subjects, roles of people or models in this file:
a registry (specialist templates, checkers, packs of checkers, limits) is passed in, reviewed as data in a pull request, and `plan(case, registry)`
proposes one team for one case. A new kind of expert is a new template in the registry, never new code here.

The plan is a small combinatorial problem and is solved exactly: for each claim the matching templates are ranked (shared fields, then evidence
types, then tags), then the best team is the one that covers every claim with the highest total match inside the token budget, counting each
field leader once. No two agents own the same claim and template, so work cannot overlap. Every planned spawn is then replayed through the
control rods (core/court/rods.py) so a plan can never contain an agent the rods would refuse. Every function returns a dict with "ok" and
never raises; a refusal is {"ok": False, "error": code}.
"""
import hashlib
import itertools
import json
import re
from datetime import datetime, timedelta, timezone

from core.court import rods

VERSION = 1
MAX_TEMPLATES = 200
MAX_CHECKERS = 200
MAX_PACKS = 50
MAX_ITEMS = 50
MAX_CLAIMS = 20
MAX_CANDIDATES = 4
MAX_NODES = 200_000
MAX_TEXT = 400
MAX_QUESTION = 1900             # the plan writes "[claim id] " before the question, and the rods allow 2000 characters
MAX_TOKENS = 1_000_000
MAX_CASE_TOKENS = 1_000_000_000
LEVELS = ("A", "B", "C")
CEILING = {"A": None, "B": "likely", "C": "cannot decide"}      # what a result at each level may say at most (as in specialist_cards.describe_capability)
_NAME = re.compile(r"[a-z][a-z0-9_-]{0,23}", re.ASCII)               # template and pack ids
_TAG = re.compile(r"[a-z0-9][a-z0-9_.-]{0,31}", re.ASCII)            # fields, tags, evidence types, checkers, profiles
_CLAIM = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,23}", re.ASCII)     # no point: the agent name is claim.template
_CASE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}", re.ASCII)
_INPUT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}", re.ASCII)
_TEMPLATE_KEYS = {"name", "role", "fields", "tags", "evidence_types", "checkers", "packs", "accept", "expected", "token_cap", "level", "model_profile"}
_REQUIRED_KEYS = {"name", "role", "fields", "accept", "expected", "token_cap", "level"}
_REGISTRY_KEYS = {"version", "templates", "checkers", "packs", "generic", "limits"}
_CLAIM_KEYS = {"id", "question", "fields", "tags", "evidence_types", "inputs"}
_START = datetime(2026, 1, 1, tzinfo=timezone.utc)


class _TooComplex(Exception):
    pass


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _bad(where):
    return _fail("bad_registry", where=where)


def _whole(value, low, high):
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def _text(value, high):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= high and value.isprintable()


def _items(value, pattern, high=MAX_ITEMS):
    """A list of distinct ids that match `pattern`, or None."""
    if not isinstance(value, (list, tuple)) or len(value) > high:
        return None
    if not all(isinstance(v, str) and pattern.fullmatch(v) for v in value) or len(set(value)) != len(value):
        return None
    return sorted(value)


def _worst(levels):
    return max(levels, key=LEVELS.index)


def validate_registry(registry):
    """Check a registry and return it in a normal form: {"ok": True, "registry": {...}} or {"ok": False, "error": "bad_registry", "where": path}.
    The registry holds `templates`, `checkers` (id -> {"level"}), optional `packs` (id -> checker ids), optional `generic` (the id of the template
    used for a claim nobody planned for) and optional `limits` (the rods limits and `per_claim`). It only describes; it grants nothing."""
    if not isinstance(registry, dict) or not set(registry) <= _REGISTRY_KEYS or registry.get("version") != VERSION or isinstance(registry.get("version"), bool):
        return _bad("registry")
    checkers_in, packs_in, templates_in = registry.get("checkers"), registry.get("packs", {}), registry.get("templates")
    if not isinstance(checkers_in, dict) or not 1 <= len(checkers_in) <= MAX_CHECKERS:
        return _bad("checkers")
    checkers = {}
    for cid in sorted(k for k in checkers_in if isinstance(k, str)):
        item = checkers_in[cid]
        if not _TAG.fullmatch(cid) or not isinstance(item, dict) or set(item) != {"level"} or item["level"] not in LEVELS:
            return _bad("checkers." + cid[:40])
        checkers[cid] = item["level"]
    if len(checkers) != len(checkers_in):
        return _bad("checkers")
    if not isinstance(packs_in, dict) or len(packs_in) > MAX_PACKS:
        return _bad("packs")
    packs = {}
    for pid in sorted(k for k in packs_in if isinstance(k, str)):
        members = _items(packs_in[pid], _TAG)
        if not _NAME.fullmatch(pid) or members is None or not members or any(m not in checkers for m in members):
            return _bad("packs." + pid[:40])
        packs[pid] = members
    if len(packs) != len(packs_in):
        return _bad("packs")
    if not isinstance(templates_in, dict) or not 1 <= len(templates_in) <= MAX_TEMPLATES:
        return _bad("templates")
    templates = {}
    for tid in sorted(k for k in templates_in if isinstance(k, str)):
        t, where = templates_in[tid], "templates." + tid[:40]
        if not _NAME.fullmatch(tid) or not isinstance(t, dict) or not _REQUIRED_KEYS <= set(t) <= _TEMPLATE_KEYS:
            return _bad(where)
        fields, tags, kinds = _items(t["fields"], _TAG), _items(t.get("tags", []), _TAG), _items(t.get("evidence_types", []), _TAG)
        own, used = _items(t.get("checkers", []), _TAG), _items(t.get("packs", []), _NAME)
        if not fields or tags is None or kinds is None or own is None or used is None or any(c not in checkers for c in own) or any(p not in packs for p in used):
            return _bad(where)
        effective = sorted(set(own) | {m for p in used for m in packs[p]})
        profile = t.get("model_profile")
        if (not _text(t["name"], 80) or t["role"] not in rods.ROLES or t["accept"] not in effective or not _text(t["expected"], MAX_TEXT)
                or not _whole(t["token_cap"], 1, MAX_TOKENS) or t["level"] not in LEVELS
                or not (profile is None or (isinstance(profile, str) and _TAG.fullmatch(profile)))):
            return _bad(where)
        templates[tid] = {"name": t["name"], "role": t["role"], "fields": fields, "tags": tags, "evidence_types": kinds, "checkers": effective,
                          "accept": t["accept"], "expected": t["expected"], "token_cap": t["token_cap"], "model_profile": profile,
                          "level": _worst([t["level"]] + [checkers[c] for c in effective])}
    if len(templates) != len(templates_in):
        return _bad("templates")
    generic = registry.get("generic")
    if generic is not None and (not isinstance(generic, str) or generic not in templates or templates[generic]["role"] == "leader"):
        return _bad("generic")
    raw = registry.get("limits", {})
    if not isinstance(raw, dict) or not all(isinstance(k, str) for k in raw):
        return _bad("limits")
    per_claim = raw.get("per_claim", 1)
    if not _whole(per_claim, 1, 3):
        return _bad("limits.per_claim")
    made = rods.limits(**{k: v for k, v in raw.items() if k != "per_claim"})
    if not made["ok"]:
        return _bad("limits." + str(made.get("name")))
    return {"ok": True, "registry": {"templates": templates, "checkers": checkers, "packs": packs, "generic": generic,
                                     "limits": made["limits"], "per_claim": per_claim}}


def _case(case):
    """The claims of a case in a normal form (sorted by id), or an error answer."""
    if not isinstance(case, dict) or not set(case) <= {"id", "tokens", "claims"} or not isinstance(case.get("id"), str) or not _CASE.fullmatch(case["id"]):
        return None, _fail("bad_case")
    if not _whole(case.get("tokens"), 1, MAX_CASE_TOKENS):
        return None, _fail("bad_budget")
    raw = case.get("claims")
    if not isinstance(raw, (list, tuple)) or not raw:
        return None, _fail("bad_claims")
    if len(raw) > MAX_CLAIMS:
        return None, _fail("too_many_claims", limit=MAX_CLAIMS)
    claims, seen = [], set()
    for c in raw:
        if not isinstance(c, dict) or not {"id", "question"} <= set(c) <= _CLAIM_KEYS or not isinstance(c["id"], str) or not _CLAIM.fullmatch(c["id"]) or c["id"] in seen:
            return None, _fail("bad_claims")
        seen.add(c["id"])
        fields, tags, kinds, inputs = (_items(c.get(k, []), p) for k, p in (("fields", _TAG), ("tags", _TAG), ("evidence_types", _TAG), ("inputs", _INPUT)))
        if None in (fields, tags, kinds, inputs) or not _text(c["question"], MAX_QUESTION):
            return None, _fail("bad_claims", claim=c["id"])
        claims.append({"id": c["id"], "question": c["question"], "fields": fields, "tags": tags, "evidence_types": kinds, "inputs": inputs})
    return sorted(claims, key=lambda c: c["id"]), None


def _candidates(claim, templates):
    """The templates that fit one claim, best first (at most MAX_CANDIDATES): a template fits when it shares a field with the claim and, if both
    list evidence types, shares one of those too. Score: 10000 per shared field, 100 per shared evidence type, 1 per shared tag."""
    found = []
    for tid in sorted(templates):
        t = templates[tid]
        if t["role"] == "leader":
            continue
        fields = sorted(set(claim["fields"]) & set(t["fields"]))
        kinds = sorted(set(claim["evidence_types"]) & set(t["evidence_types"]))
        if not fields or (claim["evidence_types"] and t["evidence_types"] and not kinds):
            continue
        tags = sorted(set(claim["tags"]) & set(t["tags"]))
        found.append({"template": tid, "score": 10000 * len(fields) + 100 * len(kinds) + len(tags), "fields": fields, "evidence_types": kinds,
                      "tags": tags, "generic": False})
    found.sort(key=lambda c: -c["score"])            # a stable sort over the sorted ids: equal scores keep the earlier template id first
    return found[:MAX_CANDIDATES]


def _leader_for(field, templates):
    return next((tid for tid in sorted(templates) if templates[tid]["role"] == "leader" and field in templates[tid]["fields"]), None)


def _solve(options, budget, templates):
    """Exact search: choose one option (a combination of candidates) per claim to maximise the total score, then minimise the tokens; a leader's
    tokens count once however many specialists it holds. Returns the chosen option indexes, or None when nothing fits the budget."""
    best = {"key": None, "pick": None}
    nodes = [0]
    suffix = [0] * (len(options) + 1)
    for i in range(len(options) - 1, -1, -1):
        suffix[i] = suffix[i + 1] + max(o["score"] for o in options[i])

    def walk(i, score, spent, leaders, pick):
        nodes[0] += 1
        if nodes[0] > MAX_NODES:
            raise _TooComplex()
        if spent > budget:
            return
        if i == len(options):
            key = (score, -spent)
            if best["key"] is None or key > best["key"]:
                best["key"], best["pick"] = key, list(pick)
            return
        if best["key"] is not None and score + suffix[i] < best["key"][0]:
            return
        for n, option in enumerate(options[i]):
            extra = option["tokens"] + sum(templates[l]["token_cap"] for l in option["leaders"] if l not in leaders)
            walk(i + 1, score + option["score"], spent + extra, leaders | option["leaders"], pick + [n])

    walk(0, 0, 0, frozenset(), [])
    return best["pick"]


def _replay(agents, templates, lim):
    """Admit every planned agent, in order, through the control rods. Time and rate are run-time rules, so the replay spaces the spawns out
    and lifts the time ceiling; every other rod (depth, width, live, total, tokens, duplicates, recursion, parents) is checked as written."""
    roles = {tid: t["role"] for tid, t in templates.items()}
    loose = dict(lim, max_seconds=rods.HIGHEST["max_seconds"])
    step, records = 60 // lim["spawn_per_minute"] + 1, []
    for n, a in enumerate(agents):
        request = {k: a[k] for k in ("agent", "parent", "template", "package", "question", "inputs", "expected", "accept", "tokens")}
        moment = (_START + timedelta(seconds=n * step)).isoformat()
        out = rods.admit_spawn(records, request, loose, roles, moment)
        if not out["ok"]:
            return _fail("rods_refused", agent=a["agent"], codes=out.get("codes", [out["error"]]))
        records.append({"seq": n + 1, "kind": "spawn", "agent": "orchestrator", "tokens": a["tokens"], "at": moment,
                        "payload": rods.spawn_payload(request)["payload"]})
    return None


def plan(case, registry):
    """Propose one team for one case from a registry: {"ok": True, "plan": {...}} or {"ok": False, "error": code}.
    `case` is {"id", "tokens", "claims": [{"id", "question", "fields", "tags", "evidence_types", "inputs"}]}; claims are taken in id order, so the
    same inputs always give the same plan. The plan lists the agents in the order they are started (leaders first), each as a rods request plus
    the claims it owns, its capability level and the highest word its result may use, and why it was chosen."""
    reg = validate_registry(registry)
    if not reg["ok"]:
        return reg
    reg = reg["registry"]
    claims, err = _case(case)
    if err:
        return err
    templates, lim, k = reg["templates"], reg["limits"], reg["per_claim"]
    options, cands = [], []
    for claim in claims:
        found = _candidates(claim, templates)
        if not found:
            if reg["generic"] is None:
                return _fail("no_generic", claim=claim["id"])
            found = [{"template": reg["generic"], "score": 0, "fields": [], "evidence_types": [], "tags": [], "generic": True}]
        cands.append(found)
        need, row = min(k, len(found)), []
        for combo in itertools.combinations(range(len(found)), need):
            chosen = [found[i] for i in combo]
            row.append({"combo": combo, "score": sum(c["score"] for c in chosen), "tokens": sum(templates[c["template"]]["token_cap"] for c in chosen),
                        "leaders": frozenset(l for l in (_leader_for(c["fields"][0], templates) if c["fields"] else None for c in chosen) if l)})
        options.append(row)
    try:
        pick = _solve(options, case["tokens"], templates)
    except _TooComplex:
        return _fail("too_complex", limit=MAX_NODES)
    if pick is None:
        least = sum(min(o["tokens"] for o in row) for row in options)
        return _fail("over_budget", case_tokens=case["tokens"], at_least=least)
    leaders, specialists, owned = {}, [], {}
    for claim, found, row, n in zip(claims, cands, options, pick):
        for i in row[n]["combo"]:
            c = found[i]
            leader = _leader_for(c["fields"][0], templates) if c["fields"] else None
            specialists.append((claim, c, leader))
            if leader:
                leaders.setdefault(leader, []).append(claim)
    agents = []
    for lid in sorted(leaders):
        t, held = templates[lid], leaders[lid]
        ids = sorted({c["id"] for c in held})
        agents.append({"agent": "lead." + lid, "parent": "orchestrator", "template": lid, "package": "pkg." + lid,
                       "question": "Lead the work on claims " + ", ".join(ids), "inputs": sorted({i for c in held for i in c["inputs"]})[:MAX_ITEMS],
                       "expected": t["expected"], "accept": t["accept"], "tokens": t["token_cap"], "claims": ids, "role": "leader", "level": t["level"],
                       "ceiling": CEILING[t["level"]], "generic": False, "model_profile": t["model_profile"],
                       "reason": {"fields": [], "evidence_types": [], "tags": [], "score": 0}})
    for claim, c, leader in sorted(specialists, key=lambda s: (s[0]["id"], s[1]["template"])):
        t = templates[c["template"]]
        level = _worst([t["level"], "B"]) if c["generic"] else t["level"]
        agents.append({"agent": claim["id"] + "." + c["template"], "parent": "lead." + leader if leader else "orchestrator",
                       "template": c["template"], "package": "pkg." + leader if leader else "pkg." + claim["id"] + "." + c["template"],
                       "question": "[" + claim["id"] + "] " + claim["question"], "inputs": list(claim["inputs"]), "expected": t["expected"],
                       "accept": t["accept"], "tokens": t["token_cap"], "claims": [claim["id"]], "role": t["role"], "level": level,
                       "ceiling": CEILING[level], "generic": c["generic"], "model_profile": t["model_profile"],
                       "reason": {"fields": c["fields"], "evidence_types": c["evidence_types"], "tags": c["tags"], "score": c["score"]}})
    refused = _replay(agents, templates, lim)
    if refused:
        return refused
    planned = sum(a["tokens"] for a in agents)           # the replay above already counts these tokens against `max_tokens`, one agent at a time
    out = {"case": case["id"], "case_tokens": case["tokens"], "planned_tokens": planned, "agents": agents,
           "claims": {c["id"]: [a["agent"] for a in agents if c["id"] in a["claims"] and a["role"] != "leader"] for c in claims},
           "unmatched": sorted(c["id"] for c, f in zip(claims, cands) if f[0]["generic"])}
    out["digest"] = hashlib.sha256(json.dumps(out, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()
    return {"ok": True, "plan": out}


def spawn_request(agent):
    """The control-rods request of one planned agent (what `rods.admit_spawn` is asked), or None if `agent` is not an entry of a plan."""
    keys = ("agent", "parent", "template", "package", "question", "inputs", "expected", "accept", "tokens")
    if not isinstance(agent, dict) or not all(k in agent for k in keys):
        return None
    return {k: agent[k] for k in keys}
