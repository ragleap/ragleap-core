"""core/court/engineering_checks.py: known answers, one published case, and refusals that never raise.

Published case: FAA, Aircraft Weight and Balance Handbook, FAA-H-8083-1B (2016), chapter 5, Figures 5-1 and 5-3 (pages 5-1 to 5-3),
https://www.faa.gov/sites/faa.gov/files/2023-09/Weight_Balance_Handbook.pdf, read 2026-12-20. The six weights and arms, the totals
(3,027 lb and 131,806.2 lb-in), the rounded CG (+43.54 in) and the CG range (+40.9 to +46.0 in at 3,100 lb, +33.0 to +46.0 in at 2,250 lb
or less, straight lines between) are the handbook's. The handbook gives no lower weight for the envelope ("2,250 lb or less"), so the
1,800 lb floor used here is synthetic: it is the lowest weight on the axis of Figure 5-5, not a stated limit. The evidence refs are
synthetic. Every other test here is synthetic.
"""
import inspect
import json
from decimal import Decimal
from fractions import Fraction

import pytest

from core.court import engineering_checks as C
from core.court import intervals

# ---------------------------------------------------------------- published: FAA-H-8083-1B, Figures 5-1 and 5-3

FAA_ITEMS = [
    {"name": "airplane", "weight": "1874", "arm": "36.1", "ref": "E1"},
    {"name": "front-seats", "weight": "300", "arm": "37.0", "ref": "E2"},
    {"name": "rear-seats", "weight": "175", "arm": "74.0", "ref": "E2"},
    {"name": "fuel-88-gal-usable", "weight": "528", "arm": "46.6", "ref": "E3"},
    {"name": "baggage-A", "weight": "100", "arm": "97.0", "ref": "E4"},
    {"name": "baggage-B", "weight": "50", "arm": "116.0", "ref": "E4"},
]
FAA_SOURCE = "FAA-H-8083-1B (2016), Figure 5-1 CG range; 1,800 lb floor is synthetic (lowest weight on the Figure 5-5 axis)"
FAA_ENVELOPE = {"points": [["33.0", "1800"], ["33.0", "2250"], ["40.9", "3100"], ["46.0", "3100"], ["46.0", "1800"]],
                "source": FAA_SOURCE, "weight_unit": "lb", "arm_unit": "in"}
FAA_LANDING_MAX_LB = 2950


def test_faa_loading_gives_the_published_totals_and_cg():
    out = C.weight_and_balance(FAA_ITEMS, FAA_ENVELOPE)
    assert out["ok"] is True
    assert out["total_weight"]["exact"] == "3027"
    assert Fraction(out["total_moment"]["exact"]) == Fraction("131806.2")
    assert Fraction(out["cg"]["exact"]) == Fraction("131806.2") / 3027 == Fraction(659031, 15135)
    assert out["cg"]["decimal"].startswith("43.54")
    assert [Fraction(i["moment"]["exact"]) for i in out["items"]] == [Fraction(x) for x in ("67651.4", "11100", "12950", "24604.8", "9700", "5800")]


def test_faa_loading_is_inside_the_envelope_and_77_lb_over_landing_weight():
    out = C.weight_and_balance(FAA_ITEMS, FAA_ENVELOPE)
    assert out["position"] == "inside" and out["within_envelope"] is True
    assert int(out["total_weight"]["exact"]) - FAA_LANDING_MAX_LB == 77            # the handbook: "77 pounds overweight for landing"
    assert out["envelope"]["source"] == FAA_SOURCE and out["moment_unit"] == "lb x in"
    assert "inside the stated envelope" in out["reading"]


def test_faa_forward_limit_at_3027_lb_is_on_the_straight_line():
    forward = Fraction("33.0") + (3027 - 2250) * (Fraction("40.9") - Fraction("33.0")) / (3100 - 2250)
    edge = [{"name": "point", "weight": "3027", "arm": f"{forward.numerator}/{forward.denominator}", "ref": "E1"}]
    assert C.weight_and_balance(edge, FAA_ENVELOPE)["position"] == "boundary"
    ahead = [{"name": "point", "weight": "3027", "arm": "40", "ref": "E1"}]
    assert C.weight_and_balance(ahead, FAA_ENVELOPE)["position"] == "outside"


# ---------------------------------------------------------------- weight and balance, synthetic

SQUARE = {"points": [["0", "0"], ["10", "0"], ["10", "100"], ["0", "100"]], "source": "synthetic square", "weight_unit": "kg", "arm_unit": "m"}


def _item(weight, arm, ref="E1", name="x"):
    return {"name": name, "weight": weight, "arm": arm, "ref": ref}


def test_boundary_counts_as_within_and_corner_too():
    on_edge = C.weight_and_balance([_item("50", "10")], SQUARE)
    assert on_edge["position"] == "boundary" and on_edge["within_envelope"] is True and "on the edge of" in on_edge["reading"]
    assert C.weight_and_balance([_item("100", "0")], SQUARE)["position"] == "boundary"


def test_outside_by_weight_or_by_cg_and_far_outside():
    assert C.weight_and_balance([_item("101", "5")], SQUARE)["within_envelope"] is False
    assert C.weight_and_balance([_item("50", "-1/3")], SQUARE)["position"] == "outside"
    far = C.weight_and_balance([_item("1", "1"), _item("-1", "0"), _item("1/10000000000000000000", "0")], SQUARE)
    assert far["ok"] is True and far["position"] == "outside"          # the CG is 10**19 m, far past geometry's coordinate limit


def test_removed_item_and_exact_fractions():
    out = C.weight_and_balance([_item("60", "2"), _item("-20", "8"), _item("1/3", "3")], SQUARE)
    assert Fraction(out["total_weight"]["exact"]) == Fraction(121, 3)
    assert Fraction(out["cg"]["exact"]) == Fraction(120 - 160 + 1) / Fraction(121, 3)


def test_total_weight_must_be_above_zero():
    assert C.weight_and_balance([_item("5", "1"), _item("-5", "2")], SQUARE)["error"] == "bad_total_weight"
    assert C.weight_and_balance([_item("0", "1")], SQUARE)["error"] == "bad_total_weight"


def test_envelope_refusals():
    crossed = {**SQUARE, "points": [["0", "0"], ["10", "100"], ["10", "0"], ["0", "100"]]}
    assert C.weight_and_balance([_item("5", "1")], crossed)["error"] == "envelope_not_simple"
    assert C.weight_and_balance([_item("5", "1")], {**SQUARE, "points": [["0", "0"], ["0", "0"], ["1", "1"]]})["error"] == "envelope_not_simple"
    assert C.weight_and_balance([_item("5", "1")], {**SQUARE, "points": [["0", "0"], ["1", "1"], [str(10 ** 13), "0"]]})["error"] == "bad_point"
    assert C.weight_and_balance([_item("5", "1")], {**SQUARE, "extra": 1})["error"] == "bad_envelope"
    assert C.weight_and_balance([_item("5", "1")], {k: v for k, v in SQUARE.items() if k != "source"})["error"] == "bad_envelope"
    assert C.weight_and_balance([_item("5", "1")], {**SQUARE, "source": " "})["error"] == "bad_source"
    assert C.weight_and_balance([_item("5", "1")], {**SQUARE, "arm_unit": ""})["error"] == "bad_unit"


def test_item_refusals():
    assert C.weight_and_balance([{**_item("5", "1"), "unit": "kg"}], SQUARE)["field"] == "unit"
    assert C.weight_and_balance([{**_item("5", "1"), 1: "x", "zz": 2}], SQUARE)["error"] == "unknown_field"
    assert C.weight_and_balance([{"name": "x", "weight": "5", "arm": "1"}], SQUARE)["field"] == "ref"
    assert C.weight_and_balance([_item("5", "1", ref="E01")], SQUARE)["error"] == "bad_ref"
    assert C.weight_and_balance([_item(5.0, "1")], SQUARE)["error"] == "bad_weight"
    assert C.weight_and_balance([_item("5", None)], SQUARE)["error"] == "bad_arm"
    assert C.weight_and_balance([_item("5", "1", name="a\nb")], SQUARE)["error"] == "bad_name"
    assert C.weight_and_balance([_item("5", "1", name="Jane Doe")], SQUARE)["error"] == "bad_name"
    assert C.weight_and_balance([_item("5", "1", name="x" * (C.MAX_NAME + 1))], SQUARE)["error"] == "bad_name"
    assert C.weight_and_balance([], SQUARE)["error"] == "bad_entries"


def test_too_big_common_denominator():
    many = [_item(f"1/{10 ** 70 + k}", "1") for k in range(200)]          # each denominator fits; their common one does not
    assert C.weight_and_balance(many, SQUARE)["error"] == "too_big"


# ---------------------------------------------------------------- tolerance stack, synthetic

def _dim(nominal, plus, minus, direction=None, unit="mm", ref="E1", name="x"):
    out = {"name": name, "nominal": nominal, "plus": plus, "minus": minus, "unit": unit, "ref": ref}
    return out if direction is None else {**out, "direction": direction}


GAP = [_dim("30.5", "0.2", "0", name="housing"), _dim("10", "0.1", "0.1", -1, name="part-1"), _dim("20", "0.2", "0.2", -1, name="part-2")]


def test_gap_stack_worst_case_is_exact():
    out = C.tolerance_stack(GAP)
    assert out["ok"] is True and out["unit"] == "mm" and out["dimensions"] == 3
    assert Fraction(out["nominal"]["exact"]) == Fraction("0.5")
    assert Fraction(out["worst_case"]["low"]["exact"]) == Fraction("0.2")
    assert Fraction(out["worst_case"]["high"]["exact"]) == Fraction("1.0")
    assert Fraction(out["worst_case"]["width"]["exact"]) == Fraction("0.8")
    assert [(c["low"]["decimal"], c["high"]["decimal"]) for c in out["contributions"]] == [("30.5", "30.7"), ("-10.1", "-9.9"), ("-20.2", "-19.8")]


def test_gap_stack_rss_brackets_the_root_and_widens_outward():
    rss = C.tolerance_stack(GAP)["rss"]
    assert Fraction(rss["centre"]["exact"]) == Fraction("0.6")             # the housing's uneven band is centred on 30.6
    assert Fraction(rss["sum_of_squares"]["exact"]) == Fraction("0.06")
    low, high = (Decimal(x) for x in rss["half_width_bracket"])
    assert low * low < Decimal("0.06") < high * high and high - low == Decimal("1e-12")
    assert rss["half_width_exact"] is False
    assert Fraction(rss["low_at_least"]["exact"]) == Fraction("0.6") - Fraction(str(high))
    assert Fraction(rss["high_at_most"]["exact"]) == Fraction("0.6") + Fraction(str(high))
    assert "not a limit" in rss["note"] and any("independently" in a for a in rss["assumptions"])


def test_worst_case_agrees_with_interval_addition():
    out = C.tolerance_stack(GAP)
    bands = [{"low": c["low"]["exact"], "high": c["high"]["exact"], "source": f"E1 {c['name']}"} for c in out["contributions"]]
    total = bands[0]
    for band in bands[1:]:
        added = intervals.combine_intervals(total, band, "+")
        total = {"low": added["low"], "high": added["high"], "source": "running sum"}
    assert Fraction(total["low"]) == Fraction(out["worst_case"]["low"]["exact"])
    assert Fraction(total["high"]) == Fraction(out["worst_case"]["high"]["exact"])


def test_rss_of_3_and_4_is_exactly_5():
    rss = C.tolerance_stack([_dim("100", "3", "3"), _dim("50", "4", "4")])["rss"]
    assert rss["half_width_bracket"] == ["5", "5"] and rss["half_width_exact"] is True
    assert rss["low_at_least"]["exact"] == "145" and rss["high_at_most"]["exact"] == "155"


@pytest.mark.parametrize("dims", [GAP, [_dim("1", "1/3", "1/3")], [_dim("0", "1/7", "0"), _dim("2", "0", "1/3", -1)]])
def test_rss_is_never_wider_than_worst_case(dims):
    out = C.tolerance_stack(dims)
    assert Fraction(out["worst_case"]["low"]["exact"]) <= Fraction(out["rss"]["low_at_least"]["exact"])
    assert Fraction(out["rss"]["high_at_most"]["exact"]) <= Fraction(out["worst_case"]["high"]["exact"])


def test_one_dimension_rss_range_is_clamped_to_the_worst_case():
    out = C.tolerance_stack([_dim("1", "1/3", "1/3")])          # the bracket's top, 0.333333333334, is above the exact 1/3
    assert out["rss"]["low_at_least"]["exact"] == "2/3" and out["rss"]["high_at_most"]["exact"] == "4/3"


def test_tolerance_refusals():
    assert C.tolerance_stack([_dim("1", "0", "0"), _dim("1", "0", "0", unit="in")])["error"] == "mixed_units"
    assert C.tolerance_stack([_dim("1", "-0.1", "0")])["error"] == "bad_plus"
    assert C.tolerance_stack([_dim("1", "0", "-0.1")])["error"] == "bad_minus"
    assert C.tolerance_stack([_dim("1", "0", "0", direction=True)])["error"] == "bad_direction"
    assert C.tolerance_stack([_dim("1", "0", "0", direction=0)])["error"] == "bad_direction"
    assert C.tolerance_stack([_dim("1", "0", "0", direction="1")])["error"] == "bad_direction"
    assert C.tolerance_stack([_dim(1.0, "0", "0")])["error"] == "bad_nominal"
    assert C.tolerance_stack([_dim("1", "0", "0")] * (C.MAX_DIMENSIONS + 1))["error"] == "bad_entries"
    assert C.tolerance_stack([_dim(f"1/{10 ** 70 + k}", "0", "0") for k in range(200)])["error"] == "too_big"


# ---------------------------------------------------------------- electrical load, synthetic

V120 = {"volts": "120", "source": "synthetic: nameplate supply"}
A15 = {"amps": "15", "source": "synthetic: breaker label"}


def _load(watts, count=None, ref="E1", name="x"):
    out = {"name": name, "watts": watts, "ref": ref}
    return out if count is None else {**out, "count": count}


def test_heater_and_lamps_below_rating_with_exact_margin():
    out = C.electrical_load([_load("1500", name="heater"), _load("60", 2, name="lamps")], V120, A15)
    assert out["ok"] is True and out["status"] == "below_rating"
    assert [x["amps"]["exact"] for x in out["loads"]] == ["25/2", "1"]
    assert out["total_amps"]["exact"] == "27/2" and out["margin_amps"]["exact"] == "3/2" and out["share_of_rating"]["exact"] == "9/10"
    assert out["total_watts"]["exact"] == "1620"
    assert out["rating"]["source"] == A15["source"] and out["supply_voltage"]["source"] == V120["source"]


def test_at_and_above_rating():
    assert C.electrical_load([_load("1800")], V120, A15)["status"] == "at_rating"
    above = C.electrical_load([_load("1500"), _load("600")], V120, A15)
    assert above["status"] == "above_rating" and above["margin_amps"]["exact"] == "-5/2"


def test_currents_stay_exact_fractions():
    out = C.electrical_load([_load("100")], {"volts": "230", "source": "synthetic"}, {"amps": "1/2", "source": "synthetic"})
    assert out["total_amps"]["exact"] == "10/23" and out["margin_amps"]["exact"] == "3/46"


def test_load_wording_makes_no_fire_claim():
    out = C.electrical_load([_load("1500")], V120, A15)
    assert any("power factor 1" in a for a in out["assumptions"]) and any("steady state" in a for a in out["assumptions"])
    assert any("does not say whether a fuse opened" in n for n in out["notes"])


def test_load_refusals():
    assert C.electrical_load([_load("-1")], V120, A15)["error"] == "bad_watts"
    assert C.electrical_load([_load("1", 0)], V120, A15)["error"] == "bad_count"
    assert C.electrical_load([_load("1", "1.5")], V120, A15)["error"] == "bad_count"
    assert C.electrical_load([_load("1", C.MAX_COUNT + 1)], V120, A15)["error"] == "bad_count"
    assert C.electrical_load([_load("1")], {"volts": "0", "source": "s"}, A15)["error"] == "bad_voltage"
    assert C.electrical_load([_load("1")], {"volts": "120"}, A15)["error"] == "bad_voltage"
    assert C.electrical_load([_load("1")], V120, {"amps": "15", "source": "s", "x": 1})["error"] == "bad_rating"
    assert C.electrical_load([_load("1")], V120, {"amps": 15.0, "source": "s"})["error"] == "bad_rating"
    assert C.electrical_load([_load("1")] * (C.MAX_LOADS + 1), V120, A15)["error"] == "bad_entries"
    assert C.electrical_load([_load(f"1/{10 ** 70 + k}") for k in range(200)], V120, A15)["error"] == "too_big"


# ---------------------------------------------------------------- parameter jumps, synthetic

RATE = {"per_second": "100", "unit": "ft", "source": "synthetic: stated largest climb rate"}


def _s(t, value, ref="E1"):
    return {"t": t, "value": value, "ref": ref}


def test_one_jump_is_flagged_with_its_refs_and_exact_rate():
    out = C.parameter_jumps([_s("0", "1000"), _s("1", "1050"), _s("2", "1300", "E2"), _s("3", "1350")], RATE)
    assert out["ok"] is True and out["count"] == 1 and out["pairs"] == 3 and out["truncated"] is False
    jump = out["jumps"][0]
    assert jump["from"] == {"index": 1, "ref": "E1"} and jump["to"] == {"index": 2, "ref": "E2"}
    assert jump["rate_per_second"]["exact"] == "250" and jump["change"]["exact"] == "250"
    assert out["largest_rate_per_second"]["exact"] == "250" and out["largest_at"] == 2
    assert out["max_rate"]["source"] == RATE["source"] and "1 of 3 sample pairs" in out["reading"]


def test_rate_equal_to_the_limit_is_not_a_jump_and_falls_count():
    out = C.parameter_jumps([_s("0", "0"), _s("1/2", "50"), _s("3/4", "-1")], RATE)
    assert [j["index"] for j in out["jumps"]] == [2]
    assert out["jumps"][0]["rate_per_second"]["exact"] == "-204"


def test_jumps_past_the_row_cap_are_counted():
    zigzag = [_s(str(i), "0" if i % 2 else "1000") for i in range(C.MAX_ROWS + 10)]
    out = C.parameter_jumps(zigzag, RATE)
    assert out["count"] == C.MAX_ROWS + 9 and len(out["jumps"]) == C.MAX_ROWS and out["truncated"] is True


def test_jump_refusals():
    assert C.parameter_jumps([_s("0", "1")], RATE)["error"] == "bad_entries"
    assert C.parameter_jumps([_s("0", "1"), _s("0", "2")], RATE)["error"] == "time_not_increasing"
    assert C.parameter_jumps([_s("1", "1"), _s("0", "2")], RATE)["index"] == 1
    assert C.parameter_jumps([_s("0", "1"), _s("1", "2")], {**RATE, "per_second": "0"})["error"] == "bad_max_rate"
    assert C.parameter_jumps([_s("0", "1"), _s("1", "2")], {"per_second": "1", "source": "s"})["error"] == "bad_max_rate"
    assert C.parameter_jumps([_s(0.5, "1"), _s("1", "2")], RATE)["error"] == "bad_time"
    assert C.parameter_jumps([_s("0", "1"), _s("1", None)], RATE)["error"] == "bad_value"
    assert C.parameter_jumps([_s("0", "1")] * (C.MAX_SAMPLES + 1), RATE)["error"] == "bad_entries"
    assert C.parameter_jumps([_s(str(k), f"1/{10 ** 70 + k}") for k in range(200)], RATE)["error"] == "too_big"


# ---------------------------------------------------------------- never raises

BAD = [None, True, 0, [], {}, set(), (), 1.5, "", "x", " ", "a\nb", b"x", object(), 10 ** 5000, -10 ** 5000, [[1, [2]]], {"a": []},
       {1: "x", "zz": 2}, Decimal("NaN"), float("nan"), float("inf"), Fraction(10 ** 5000), Fraction(1, 3 ** 20000), Fraction(1, 2),
       "E0", "1e999", "-5", "1/0", "nan", "inf", str(10 ** 399)]
VALID = {
    "weight_and_balance": ([_item("50", "5")], SQUARE),
    "tolerance_stack": ([_dim("10", "0.1", "0.2", -1), _dim("30", "0.1", "0.1")],),
    "electrical_load": ([_load("1500", 2), _load("60")], V120, A15),
    "parameter_jumps": ([_s("0", "10"), _s("1", "20")], RATE),
}
PUBLIC = sorted(n for n, f in inspect.getmembers(C, inspect.isfunction) if not n.startswith("_") and f.__module__ == C.__name__)


def _run(name, args):
    out = getattr(C, name)(*args)
    assert type(out) is dict and out["ok"] in (True, False)
    json.dumps(out)
    return out


def _refused(name, args):
    out = _run(name, args)
    return out["ok"] is False and isinstance(out["error"], str)


def test_public_functions_are_the_ones_fuzzed():
    assert PUBLIC == sorted(VALID)


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert _run(name, args)["ok"] is True, name


# A value from BAD that is valid in one place: (function, where, value). Text fields accept any printable text.
TEXT_OK = {"x", "E0", "1e999", "-5", "1/0", "nan", "inf", str(10 ** 399)}
NUMBER_OK = {0, "-5"}
OPTIONAL = {"direction", "count"}
ID_OK = {"x", "E0", "1e999", "-5", "nan", "inf"}


def _ok_here(where, bad):
    """True when `bad` is a valid value at `where` (a field name), so the call may succeed."""
    if where == "t":
        return type(bad) in (str, int) and bad in ("-5", 0)       # still before the next sample at t = 1
    if where == "name":
        return type(bad) is str and bad in ID_OK
    if where in ("source", "weight_unit", "arm_unit", "unit"):
        return type(bad) is str and bad in TEXT_OK
    if where in ("weight", "arm", "corner", "nominal", "value"):
        return type(bad) in (str, int) and bad in NUMBER_OK
    if where in ("plus", "minus", "watts"):
        return type(bad) is int and bad == 0
    return False


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_position_is_a_refusal(name):
    args = VALID[name]
    for position in range(len(args)):
        for bad in BAD:
            trial = list(args)
            trial[position] = bad
            assert _refused(name, trial), (name, position, bad)


def _dict_args(name):
    """(position, is_list, template dict) for every dict argument and for the first entry of every list argument."""
    for position, arg in enumerate(VALID[name]):
        if isinstance(arg, dict):
            yield position, False, arg
        elif isinstance(arg, list) and arg and isinstance(arg[0], dict):
            yield position, True, arg[0]


def _with(name, position, is_list, record):
    trial = list(VALID[name])
    trial[position] = [record] + list(VALID[name][position][1:]) if is_list else record
    return trial


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_field_is_a_refusal(name):
    for position, is_list, template in _dict_args(name):
        for key in template:
            for bad in BAD:
                out = _run(name, _with(name, position, is_list, {**template, key: bad}))
                if not _ok_here(key, bad):
                    assert out["ok"] is False and isinstance(out["error"], str), (name, position, key, bad)
            trial = _with(name, position, is_list, {k: v for k, v in template.items() if k != key})
            assert _run(name, trial)["ok"] is (key in OPTIONAL), (name, position, key, "missing")
        for odd in ({**template, 1: "x"}, {**template, "zz": 1}, {**template, (1, 2): 1, "a": 1}):
            assert _refused(name, _with(name, position, is_list, odd)), (name, position, odd)
        if is_list:
            for bad in BAD:
                trial = list(VALID[name])
                trial[position] = [bad]
                assert _refused(name, trial), (name, position, bad)


def test_every_bad_value_in_every_envelope_point_and_coordinate_is_a_refusal():
    points = SQUARE["points"]
    for i in range(len(points)):
        for bad in BAD:
            trial = [list(p) for p in points]
            trial[i] = bad
            assert _refused("weight_and_balance", [[_item("50", "5")], {**SQUARE, "points": trial}]), (i, bad)
            for j in (0, 1):
                trial = [list(p) for p in points]
                trial[i][j] = bad
                out = _run("weight_and_balance", [[_item("50", "5")], {**SQUARE, "points": trial}])
                if not _ok_here("corner", bad):
                    assert out["ok"] is False, (i, j, bad)


def test_too_many_entries_and_points_are_refused():
    assert C.weight_and_balance([_item("1", "1")] * (C.MAX_ITEMS + 1), SQUARE)["error"] == "bad_entries"
    many = [[str(k), str(k * k)] for k in range(C.MAX_POINTS + 1)]
    assert C.weight_and_balance([_item("1", "1")], {**SQUARE, "points": many})["error"] == "bad_envelope"


def test_wording_never_names_a_cause():
    outputs = [json.dumps(_run(name, args)) for name, args in VALID.items()]
    outputs.append(json.dumps(C.weight_and_balance(FAA_ITEMS, FAA_ENVELOPE)))
    outputs.append(json.dumps(C.parameter_jumps([_s("0", "0"), _s("1", "500")], RATE)))
    for text in [*outputs, inspect.getsource(C)]:
        low = text.lower()
        for word in ("the cause was", "caused the", "guilty", "negligent", "to blame", "unsafe"):
            assert word not in low, word
