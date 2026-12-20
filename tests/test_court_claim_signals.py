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


# ---------------------------------------------------------------- never raises

BAD = [None, True, 0, [], {}, set(), 1.5, "", "x", "not an id!", b"x", object(), 10 ** 5000, -10 ** 5000, [[1, [2]]], {"a": []},
       {1: "x", "zz": 2}, Decimal("NaN"), float("nan"), Fraction(10 ** 5000), Fraction(1, 3 ** 20000), Fraction(1, 2), "E0", "2024-02-30",
       "1e999", "-5", "1/0"]
FULL_CLAIM = _claim("C1", "P1", "E1", "2024-01-20", loss="2024-01-19", amount="900", unit="EUR", claimant="k1", address="a1",
                    bank_account="b1", phone="t1", repairer="r1", provider="m1")
START = _event("P1", "E2", "start", "2024-01-10")
VALID = {
    "claim_timing": ([FULL_CLAIM], [START], 30, SOURCE),
}
TEXT_OK = ("x", "not an id!", "E0", "2024-02-30", "1e999", "-5", "1/0")
ID_OK = ("x", "E0", "2024-02-30", "1e999", "-5")              # opaque ids: letters, digits and _ . : -
ID_FIELDS = ("claim", "policy", *C.CLAIM_KEYS)
FIELD_OK = {(k, v) for k in ID_FIELDS for v in ID_OK} | {("unit", v) for v in TEXT_OK}
SOURCE_POSITION = {"claim_timing": 3}
MUST_HAVE = {"claims": set(C._CLAIM_REQUIRED), "policies": {"policy", "ref", "event", "date"}}
LIST_NAME = {("claim_timing", 0): "claims", ("claim_timing", 1): "policies"}
PUBLIC = sorted(n for n, f in inspect.getmembers(C, inspect.isfunction) if not n.startswith("_") and f.__module__ == C.__name__)


def _may_succeed(name, position, bad):
    """A few values from BAD are valid in some positions: an empty list of records, a window of 0, and any text as a source."""
    if type(bad) is list and bad == []:
        return (name, position) in LIST_NAME
    if type(bad) is int and bad == 0:
        return name == "claim_timing" and position == 2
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
    for text in [*outputs, inspect.getsource(C)]:
        low = text.lower()
        for word in ACCUSING:
            assert word not in low, word
