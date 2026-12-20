"""AI court control rods (#2100, part of the nth agentic system #2079): brakes on junk, duplicate and runaway agents.

Plain code, standard library only, no model, no network, no database, nothing hard-coded about subjects, roles of people or models.
Every state is DERIVED from a list of proof log records (core/court/prooflog.py: `read(case_id)["records"]`), so a restart gives the same
answers and a test needs no database. Every function returns a dict with "ok" and never raises; a refusal is {"ok": False, "error": code}.

The rods do not depend on the agents behaving: an orchestrator asks `admit_spawn` before it starts an agent, writes the answer to the log
(`spawn_payload` for an admitted agent, `refusal_payload` for a refused one) and the next question is answered from the log again.
The defaults of every limit are only a starting point: the maintainers decide them (#1842), and an operator can lower them.
"""
import hashlib
import json
import re
import unicodedata
from datetime import datetime, timezone
from fractions import Fraction

MAX_RECORDS = 5000
MAX_TEXT = 2000
MAX_INPUTS = 50
MAX_TEMPLATES = 200
MAX_FLAGS = 20
ORCHESTRATOR = "orchestrator"
ROLES = ("leader", "specialist", "worker")
NEAR = Fraction(4, 5)
DEFAULTS = {"max_depth": 3, "max_width": 5, "max_live": 10, "max_total": 50, "max_tokens": 200_000, "max_seconds": 3600, "max_rounds": 5,
            "spawn_per_minute": 10, "progress_steps": 3, "progress_failures": 3, "min_gain": 1, "fuse_seconds": 60, "burn_per_minute": 20_000}
HIGHEST = {"max_depth": 10, "max_width": 50, "max_live": 200, "max_total": 1000, "max_tokens": 10 ** 9, "max_seconds": 10 ** 6, "max_rounds": 50,
           "spawn_per_minute": 600, "progress_steps": 100, "progress_failures": 100, "min_gain": 1000, "fuse_seconds": 3600, "burn_per_minute": 10 ** 8}
REFUSALS = ("case_paused", "case_stopped", "bad_request", "agent_exists", "unknown_template", "bad_package", "package_stopped", "parent_not_allowed",
            "no_expected_output", "no_accept_check", "duplicate", "recursion", "too_deep", "too_wide", "too_many_live", "too_many_total",
            "over_budget", "out_of_time", "spawn_rate")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}")


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def limits(**overrides):
    """The limits as data: the defaults with `overrides` on top. Every value is a whole number from 1 up to its own highest allowed value."""
    out = dict(DEFAULTS)
    for name, value in overrides.items():
        if name not in DEFAULTS:
            return _fail("unknown_limit", name=name[:40])
        if not _int(value) or not 1 <= value <= HIGHEST[name]:
            return _fail("bad_limit", name=name)
        out[name] = value
    return {"ok": True, "limits": out}


def _lim(arg):
    if arg is None:
        return dict(DEFAULTS), None
    if isinstance(arg, dict) and arg.get("ok") is True and isinstance(arg.get("limits"), dict):
        arg = arg["limits"]
    if not isinstance(arg, dict) or not all(isinstance(k, str) for k in arg):
        return None, _fail("bad_limits")
    made = limits(**arg)
    return (made["limits"], None) if made["ok"] else (None, made)


def _records(records):
    if not isinstance(records, (list, tuple)):
        return None, _fail("bad_records")
    if len(records) > MAX_RECORDS:
        return None, _fail("too_many_records")
    if not all(isinstance(r, dict) for r in records):
        return None, _fail("bad_records")
    return list(records), None


def _templates(templates):
    """name -> role. A list, tuple or set of names means every template is a specialist; a dict gives each name its role (data, not code)."""
    if isinstance(templates, (list, tuple, set, frozenset)):
        if len(templates) > MAX_TEMPLATES or not all(isinstance(n, str) for n in templates):
            return None
        templates = {n: "specialist" for n in templates}
    if not isinstance(templates, dict) or len(templates) > MAX_TEMPLATES:
        return None
    if not all(_id(n) and r in ROLES for n, r in templates.items()):
        return None
    return dict(templates)


def _when(value):
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str):
        try:
            moment = datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    if moment.tzinfo is None:
        return None
    try:
        return moment.astimezone(timezone.utc)          # one zone for every comparison: two zones near the ends of the calendar can overflow
    except (OverflowError, ValueError):
        return None


def _payload(rec):
    pay = rec.get("payload")
    if isinstance(pay, str):
        try:
            pay = json.loads(pay)
        except (ValueError, RecursionError):
            return {}
    return pay if isinstance(pay, dict) else {}


def _normal(question):
    text = " ".join(unicodedata.normalize("NFKC", question).casefold().split())
    return text.rstrip(" .?!;:,")


def _key(template, question, inputs):
    """SHA-256 of the canonical form: template + normalised question + sorted input ids."""
    form = json.dumps({"i": sorted(set(inputs)), "q": _normal(question), "t": template}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(form.encode("ascii")).hexdigest()


def _state(recs):
    agents, kids, pkg_stopped, spawn_at, burn, attempts, refused = {}, {}, set(), [], [], [], {}
    spent, ignored, first, paused, case_stopped = 0, 0, None, None, False
    for rec in recs:
        kind, pay, at, tok = rec.get("kind"), _payload(rec), _when(rec.get("at")), rec.get("tokens")
        tok = tok if _int(tok) and tok > 0 else 0
        spent += tok
        if at is not None:
            burn.append((at, tok))
            first = at if first is None else first
        if kind == "spawn":
            who, par, pkg, tpl, q, ins = pay.get("agent"), pay.get("parent"), pay.get("package"), pay.get("template"), pay.get("question"), pay.get("inputs")
            if not (_id(who) and _id(par) and _id(pkg) and isinstance(tpl, str)) or who == ORCHESTRATOR or who in agents or (par != ORCHESTRATOR and par not in agents):
                ignored += 1
                continue
            ok_key = isinstance(q, str) and isinstance(ins, list) and all(isinstance(i, str) for i in ins)
            agents[who] = {"parent": par, "template": tpl, "package": pkg, "status": "live", "key": _key(tpl, q, ins) if ok_key else None,
                           "depth": 1 if par == ORCHESTRATOR else agents[par]["depth"] + 1}
            kids[par] = kids.get(par, 0) + 1
            if at is not None:
                spawn_at.append(at)
                attempts.append(at)
        elif kind == "note":
            for word, status in (("stop", "stopped"), ("done", "done")):
                if word in pay:
                    target = agents.get(pay[word]) if isinstance(pay[word], str) else None
                    if target is not None and target["status"] == "live":
                        target["status"] = status
            if pay.get("fuse") == "pause":
                paused = "fuse"
            elif pay.get("fuse") == "resume":
                paused = None
        elif kind == "human":
            action, target, ident = pay.get("action"), pay.get("target"), pay.get("id")
            if target == "case" and action == "pause":
                paused = "human"
            elif target == "case" and action == "resume":
                paused = None
            elif target == "case" and action == "stop":
                case_stopped = True
            elif target == "package" and action == "stop" and _id(ident):
                pkg_stopped.add(ident)
                for a in agents.values():
                    if a["package"] == ident and a["status"] == "live":
                        a["status"] = "stopped"
            elif target == "agent" and action == "stop" and isinstance(ident, str) and ident in agents and agents[ident]["status"] == "live":
                agents[ident]["status"] = "stopped"
        elif kind == "refusal" and pay.get("gate") == "rods" and isinstance(pay.get("codes"), list):
            for code in pay["codes"]:
                if code in REFUSALS:
                    refused[code] = refused.get(code, 0) + 1
            if at is not None:
                attempts.append(at)
    return {"agents": agents, "kids": kids, "pkg_stopped": pkg_stopped, "spawn_at": spawn_at, "burn": burn, "attempts": attempts, "refused": refused,
            "spent": spent, "ignored": ignored, "first": first, "paused": paused, "case_stopped": case_stopped}


def _setup(records, limits_arg):
    recs, err = _records(records)
    if err:
        return None, None, err
    lim, err = _lim(limits_arg)
    if err:
        return None, None, err
    return recs, lim, None


def live_state(records):
    """What the log says now: each agent with its parent, template, package, depth and status (live, done or stopped), the children of each parent,
    each package, the totals, the tokens spent, whether the case is paused (by the fuse or a human) or stopped, and how many records were ignored."""
    recs, err = _records(records)
    if err:
        return err
    st = _state(recs)
    agents = st["agents"]
    packages = {}
    for a in agents.values():
        p = packages.setdefault(a["package"], {"agents": 0, "live": 0, "stopped": a["package"] in st["pkg_stopped"]})
        p["agents"] += 1
        p["live"] += a["status"] == "live"
    for name in st["pkg_stopped"]:
        packages.setdefault(name, {"agents": 0, "live": 0, "stopped": True})
    return {"ok": True, "agents": agents, "children": dict(st["kids"]), "packages": packages, "total": len(agents),
            "live": sum(a["status"] == "live" for a in agents.values()), "tokens": st["spent"], "paused": st["paused"] is not None,
            "pause_reason": st["paused"], "case_stopped": st["case_stopped"], "spawn_times": [t.isoformat() for t in st["spawn_at"]],
            "ignored": st["ignored"]}


def _request(req):
    """The cleaned fields of a spawn request, or None if its shape is wrong (a missing expected output or check is a different refusal)."""
    if not isinstance(req, dict):
        return None
    f = {k: req.get(k) for k in ("agent", "parent", "template", "package", "question", "inputs", "expected", "accept")}
    tokens = req.get("tokens", 0)
    for key in ("expected", "accept"):
        if f[key] is None:
            f[key] = ""
    good = (_id(f["agent"]) and _id(f["parent"]) and _id(f["package"]) and isinstance(f["template"], str) and isinstance(f["question"], str)
            and 0 < len(f["question"].strip()) and len(f["question"]) <= MAX_TEXT and isinstance(f["inputs"], (list, tuple)) and len(f["inputs"]) <= MAX_INPUTS
            and all(_id(i) for i in f["inputs"]) and isinstance(f["expected"], str) and len(f["expected"]) <= MAX_TEXT
            and isinstance(f["accept"], str) and len(f["accept"]) <= MAX_TEXT and _int(tokens) and tokens >= 0)
    if not good:
        return None
    f["inputs"], f["tokens"] = list(f["inputs"]), tokens
    return f


def _refused(codes):
    return {"ok": False, "error": "refused", "codes": sorted(codes, key=REFUSALS.index)}


def admit_spawn(records, request, limits, templates, now):
    """Answer one spawn request from the log: {"ok": True, "key", "depth"} or {"ok": False, "error": "refused", "codes": [...]} (every code that applies).
    `templates` is the registry (names, or name -> role); only the orchestrator and a live leader may spawn; `now` is an aware time."""
    recs, lim, err = _setup(records, limits)
    if err:
        return err
    tpl, moment = _templates(templates), _when(now)
    if tpl is None:
        return _fail("bad_templates")
    if moment is None:
        return _fail("bad_now")
    st = _state(recs)
    codes = []
    if st["paused"] is not None:
        codes.append("case_paused")
    if st["case_stopped"]:
        codes.append("case_stopped")
    f = _request(request)
    if f is None:
        return _refused(codes + ["bad_request"])
    agents, parent = st["agents"], f["parent"]
    if f["agent"] == ORCHESTRATOR or f["agent"] in agents:
        codes.append("agent_exists")
    if f["template"] not in tpl:
        codes.append("unknown_template")
    mother = agents.get(parent)
    if parent != ORCHESTRATOR and (mother is None or mother["status"] != "live" or tpl.get(mother["template"]) != "leader"):
        codes.append("parent_not_allowed")
    if mother is not None and f["package"] != mother["package"]:
        codes.append("bad_package")
    if f["package"] in st["pkg_stopped"]:
        codes.append("package_stopped")
    if not f["expected"].strip():
        codes.append("no_expected_output")
    if not f["accept"].strip():
        codes.append("no_accept_check")
    key = _key(f["template"], f["question"], f["inputs"])
    if any(a["key"] == key and a["status"] != "stopped" for a in agents.values()):
        codes.append("duplicate")
    cur, seen = parent, 0
    while cur in agents and seen <= len(agents):
        if agents[cur]["package"] == f["package"] and agents[cur]["template"] == f["template"]:
            codes.append("recursion")
            break
        cur, seen = agents[cur]["parent"], seen + 1
    depth = 1 if mother is None else mother["depth"] + 1
    if depth > lim["max_depth"]:
        codes.append("too_deep")
    if st["kids"].get(parent, 0) >= lim["max_width"]:
        codes.append("too_wide")
    if sum(a["status"] == "live" for a in agents.values()) >= lim["max_live"]:
        codes.append("too_many_live")
    if len(agents) >= lim["max_total"]:
        codes.append("too_many_total")
    if st["spent"] + f["tokens"] > lim["max_tokens"]:
        codes.append("over_budget")
    if st["first"] is not None and (moment - st["first"]).total_seconds() > lim["max_seconds"]:
        codes.append("out_of_time")
    if sum(1 for t in st["spawn_at"] if 0 <= (moment - t).total_seconds() < 60) >= lim["spawn_per_minute"]:
        codes.append("spawn_rate")
    return _refused(codes) if codes else {"ok": True, "key": key, "depth": depth}


def spawn_payload(request):
    """The payload of the `spawn` record for an admitted request (with its duplicate key), to be written to the log."""
    f = _request(request)
    if f is None:
        return _fail("bad_request")
    return {"ok": True, "payload": {"agent": f["agent"], "parent": f["parent"], "template": f["template"], "package": f["package"],
                                    "question": _normal(f["question"]), "inputs": sorted(set(f["inputs"])), "expected": f["expected"], "accept": f["accept"],
                                    "key": _key(f["template"], f["question"], f["inputs"])}}


def refusal_payload(request, codes):
    """The payload of the `refusal` record for a refused request (so the fuse and the counters see it)."""
    if not isinstance(codes, (list, tuple)) or not codes or not all(isinstance(c, str) and c in REFUSALS for c in codes):
        return _fail("bad_codes")
    who = request.get("agent") if isinstance(request, dict) else None
    return {"ok": True, "payload": {"gate": "rods", "subject": who if _id(who) else "", "codes": sorted(set(codes), key=REFUSALS.index)}}


def near_duplicate_flags(records, request):
    """Agents of the same template and package whose question shares at least 4/5 of its words with this one but is not the same question.
    Only a flag for a person or the orchestrator: it is never a refusal."""
    recs, err = _records(records)
    if err:
        return err
    f = _request(request)
    if f is None:
        return _fail("bad_request")
    own, key, flags = set(_normal(f["question"]).split()), _key(f["template"], f["question"], f["inputs"]), []
    for rec in recs:
        pay = _payload(rec)
        if rec.get("kind") != "spawn" or pay.get("template") != f["template"] or pay.get("package") != f["package"] or not isinstance(pay.get("question"), str):
            continue
        other = set(_normal(pay["question"]).split())
        if not own or not other or not _id(pay.get("agent")):
            continue
        same = Fraction(len(own & other), len(own | other))
        if same >= NEAR and own != other:
            flags.append({"agent": pay["agent"], "similarity": str(same)})
    return {"ok": True, "near_duplicate_flags": flags[:MAX_FLAGS], "key": key}


def _gain(rec, pay):
    kind = rec.get("kind")
    return (kind == "check" and pay.get("ok") is True) or kind == "evidence" or (kind == "note" and "answered" in pay)


def check_progress(records, agent_id, limits):
    """The progress rule for one agent: stop after `progress_failures` failed acceptance checks in a row, or when none of its last
    `progress_steps` records added anything (a verified check, a cited evidence item, an answered question)."""
    recs, lim, err = _setup(records, limits)
    if err:
        return err
    agent = _state(recs)["agents"].get(agent_id) if isinstance(agent_id, str) else None
    if agent is None:
        return _fail("unknown_agent")
    if agent["status"] != "live":
        return {"ok": True, "action": "stop", "reason": "ended"}
    own = [(r, _payload(r)) for r in recs if isinstance(r.get("agent"), str) and r["agent"] == agent_id and r.get("kind") != "spawn"]
    fails = 0
    for r, pay in reversed(own):
        if r.get("kind") != "check":
            continue
        if pay.get("ok") is not False:
            break
        fails += 1
    if fails >= lim["progress_failures"]:
        return {"ok": True, "action": "stop", "reason": "failed_checks"}
    last = own[-lim["progress_steps"]:]
    if len(last) >= lim["progress_steps"] and not any(_gain(r, pay) for r, pay in last):
        return {"ok": True, "action": "stop", "reason": "no_gain"}
    return {"ok": True, "action": "continue", "reason": "progressing"}


def package_gain(records, package, limits):
    """The stop rule of fission at package level: when the last `progress_steps` records of the package's agents add fewer than `min_gain`
    verified items, the answer is `stop_splitting`."""
    recs, lim, err = _setup(records, limits)
    if err:
        return err
    members = {n for n, a in _state(recs)["agents"].items() if a["package"] == package} if isinstance(package, str) else set()
    if not members:
        return _fail("unknown_package")
    own = [(r, _payload(r)) for r in recs if isinstance(r.get("agent"), str) and r["agent"] in members and r.get("kind") != "spawn"]
    last = own[-lim["progress_steps"]:]
    if len(last) < lim["progress_steps"]:
        return {"ok": True, "action": "continue", "reason": "too_early", "gain": sum(_gain(r, p) for r, p in last)}
    gain = sum(_gain(r, p) for r, p in last)
    return {"ok": True, "action": "continue" if gain >= lim["min_gain"] else "stop_splitting", "reason": "gain" if gain >= lim["min_gain"] else "no_gain", "gain": gain}


def fuse(records, limits, now):
    """The fuse: `pause` when the attempts to spawn (admitted or refused) or the tokens burned inside the last `fuse_seconds` run above
    `spawn_per_minute` or `burn_per_minute` when counted per minute. A paused case refuses every spawn until a person resumes it."""
    recs, lim, err = _setup(records, limits)
    if err:
        return err
    moment = _when(now)
    if moment is None:
        return _fail("bad_now")
    st = _state(recs)
    if st["paused"] is not None:
        return {"ok": True, "state": "pause", "reason": "already_paused"}
    def inside(t):
        return 0 <= (moment - t).total_seconds() < lim["fuse_seconds"]
    tries, burned = sum(1 for t in st["attempts"] if inside(t)), sum(n for t, n in st["burn"] if inside(t))
    if tries * 60 > lim["spawn_per_minute"] * lim["fuse_seconds"]:
        return {"ok": True, "state": "pause", "reason": "spawn_rate", "attempts": tries, "tokens": burned}
    if burned * 60 > lim["burn_per_minute"] * lim["fuse_seconds"]:
        return {"ok": True, "state": "pause", "reason": "token_burn", "attempts": tries, "tokens": burned}
    return {"ok": True, "state": "ok", "reason": "within_limits", "attempts": tries, "tokens": burned}


def counters(records):
    """Live counters for a dashboard: spawned, alive, finished, stopped, refused by code, duplicates, packages stopped, paused and tokens."""
    recs, err = _records(records)
    if err:
        return err
    st = _state(recs)
    by = [a["status"] for a in st["agents"].values()]
    return {"ok": True, "spawned": len(by), "alive": by.count("live"), "finished": by.count("done"), "stopped": by.count("stopped"),
            "refused": dict(st["refused"]), "duplicates": st["refused"].get("duplicate", 0), "packages_stopped": len(st["pkg_stopped"]),
            "paused": st["paused"] is not None, "case_stopped": st["case_stopped"], "tokens": st["spent"]}
