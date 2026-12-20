"""Registry and team plan (#2085): the team comes from data; an invented subject needs no change in code."""
import copy
import inspect
import itertools
import json
import random

import pytest

from core.court import registry as R
from core.court import rods, specialist_cards


def reg(**kw):
    base = {
        "version": 1,
        "checkers": {"count_check": {"level": "A"}, "math_check": {"level": "A"}, "source_check": {"level": "B"}, "guess_check": {"level": "C"}},
        "packs": {"numbers": ["count_check", "math_check"]},
        "generic": "field-researcher",
        "limits": {},
        "templates": {
            "spore-reader": {"name": "Spore reader", "role": "specialist", "fields": ["xenobotany"], "tags": ["spores"], "evidence_types": ["photo", "text"],
                             "packs": ["numbers"], "accept": "count_check", "expected": "a spore count with its source", "token_cap": 3000, "level": "A"},
            "root-analyst": {"name": "Root analyst", "role": "specialist", "fields": ["xenobotany"], "tags": ["roots"], "evidence_types": ["text"],
                             "checkers": ["source_check"], "accept": "source_check", "expected": "a cited description", "token_cap": 2000, "level": "A"},
            "orbit-checker": {"name": "Orbit checker", "role": "worker", "fields": ["orbital-mechanics"], "checkers": ["math_check"], "accept": "math_check",
                              "expected": "a checked orbit figure", "token_cap": 4000, "level": "A", "model_profile": "deep"},
            "lead-xeno": {"name": "Xenobotany leader", "role": "leader", "fields": ["xenobotany"], "checkers": ["source_check"], "accept": "source_check",
                          "expected": "a joined result", "token_cap": 1000, "level": "A"},
            "field-researcher": {"name": "Field researcher", "role": "specialist", "fields": ["general"], "checkers": ["source_check"],
                                 "accept": "source_check", "expected": "cited sources only", "token_cap": 2500, "level": "A"},
        },
    }
    base.update(kw)
    return base


def case(**kw):
    base = {"id": "case-1", "tokens": 60000, "claims": [
        {"id": "c1", "question": "How many spores are in the photo?", "fields": ["xenobotany"], "tags": ["spores"], "evidence_types": ["photo"], "inputs": ["E1"]},
        {"id": "c2", "question": "What do the roots look like?", "fields": ["xenobotany"], "tags": ["roots"], "evidence_types": ["text"], "inputs": ["E2"]},
        {"id": "c3", "question": "Is the stated orbit possible?", "fields": ["orbital-mechanics"], "inputs": []},
        {"id": "c4", "question": "Whose crest is this?", "fields": ["heraldry"], "inputs": ["E3"]},
    ]}
    base.update(kw)
    return base


def by_agent(out):
    return {a["agent"]: a for a in out["plan"]["agents"]}


# ---------------------------------------------------------------- the invented subject

def test_a_plan_for_subjects_that_exist_only_in_the_test_data():
    out = R.plan(case(), reg())
    assert out["ok"] is True
    plan, agents = out["plan"], by_agent(out)
    assert [a["agent"] for a in plan["agents"]] == ["lead.lead-xeno", "c1.spore-reader", "c2.root-analyst", "c3.orbit-checker", "c4.field-researcher"]
    assert agents["c1.spore-reader"]["parent"] == agents["c2.root-analyst"]["parent"] == "lead.lead-xeno" and agents["c3.orbit-checker"]["parent"] == "orchestrator"
    assert agents["c1.spore-reader"]["package"] == agents["c2.root-analyst"]["package"] == agents["lead.lead-xeno"]["package"] == "pkg.lead-xeno"
    assert agents["c3.orbit-checker"]["package"] == "pkg.c3.orbit-checker"
    assert plan["claims"] == {"c1": ["c1.spore-reader"], "c2": ["c2.root-analyst"], "c3": ["c3.orbit-checker"], "c4": ["c4.field-researcher"]}
    assert plan["unmatched"] == ["c4"] and agents["c4.field-researcher"]["generic"] is True and agents["c1.spore-reader"]["generic"] is False
    assert agents["c1.spore-reader"]["reason"] == {"fields": ["xenobotany"], "evidence_types": ["photo"], "tags": ["spores"], "score": 10101}
    assert agents["c2.root-analyst"]["reason"]["score"] == 10000 + 100 + 1
    assert plan["planned_tokens"] == 1000 + 3000 + 2000 + 4000 + 2500 and plan["case_tokens"] == 60000 and len(plan["digest"]) == 64
    assert agents["c3.orbit-checker"]["model_profile"] == "deep" and agents["c1.spore-reader"]["model_profile"] is None
    assert agents["c1.spore-reader"]["inputs"] == ["E1"] and agents["lead.lead-xeno"]["inputs"] == ["E1", "E2"]
    assert agents["c4.field-researcher"]["question"] == "[c4] Whose crest is this?"


def test_levels_and_ceilings_follow_the_templates_checkers_and_the_generic_rule():
    agents = by_agent(R.plan(case(), reg()))
    assert agents["c1.spore-reader"]["level"] == "A" and agents["c1.spore-reader"]["ceiling"] is None           # all its checkers are level A
    assert agents["c2.root-analyst"]["level"] == "B" and agents["c2.root-analyst"]["ceiling"] == "likely"        # a source check is level B
    assert agents["c4.field-researcher"]["level"] == "B" and agents["c4.field-researcher"]["ceiling"] == "likely"   # a claim nobody planned for is never above B
    weak = reg()
    weak["templates"]["orbit-checker"]["level"] = "C"
    assert by_agent(R.plan(case(), weak))["c3.orbit-checker"]["ceiling"] == "cannot decide"
    weak = reg()
    weak["templates"]["field-researcher"]["checkers"] = ["guess_check"]
    weak["templates"]["field-researcher"]["accept"] = "guess_check"
    low = by_agent(R.plan(case(), weak))["c4.field-researcher"]
    assert low["level"] == "C" and low["ceiling"] == "cannot decide"
    assert R.CEILING == {level: specialist_cards.describe_capability(cited=True, checked=level == "A", check_failed=False, versioned_references=level == "A",
                                                                     needs_missing_data=level == "C", conflicted=False)["ceiling"] for level in "ABC"}


def test_adding_an_expert_is_adding_data_not_code():
    r = reg()
    r["templates"]["lichen-reader"] = {"name": "Lichen reader", "role": "specialist", "fields": ["lichenology"], "accept": "count_check",
                                       "checkers": ["count_check"], "expected": "a lichen count", "token_cap": 1500, "level": "A"}
    c = case()
    c["claims"][3] = {"id": "c4", "question": "How many lichens?", "fields": ["lichenology"], "inputs": []}
    before, after = R.plan(case(), reg()), R.plan(c, r)
    assert before["plan"]["unmatched"] == ["c4"] and after["plan"]["unmatched"] == [] and "c4.lichen-reader" in by_agent(after)


def test_without_a_generic_template_an_unplanned_subject_is_refused_not_guessed():
    r = reg()
    del r["generic"]
    assert R.plan(case(), r) == {"ok": False, "error": "no_generic", "claim": "c4"}
    assert R.plan(case(claims=case()["claims"][:3]), r)["ok"] is True


def test_the_plan_is_the_same_whatever_the_order_of_the_input():
    base = R.plan(case(), reg())
    shuffled_case = case()
    shuffled_case["claims"].reverse()
    r = reg()
    r["templates"] = dict(reversed(list(r["templates"].items())))
    r["checkers"] = dict(reversed(list(r["checkers"].items())))
    assert R.plan(shuffled_case, r) == base and R.plan(case(), reg()) == base
    assert json.loads(json.dumps(base)) == base


def test_every_planned_agent_is_admitted_by_the_control_rods_again():
    out = R.plan(case(), reg())
    roles = {tid: t["role"] for tid, t in reg()["templates"].items()}
    records = []
    for n, a in enumerate(out["plan"]["agents"]):
        request = R.spawn_request(a)
        assert set(request) == {"agent", "parent", "template", "package", "question", "inputs", "expected", "accept", "tokens"}
        answer = rods.admit_spawn(records, request, None, roles, "2026-01-01T00:%02d:00+00:00" % (n * 2))
        assert answer["ok"] is True, answer
        records.append({"kind": "spawn", "tokens": a["tokens"], "at": "2026-01-01T00:%02d:00+00:00" % (n * 2), "payload": rods.spawn_payload(request)["payload"]})
    assert R.spawn_request({"agent": "x"}) is None and R.spawn_request(None) is None


# ---------------------------------------------------------------- exact choice against a brute-force oracle

def oracle(claims, r, budget):
    """Everything the plan could be, written out again from the rules, to find the best total score and then the fewest tokens."""
    templates, k = r["templates"], r.get("limits", {}).get("per_claim", 1)
    per_claim = []
    for claim in sorted(claims, key=lambda c: c["id"]):
        found = []
        for tid, t in sorted(templates.items()):
            if t["role"] == "leader":
                continue
            fields = set(claim.get("fields", [])) & set(t["fields"])
            kinds = set(claim.get("evidence_types", [])) & set(t.get("evidence_types", []))
            if not fields or (claim.get("evidence_types") and t.get("evidence_types") and not kinds):
                continue
            found.append((10000 * len(fields) + 100 * len(kinds) + len(set(claim.get("tags", [])) & set(t.get("tags", []))), tid, sorted(fields)[0], t["token_cap"]))
        found.sort(key=lambda f: (-f[0], f[1]))
        found = found[:4] or [(0, r["generic"], None, templates[r["generic"]]["token_cap"])]
        per_claim.append(list(itertools.combinations(found, min(k, len(found)))))
    best = None
    for pick in itertools.product(*per_claim):
        chosen = [c for combo in pick for c in combo]
        leaders = {next((tid for tid, t in sorted(templates.items()) if t["role"] == "leader" and c[2] in t["fields"]), None) for c in chosen if c[2]} - {None}
        spent = sum(c[3] for c in chosen) + sum(templates[l]["token_cap"] for l in leaders)
        if spent <= budget and (best is None or (sum(c[0] for c in chosen), -spent) > best):
            best = (sum(c[0] for c in chosen), -spent)
    return best


def random_registry(rnd):
    fields = ["f%d" % i for i in range(4)]
    templates = {}
    for i in range(rnd.randint(3, 7)):
        templates["t%d" % i] = {"name": "t%d" % i, "role": "specialist", "fields": rnd.sample(fields, rnd.randint(1, 2)), "tags": rnd.sample(["a", "b", "c"], rnd.randint(0, 2)),
                                "evidence_types": rnd.sample(["p", "q"], rnd.randint(0, 2)), "checkers": ["count_check"], "accept": "count_check",
                                "expected": "x", "token_cap": rnd.choice([500, 900, 1300, 2000, 3100]), "level": "A"}
    for i in range(rnd.randint(0, 2)):
        templates["l%d" % i] = {"name": "l%d" % i, "role": "leader", "fields": rnd.sample(fields, rnd.randint(1, 3)), "checkers": ["count_check"], "accept": "count_check",
                                "expected": "x", "token_cap": rnd.choice([300, 800]), "level": "A"}
    templates["gen"] = {"name": "gen", "role": "specialist", "fields": ["zz"], "checkers": ["count_check"], "accept": "count_check", "expected": "x", "token_cap": 700, "level": "A"}
    return {"version": 1, "checkers": {"count_check": {"level": "A"}}, "generic": "gen", "templates": templates,
            "limits": {"max_width": 50, "max_live": 200, "max_total": 1000, "max_depth": 3, "per_claim": rnd.randint(1, 2)}}


def random_claims(rnd):
    return [{"id": "c%d" % i, "question": "question %d" % i, "fields": rnd.sample(["f0", "f1", "f2", "f3", "other"], rnd.randint(0, 2)),
             "tags": rnd.sample(["a", "b", "c"], rnd.randint(0, 2)), "evidence_types": rnd.sample(["p", "q"], rnd.randint(0, 1)), "inputs": []}
            for i in range(rnd.randint(1, 5))]


def test_the_plan_is_the_best_possible_team_for_hundreds_of_random_small_cases():
    rnd, tight, done = random.Random(2085), 0, 0
    for n in range(400):
        r, claims = random_registry(rnd), random_claims(rnd)
        budget = rnd.choice([1500, 3000, 6000, 12000, 40000])
        want = oracle(claims, r, budget)
        out = R.plan({"id": "k%d" % n, "tokens": budget, "claims": claims}, r)
        if want is None:
            assert out["ok"] is False and out["error"] == "over_budget", (n, out)
            continue
        assert out["ok"] is True, (n, out)
        agents = out["plan"]["agents"]
        specialists = [a for a in agents if a["role"] != "leader"]
        assert (sum(a["reason"]["score"] for a in specialists), -out["plan"]["planned_tokens"]) == want, n
        assert out["plan"]["planned_tokens"] <= budget
        pairs = [(c, a["template"]) for a in specialists for c in a["claims"]]
        assert len(pairs) == len(set(pairs)) and len({a["agent"] for a in agents}) == len(agents)          # nobody owns the same claim and template twice
        assert sorted({c for c, _ in pairs}) == sorted(c["id"] for c in claims)                          # every claim is owned
        done += 1
        tight += out["plan"]["planned_tokens"] > budget * 0.6
    assert done > 250 and tight > 20                  # the budget really decided some of the choices


def test_a_tight_budget_picks_the_cheaper_team_and_an_impossible_one_is_refused():
    r = reg()
    r["templates"]["spore-cheap"] = {"name": "Cheap", "role": "specialist", "fields": ["xenobotany"], "tags": ["spores"], "checkers": ["count_check"],
                                     "accept": "count_check", "expected": "a count", "token_cap": 400, "level": "A"}
    c = case(claims=case()["claims"][:1])
    rich = R.plan(dict(c, tokens=10000), r)
    assert "c1.spore-reader" in by_agent(rich)                                      # the better match when it fits
    poor = R.plan(dict(c, tokens=1500), r)
    assert "c1.spore-cheap" in by_agent(poor) and poor["plan"]["planned_tokens"] == 400 + 1000
    assert R.plan(dict(c, tokens=1399), r) == {"ok": False, "error": "over_budget", "case_tokens": 1399, "at_least": 400}
    assert R.plan(dict(c, tokens=1400), r)["ok"] is True


def test_two_agents_per_claim_use_two_different_templates():
    r = reg(limits={"per_claim": 2})
    out = R.plan(case(claims=case()["claims"][:2]), r)
    assert out["ok"] is True and out["plan"]["claims"]["c1"] == ["c1.spore-reader"]               # only one template fits a photo claim
    assert sorted(out["plan"]["claims"]["c2"]) == ["c2.root-analyst", "c2.spore-reader"]          # two different templates fit a text claim


def test_the_search_gives_up_honestly_when_the_case_is_too_big_to_solve_exactly(monkeypatch):
    monkeypatch.setattr(R, "MAX_NODES", 3)
    assert R.plan(case(), reg()) == {"ok": False, "error": "too_complex", "limit": 3}
    monkeypatch.setattr(R, "MAX_NODES", 200_000)
    assert R.plan(case(), reg())["ok"] is True


# ---------------------------------------------------------------- limits come from the rods

def test_a_plan_the_rods_would_refuse_is_refused_with_their_codes():
    r = reg(limits={"max_width": 1})
    out = R.plan(case(), r)
    assert out["ok"] is False and out["error"] == "rods_refused" and out["codes"] == ["too_wide"] and out["agent"] == "c2.root-analyst"
    assert R.plan(case(), reg(limits={"max_width": 2}))["agent"] == "c4.field-researcher"        # the orchestrator would hold three: the leader and two others
    assert R.plan(case(), reg(limits={"max_width": 3}))["ok"] is True
    assert R.plan(case(), reg(limits={"max_total": 4}))["codes"] == ["too_many_total"] and R.plan(case(), reg(limits={"max_total": 5}))["ok"] is True
    assert R.plan(case(), reg(limits={"max_depth": 1}))["ok"] is False
    assert R.plan(case(), reg(limits={"max_tokens": 12499}))["codes"] == ["over_budget"] and R.plan(case(), reg(limits={"max_tokens": 12500}))["ok"] is True
    assert R.plan(case(), reg(limits={"spawn_per_minute": 1}))["ok"] is True and R.plan(case(), reg(limits={"max_live": 3}))["codes"] == ["too_many_live"]


# ---------------------------------------------------------------- the registry as data

def test_the_registry_comes_back_in_a_normal_form():
    out = R.validate_registry(reg())
    assert out["ok"] is True
    t = out["registry"]["templates"]["spore-reader"]
    assert t["checkers"] == ["count_check", "math_check"] and t["level"] == "A" and t["fields"] == ["xenobotany"] and out["registry"]["per_claim"] == 1
    assert out["registry"]["templates"]["root-analyst"]["level"] == "B" and out["registry"]["limits"] == rods.DEFAULTS and out["registry"]["generic"] == "field-researcher"
    minimal = {"version": 1, "checkers": {"c": {"level": "C"}}, "templates": {"t": {"name": "T", "role": "worker", "fields": ["x"], "accept": "c", "checkers": ["c"],
                                                                                     "expected": "e", "token_cap": 1, "level": "A"}}}
    ok = R.validate_registry(minimal)
    assert ok["ok"] is True and ok["registry"]["generic"] is None and ok["registry"]["packs"] == {} and ok["registry"]["templates"]["t"]["level"] == "C"


def mutate(path, value):
    r = reg()
    node = r
    for key in path[:-1]:
        node = node[key]
    if value is KeyError:
        del node[path[-1]]
    else:
        node[path[-1]] = value
    return r


@pytest.mark.parametrize("path,value,where", [
    (("version",), 2, "registry"), (("version",), True, "registry"), (("version",), KeyError, "registry"), (("extra",), 1, "registry"),
    (("checkers",), {}, "checkers"), (("checkers",), [], "checkers"), (("checkers", "count_check"), {"level": "D"}, "checkers.count_check"),
    (("checkers", "count_check"), {"level": "A", "x": 1}, "checkers.count_check"), (("checkers", "Bad Id"), {"level": "A"}, "checkers.Bad Id"),
    (("checkers", 5), {"level": "A"}, "checkers"),
    (("packs",), [], "packs"), (("packs", "numbers"), ["nope"], "packs.numbers"), (("packs", "numbers"), [], "packs.numbers"), (("packs", "Numbers"), ["count_check"], "packs.Numbers"),
    (("templates",), {}, "templates"), (("templates",), [], "templates"), (("templates", "Bad"), {}, "templates.Bad"), (("templates", 5), {}, "templates"),
    (("templates", "spore-reader", "role"), "king", "templates.spore-reader"), (("templates", "spore-reader", "level"), "Z", "templates.spore-reader"),
    (("templates", "spore-reader", "fields"), [], "templates.spore-reader"), (("templates", "spore-reader", "fields"), ["Bad Field"], "templates.spore-reader"),
    (("templates", "spore-reader", "fields"), ["a", "a"], "templates.spore-reader"), (("templates", "spore-reader", "fields"), "xenobotany", "templates.spore-reader"),
    (("templates", "spore-reader", "tags"), ["Bad"], "templates.spore-reader"), (("templates", "spore-reader", "evidence_types"), [5], "templates.spore-reader"),
    (("templates", "spore-reader", "checkers"), ["nope"], "templates.spore-reader"), (("templates", "spore-reader", "packs"), ["nope"], "templates.spore-reader"),
    (("templates", "spore-reader", "accept"), "source_check", "templates.spore-reader"), (("templates", "spore-reader", "accept"), KeyError, "templates.spore-reader"),
    (("templates", "spore-reader", "expected"), "  ", "templates.spore-reader"), (("templates", "spore-reader", "expected"), "x" * 401, "templates.spore-reader"),
    (("templates", "spore-reader", "name"), "", "templates.spore-reader"), (("templates", "spore-reader", "name"), "x" * 81, "templates.spore-reader"),
    (("templates", "spore-reader", "token_cap"), 0, "templates.spore-reader"), (("templates", "spore-reader", "token_cap"), 1_000_001, "templates.spore-reader"),
    (("templates", "spore-reader", "token_cap"), True, "templates.spore-reader"), (("templates", "spore-reader", "model_profile"), "Bad Profile", "templates.spore-reader"),
    (("templates", "spore-reader", "mystery"), 1, "templates.spore-reader"),
    (("generic",), "nope", "generic"), (("generic",), "lead-xeno", "generic"), (("generic",), 5, "generic"),
    (("limits",), [], "limits"), (("limits", "per_claim"), 0, "limits.per_claim"), (("limits", "per_claim"), 4, "limits.per_claim"), (("limits", "max_depht"), 3, "limits.max_depht"),
    (("limits", "max_depth"), 0, "limits.max_depth"),
])
def test_a_bad_registry_is_refused_and_says_where(path, value, where):
    assert R.validate_registry(mutate(path, value)) == {"ok": False, "error": "bad_registry", "where": where}
    assert R.plan(case(), mutate(path, value))["error"] == "bad_registry"


def test_the_edges_of_the_registry_that_are_allowed():
    r = reg(limits={"per_claim": 3, "max_depth": 10})
    assert R.validate_registry(r)["ok"] is True and R.validate_registry(reg(limits={"per_claim": 1}))["ok"] is True
    r = reg()
    r["templates"]["spore-reader"].update(token_cap=1_000_000, name="x" * 80, expected="y" * 400, model_profile="a" + "b" * 31)
    assert R.validate_registry(r)["ok"] is True
    r["templates"]["spore-reader"].update(token_cap=1, fields=["f" + "g" * 31])
    assert R.validate_registry(r)["ok"] is True
    r["templates"]["spore-reader"]["fields"] = ["f" + "g" * 32]
    assert R.validate_registry(r)["ok"] is False
    big = reg()
    for i in range(R.MAX_TEMPLATES - 5):
        big["templates"]["t%d" % i] = dict(big["templates"]["orbit-checker"])
    assert R.validate_registry(big)["ok"] is True
    assert len(big["templates"]) == 200
    big["templates"]["t-extra"] = dict(big["templates"]["orbit-checker"])
    assert R.validate_registry(big) == {"ok": False, "error": "bad_registry", "where": "templates"}           # 201
    many = reg()
    many["checkers"] = {"c%d" % i: {"level": "A"} for i in range(200)}
    many["templates"] = {"t": {"name": "T", "role": "worker", "fields": ["x"], "accept": "c0", "checkers": ["c0"], "expected": "e", "token_cap": 1, "level": "A"}}
    many["packs"], many["generic"] = {}, None
    assert R.validate_registry(many)["ok"] is True
    many["checkers"]["c200"] = {"level": "A"}
    assert R.validate_registry(many)["where"] == "checkers"


# ---------------------------------------------------------------- the case

@pytest.mark.parametrize("bad,code", [
    (None, "bad_case"), ([], "bad_case"), ({}, "bad_case"), (case(id="bad id"), "bad_case"), (case(id=5), "bad_case"), (case(extra=1), "bad_case"),
    (case(tokens=0), "bad_budget"), (case(tokens=True), "bad_budget"), (case(tokens=1.5), "bad_budget"), (case(tokens=R.MAX_CASE_TOKENS + 1), "bad_budget"),
    (case(claims=[]), "bad_claims"), (case(claims="x"), "bad_claims"), (case(claims=[5]), "bad_claims"),
    (case(claims=[{"id": "c.1", "question": "q"}]), "bad_claims"), (case(claims=[{"id": "c1"}]), "bad_claims"), (case(claims=[{"id": "c1", "question": " "}]), "bad_claims"),
    (case(claims=[{"id": "c1", "question": "q"}, {"id": "c1", "question": "q2"}]), "bad_claims"), (case(claims=[{"id": "c1", "question": "q", "extra": 1}]), "bad_claims"),
    (case(claims=[{"id": "c1", "question": "q", "fields": "x"}]), "bad_claims"), (case(claims=[{"id": "c1", "question": "q", "fields": ["Bad"]}]), "bad_claims"),
    (case(claims=[{"id": "c1", "question": "q", "tags": [1]}]), "bad_claims"), (case(claims=[{"id": "c1", "question": "q", "inputs": ["bad id"]}]), "bad_claims"),
    (case(claims=[{"id": "c1", "question": "q" * 1901}]), "bad_claims"),
])
def test_a_bad_case_is_refused_with_its_code(bad, code):
    assert R.plan(bad, reg())["error"] == code


def test_the_edges_of_the_case():
    ok = {"id": "k" * 40, "tokens": 10 ** 9, "claims": [{"id": "c" * 24, "question": "q" * 1900, "fields": ["xenobotany"], "inputs": ["E%d" % i for i in range(50)]}]}
    assert R.plan(ok, reg())["ok"] is True
    ok["id"] = "k" * 41
    assert R.plan(ok, reg())["error"] == "bad_case"
    ok["id"], ok["claims"][0]["question"] = "k", "q" * 1901
    assert R.plan(ok, reg())["error"] == "bad_claims"
    many = {"id": "k", "tokens": 10 ** 6, "claims": [{"id": "c%d" % i, "question": "q%d" % i, "fields": ["orbital-mechanics"]} for i in range(R.MAX_CLAIMS)]}
    assert R.plan(many, reg(limits={"max_width": 50, "max_live": 200, "max_total": 1000}))["ok"] is True
    many["claims"].append({"id": "extra", "question": "q"})
    assert R.plan(many, reg()) == {"ok": False, "error": "too_many_claims", "limit": 20}
    assert R.plan(case(claims=[{"id": "c1", "question": "q", "fields": ["xenobotany"]}]), reg())["plan"]["claims"] == {"c1": ["c1.root-analyst"]}      # equal score: the cheaper one, then the earlier name


def test_a_claim_with_no_field_goes_to_the_generic_template_and_a_template_with_other_evidence_does_not_fit():
    plan = R.plan(case(claims=[{"id": "c1", "question": "q"}]), reg())["plan"]
    assert plan["unmatched"] == ["c1"] and plan["agents"][0]["template"] == "field-researcher"
    odd = R.plan(case(claims=[{"id": "c1", "question": "q", "fields": ["xenobotany"], "evidence_types": ["radar"]}]), reg())["plan"]
    assert odd["unmatched"] == ["c1"]                       # both templates list evidence types and neither lists radar
    r = reg()
    r["templates"]["root-analyst"]["evidence_types"] = []
    fits = R.plan(case(claims=[{"id": "c1", "question": "q", "fields": ["xenobotany"], "evidence_types": ["radar"]}]), r)["plan"]
    assert fits["unmatched"] == [] and fits["agents"][-1]["template"] == "root-analyst"      # a template that lists none fits any evidence


def test_at_most_four_candidates_are_looked_at_per_claim():
    r = reg()
    for i in range(6):
        r["templates"]["extra%d" % i] = {"name": "E", "role": "specialist", "fields": ["xenobotany"], "tags": ["t%d" % i], "checkers": ["count_check"], "accept": "count_check",
                                         "expected": "e", "token_cap": 100, "level": "A"}
    c = case(claims=[{"id": "c1", "question": "q", "fields": ["xenobotany"], "tags": ["t4", "t5", "t3", "t2", "t1", "t0"]}])
    claims, _ = R._case(c)
    got = R._candidates(claims[0], R.validate_registry(r)["registry"]["templates"])
    assert len(got) == 4 and [g["template"] for g in got][:1] == ["extra0"]


# ---------------------------------------------------------------- no names in the code, never raises

def test_the_code_names_no_subject_and_no_model():
    src = inspect.getsource(R).lower()
    for word in ("gpt", "claude", "gemini", "anthropic", "openai", "llama", "mistral", "ollama", "medic", "physic", "chemi", "ballist", "forensic", "finance", "biolog",
                 "xenobotany", "botany", "orbit", "heraldry", "lichen", "lawyer", "detective", "judge", "critic", "advocate", "geolog", "astro", "cipher"):
        assert word not in src, word


def test_nothing_raises_on_odd_input():
    rnd = random.Random(5)
    pool = [None, "", "x", "\ud800", 0, 1, -1, 10 ** 400, 2.5, float("nan"), True, [], [1], {}, {"a": 1}, [{}], (1,), object(), reg(), case(), reg()["templates"], case()["claims"]]
    for _ in range(1500):
        assert isinstance(R.plan(rnd.choice(pool), rnd.choice(pool)), dict) and isinstance(R.validate_registry(rnd.choice(pool)), dict)
    for _ in range(300):
        assert R.spawn_request(rnd.choice(pool)) in (None,) or isinstance(R.spawn_request(rnd.choice(pool)), dict)
    for _ in range(600):
        r, c = copy.deepcopy(reg()), copy.deepcopy(case())
        for target in (r, c):
            node = target
            for _ in range(rnd.randint(1, 3)):
                key = rnd.choice(list(node)) if isinstance(node, dict) and node else None
                if key is None or not isinstance(node[key], (dict, list)):
                    break
                node = node[key] if isinstance(node[key], dict) else None
                if node is None:
                    break
            if isinstance(node, dict) and node:
                node[rnd.choice(list(node))] = rnd.choice(pool)
        assert isinstance(R.plan(c, r), dict)


def test_every_public_function_is_covered_here():
    public = sorted(n for n, f in inspect.getmembers(R, inspect.isfunction) if not n.startswith("_") and f.__module__ == R.__name__)
    assert public == ["plan", "spawn_request", "validate_registry"]


# ---------------------------------------------------------------- gaps found by the mutation run

def tpl(fields, cap=1000, **kw):
    t = {"name": "T", "role": "specialist", "fields": fields, "checkers": ["count_check"], "accept": "count_check", "expected": "e", "token_cap": cap, "level": "A"}
    t.update(kw)
    return t


def small(templates, **kw):
    r = {"version": 1, "checkers": {"count_check": {"level": "A"}}, "templates": templates}
    r.update(kw)
    return r


def one(fields=("x",), **kw):
    return {"id": "k", "tokens": 100000, "claims": [dict({"id": "c1", "question": "q", "fields": list(fields)}, **kw)]}


def test_equal_scores_and_equal_cost_pick_the_earlier_template_id():
    r = small({"bb-t": tpl(["x"]), "aa-t": tpl(["x"])})
    assert R.plan(one(), r)["plan"]["claims"] == {"c1": ["c1.aa-t"]}
    cheap = small({"aa-t": tpl(["x"], 900), "bb-t": tpl(["x"], 800)})
    assert R.plan(one(), cheap)["plan"]["claims"] == {"c1": ["c1.bb-t"]}                     # the same score: fewer tokens wins before the name does


def test_agents_of_one_claim_are_listed_by_template_name_not_by_score():
    out = R.plan(case(claims=[{"id": "c2", "question": "q", "fields": ["xenobotany"], "tags": ["spores"], "evidence_types": ["text"]}]), reg(limits={"per_claim": 2}))
    assert [a["agent"] for a in out["plan"]["agents"] if a["role"] != "leader"] == ["c2.root-analyst", "c2.spore-reader"]
    assert [a["reason"]["score"] for a in out["plan"]["agents"] if a["role"] != "leader"] == [10100, 10101]


def test_leaders_are_listed_by_name_and_hold_only_their_own_claims():
    r = small({"lead-b": tpl(["fb"], 500, role="leader"), "lead-a": tpl(["fa"], 400, role="leader"), "sp-a": tpl(["fa"]), "sp-b": tpl(["fb"])})
    c = {"id": "k", "tokens": 100000, "claims": [{"id": "c1", "question": "q", "fields": ["fb"]}, {"id": "c2", "question": "q", "fields": ["fa"]}]}
    out = R.plan(c, r)["plan"]
    assert [a["agent"] for a in out["agents"]] == ["lead.lead-a", "lead.lead-b", "c1.sp-b", "c2.sp-a"]
    agents = by_agent({"plan": out})
    assert agents["lead.lead-a"]["claims"] == ["c2"] and agents["lead.lead-b"]["claims"] == ["c1"] and agents["c1.sp-b"]["parent"] == "lead.lead-b"
    assert R.plan(one(("fa",)), small({"lead-a": tpl(["fa"], role="leader"), "lead-0": tpl(["fa"], 1, role="leader"), "sp": tpl(["fa"])}))["plan"]["agents"][0]["agent"] == "lead.lead-0"


def test_a_field_without_a_leader_template_is_led_by_the_orchestrator_and_a_leader_template_is_never_a_specialist():
    r = small({"sp": tpl(["x"]), "boss": tpl(["x"], role="leader"), "other": tpl(["y"], role="leader")})
    out = by_agent(R.plan(one(), r))
    assert sorted(out) == ["c1.sp", "lead.boss"] and out["c1.sp"]["parent"] == "lead.boss"
    assert by_agent(R.plan(one(("zz",)), small({"sp": tpl(["x"]), "boss": tpl(["zz"], role="leader")}, generic="sp")))["c1.sp"]["generic"] is True


def test_a_leader_holds_the_inputs_of_all_its_claims_up_to_fifty():
    r = small({"lead": tpl(["x"], role="leader"), "sp": tpl(["x"])}, limits={"max_width": 50})
    c = {"id": "k", "tokens": 100000, "claims": [{"id": "c1", "question": "q", "fields": ["x"], "inputs": ["A%d" % i for i in range(30)]},
                                                  {"id": "c2", "question": "q2", "fields": ["x"], "inputs": ["B%d" % i for i in range(30)]}]}
    out = by_agent(R.plan(c, r))
    assert len(out["lead.lead"]["inputs"]) == 50 and out["lead.lead"]["inputs"] == sorted(out["lead.lead"]["inputs"]) and len(out["c1.sp"]["inputs"]) == 30
    assert R.plan(one(inputs=["E%d" % i for i in range(51)]), r)["error"] == "bad_claims"
    assert R.plan(one(fields=["f%d" % i for i in range(51)]), r)["error"] == "bad_claims"
    assert R.plan(one(tags=["t%d" % i for i in range(51)]), r)["error"] == "bad_claims"


def test_time_and_rate_are_run_time_rules_not_part_of_a_plan():
    assert R.plan(case(), reg(limits={"max_seconds": 10}))["ok"] is True
    assert R.plan(case(), reg(limits={"spawn_per_minute": 600}))["ok"] is True


def test_the_digest_is_the_hash_of_the_plan_with_sorted_keys():
    import hashlib
    plan = R.plan(case(), reg())["plan"]
    body = {k: v for k, v in plan.items() if k != "digest"}
    assert plan["digest"] == hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    assert R.plan(case(tokens=60001), reg())["plan"]["digest"] != plan["digest"]


def test_a_generic_claim_is_never_above_level_b_even_if_its_template_and_checkers_are_level_a():
    r = reg()
    r["templates"]["field-researcher"].update(checkers=["count_check"], accept="count_check")
    assert r["templates"]["field-researcher"]["level"] == "A"
    agent = by_agent(R.plan(case(), r))["c4.field-researcher"]
    assert agent["generic"] is True and agent["level"] == "B" and agent["ceiling"] == "likely"
    r["templates"]["field-researcher"]["fields"] = ["heraldry"]            # now it is a normal match for the claim
    normal = by_agent(R.plan(case(), r))["c4.field-researcher"]
    assert normal["generic"] is False and normal["level"] == "A" and normal["ceiling"] is None


def test_the_exact_search_prunes_and_gives_up_at_exactly_its_node_limit(monkeypatch):
    t = {"t%d" % i: tpl(["x"], 100, tags=["g%d" % i]) for i in range(4)}
    wide = {"id": "k", "tokens": 10 ** 6, "claims": [{"id": "c%d" % i, "question": "q%d" % i, "fields": ["x"], "tags": ["g0"]} for i in range(8)]}
    r = small(t, limits={"max_width": 50, "max_live": 200, "max_total": 1000})
    assert R.plan(wide, r)["ok"] is True
    monkeypatch.setattr(R, "MAX_NODES", 100)
    assert R.plan(wide, r)["ok"] is True                    # pruning keeps the search small; without it 4 to the power 8 nodes would be needed
    monkeypatch.setattr(R, "MAX_NODES", 2)
    assert R.plan(one(), small({"sp": tpl(["x"])}))["ok"] is True       # a root and one leaf
    monkeypatch.setattr(R, "MAX_NODES", 1)
    assert R.plan(one(), small({"sp": tpl(["x"])}))["error"] == "too_complex"


def test_the_length_of_template_pack_and_checker_ids():
    long_ok, long_bad = "a" + "b" * 23, "a" + "b" * 24
    for name, ok in ((long_ok, True), (long_bad, False)):
        r = small({name: tpl(["x"])})
        assert R.validate_registry(r)["ok"] is ok
        r = small({"t": tpl(["x"], packs=["p"])}, packs={name: ["count_check"]})
        r["templates"]["t"]["packs"] = [name]
        assert R.validate_registry(r)["ok"] is ok
