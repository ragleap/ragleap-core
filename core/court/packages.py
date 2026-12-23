"""Work packages for the AI court (issue #1924, docs/court-packages.md): what a package is, the budget sum, merged duplicates, spawns, results.

A package is one question with its inputs, a token budget, a depth, a deadline and an owner. It never changes: the first record that defines an
id counts. The limits are the ones of the control rods (rods.py) and the two package counts of orchestrator.py; this module adds records.
`admit` asks the rods and adds the rules of the package. A refusal by a rule returns entries too, so a stop can be recorded.
A package ends with one result record, which says "claims" or "no_result" and why. Silence is not a result: without that record it is open.

Nothing here writes: a function returns "entries", and the caller puts them in the proof log (#1882) in order. What happened is always worked
out again from the records of the log. Those are untrusted, so for each one the entry this module would have written is built from its checked
values, and the record counts only if it is exactly that entry.

Plain code: no database, no network, no files, no model, no clock. Public functions return dicts with "ok" and never raise. Outside values are
compared by exact type (type(x) is str), because a subclass can bring its own comparison that raises.
"""
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from core.court import ledger, messages, orchestrator, prooflog, rods, specialist_cards, strategies, tokens
from core.court.crossexam import _dict, _hash_ok, _same, _text, _whole

KEYS = ("id", "question", "field", "inputs", "budget", "max_depth", "deadline", "must_cite", "allowed_tools")
MAX_PACKAGES = orchestrator.MAX_PACKAGES        # the packages of a case, and apart from them the merged ids
MAX_CHILDREN = orchestrator.MAX_CHILDREN        # the packages of one owner
MAX_DEADLINE = 40                               # characters
MAX_ROWS = 5000                                 # evidence rows, and claim rows, in one call
MAX_CLAIMS = 200                                # in one result
MAX_PROBLEMS = 64
DEFINE = "define"                               # the subject of a refused definition, so no package has this id
DIFFERS = ("field", "budget", "max_depth", "deadline", "allowed_tools")         # what a duplicate can have that the kept package has not
REFUSALS = ("package_exists", "duplicate_id", "unknown_field", "unknown_tool", "unknown_evidence", "depth_over_limit", "deadline_passed", "too_big",
            "too_many_packages", "too_many_merged", "too_many_children", "over_budget", "unknown_package", "package_merged", "package_ended",
            "no_tokens", "inputs_widened", "over_package_budget", "too_deep_for_package", "past_deadline", "not_the_owner", "unknown_claim",
            "claim_without_citation", "claim_outside_inputs", "claim_in_another_package")
REASONS = ("empty", "failed", "claims_refused", "limit", "budget", "deadline", "needs_evidence", "stopped")
OUTCOMES = ("claims", "no_result")
STATUSES = ("defined", "running", "result", "no_result")


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


# ---------------------------------------------------------------- checks of outside values

def _name(value) -> bool:
    return type(value) is str and rods._ID.fullmatch(value) is not None


def _id(value) -> bool:
    return _name(value) and value != DEFINE


def _refs_ok(refs, letter, high) -> bool:
    """A list of at most `high` distinct refs of the ledger: E1, or C1."""
    return type(refs) is list and len(refs) <= high and all(messages._ref_ok(_text(r), letter) for r in refs) and len(set(refs)) == len(refs)


def _moment(value):
    """The time in UTC, or None. The code of a time zone the caller wrote could raise, so only those of the standard library are read."""
    if type(value) is str or type(value) is datetime and type(value.tzinfo) in (timezone, ZoneInfo):
        return rods._when(value)
    return None


def _limits(value):
    """The limits as the rods read them, after a check that every value inside has an exact type: (limits, None) or (None, the refusal)."""
    if value is not None and not (_dict(value) and strategies._plain(value)):
        return None, _fail("bad_limits")
    return rods._lim(value)


def _catalogue(value):
    """The identifiers the deployment has registered, as a set, or None."""
    if type(value) not in (list, tuple, set, frozenset) or not all(specialist_cards._identifier(v) for v in value):
        return None
    return set(value)


def _evidence(rows):
    """The refs of the ledger's evidence rows, or None."""
    if type(rows) is not list or len(rows) > MAX_ROWS or not all(_dict(r) and messages._ref_ok(_text(r.get("ref")), "E") for r in rows):
        return None
    return {r["ref"] for r in rows}


def _templates_ok(value) -> bool:
    """Only plain types, before the rods look at the templates."""
    if type(value) is dict:
        return _dict(value) and all(type(role) is str for role in value.values())
    return type(value) in (list, tuple, set, frozenset) and all(type(name) is str for name in value)


def _claims(rows):
    """claim ref -> the evidence it cites, from the ledger's claim rows, or None."""
    if type(rows) is not list or len(rows) > MAX_ROWS or not all(
            _dict(r) and messages._ref_ok(_text(r.get("ref")), "C") and _refs_ok(r.get("evidence"), "E", MAX_ROWS) for r in rows):
        return None
    return {r["ref"]: set(r["evidence"]) for r in rows}


def _outcome(claims, reason):
    """How a package ended, when exactly one of the two is given and has the right form, else None."""
    if claims is None:
        return {"outcome": "no_result", "reason": reason} if _text(reason) in REASONS else None
    if reason is not None or not _refs_ok(claims, "C", MAX_CLAIMS) or not claims:
        return None
    return {"outcome": "claims", "claims": list(claims)}


def _checked(package):
    """(the package with its values as they are stored, None), or (None, the first key whose value has the wrong form). The rules that need
    the catalogues, the evidence or the limits come later."""
    question, budget, depth, deadline, tools = (package[k] for k in ("question", "budget", "max_depth", "deadline", "allowed_tools"))
    end = _moment(deadline) if type(deadline) is str and len(deadline) <= MAX_DEADLINE else None
    good = {"id": _id(package["id"]),
            "question": type(question) is str and bool(question.strip()) and len(question) <= rods.MAX_TEXT and question.isprintable(),
            "field": specialist_cards._identifier(package["field"]),
            "inputs": _refs_ok(package["inputs"], "E", rods.MAX_INPUTS),
            "budget": type(budget) is int and budget >= 1,
            "max_depth": type(depth) is int and depth >= 1,
            "deadline": end is not None,
            "must_cite": package["must_cite"] is True,
            "allowed_tools": specialist_cards._references(tools, tools)}         # the form only: each tool is in the list itself
    for name in KEYS:
        if not good[name]:
            return None, name
    return dict(package, inputs=sorted(package["inputs"], key=lambda ref: int(ref[1:])), deadline=end.isoformat(), allowed_tools=sorted(tools)), None


def _key(package) -> str:
    """Two packages with the same key are the same package: the question in the normal form of the rods, and the inputs."""
    form = json.dumps({"i": package["inputs"], "q": rods._normal(package["question"])}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(form.encode("ascii")).hexdigest()


# ---------------------------------------------------------------- the entries, for new ones and for checking recorded ones

def _entry(kind, payload, agent="", used=0) -> dict:
    return {"kind": kind, "agent": agent, "payload": payload, "tokens": used}


def _defined_entry(package, owner) -> dict:
    return _entry("note", {"packages": "defined", "package": package["id"], "owner": owner, "key": _key(package),
                           **{k: package[k] for k in KEYS[1:]}})


def _merged_entry(pid, owner, into, key, differs) -> dict:
    return _entry("note", {"packages": "merged", "package": pid, "owner": owner, "into": into, "key": key, "differs": differs})


def _refusal_entry(subject, codes, **agent) -> dict:
    return _entry("refusal", {"gate": "packages", "subject": subject, "codes": codes, **agent})


def _result_entry(pid, owner, outcome) -> dict:
    return _entry("message", {"packages": "result", "package": pid, "owner": owner, **outcome})


def _is_entry(record, entry) -> bool:
    return all(_same(record.get(k), entry[k]) for k in entry)


def _fits(entry) -> bool:
    return len(prooflog.canonical(entry["payload"])) <= prooflog.MAX_PAYLOAD


def _refused(subject, problems, theirs=(), before=(), **agent) -> dict:
    """The answer to a call that a rule stops, with the record of the stop. `problems` is a set of (package id, code), `theirs` the codes of
    the rods and `before` their own record."""
    codes = [*theirs, *sorted({code for _, code in problems}, key=REFUSALS.index)]
    problems = [{"code": code, "package": pid} for pid, code in sorted(problems | {(subject, code) for code in theirs})[:MAX_PROBLEMS]]
    return {"ok": False, "error": "refused", "codes": codes, "problems": problems, "entries": [*before, _refusal_entry(subject, codes, **agent)]}


# ---------------------------------------------------------------- what the records say

class _Log:
    """The packages so far. Each take_* method applies one record, or returns the name of the counter it belongs to."""

    def __init__(self, records, case_tokens):
        self.case_tokens = case_tokens
        self.packages, self.merged = {}, {}                      # id: the package as state() shows it; merged id: the id it went into
        self.records = records
        self.first = {}                                          # key: the id of the package with this key
        self.claimed = {}                                        # claim ref: the id of the package whose result names it
        self.skipped = self.ignored = 0
        take = {"defined": self.take_defined, "merged": self.take_merged, "result": self.take_result}
        for record in records:
            payload = record.get("payload")
            if not _dict(payload):
                continue
            if "packages" in payload:                            # any other record of the log is passed over
                apply = take.get(_text(payload["packages"]))
                outcome = apply(record, payload) if apply else "skipped"
            elif _text(payload.get("gate")) == "packages":
                outcome = self.take_refusal(record, payload)
            else:
                continue
            self.skipped += outcome == "skipped"
            self.ignored += outcome == "ignored"
        self.count_agents(records)

    def known(self, pid) -> bool:
        return pid in self.packages or pid in self.merged

    def place(self, package, owner, max_packages=MAX_PACKAGES, max_children=MAX_CHILDREN) -> list:
        """Add a checked package with a new id, or merge it into the one with its key. The answer is the codes of the rules that forbid it,
        and then nothing is added."""
        key, held = _key(package), self.packages.values()
        into = self.first.get(key)
        if into:
            rules = {"too_many_merged": len(self.merged) >= MAX_PACKAGES, "over_budget": package["budget"] > self.case_tokens}
        else:
            rules = {"too_many_packages": len(held) >= max_packages, "too_many_children": sum(p["owner"] == owner for p in held) >= max_children,
                     "over_budget": sum(p["budget"] for p in held) + package["budget"] > self.case_tokens}
        codes = [code for code, broken in rules.items() if broken]
        if not codes and into:
            self.merged[package["id"]] = into
        elif not codes:
            self.first[key] = package["id"]
            self.packages[package["id"]] = {
                **{k: package[k] for k in KEYS[1:]}, "owner": owner, "key": key,
                "agents": [], "tokens": 0, "refusals": {},
                "outcome": None, "claims": None, "reason": None,
            }
        return codes

    def take_defined(self, record, payload):
        package = _checked({"id": payload.get("package"), **{k: payload.get(k) for k in KEYS[1:]}})[0]
        owner = payload.get("owner")
        if (package is None or not _name(owner) or package["max_depth"] > rods.HIGHEST["max_depth"]
                or not _is_entry(record, _defined_entry(package, owner))):
            return "skipped"
        if self.known(package["id"]):
            return "ignored"
        if self.place(package, owner):
            return "skipped"

    def take_merged(self, record, payload):
        pid, owner, into, differs = (payload.get(k) for k in ("package", "owner", "into", "differs"))
        kept = self.packages.get(_text(into))
        if kept is None or not _id(pid) or not _name(owner) or type(differs) is not list:
            return "skipped"
        if not _is_entry(record, _merged_entry(pid, owner, into, kept["key"], [k for k in DIFFERS if k in differs])):
            return "skipped"
        if self.known(pid):
            return "ignored"
        if len(self.merged) >= MAX_PACKAGES:
            return "skipped"
        self.merged[pid] = into

    def take_refusal(self, record, payload):
        subject, codes, agent = payload.get("subject"), payload.get("codes"), {k: payload[k] for k in ("agent",) if k in payload}
        if type(codes) is not list or not codes or not all(_text(c) in REFUSALS + rods.REFUSALS for c in codes):
            return "skipped"
        if len(set(codes)) != len(codes):
            return "skipped"
        if not all(map(_name, agent.values())) or not _is_entry(record, _refusal_entry(_text(subject), codes, **agent)):
            return "skipped"
        if subject == DEFINE:
            return None
        if subject not in self.packages:
            return "skipped"
        shown = self.packages[subject]["refusals"]
        shown.update({code: shown.get(code, 0) + 1 for code in codes})

    def take_result(self, record, payload):
        pid, outcome = _text(payload.get("package")), _outcome(payload.get("claims"), payload.get("reason"))
        package = self.packages.get(pid)
        if package is None or outcome is None or not _is_entry(record, _result_entry(pid, package["owner"], outcome)):
            return "skipped"
        if package["outcome"]:
            return "ignored"
        if any(ref in self.claimed for ref in outcome.get("claims", ())):
            return "skipped"
        package.update(outcome)
        self.claimed.update(dict.fromkeys(outcome.get("claims", ()), pid))

    def count_agents(self, records):
        """The agents of each package as the rods see them, and the tokens of every record that names it, whatever else is in the record."""
        self.agents = rods.live_state(records)["agents"]
        for name, agent in self.agents.items():
            if agent["package"] in self.packages:
                self.packages[agent["package"]]["agents"].append(name)
        for record in records:
            payload, used = record.get("payload"), record.get("tokens")
            package = self.packages.get(_text(payload.get("package"))) if _dict(payload) else None
            if package and type(used) is int and used > 0:
                package["tokens"] += used


def _read(records, chain, case_tokens):
    """The log, when `records` are all the records of the chain that the caller verified: (the log, None) or (None, the refusal)."""
    if type(records) is not list:
        return None, _fail("bad_records")
    if len(records) > rods.MAX_RECORDS:
        return None, _fail("too_many_records")
    if not all(type(r) is dict for r in records):
        return None, _fail("bad_records")
    if not _dict(chain):
        return None, _fail("bad_chain")
    if chain.get("ok") is not True:
        return None, _fail("chain_not_verified")
    length, head = chain.get("length"), chain.get("head")
    if type(length) is not int or length < 0 or not _hash_ok(head):
        return None, _fail("bad_chain")
    records = [strategies._clean(r) for r in records]            # only plain values, so that no other module meets anything else
    last = records[-1].get("digest") if records else prooflog.GENESIS
    if len(records) != length or not _same(last, head) or not all(_same(r.get("seq"), n) for n, r in enumerate(records, 1)):
        return None, _fail("log_not_whole")
    if not _whole(case_tokens, 1, ledger.MAX_BUDGET):
        return None, _fail("bad_budget")
    return _Log(records, case_tokens), None


# ---------------------------------------------------------------- the public functions

def share(case_tokens, weights) -> dict:
    """Budgets for packages by whole-number weights, {package id: weight}. They add up to exactly `case_tokens`."""
    if not _whole(case_tokens, 1, ledger.MAX_BUDGET):
        return _fail("bad_budget")
    if not _dict(weights) or not weights or not all(_id(pid) and type(w) is int and w >= 1 for pid, w in weights.items()):
        return _fail("bad_weights")
    budgets = tokens.allocate(case_tokens, weights)
    if not all(budgets.values()):                                # more packages than tokens: no package can have a budget of 0
        return _fail("bad_weights")
    return {"ok": True, "budgets": budgets}


def define(records, chain, evidence, packages, owners, *, case_tokens, fields, tools, now, limits=None, max_packages=MAX_PACKAGES,
           max_children=MAX_CHILDREN) -> dict:
    """Define packages, all of them or none. One with the question and the inputs of another is merged into it: into the one the log holds, else
    into the one with the smallest id."""
    log, err = _read(records, chain, case_tokens)
    if err:
        return err
    moment, refs, fields, tools = _moment(now), _evidence(evidence), _catalogue(fields), _catalogue(tools)
    if moment is None:
        return _fail("bad_now")
    limits, err = _limits(limits)
    if err:
        return err
    if not _whole(max_packages, 1, MAX_PACKAGES) or not _whole(max_children, 1, MAX_CHILDREN):
        return _fail("bad_count")
    if refs is None:
        return _fail("bad_evidence")
    if fields is None or tools is None:
        return _fail("bad_catalogue")
    if type(packages) is not list or not packages:
        return _fail("bad_packages")
    new = []
    for package in packages:
        if not _dict(package) or not package.keys() <= set(KEYS):
            return _fail("bad_package")
        where = next((k for k in KEYS if k not in package), None)
        if where is None:
            package, where = _checked(package)
        if where:
            return _fail("bad_package", where=where)
        new.append(package)
    counts = Counter(package["id"] for package in new)
    if not _dict(owners) or owners.keys() != counts.keys() or not all(map(_name, owners.values())):
        return _fail("bad_owners")
    taken, problems, entries = {pid for pid in counts if log.known(pid)}, set(), []
    for package in sorted(new, key=lambda p: p["id"]):
        pid, owner = package["id"], owners[package["id"]]
        rules = {"package_exists": pid in taken, "duplicate_id": counts[pid] > 1, "unknown_field": package["field"] not in fields,
                 "unknown_tool": not tools.issuperset(package["allowed_tools"]), "unknown_evidence": not refs.issuperset(package["inputs"]),
                 "depth_over_limit": package["max_depth"] > limits["max_depth"], "deadline_passed": rods._when(package["deadline"]) <= moment}
        codes = [code for code, broken in rules.items() if broken]
        if pid not in taken and counts[pid] == 1:
            codes += log.place(package, owner, max_packages, max_children)
        entry = _defined_entry(package, owner)
        if pid in log.merged:
            kept = log.packages[log.merged[pid]]
            entry = _merged_entry(pid, owner, log.merged[pid], kept["key"], [k for k in DIFFERS if package[k] != kept[k]])
        if not codes and not _fits(entry):                       # last, because a number that is far too large cannot be written down at all
            codes.append("too_big")
        problems.update((pid, code) for code in codes)
        entries.append(entry)
    if problems:
        return _refused(DEFINE, problems)
    return {"ok": True, "defined": [pid for pid in sorted(counts) if pid in log.packages],
            "merged": {pid: log.merged[pid] for pid in sorted(counts) if pid in log.merged}, "entries": entries}


def admit(records, chain, request, *, case_tokens, templates, now, limits=None) -> dict:
    """Answer one spawn request: the rods decide first (rods.admit_spawn), then the rules of the package. Every code that applies is named."""
    log, err = _read(records, chain, case_tokens)
    if err:
        return err
    moment = _moment(now)
    if moment is None:
        return _fail("bad_now")
    limits, err = _limits(limits)
    if err:
        return err
    if not _templates_ok(templates):
        return _fail("bad_templates")
    spawn = rods.spawn_payload(request) if _dict(request) and strategies._plain(request) else _fail("bad_request")
    if not spawn["ok"]:
        return spawn
    said = rods.admit_spawn(log.records, request, limits, templates, moment)
    if said.get("error") not in (None, "refused"):
        return said
    payload, used, theirs = spawn["payload"], request.get("tokens", 0), said.get("codes", [])
    pid, agent = payload["package"], payload["agent"]
    package, parent = log.packages.get(pid), log.agents.get(payload["parent"])
    depth = parent["depth"] + 1 if parent else 1
    rules, entries = {"no_tokens": used < 1}, []
    if package is None:
        rules["package_merged" if pid in log.merged else "unknown_package"] = True
    else:
        entries = [_entry("spawn", dict(payload, field=package["field"]), agent, used)]
        rules.update({"too_big": not _fits(entries[0]), "inputs_widened": not set(payload["inputs"]) <= set(package["inputs"]),
                      "package_ended": package["outcome"] is not None,
                      "over_package_budget": package["tokens"] + used > package["budget"], "too_deep_for_package": depth > package["max_depth"],
                      "past_deadline": moment > rods._when(package["deadline"])})
    problems = {(pid, code) for code, broken in rules.items() if broken}
    if problems or theirs:
        before = [_entry("refusal", rods.refusal_payload(request, theirs)["payload"])] if theirs else []
        return _refused(pid, problems, theirs, before, agent=agent)
    return {"ok": True, "package": pid, "agent": agent, "depth": depth, "entries": entries}


def result(records, chain, rows, *, case_tokens, package, owner, claims=None, reason=None) -> dict:
    """End a package with exactly one of `claims`, a list of at least one claim ref, or `reason`, one of REASONS for having no result."""
    log, err = _read(records, chain, case_tokens)
    if err:
        return err
    cites, outcome = _claims(rows), _outcome(claims, reason)
    if cites is None:
        return _fail("bad_rows")
    if outcome is None or not _id(package) or not _name(owner):
        return _fail("bad_result")
    held = log.packages.get(package)
    if held is None:
        return _refused(package, {(package, "package_merged" if package in log.merged else "unknown_package")})
    rules = {"package_ended": held["outcome"] is not None, "not_the_owner": owner != held["owner"]}
    codes = {code for code, broken in rules.items() if broken}
    for ref in outcome.get("claims", ()):
        if ref not in cites:
            codes.add("unknown_claim")
        elif not cites[ref]:
            codes.add("claim_without_citation")
        elif not cites[ref] <= set(held["inputs"]):
            codes.add("claim_outside_inputs")
        if log.claimed.get(ref, package) != package:
            codes.add("claim_in_another_package")
    if codes:
        return _refused(package, {(package, code) for code in codes})
    return {"ok": True, "package": package, "outcome": outcome["outcome"], "entries": [_result_entry(package, owner, outcome)]}


def _status(package) -> str:
    if package["outcome"]:
        return "result" if package["outcome"] == "claims" else "no_result"
    return "running" if package["agents"] else "defined"


def state(records, chain, *, case_tokens, now=None) -> dict:
    """The packages of the case, from the records of its log. "merged" holds the ids of duplicates with the id each went into, "open" the packages
    without a result record and "with_claims" the only ones that have a result. "skipped" counts records of this module that are malformed or
    break a rule, and "ignored" valid ones that came too late: the id was known already, or the package had ended."""
    log, err = _read(records, chain, case_tokens)
    if err:
        return err
    moment = _moment(now)
    if moment is None and now is not None:
        return _fail("bad_now")
    for package in log.packages.values():
        ended = package["outcome"] is not None
        package["overdue"] = None if moment is None else not ended and moment > rods._when(package["deadline"])
        package["status"] = _status(package)
    return {"ok": True, "packages": log.packages, "merged": log.merged,
            "open": [pid for pid, p in log.packages.items() if p["outcome"] is None],
            "with_claims": [pid for pid, p in log.packages.items() if p["outcome"] == "claims"], "skipped": log.skipped, "ignored": log.ignored}
