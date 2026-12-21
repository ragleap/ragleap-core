"""Domain profiles (#2198): the profile format, hard limits that a profile may only tighten, and the output check. Invented domains only."""
import ast
import copy
import inspect
import pathlib
import random
import re

import pytest

from core.court import domain_profiles as D

CEILINGS = {"max_crates_per_order": 500, "max_orders_per_day": 5, "max_tokens": 200_000}


def orchard(**kw):
    base = {
        "version": 1,
        "id": "orchard-logistics",
        "name": "Orchard logistics",
        "roles": ["dispatcher", "safety-officer"],
        "outputs": {"analysis": [], "scenario": [], "route-plan": ["dispatcher"], "load-order": ["safety-officer", "dispatcher"]},
        "never_automatic": ["truck-booking", "load-order"],
        "limits": {"max_crates_per_order": 400, "max_orders_per_day": 5},
        "data": {"private": True, "keep_days": 30, "share_outside": False},
        "forbidden": ["Guaranteed delivery", "risk  free"],
    }
    base.update(kw)
    return base


def tide(**kw):
    base = {
        "version": 1,
        "id": "tide-survey",
        "name": "Tide survey",
        "roles": ["harbour-surveyor"],
        "outputs": {"tide-table-draft": ["harbour-surveyor"], "hypothesis": []},
        "never_automatic": [],
        "limits": {},
        "data": {"private": False, "keep_days": 0, "share_outside": True},
        "forbidden": [],
    }
    base.update(kw)
    return base


# ---------------------------------------------------------------- the format

def test_a_good_profile_comes_back_in_a_normal_form():
    out = D.validate_profile(orchard(), CEILINGS)
    assert out["ok"] is True
    p = out["profile"]
    assert p["roles"] == ["dispatcher", "safety-officer"]
    assert list(p["outputs"]) == ["analysis", "load-order", "route-plan", "scenario"]
    assert p["outputs"]["load-order"] == ["dispatcher", "safety-officer"]
    assert p["never_automatic"] == ["load-order", "truck-booking"]
    assert p["forbidden"] == ["guaranteed delivery", "risk free"]
    assert p["data"] == {"private": True, "keep_days": 30, "share_outside": False}
    assert D.validate_profile(tide(), {})["ok"] is True


def test_the_answer_of_validate_profile_is_taken_again():
    first = D.validate_profile(orchard(), CEILINGS)
    assert D.validate_profile(first, CEILINGS) == first


@pytest.mark.parametrize("field", ["ceilings", "max_tokens", "override", "grants", "Limits", "notes"])
def test_unknown_fields_are_refused(field):
    assert D.validate_profile(dict(orchard(), **{field: 1}), CEILINGS)["error"] == "unknown_field"


def test_a_key_that_is_not_text_is_refused_without_sorting():
    assert D.validate_profile({1: "x", "id": "orchard-logistics"}, CEILINGS) == {"ok": False, "error": "unknown_field", "field": "?"}
    assert D.validate_profile({None: 1, (1, 2): 2, "a": 3}, CEILINGS)["error"] == "unknown_field"


@pytest.mark.parametrize("field", D.FIELDS)
def test_each_field_is_required(field):
    rec = orchard()
    del rec[field]
    assert D.validate_profile(rec, CEILINGS) == {"ok": False, "error": "missing_field", "field": field}


@pytest.mark.parametrize("field, value, code", [
    ("version", 2, "bad_version"), ("version", True, "bad_version"), ("version", "1", "bad_version"),
    ("id", "Orchard", "bad_id"), ("id", "", "bad_id"), ("id", "a" * 41, "bad_id"), ("id", "1abc", "bad_id"),
    ("name", "", "bad_name"), ("name", "  ", "bad_name"), ("name", "x" * 81, "bad_name"), ("name", "a\nb", "bad_name"),
    ("roles", "dispatcher", "bad_roles"), ("roles", ["dispatcher", "dispatcher"], "bad_roles"), ("roles", ["Dispatcher"], "bad_roles"),
    ("outputs", {}, "bad_outputs"), ("outputs", [], "bad_outputs"), ("outputs", {"analysis": "dispatcher"}, "bad_outputs"),
    ("outputs", {"Analysis": []}, "bad_outputs"), ("outputs", {"analysis": ["dispatcher", "dispatcher"]}, "bad_outputs"),
    ("never_automatic", "truck-booking", "bad_never_automatic"), ("never_automatic", ["x", "x"], "bad_never_automatic"),
    ("limits", [], "bad_limits"), ("limits", {"max_orders_per_day": -1}, "bad_limits"), ("limits", {"max_orders_per_day": 1.0}, "bad_limits"),
    ("limits", {"max_orders_per_day": True}, "bad_limits"), ("limits", {"max_orders_per_day": D.MAX_VALUE + 1}, "bad_limits"),
    ("limits", {"Max": 1}, "bad_limits"), ("limits", {"max_orders_per_day": float("nan")}, "bad_limits"),
    ("data", {}, "bad_data"), ("data", {"private": 1, "keep_days": 1, "share_outside": False}, "bad_data"),
    ("data", {"private": True, "keep_days": D.MAX_KEEP_DAYS + 1, "share_outside": False}, "bad_data"),
    ("data", {"private": True, "keep_days": 1, "share_outside": False, "extra": 1}, "bad_data"),
    ("forbidden", "risk free", "bad_forbidden"), ("forbidden", [""], "bad_forbidden"), ("forbidden", ["  "], "bad_forbidden"),
    ("forbidden", ["!!!"], "bad_forbidden"), ("forbidden", ["Risk Free", "risk free"], "bad_forbidden"), ("forbidden", [1], "bad_forbidden"),
    ("forbidden", ["x" * (D.MAX_PHRASE + 1)], "bad_forbidden"), ("forbidden", ["a\x00b"], "bad_forbidden"),
])
def test_bad_fields_get_their_own_code(field, value, code):
    assert D.validate_profile(orchard(**{field: value}), CEILINGS)["error"] == code


def test_the_edges_of_the_format_are_allowed():
    edge = orchard(id="a" * 40, name="x" * 80, forbidden=["x" * D.MAX_PHRASE], data={"private": True, "keep_days": D.MAX_KEEP_DAYS, "share_outside": False},
                   limits={"max_orders_per_day": 0})
    assert D.validate_profile(edge, CEILINGS)["ok"] is True
    assert D.validate_profile(orchard(roles=[], outputs={"analysis": []}, never_automatic=[]), CEILINGS)["ok"] is True


def test_an_output_may_only_name_roles_the_profile_has():
    out = D.validate_profile(orchard(outputs={"route-plan": ["dispatcher", "night-clerk"]}), CEILINGS)
    assert out == {"ok": False, "error": "unknown_role", "kind": "route-plan", "role": "night-clerk"}


def test_a_never_automatic_output_with_no_signoff_role_is_refused():
    out = D.validate_profile(orchard(outputs={"analysis": [], "load-order": []}), CEILINGS)
    assert out == {"ok": False, "error": "empty_signoff", "kind": "load-order"}


def test_a_never_automatic_action_that_is_not_an_output_is_simply_not_allowed():
    out = D.validate_profile(orchard(never_automatic=["truck-booking"]), CEILINGS)
    assert out["ok"] is True and "truck-booking" not in out["profile"]["outputs"]


@pytest.mark.parametrize("field, size, limit", [("roles", D.MAX_ROLES, "roles"), ("never_automatic", D.MAX_NEVER, "never_automatic"),
                                                ("forbidden", D.MAX_FORBIDDEN, "forbidden")])
def test_lists_have_a_ceiling(field, size, limit):
    names = [f"w{i}" for i in range(size + 1)]
    rec = orchard(**{field: names[:size]})
    if field == "roles":
        rec["outputs"] = {"analysis": []}
    assert D.validate_profile(rec, CEILINGS)["ok"] is True
    rec[field] = names
    assert D.validate_profile(rec, CEILINGS) == {"ok": False, "error": "too_big", "what": limit, "limit": size}


def test_outputs_limits_and_ceilings_have_a_ceiling():
    kinds = {f"k{i}": [] for i in range(D.MAX_KINDS)}
    assert D.validate_profile(orchard(outputs=kinds, never_automatic=[]), CEILINGS)["ok"] is True
    kinds["k-extra"] = []
    assert D.validate_profile(orchard(outputs=kinds, never_automatic=[]), CEILINGS)["error"] == "too_big"
    many = {f"l{i}": 1 for i in range(D.MAX_LIMITS)}
    assert D.validate_profile(orchard(limits=many), many)["ok"] is True
    more = dict(many, extra=1)
    assert D.validate_profile(orchard(limits=more), many) == {"ok": False, "error": "too_big", "what": "limits", "limit": D.MAX_LIMITS}
    assert D.validate_profile(orchard(limits={}), more) == {"ok": False, "error": "too_big", "what": "ceilings", "limit": D.MAX_LIMITS}


# ---------------------------------------------------------------- hard limits: tighten only

def test_a_profile_that_lifts_a_hard_limit_is_refused_and_the_limit_is_named():
    out = D.validate_profile(orchard(limits={"max_crates_per_order": 501, "max_orders_per_day": 5}), CEILINGS)
    assert out == {"ok": False, "error": "lifts_hard_limit", "limit": "max_crates_per_order", "value": 501, "ceiling": 500}


def test_a_limit_equal_to_its_ceiling_is_allowed():
    assert D.validate_profile(orchard(limits={"max_crates_per_order": 500, "max_orders_per_day": 5}), CEILINGS)["ok"] is True


def test_each_limit_is_checked_and_the_first_name_in_order_is_reported():
    lifted = {"max_crates_per_order": 10 ** 6, "max_orders_per_day": 6}
    assert D.validate_profile(orchard(limits=lifted), CEILINGS)["limit"] == "max_crates_per_order"
    assert D.validate_profile(orchard(limits={"max_orders_per_day": 6}), CEILINGS)["limit"] == "max_orders_per_day"
    assert D.validate_profile(orchard(limits={"max_tokens": 200_001}), CEILINGS)["limit"] == "max_tokens"


def test_a_zero_ceiling_allows_only_zero():
    assert D.validate_profile(orchard(limits={"max_orders_per_day": 0}), {"max_orders_per_day": 0})["ok"] is True
    assert D.validate_profile(orchard(limits={"max_orders_per_day": 1}), {"max_orders_per_day": 0})["error"] == "lifts_hard_limit"


def test_a_limit_without_a_ceiling_is_refused():
    out = D.validate_profile(orchard(limits={"max_ladders": 2}), CEILINGS)
    assert out == {"ok": False, "error": "unknown_limit", "limit": "max_ladders"}
    assert D.validate_profile(orchard(), {})["error"] == "unknown_limit"


@pytest.mark.parametrize("ceilings", [None, [], "max_tokens", {"max_tokens": -1}, {"max_tokens": 2.0}, {"max_tokens": True},
                                      {"max_tokens": D.MAX_VALUE + 1}, {"Max": 1}, {1: 1}, {"max_tokens": float("nan")}, {"max_tokens": None}])
def test_bad_ceilings_are_refused(ceilings):
    assert D.validate_profile(orchard(limits={}), ceilings)["error"] == "bad_ceilings"


def test_validation_does_not_change_the_caller_data():
    rec, ceil = orchard(), dict(CEILINGS)
    before = copy.deepcopy((rec, ceil))
    D.validate_profile(rec, ceil)
    assert (rec, ceil) == before


# ---------------------------------------------------------------- the output check

def test_an_allowed_output_with_its_signoffs_and_clean_text_passes():
    out = D.check_output(orchard(), "load-order", "Load 300 crates on the north truck.", ["safety-officer", "dispatcher"])
    assert out == {"ok": True, "kind": "load-order", "signed": ["dispatcher", "safety-officer"], "screen": D.SCREEN}
    assert "screen, not a guarantee" in out["screen"]
    assert D.check_output(orchard(), "analysis", "", [])["ok"] is True


def test_an_output_kind_not_in_the_profile_is_refused():
    out = D.check_output(orchard(), "truck-booking", "Book the truck.", ["dispatcher", "safety-officer"])
    assert out == {"ok": False, "error": "output_not_allowed", "kind": "truck-booking"}
    assert D.check_output(tide(), "analysis", "x", [])["error"] == "output_not_allowed"


def test_an_output_that_needs_a_signoff_is_refused_without_it():
    out = D.check_output(orchard(), "load-order", "Load 300 crates.", ["dispatcher"])
    assert out == {"ok": False, "error": "missing_signoff", "kind": "load-order", "missing": ["safety-officer"]}
    assert D.check_output(orchard(), "load-order", "Load 300 crates.", [])["missing"] == ["dispatcher", "safety-officer"]
    assert D.check_output(tide(), "tide-table-draft", "High water at noon.", [])["error"] == "missing_signoff"
    assert D.check_output(tide(), "tide-table-draft", "High water at noon.", ("harbour-surveyor",))["ok"] is True
    assert D.check_output(tide(), "hypothesis", "The bar moved.", frozenset())["ok"] is True


def test_a_signoff_by_a_role_the_profile_does_not_know_is_refused():
    out = D.check_output(orchard(), "route-plan", "Go north.", ["dispatcher", "night-clerk"])
    assert out == {"ok": False, "error": "unknown_role", "role": "night-clerk"}


@pytest.mark.parametrize("text", ["This is GUARANTEED DELIVERY.", "risk free", "It is Risk\n\t Free!", "(risk free)", "guaranteed\u200b delivery",
                                  "\uff32\uff49\uff53\uff4b free", "x. Risk free", "risk free."])
def test_a_forbidden_phrase_is_found_in_any_case_and_spacing(text):
    out = D.check_output(orchard(), "analysis", text, [])
    assert out["ok"] is False and out["error"] == "forbidden_word" and out["kind"] == "analysis"
    assert out["phrase"] in ("guaranteed delivery", "risk free")


@pytest.mark.parametrize("text", ["riskfree", "risk freely", "risk free_x", "unrisk free", "guaranteed deliverys", "risk-free", "risk", ""])
def test_a_forbidden_phrase_matches_whole_words_only(text):
    assert D.check_output(orchard(), "analysis", text, [])["ok"] is True


def test_guarantee_does_not_match_guaranteed_so_a_profile_lists_both():
    one = tide(forbidden=["guarantee"])
    assert D.check_output(one, "hypothesis", "It is guaranteed.", [])["ok"] is True
    assert D.check_output(one, "hypothesis", "We guarantee it.", [])["phrase"] == "guarantee"
    both = tide(forbidden=["guarantee", "guaranteed"])
    assert D.check_output(both, "hypothesis", "It is guaranteed.", [])["phrase"] == "guaranteed"


def test_a_later_match_is_found_after_an_earlier_part_word():
    assert D.check_output(orchard(), "analysis", "risk freely, then risk free", [])["error"] == "forbidden_word"
    assert D.check_output(orchard(), "analysis", "unrisk free and risk freely", [])["ok"] is True


def test_forbidden_words_are_refused_even_with_every_signoff():
    out = D.check_output(orchard(), "load-order", "Guaranteed delivery by noon.", ["dispatcher", "safety-officer"])
    assert out["error"] == "forbidden_word"


@pytest.mark.parametrize("args, code", [
    (("Load", "x", []), "bad_kind"), ((None, "x", []), "bad_kind"), (("load-order", None, []), "bad_text"), (("load-order", b"x", []), "bad_text"),
    (("analysis", "x", "dispatcher"), "bad_signoffs"), (("analysis", "x", None), "bad_signoffs"), (("analysis", "x", ["Dispatcher"]), "bad_signoffs"),
    (("analysis", "x", [1]), "bad_signoffs"), (("analysis", "x", {"dispatcher": True}), "bad_signoffs"),
])
def test_bad_arguments_of_check_output(args, code):
    assert D.check_output(orchard(), *args)["error"] == code


def test_text_and_signoffs_have_a_ceiling():
    assert D.check_output(orchard(), "analysis", "x" * D.MAX_TEXT, [])["ok"] is True
    assert D.check_output(orchard(), "analysis", "x" * (D.MAX_TEXT + 1), []) == {"ok": False, "error": "too_big", "what": "text", "limit": D.MAX_TEXT}
    many = [f"r{i}" for i in range(D.MAX_SIGNOFFS + 1)]
    assert D.check_output(orchard(), "analysis", "x", many)["what"] == "signoffs"


def test_check_output_checks_the_profile_format_and_takes_the_answer_of_validate_profile():
    assert D.check_output(dict(orchard(), extra=1), "analysis", "x", [])["error"] == "unknown_field"
    assert D.check_output(orchard(outputs={"load-order": []}), "load-order", "x", [])["error"] == "empty_signoff"
    good = D.validate_profile(orchard(), CEILINGS)
    assert D.check_output(good, "route-plan", "Go north.", ["dispatcher"])["ok"] is True


# ---------------------------------------------------------------- fuzz: nothing raises

class Odd:
    """A value whose comparisons and hash raise: no check may lean on them."""

    def __eq__(self, other):
        raise RuntimeError("eq")

    def __lt__(self, other):
        raise RuntimeError("lt")

    __hash__ = None


def nested(depth):
    value = [float("nan")]
    for i in range(depth):
        value = {"x": value, i: [value]}
    return value


JUNK = [None, "", " ", "x", "analysis", "load-order", "dispatcher", "\ud800", "a\x00b", "\u200b", 0, 1, -1, True, False, 2.5, float("nan"), float("inf"),
        -float("inf"), 10 ** 400, -(10 ** 400), D.MAX_VALUE, D.MAX_VALUE + 1, b"x", bytearray(b"x"), [], [1], ["x", 1, None], {}, {1: 2},
        {"a": 1, 2: "b", None: [], (1,): {}}, {"max_tokens": float("nan")}, {"max_tokens": 10 ** 400}, {"max_tokens": 1, 2: 3}, [{}], nested(30),
        (1,), set(), frozenset({"x"}), {"dispatcher"}, Odd(), [Odd()], {"k": Odd()}, object(), "x" * (D.MAX_TEXT + 1), ["w"] * 1000]


def junk_profile(rnd):
    rec = orchard()
    for _ in range(rnd.randint(1, 3)):
        field = rnd.choice(list(D.FIELDS) + ["extra", 1, None, (1,)])
        rec[field] = rnd.choice(JUNK)
    if rnd.random() < 0.3:
        rec["outputs"] = {rnd.choice(["analysis", "load-order", 1, None, (1,)]): rnd.choice(JUNK)}
    if rnd.random() < 0.3:
        rec["data"] = {rnd.choice(list(D.DATA_FIELDS) + [1, None]): rnd.choice(JUNK)}
    if rnd.random() < 0.3:
        rec["limits"] = {rnd.choice(["max_tokens", "max_orders_per_day", 1, None]): rnd.choice(JUNK)}
    return rec


def answer_is_shaped(out):
    assert type(out) is dict and out["ok"] in (True, False)
    if not out["ok"]:
        assert type(out["error"]) is str


def public_calls():
    return {"validate_profile": [orchard(), CEILINGS], "check_output": [orchard(), "load-order", "x", ["dispatcher", "safety-officer"]],
            "effective_limits": [orchard(), CEILINGS]}


def test_nothing_raises_on_junk_in_any_argument():
    rnd = random.Random(2198)
    for _ in range(2000):
        prof = rnd.choice([rnd.choice(JUNK), orchard(), junk_profile(rnd), {"ok": True, "profile": rnd.choice(JUNK + [junk_profile(rnd)])}])
        ceil = rnd.choice([rnd.choice(JUNK), CEILINGS, {rnd.choice(["max_tokens", 1, None, "Max"]): rnd.choice(JUNK)}])
        for out in (D.validate_profile(prof, ceil), D.effective_limits(prof, ceil), D.check_output(prof, rnd.choice(JUNK), rnd.choice(JUNK), rnd.choice(JUNK)),
                    D.check_output(orchard(), "analysis", rnd.choice(JUNK), []), D.check_output(orchard(), "load-order", "x", rnd.choice(JUNK))):
            answer_is_shaped(out)


def test_every_argument_position_takes_every_junk_value():
    for name, args in public_calls().items():
        for pos in range(len(args)):
            for value in JUNK:
                answer_is_shaped(getattr(D, name)(*[value if i == pos else a for i, a in enumerate(args)]))


def test_every_profile_field_takes_every_junk_value():
    for field in D.FIELDS:
        for value in JUNK:
            rec = orchard(**{field: value})
            answer_is_shaped(D.validate_profile(rec, CEILINGS))
            answer_is_shaped(D.effective_limits(rec, CEILINGS))
            answer_is_shaped(D.check_output(rec, "analysis", "x", []))
    for field in D.DATA_FIELDS:
        for value in JUNK:
            answer_is_shaped(D.validate_profile(orchard(data=dict(orchard()["data"], **{field: value})), CEILINGS))
    for value in JUNK:
        for rec in (orchard(outputs={"analysis": value}), orchard(outputs={"analysis": [], "load-order": [value]}), orchard(limits={"max_tokens": value}),
                    orchard(forbidden=[value]), orchard(roles=[value]), orchard(never_automatic=[value])):
            answer_is_shaped(D.validate_profile(rec, CEILINGS))
        answer_is_shaped(D.validate_profile(orchard(limits={}), {"max_tokens": value}))
        answer_is_shaped(D.effective_limits(orchard(limits={}), {"max_tokens": value}))


def test_mixed_type_keys_are_refused_without_sorting_them():
    mixed = {"a": 1, 2: "b", None: [], (1,): {}}
    assert D.validate_profile(orchard(outputs=mixed), CEILINGS)["error"] == "bad_outputs"
    assert D.validate_profile(orchard(limits=mixed), CEILINGS)["error"] == "bad_limits"
    assert D.validate_profile(orchard(data=mixed), CEILINGS)["error"] == "bad_data"
    assert D.validate_profile(orchard(limits={}), mixed)["error"] == "bad_ceilings"
    assert D.validate_profile({**orchard(), 3: 1}, CEILINGS)["error"] == "unknown_field"


def test_the_answer_is_the_same_every_time():
    first = (D.validate_profile(orchard(), CEILINGS), D.check_output(orchard(), "analysis", "Risk free!", []))
    for _ in range(5):
        rec = orchard(roles=list(reversed(orchard()["roles"])), forbidden=list(reversed(orchard()["forbidden"])))
        rec["outputs"] = dict(reversed(list(orchard()["outputs"].items())))
        assert (D.validate_profile(copy.deepcopy(rec), dict(reversed(list(CEILINGS.items())))), D.check_output(rec, "analysis", "Risk free!", [])) == first


# ---------------------------------------------------------------- no real names in the source, the tests or the page

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _words(spaced):
    """The names are written with a `|` inside each one, so this file never holds a name it bans."""
    return [w.replace("|", "").replace("_", " ") for w in spaced.split()]


# Regulators, agencies, exchanges and alliances: whole words, upper case exactly.
ACRONYMS = _words("S|EC F|DA NA|TO F|BI C|IA N|SA CF|TC FIN|RA F|CA ES|MA E|MA MH|RA NY|SE NAS|DAQ L|SE C|ME D|EA A|TF I|MF W|HO")
# Organisations, companies and product names: whole words, any case.
NAMES = _words("inter|pol euro|pol pfi|zer mod|erna bay|er nova|rtis gold|man black|rock lock|heed rayt|heon reut|ers bloom|berg penta|gon "
               "scotland_y|ard asp|irin ibu|profen parac|etamol fent|anyl morp|hine ins|ulin warf|arin metf|ormin bina|nce coin|base")
# Broad fields: any part of a word, any case. The page may name these fields, the code and the tests may not.
FIELD_WORDS = _words("fin|anc trad|ing med|ic clin|ic pati|ent diag|nos def|ence def|ense mili|tary wea|pon pol|ice journ|alis law|yer sto|ck bitc|oin dr|ug")


def real_names(text, fields=True):
    found = [w for w in ACRONYMS if re.search(rf"(?<![A-Za-z0-9_]){w}(?![A-Za-z0-9_])", text)]
    found += [w for w in NAMES if re.search(rf"(?<![A-Za-z0-9_]){w}(?![A-Za-z0-9_])", text, re.IGNORECASE)]
    if fields:
        found += [w for w in FIELD_WORDS if w in text.lower()]
    return found


def test_the_scan_finds_a_name_when_one_is_there():
    assert real_names("The " + ACRONYMS[0] + " said so.") == [ACRONYMS[0]]
    assert real_names("ask " + NAMES[0].upper() + " now", fields=False) == [NAMES[0]]
    assert real_names("A " + FIELD_WORDS[0] + "e desk") == [FIELD_WORDS[0]]
    assert real_names("max_" + ACRONYMS[0] + "ONDS and security reviewer and signatory") == []


def test_the_module_and_the_tests_name_no_real_organisation_and_no_field():
    files = [ROOT / "core" / "court" / "domain_profiles.py", *sorted((ROOT / "tests").glob("test_court_domain_profiles*.py"))]
    assert len(files) >= 2
    for path in files:
        assert real_names(path.read_text()) == [], path.name


def test_the_page_names_broad_fields_but_no_real_organisation():
    page = (ROOT / "docs" / "court-domain-profiles.md").read_text()
    assert real_names(page, fields=False) == []
    for field in _words("Trad|ing_and_fin|ance Med|ical Def|ence_and_security Pol|ice,_advocates_and_journ|alists Research"):
        assert f"**{field}.**" in page, field


# ---------------------------------------------------------------- the limits that apply

def test_effective_limits_take_the_lower_value_and_keep_every_ceiling():
    out = D.effective_limits(orchard(), CEILINGS)
    assert out == {"ok": True, "limits": {"max_crates_per_order": 400, "max_orders_per_day": 5, "max_tokens": 200_000},
                   "tightened": ["max_crates_per_order"]}


def test_effective_limits_are_never_higher_than_a_ceiling():
    for value in (0, 1, 499, 500):
        out = D.effective_limits(orchard(limits={"max_crates_per_order": value}), CEILINGS)
        assert out["limits"]["max_crates_per_order"] == value
        assert all(out["limits"][k] <= CEILINGS[k] for k in CEILINGS)
    assert D.effective_limits(orchard(limits={}), CEILINGS) == {"ok": True, "limits": CEILINGS, "tightened": []}
    assert D.effective_limits(orchard(limits={}), {}) == {"ok": True, "limits": {}, "tightened": []}


def test_effective_limits_refuse_a_profile_that_lifts_a_limit_instead_of_cutting_it_down():
    out = D.effective_limits(orchard(limits={"max_orders_per_day": 6}), CEILINGS)
    assert out == {"ok": False, "error": "lifts_hard_limit", "limit": "max_orders_per_day", "value": 6, "ceiling": 5}
    assert D.effective_limits(orchard(limits={"max_ladders": 1}), CEILINGS)["error"] == "unknown_limit"
    assert D.effective_limits(orchard(), None)["error"] == "bad_ceilings"
    assert D.effective_limits(None, CEILINGS)["error"] == "bad_profile"


def test_effective_limits_take_the_answer_of_validate_profile_and_change_nothing():
    rec, ceil = orchard(), dict(CEILINGS)
    before = copy.deepcopy((rec, ceil))
    good = D.validate_profile(rec, ceil)
    assert D.effective_limits(good, ceil) == D.effective_limits(rec, ceil)
    assert (rec, ceil) == before


def test_every_public_function_is_covered_here():
    public = sorted(n for n, f in inspect.getmembers(D, inspect.isfunction) if not n.startswith("_") and f.__module__ == D.__name__)
    assert public == ["check_output", "effective_limits", "validate_profile"] == sorted(public_calls())


def test_the_code_reads_no_clock_no_network_and_no_randomness():
    tree = ast.parse(inspect.getsource(D))
    imported = sorted({a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
                      | {f"{n.module}.{a.name}" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names})
    assert imported == ["re", "unicodedata"]
    called = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not called & {"now", "utcnow", "today", "time", "open", "urandom", "random", "search", "match", "sub"}
    patterns = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "compile"]
    assert patterns and all(isinstance(n.args[0], ast.Constant) for n in patterns)    # caller text is never made into a pattern
