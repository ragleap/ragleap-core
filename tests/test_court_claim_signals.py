"""core/court/claim_signals.py: known answers on synthetic, labelled records, and refusals that never raise.

Every claim, policy and amount here is synthetic: no published insurance case with record-level dates and amounts was found and checked,
so none is used. The ids are opaque and name no one.
"""
import inspect
import json
from decimal import Decimal
from fractions import Fraction

import pytest

from core.court import claim_signals as C

SOURCE = "claims review rule in E90, version of 2024-01-01 (synthetic)"


def _claim(claim, policy, ref, filed, **more):
    return {"claim": claim, "policy": policy, "ref": ref, "filed": filed, **more}


def _event(policy, ref, event, day):
    return {"policy": policy, "ref": ref, "event": event, "date": day}


# ---------------------------------------------------------------- claim timing (synthetic)

POLICIES = [_event("P1", "E1", "start", "2024-01-10"), _event("P1", "E2", "increase", "2024-03-01"), _event("P1", "E3", "cancel", "2024-06-30"),
            _event("P2", "E4", "start", "2024-02-01")]
CLAIMS = [_claim("C1", "P1", "E5", "2024-01-20", loss="2024-01-18"),     # 10 days after start
          _claim("C2", "P1", "E6", "2024-03-15"),                         # 14 days after the increase
          _claim("C3", "P1", "E7", "2024-06-25"),                         # 5 days before the cancel
          _claim("C4", "P2", "E8", "2024-05-01", loss="2024-01-25"),     # loss 7 days before start
          _claim("C5", "P2", "E9", "2024-01-30", loss="2024-01-29"),     # filed 2 days and loss 3 days before start
          _claim("C6", "P9", "E10", "2024-04-01")]                        # no such policy in the list


def test_claim_timing_known_answers():
    r = C.claim_timing(CLAIMS, POLICIES, 14, SOURCE)
    assert r["ok"] is True and r["source"] == SOURCE and (r["claims"], r["policies"]) == (6, 2)
    assert [(x["claim"], x["days_after"]) for x in r["after_start"]] == [("C1", 10)]
    assert r["after_start"][0]["entries"] == [{"list": "claims", "index": 0, "ref": "E5"}, {"list": "policies", "index": 0, "ref": "E1"}]
    assert [(x["claim"], x["days_after"], x["increase"]) for x in r["after_increase"]] == [("C2", 14, "2024-03-01")]
    assert [(x["claim"], x["days_before"]) for x in r["before_cancel"]] == [("C3", 5)]
    facts = r["facts"]
    assert [(x["claim"], x["days_before_start"]) for x in facts["filed_before_start"]] == [("C5", 2)]
    assert [(x["claim"], x["days_before_start"]) for x in facts["loss_before_start"]] == [("C5", 3), ("C4", 7)]
    assert [x["claim"] for x in facts["no_policy"]] == ["C6"] and r["truncated"] is False
    assert r["false_positive_rate"] is None and "not measured" in r["false_positive_note"]
    assert any("new car" in x for x in r["innocent_explanations"])


def test_claim_timing_window_edges():
    r = C.claim_timing(CLAIMS, POLICIES, 13, SOURCE)
    assert r["after_increase"] == [] and [x["claim"] for x in r["after_start"]] == ["C1"]
    r = C.claim_timing(CLAIMS, POLICIES, 4, SOURCE)
    assert r["after_start"] == [] and r["before_cancel"] == []
    same_day = [_claim("C1", "P1", "E5", "2024-01-10"), _claim("C2", "P1", "E6", "2024-06-30")]
    r = C.claim_timing(same_day, POLICIES, 0, SOURCE)
    assert [x["claim"] for x in r["after_start"]] == ["C1"] and [x["claim"] for x in r["before_cancel"]] == ["C2"]


def test_claim_timing_leap_day_and_several_increases():
    pols = [_event("P1", "E1", "start", "2024-02-28"), _event("P1", "E2", "increase", "2024-03-01"),
            _event("P1", "E3", "increase", "2024-02-29")]
    r = C.claim_timing([_claim("C1", "P1", "E4", "2024-03-01")], pols, 2, SOURCE)
    assert r["after_start"][0]["days_after"] == 2
    assert [(x["increase"], x["days_after"]) for x in r["after_increase"]] == [("2024-02-29", 1), ("2024-03-01", 0)]


def test_claim_timing_policy_refusals():
    start = _event("P1", "E1", "start", "2024-01-10")
    assert C.claim_timing([], [start, start], 1, SOURCE)["error"] == "duplicate_start"
    cancel = _event("P1", "E2", "cancel", "2024-02-10")
    assert C.claim_timing([], [start, cancel, cancel], 1, SOURCE) == {"ok": False, "error": "duplicate_cancel", "list": "policies", "index": 2}
    assert C.claim_timing([], [cancel], 1, SOURCE)["error"] == "missing_start"
    assert C.claim_timing([], [start, _event("P1", "E2", "increase", "2024-01-09")], 1, SOURCE)["error"] == "bad_policy_dates"
    assert C.claim_timing([], [_event("P1", "E1", "renew", "2024-01-10")], 1, SOURCE)["error"] == "bad_event"


def test_claim_timing_claim_refusals():
    good = _claim("C1", "P1", "E1", "2024-01-10")
    assert C.claim_timing([good, good], [], 1, SOURCE) == {"ok": False, "error": "duplicate_claim", "list": "claims", "index": 1}
    assert C.claim_timing([{**good, "claimant": "Jane Doe"}], [], 1, SOURCE)["error"] == "bad_claimant"
    assert C.claim_timing([{**good, "name": "x"}], [], 1, SOURCE)["field"] == "name"
    assert C.claim_timing([{**good, "amount": "0"}], [], 1, SOURCE)["error"] == "bad_amount"
    for bad in (-1, C.MAX_WINDOW + 1, True, "3", 1.0):
        assert C.claim_timing([good], [], bad, SOURCE)["error"] == "bad_window"
    for bad in ("", "   ", None, 7, "x" * 501, "line\nbreak"):
        assert C.claim_timing([good], [], 1, bad)["error"] == "bad_source"


def test_claim_timing_truncates_at_the_group_limit():
    claims = [_claim(f"C{i}", "P9", "E1", "2024-01-01") for i in range(C.MAX_GROUPS + 1)]
    r = C.claim_timing(claims, [], 1, SOURCE)
    assert r["truncated"] is True and len(r["facts"]["no_policy"]) == C.MAX_GROUPS


# ---------------------------------------------------------------- repeated claimants (synthetic)

REPEATS = [_claim("R1", "P1", "E1", "2024-01-01", bank_account="b1", phone="t1"), _claim("R2", "P2", "E2", "2024-01-10", bank_account="b1"),
           _claim("R3", "P3", "E3", "2024-01-20", bank_account="b1"), _claim("R4", "P4", "E4", "2024-03-01", bank_account="b1"),
           _claim("R5", "P5", "E5", "2024-01-05", bank_account="b2", phone="t1"), _claim("R6", "P6", "E6", "2024-01-06", bank_account="b2")]


def test_repeated_claimants_known_answers():
    r = C.repeated_claimants(REPEATS, ["bank_account"], 3, 30, SOURCE)
    assert r["ok"] is True and r["with_key"] == {"bank_account": 6} and r["source"] == SOURCE
    assert [(g["value"], g["claims"], g["span_days"]) for g in r["groups"]] == [("b1", ["R1", "R2", "R3"], 19)]
    assert r["groups"][0]["entries"][2] == {"list": "claims", "index": 2, "ref": "E3"}
    assert r["false_positive_rate"] is None and "not measured" in r["false_positive_note"]
    assert any("household" in x for x in r["innocent_explanations"])


def test_repeated_claimants_window_edges_and_key_order():
    r = C.repeated_claimants(REPEATS, ["phone", "bank_account"], 2, 9, SOURCE)
    assert r["keys"] == ["bank_account", "phone"] and r["with_key"] == {"bank_account": 6, "phone": 2}
    assert [(g["key"], g["value"], g["claims"]) for g in r["groups"]] == [("bank_account", "b1", ["R1", "R2"]),
                                                                         ("bank_account", "b2", ["R5", "R6"]), ("phone", "t1", ["R1", "R5"])]
    r = C.repeated_claimants(REPEATS, ["bank_account"], 2, 8, SOURCE)
    assert [g["value"] for g in r["groups"]] == ["b2"]
    r = C.repeated_claimants(REPEATS, ["bank_account"], 2, 0, SOURCE)
    assert r["groups"] == []


def test_repeated_claimants_lists_only_maximal_windows():
    rows = [_claim(f"Q{d}", "P1", f"E{d}", f"2024-01-0{d}", repairer="r1") for d in (1, 2, 3, 6)]
    r = C.repeated_claimants(rows, ["repairer"], 2, 2, SOURCE)
    assert [g["claims"] for g in r["groups"]] == [["Q1", "Q2", "Q3"]]
    r = C.repeated_claimants(rows, ["repairer"], 2, 3, SOURCE)
    assert [g["claims"] for g in r["groups"]] == [["Q1", "Q2", "Q3"], ["Q3", "Q6"]]


def test_repeated_claimants_refusals():
    for bad in ([], ["name"], ["phone", "phone"], "phone", [1], list(C.CLAIM_KEYS) + ["phone"], None):
        assert C.repeated_claimants(REPEATS, bad, 2, 1, SOURCE)["error"] == "bad_keys", bad
    for bad in (1, 0, True, "3", 2.0, C.MAX_ENTRIES + 1):
        assert C.repeated_claimants(REPEATS, ["phone"], bad, 1, SOURCE)["error"] == "bad_min_claims", bad
    assert C.repeated_claimants(REPEATS, ["phone"], 2, -1, SOURCE)["error"] == "bad_window"
    assert C.repeated_claimants(REPEATS, ["phone"], 2, 1, "")["error"] == "bad_source"


def test_repeated_claimants_truncate_at_the_group_limit():
    rows = [_claim(f"C{i}-{j}", "P1", "E1", "2024-01-01", phone=f"t{i}") for i in range(C.MAX_GROUPS + 1) for j in range(2)]
    r = C.repeated_claimants(rows, ["phone"], 2, 0, SOURCE)
    assert r["truncated"] is True and len(r["groups"]) == C.MAX_GROUPS


# ---------------------------------------------------------------- amount patterns (synthetic)

LIMIT_SOURCE = "settlement authority limit in E91, version of 2024-01-01 (synthetic)"
AMOUNTS = [_claim("A1", "P1", "E1", "2024-02-01", amount="9500"),        # on the band floor: in
           _claim("A2", "P2", "E2", "2024-02-02", amount="9999.99"),
           _claim("A3", "P3", "E3", "2024-02-03", amount="10000"),       # at the limit: not under it
           _claim("A4", "P4", "E4", "2024-02-04", amount="9499.99"),     # below the band
           _claim("A5", "P5", "E5", "2024-01-15", amount="9999.990"),    # the same amount as A2, written differently
           _claim("A6", "P6", "E6", "2024-02-06")]                        # no amount


def test_amount_patterns_known_answers():
    r = C.amount_patterns(AMOUNTS, "10000", "500", LIMIT_SOURCE)
    assert r["ok"] is True and r["source"] == LIMIT_SOURCE and r["band_floor"]["exact"] == "9500"
    assert (r["claims"], r["with_amount"], r["at_or_above_limit"]) == (6, 5, 1)
    assert [(x["claim"], x["below_limit_by"]["exact"]) for x in r["just_under"]] == [("A5", "1/100"), ("A1", "500"), ("A2", "1/100")]
    assert [(g["amount"]["exact"], g["claims"]) for g in r["repeated_amounts"]] == [("999999/100", ["A5", "A2"])]
    assert r["repeated_amounts"][0]["entries"] == [{"list": "claims", "index": 4, "ref": "E5"}, {"list": "claims", "index": 1, "ref": "E2"}]
    assert r["false_positive_rate"] is None and "not measured" in r["false_positive_note"]
    assert any("price list" in x for x in r["innocent_explanations"])


def test_amount_patterns_exact_band_edges():
    rows = [_claim("F1", "P1", "E1", "2024-01-01", amount="2999/3"), _claim("F2", "P1", "E2", "2024-01-02", amount="999.666")]
    r = C.amount_patterns(rows, "1000", "1/3", LIMIT_SOURCE)
    assert [x["claim"] for x in r["just_under"]] == ["F1"] and r["just_under"][0]["below_limit_by"]["exact"] == "1/3"
    r = C.amount_patterns(rows, "1000", "1000", LIMIT_SOURCE)
    assert [x["claim"] for x in r["just_under"]] == ["F1", "F2"] and r["repeated_amounts"] == []


def test_amount_patterns_refusals():
    for bad in ("0", "-1", 1.5, None, "x", 10 ** 5000):
        assert C.amount_patterns(AMOUNTS, bad, "1", LIMIT_SOURCE)["error"] == "bad_limit", bad
    for bad in ("0", "10001", 1.5, None, "-1"):
        assert C.amount_patterns(AMOUNTS, "10000", bad, LIMIT_SOURCE)["error"] == "bad_band", bad
    assert C.amount_patterns(AMOUNTS, "10000", "1", "")["error"] == "bad_source"
    mixed = AMOUNTS + [_claim("A7", "P7", "E7", "2024-02-07", amount="1", unit="EUR")]
    assert C.amount_patterns(mixed, "10000", "1", LIMIT_SOURCE)["error"] == "mixed_units"
    huge = [_claim(f"H{p}", "P1", "E1", "2024-01-01", amount=f"1/{p}") for p in _primes(2000)]
    assert C.amount_patterns(huge, "10000", "1", LIMIT_SOURCE)["error"] == "too_big"


def test_amount_patterns_truncate_at_the_group_limit():
    rows = [_claim(f"C{i}-{j}", "P1", "E1", "2024-01-01", amount=str(i + 1)) for i in range(C.MAX_GROUPS + 1) for j in range(2)]
    r = C.amount_patterns(rows, "100000", "1", LIMIT_SOURCE)
    assert r["truncated"] is True and len(r["repeated_amounts"]) == C.MAX_GROUPS


def _primes(n):
    out, k = [], 2
    while len(out) < n:
        if all(k % p for p in out if p * p <= k):
            out.append(k)
        k += 1
    return out


# ---------------------------------------------------------------- never raises

BAD = [None, True, 0, [], {}, set(), 1.5, "", "x", "not an id!", b"x", object(), 10 ** 5000, -10 ** 5000, [[1, [2]]], {"a": []},
       {1: "x", "zz": 2}, Decimal("NaN"), float("nan"), Fraction(10 ** 5000), Fraction(1, 3 ** 20000), Fraction(1, 2), "E0", "2024-02-30",
       "1e999", "-5", "1/0"]
FULL_CLAIM = _claim("C1", "P1", "E1", "2024-01-20", loss="2024-01-19", amount="900", unit="EUR", claimant="k1", address="a1",
                    bank_account="b1", phone="t1", repairer="r1", provider="m1")
START = _event("P1", "E2", "start", "2024-01-10")
VALID = {
    "claim_timing": ([FULL_CLAIM], [START], 30, SOURCE),
    "repeated_claimants": ([FULL_CLAIM, {**FULL_CLAIM, "claim": "C2"}], ["bank_account"], 2, 30, SOURCE),
    "amount_patterns": ([FULL_CLAIM, {**FULL_CLAIM, "claim": "C2"}], "1000", "200", SOURCE),
}
TEXT_OK = ("x", "not an id!", "E0", "2024-02-30", "1e999", "-5", "1/0")
ID_OK = ("x", "E0", "2024-02-30", "1e999", "-5")              # opaque ids: letters, digits and _ . : -
ID_FIELDS = ("claim", "policy", *C.CLAIM_KEYS)
FIELD_OK = {(k, v) for k in ID_FIELDS for v in ID_OK} | {("unit", v) for v in TEXT_OK}
SOURCE_POSITION = {"claim_timing": 3, "repeated_claimants": 4, "amount_patterns": 3}
WINDOW_POSITION = {"claim_timing": 2, "repeated_claimants": 3}
MUST_HAVE = {"claims": set(C._CLAIM_REQUIRED), "policies": {"policy", "ref", "event", "date"}}
LIST_NAME = {("claim_timing", 0): "claims", ("claim_timing", 1): "policies", ("repeated_claimants", 0): "claims",
             ("amount_patterns", 0): "claims"}
PUBLIC = sorted(n for n, f in inspect.getmembers(C, inspect.isfunction) if not n.startswith("_") and f.__module__ == C.__name__)


def _may_succeed(name, position, bad):
    """A few values from BAD are valid in some positions: an empty list of records, a window of 0, and any text as a source."""
    if type(bad) is list and bad == []:
        return (name, position) in LIST_NAME
    if type(bad) is int and bad == 0:
        return WINDOW_POSITION.get(name) == position
    return SOURCE_POSITION.get(name) == position and bad in TEXT_OK


def test_public_functions_are_the_ones_fuzzed():
    assert PUBLIC == sorted(VALID)


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert getattr(C, name)(*args)["ok"] is True, name


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_position_is_a_refusal(name):
    args = VALID[name]
    for position in range(len(args)):
        for bad in BAD:
            trial = list(args)
            trial[position] = bad
            out = getattr(C, name)(*trial)
            assert type(out) is dict and out["ok"] in (True, False), (name, position, bad)
            if not _may_succeed(name, position, bad):
                assert out["ok"] is False and isinstance(out["error"], str), (name, position, bad)


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_record_field_is_a_refusal(name):
    args = VALID[name]
    for position, records in enumerate(args):
        if (name, position) not in LIST_NAME:
            continue
        for key in records[0]:
            for bad in BAD:
                trial = list(args)
                trial[position] = [{**records[0], key: bad}] + list(records[1:])
                out = getattr(C, name)(*trial)
                assert type(out) is dict and out["ok"] in (True, False), (name, position, key, bad)
                if not (type(bad) is str and (key, bad) in FIELD_OK):
                    assert out["ok"] is False and isinstance(out["error"], str), (name, position, key, bad)


@pytest.mark.parametrize("name", sorted(VALID))
def test_records_that_are_not_dicts_or_lack_fields_are_refused(name):
    args = VALID[name]
    for position, records in enumerate(args):
        if (name, position) not in LIST_NAME:
            continue
        for bad in BAD:
            trial = list(args)
            trial[position] = [bad]
            assert getattr(C, name)(*trial)["ok"] is False, (name, position, bad)
        for key in records[0]:
            trial = list(args)
            trial[position] = [{k: v for k, v in records[0].items() if k != key}]
            out = getattr(C, name)(*trial)
            assert out["ok"] is (key not in MUST_HAVE[LIST_NAME[(name, position)]]), (name, position, key)
        trial = list(args)
        trial[position] = [records[0]] * (C.MAX_ENTRIES + 1)
        assert getattr(C, name)(*trial)["error"] == "bad_entries"


def test_results_are_deterministic_and_json():
    for name, args in VALID.items():
        assert json.dumps(getattr(C, name)(*args), sort_keys=True) == json.dumps(getattr(C, name)(*args), sort_keys=True)
    assert json.dumps(C.claim_timing(CLAIMS, POLICIES, 14, SOURCE))


ACCUSING = ("fraud", "launder", "suspicious", "guilty", "criminal", "this is a match", "the cause was")


def test_wording_never_accuses():
    outputs = [json.dumps(getattr(C, name)(*args)) for name, args in VALID.items()]
    outputs.append(json.dumps(C.claim_timing(CLAIMS, POLICIES, 14, SOURCE)))
    outputs.append(json.dumps(C.repeated_claimants(REPEATS, ["phone", "bank_account"], 2, 9, SOURCE)))
    outputs.append(json.dumps(C.amount_patterns(AMOUNTS, "10000", "500", LIMIT_SOURCE)))
    for text in [*outputs, inspect.getsource(C)]:
        low = text.lower()
        for word in ACCUSING:
            assert word not in low, word
