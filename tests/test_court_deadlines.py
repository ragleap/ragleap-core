"""Known-answer tests for core/court/deadlines.py.

Published (each page fetched on 2026-12-20):
- US Federal Rules of Civil Procedure, Rule 6(a) and the Committee Notes on the 2009 amendment, read on the Cornell LII copy
  (https://www.law.cornell.edu/rules/frcp/rule_6). Rule 6(a)(1): exclude the day of the triggering event, count every day, include the last
  day, and if it is a Saturday, Sunday or legal holiday run on to the next day that is not one. Rule 6(a)(5): the next day is counted
  forward after an event and backward before one. The 2009 note works these examples: 30 days after an event, the thirtieth day is
  Saturday 1 September 2007 and Monday 3 September is Labor Day, so the filing is due Tuesday 4 September 2007; 21 days before an event,
  the twenty-first day is Saturday 1 September, so it is due Friday 31 August; 14 days after an event, the fourteenth day is Monday
  21 April 2008 (Patriot's Day, a state holiday), so it is due Tuesday 22 April; 14 days before an event, the fourteenth day is 21 April
  and the state holiday does not count for a backward deadline, so it is due Monday 21 April; and the 14th day after a Monday is a Monday.
  The note gives the day the period ends, not the event date: the event dates here are the test's choice, worked back from that day.
- UK Civil Procedure Rules, rule 2.8 (https://www.justice.gov.uk/courts/procedure-rules/civil/rules/part02, page updated 1 October 2023).
  Days are clear days: the day the period begins is not counted, nor the day of an event that ends it. Examples: (i) notice at least
  3 days before a hearing on Friday 20 October, last date for service Monday 16 October; (ii) a hearing at least 28 days after notice
  given on 1 October, earliest hearing 30 October; (iii) particulars within 14 days of service on 2 October, last day 16 October; and
  rule 2.8(4), for a period of 5 days or less weekends and bank holidays do not count: notice at least 3 days before a hearing on Monday
  20 October, last date Tuesday 14 October. The rule gives no year: the years here (2017 and 2025) are the test's choice, picked so the
  weekdays match the rule's text.
Tests marked "synthetic" use invented inputs with answers worked by hand or by a brute force day loop.
"""
import ast
import inspect
import random
import sys
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

from core.court import deadlines as D

FRCP = "US FRCP Rule 6(a)(1) and 6(a)(5), Cornell LII copy"
CPR = "UK CPR rule 2.8"
LABOR_DAY_2007 = {"date": "2007-09-03", "source": "FRCP Rule 6(a)(6)(A), Labor Day", "name": "Labor Day"}
PATRIOTS_DAY_2008 = {"date": "2008-04-21", "source": "FRCP 2009 Committee Note, Patriot's Day in the relevant state", "name": "Patriot's Day"}


def rules(**more):
    base = {"source": FRCP, "direction": "after", "start_day": "excluded", "count": "every_day", "result": "end_of_period",
            "month_end": "last_day_of_month", "roll": "next_working_day", "weekend": ["saturday", "sunday"], "holidays": []}
    return {**base, **more}


def cpr(**more):
    return rules(source=CPR, roll="none", **more)


def add(start, amount, unit, r):
    out = D.add_period(start, amount, unit, r)
    assert out["ok"] is True, out
    return out


def weekday(text):
    return date.fromisoformat(text).strftime("%A")


# ---------------------------------------------------------------- published: FRCP Rule 6(a), 2009 Committee Note

def test_frcp_30_days_after_runs_past_the_weekend_and_labor_day():
    out = add("2007-08-02", 30, "days", rules(holidays=[LABOR_DAY_2007]))
    assert out["period_end"] == "2007-09-01" and weekday("2007-09-01") == "Saturday"
    assert out["result"] == "2007-09-04" and out["result_weekday"] == "tuesday" and out["rolled_days"] == 3
    assert "2007-09-03 (Monday) is a listed holiday" in out["steps"]
    assert out["summary"] == "Under these stated rules the calculation gives 2007-09-04 (Tuesday)."


def test_frcp_21_days_before_moves_back_to_friday():
    out = add("2007-09-22", 21, "days", rules(direction="before", roll="previous_working_day"))
    assert out["period_end"] == "2007-09-01" and out["result"] == "2007-08-31" and weekday("2007-08-31") == "Friday"


def test_frcp_state_holiday_after_an_event_moves_the_deadline():
    out = add("2008-04-07", 14, "days", rules(holidays=[PATRIOTS_DAY_2008]))
    assert out["period_end"] == "2008-04-21" and out["result"] == "2008-04-22"


def test_frcp_state_holiday_is_not_listed_for_a_backward_deadline():
    # Rule 6(a)(6)(C) counts state holidays only for periods measured after an event, so the caller leaves it out of the list.
    out = add("2008-05-05", 14, "days", rules(direction="before", roll="previous_working_day"))
    assert out["result"] == "2008-04-21" and out["rolled_days"] == 0


def test_frcp_the_14th_day_after_a_monday_is_a_monday():
    for monday in ("2026-01-05", "2026-06-01", "2027-03-01"):
        out = add(monday, 14, "days", rules(roll="none"))
        assert weekday(monday) == "Monday" and out["result_weekday"] == "monday"


# ---------------------------------------------------------------- published: UK CPR rule 2.8

def test_cpr_example_iii_14_days_of_service():
    assert add("2017-10-02", 14, "days", cpr())["result"] == "2017-10-16"


def test_cpr_example_ii_28_clear_days_before_the_hearing():
    out = add("2017-10-01", 28, "days", cpr(result="day_beyond_period"))
    assert out["period_end"] == "2017-10-29" and out["result"] == "2017-10-30"


def test_cpr_example_i_3_clear_days_before_a_friday_hearing():
    assert weekday("2017-10-20") == "Friday"
    out = add("2017-10-20", 3, "days", cpr(direction="before", result="day_beyond_period"))
    assert out["result"] == "2017-10-16" and weekday("2017-10-16") == "Monday"


def test_cpr_2_8_4_short_periods_skip_the_weekend():
    assert weekday("2025-10-20") == "Monday"
    out = add("2025-10-20", 3, "days", cpr(direction="before", result="day_beyond_period", count="working_days_only"))
    assert out["period_end"] == "2025-10-15" and out["result"] == "2025-10-14" and weekday("2025-10-14") == "Tuesday"


# ---------------------------------------------------------------- synthetic: months, years, start day, weeks

def test_month_end_conventions_are_both_echoed_and_applied():   # synthetic
    last = add("2023-01-31", 1, "months", rules(roll="none"))
    spill = add("2023-01-31", 1, "months", rules(roll="none", month_end="first_day_of_next_month"))
    assert last["result"] == "2023-02-28" and spill["result"] == "2023-03-01"
    assert last["conventions"]["month_end"] == "last_day_of_month" and spill["conventions"]["month_end"] == "first_day_of_next_month"
    assert "2023-02-31 does not exist; month_end last_day_of_month applies" in last["steps"]
    assert add("2024-01-31", 1, "months", rules(roll="none"))["result"] == "2024-02-29"


def test_leap_day_plus_a_year():   # synthetic
    assert add("2024-02-29", 1, "years", rules(roll="none"))["result"] == "2025-02-28"
    assert add("2024-02-29", 4, "years", rules(roll="none"))["result"] == "2028-02-29"
    assert add("2024-02-29", 1, "years", rules(roll="none", month_end="first_day_of_next_month"))["result"] == "2025-03-01"


def test_months_before_and_across_a_year():   # synthetic
    assert add("2026-03-31", 1, "months", rules(direction="before", roll="none"))["result"] == "2026-02-28"
    assert add("2026-11-15", 3, "months", rules(roll="none"))["result"] == "2027-02-15"
    assert add("2026-02-15", 14, "months", rules(direction="before", roll="none"))["result"] == "2024-12-15"


def test_start_day_included_ends_one_day_earlier():   # synthetic
    assert add("2026-03-02", 10, "days", rules(roll="none", start_day="included"))["result"] == "2026-03-11"
    assert add("2026-03-02", 1, "days", rules(roll="none", start_day="included"))["result"] == "2026-03-02"
    assert add("2026-03-02", 1, "months", rules(roll="none", start_day="included"))["result"] == "2026-04-01"
    assert add("2026-03-02", 1, "months", rules(roll="none", start_day="included", direction="before"))["result"] == "2026-02-03"


def test_weeks_are_seven_days():   # synthetic
    assert add("2026-12-20", 2, "weeks", rules(roll="none"))["result"] == "2027-01-03"
    assert D.add_period("2026-12-20", 2, "weeks", rules(count="working_days_only")) == {"ok": False, "error": "bad_rules", "field": "count"}


def test_friday_and_saturday_weekend():   # synthetic
    r = rules(weekend=["friday", "saturday"])
    out = add("2026-12-04", 7, "days", r)   # 7 days after a Friday is a Friday, then Saturday, then Sunday is a working day
    assert out["period_end"] == "2026-12-11" and out["result"] == "2026-12-13"
    assert add("2026-12-04", 7, "days", rules())["result"] == "2026-12-11"


def test_roll_skips_runs_of_holidays():   # synthetic
    holidays = [{"date": "2026-12-25", "source": "s"}, {"date": "2026-12-28", "source": "s"}, {"date": "2026-12-28", "source": "t"}]
    out = add("2026-12-15", 10, "days", rules(holidays=holidays))
    assert out["period_end"] == "2026-12-25" and out["result"] == "2026-12-29" and out["rolled_days"] == 4
    assert out["conventions"]["holidays"] == holidays


def test_every_day_matches_timedelta():   # synthetic
    rng = random.Random(11)
    for _ in range(300):
        start = date(2000, 1, 1) + timedelta(days=rng.randrange(20000))
        n = rng.randrange(1, 3000)
        sign = rng.choice((1, -1))
        out = add(start.isoformat(), n, "days", rules(roll="none", direction="after" if sign == 1 else "before"))
        assert out["result"] == (start + timedelta(days=sign * n)).isoformat()


def test_working_days_only_matches_a_day_loop():   # synthetic
    rng = random.Random(5)
    for _ in range(200):
        start = date(2020, 1, 1) + timedelta(days=rng.randrange(3000))
        n = rng.randrange(1, 40)
        weekend = rng.sample(list(D.WEEKDAYS), rng.randrange(0, 4))
        hol = {start + timedelta(days=rng.randrange(1, 80)) for _ in range(5)}
        out = add(start.isoformat(), n, "days", rules(roll="none", count="working_days_only", weekend=weekend,
                                                      holidays=[{"date": h.isoformat(), "source": "s"} for h in hol]))
        day, seen = start, 0
        while seen < n:
            day += timedelta(days=1)
            if D.WEEKDAYS[day.weekday()] not in weekend and day not in hol:
                seen += 1
        assert out["result"] == day.isoformat()


def test_dates_outside_years_1_to_9999_are_refused():   # synthetic
    assert D.add_period("9999-12-20", 30, "days", rules()) == {"ok": False, "error": "out_of_range"}
    assert D.add_period("0001-01-10", 1, "months", rules(direction="before")) == {"ok": False, "error": "out_of_range"}
    assert D.add_period("9999-12-31", 1, "days", rules(roll="none", start_day="included"))["result"] == "9999-12-31"
    assert D.add_period("9999-12-31", 1, "days", rules(start_day="included", result="day_beyond_period")) == {"ok": False, "error": "out_of_range"}
    assert D.add_period("9999-12-31", 1, "days", rules(start_day="included", holidays=[{"date": "9999-12-31", "source": "s"}])) == {
        "ok": False, "error": "out_of_range"}


def test_the_output_echoes_every_convention_and_says_it_is_not_advice():
    r = rules(holidays=[LABOR_DAY_2007])
    out = add("2007-08-02", 30, "days", r)
    assert out["source"] == FRCP
    assert out["conventions"] == {k: v for k, v in r.items() if k != "source"}
    assert D.NOTE_ADVICE in out["notes"] and "a lawyer decides" in D.NOTE_ADVICE


# ---------------------------------------------------------------- working_days_between

def test_working_days_in_december_2026():   # synthetic
    out = D.working_days_between("2026-12-01", "2026-12-31", [{"date": "2026-12-25", "source": "s"}], ["saturday", "sunday"])
    assert out["calendar_days"] == 31 and out["weekend_days"] == 8
    assert out["working_days"] == {"both_ends_included": 22, "start_excluded": 21, "both_ends_excluded": 20}


def test_a_holiday_on_a_weekend_day_is_not_counted_twice():   # synthetic
    out = D.working_days_between("2026-12-21", "2026-12-27", [{"date": "2026-12-26", "source": "s"}], ["saturday", "sunday"])
    assert out["working_days"]["both_ends_included"] == 5
    assert out["holidays_on_weekend_days"] == [{"date": "2026-12-26", "source": "s"}] and out["holidays_on_working_days"] == []


def test_friday_saturday_weekend_and_one_day_ranges():   # synthetic
    out = D.working_days_between("2026-12-18", "2026-12-24", [], ["friday", "saturday"])
    assert out["working_days"]["both_ends_included"] == 5
    one = D.working_days_between("2026-12-21", "2026-12-21", [], ["saturday", "sunday"])
    assert one["working_days"] == {"both_ends_included": 1, "start_excluded": 0, "both_ends_excluded": 0}
    assert D.working_days_between("2026-12-22", "2026-12-21", [], []) == {"ok": False, "error": "bad_range"}


def test_working_days_between_matches_a_day_loop():   # synthetic
    rng = random.Random(3)
    for _ in range(300):
        a = date(2020, 1, 1) + timedelta(days=rng.randrange(3000))
        b = a + timedelta(days=rng.randrange(0, 400))
        weekend = rng.sample(list(D.WEEKDAYS), rng.randrange(0, 4))
        hol = [a + timedelta(days=rng.randrange(-20, 420)) for _ in range(rng.randrange(0, 12))]
        out = D.working_days_between(a.isoformat(), b.isoformat(), [{"date": h.isoformat(), "source": "s"} for h in hol], weekend)
        days = [a + timedelta(days=i) for i in range((b - a).days + 1)]
        good = [d for d in days if D.WEEKDAYS[d.weekday()] not in weekend and d not in hol]
        assert out["working_days"]["both_ends_included"] == len(good)
        assert out["working_days"]["start_excluded"] == len([d for d in good if d != a])
        assert out["working_days"]["both_ends_excluded"] == len([d for d in good if d not in (a, b)])


def test_working_days_span_limit():
    last = date(2000, 1, 1) + timedelta(days=D.MAX_SPAN_DAYS - 1)
    assert D.working_days_between("2000-01-01", last.isoformat(), [], [])["calendar_days"] == D.MAX_SPAN_DAYS
    beyond = (last + timedelta(days=1)).isoformat()
    assert D.working_days_between("2000-01-01", beyond, [], []) == {"ok": False, "error": "too_big"}



# ---------------------------------------------------------------- limitation_check

def limit(event, filed, amount, unit, r):
    out = D.limitation_check(event, filed, {"amount": amount, "unit": unit}, r)
    assert out["ok"] is True, out
    return out


def test_limitation_on_the_frcp_30_day_example():
    # The period end and the roll are the FRCP Rule 6(a) 2009 note example; the filing dates are the test's choice.
    r = rules(holidays=[LABOR_DAY_2007])
    on = limit("2007-08-02", "2007-09-04", 30, "days", r)
    assert on["last_day"] == "2007-09-04" and on["filing_position"] == "on" and on["margin_days"] == 0
    assert on["summary"] == ("Under these stated rules the computed last day is 2007-09-04 (Tuesday) and the filing date 2007-09-04 is on "
                             "that day.")
    late = limit("2007-08-02", "2007-09-05", 30, "days", r)
    assert late["filing_position"] == "after" and late["margin_days"] == -1
    assert late["summary"].endswith("the filing date 2007-09-05 is after it by 1 days.")


def test_limitation_in_years_with_margin():   # synthetic
    r = rules(source="a three-year limitation period, statute section given as text")
    out = limit("2023-03-15", "2026-03-01", 3, "years", r)
    assert out["last_day"] == "2026-03-16" and out["filing_position"] == "before" and out["margin_days"] == 15
    assert out["steps"][1:] == ["the period ends on 2026-03-15 (Sunday)", "2026-03-15 (Sunday) is a weekend day",
                                "roll next_working_day gives 2026-03-16 (Monday)"]
    plain = limit("2023-03-15", "2026-03-16", 3, "years", rules(roll="none"))
    assert plain["last_day"] == "2026-03-15" and plain["filing_position"] == "after" and plain["margin_days"] == -1


def test_limitation_lists_what_it_does_not_model_and_never_rules_on_the_claim():   # synthetic
    out = limit("2020-01-10", "2019-12-01", 2, "years", rules())
    assert out["filing_position"] == "before" and "The filing date is before the event date." in out["notes"]
    joined = " ".join(out["not_modelled"])
    for word in ("tolling", "discovery rule", "minority", "disability", "agreements"):
        assert word in joined, word
    for name, args in VALID.items():
        text = repr(getattr(D, name)(*args)).lower()
        for word in ("barred", "valid", "time-bar", "statute-barred"):
            assert word not in text, (name, word)


def test_limitation_refuses_a_backward_period_and_bad_inputs():
    r = rules()
    assert D.limitation_check("2026-01-01", "2026-02-01", {"amount": 1, "unit": "months"}, rules(direction="before")) == {
        "ok": False, "error": "bad_rules", "field": "direction"}
    assert D.limitation_check("2026-02-30", "2026-02-01", {"amount": 1, "unit": "months"}, r) == {
        "ok": False, "error": "bad_date", "field": "event_date"}
    assert D.limitation_check("2026-01-01", "x", {"amount": 1, "unit": "months"}, r) == {"ok": False, "error": "bad_date", "field": "filed_date"}
    assert D.limitation_check("2026-01-01", "2026-02-01", {"amount": 1}, r) == {"ok": False, "error": "bad_period"}
    assert D.limitation_check("2026-01-01", "2026-02-01", {"amount": 101, "unit": "years"}, r) == {"ok": False, "error": "too_big"}


# ---------------------------------------------------------------- never raises

class _BadLen(str):
    def __len__(self):
        raise RuntimeError("boom")


class _Odd:
    def __eq__(self, other):
        raise RuntimeError("boom")

    __hash__ = object.__hash__


BAD = [None, True, False, 0, 1, -1, 1.5, float("nan"), float("inf"), 10 ** 5000, -10 ** 5000, Fraction(1, 3), Decimal("NaN"), "", " ", "a b",
       "٢٠٢٦-١٢-٢٠", "2026-02-30", "2026-13-01", "2026/12/20", "2026-12-20T10:00", "20261220", "0000-01-01", b"2026-12-20", bytearray(b"x"),
       {}, {1: 0, "zz": 0}, [[]], [None], ["2026-12-20"], (1, 2), {1, 2}, frozenset(), object(), _Odd(), {_Odd(): 1}, "E" * 5000,
       "9" * 5000, _BadLen("2026-12-20"), date(2026, 12, 20), [{"date": [], "source": {}}], {"amount": [], "unit": {}}]
HOLIDAY = {"date": "2026-12-25", "source": "s", "name": "n"}
VALID = {
    "add_period": ("2026-12-01", 30, "days", rules(holidays=[HOLIDAY])),
    "working_days_between": ("2026-12-01", "2026-12-31", [HOLIDAY], ["saturday", "sunday"]),
    "limitation_check": ("2026-12-01", "2027-01-15", {"amount": 30, "unit": "days"}, rules(holidays=[HOLIDAY])),
}


def _valid_in_slot(slot, bad):
    """True when a junk value is a valid input in this slot, so it is skipped."""
    if slot in ("source", "holiday.source"):
        return type(bad) is str and bad.strip() != "" and len(bad) <= D.MAX_SOURCE
    if slot == "holiday.name":
        return type(bad) is str and bad.strip() != "" and len(bad) <= D.MAX_NAME
    if slot in ("weekend", "holidays"):
        return type(bad) in (list, tuple) and len(bad) == 0
    if slot in ("add_period.1", "period.amount"):
        return type(bad) is int and 1 <= bad <= D.MAX_AMOUNT["days"]
    return False


def _refused(out):
    return type(out) is dict and out["ok"] is False and isinstance(out["error"], str)


def test_public_functions_are_the_ones_fuzzed():
    public = sorted(n for n, f in inspect.getmembers(D, inspect.isfunction) if not n.startswith("_") and f.__module__ == D.__name__)
    assert public == sorted(VALID)


def test_every_bad_value_in_every_argument_position_is_refused():
    for name, args in VALID.items():
        assert getattr(D, name)(*args)["ok"] is True, name
        for position in range(len(args)):
            slot = {("working_days_between", 2): "holidays", ("working_days_between", 3): "weekend"}.get((name, position), f"{name}.{position}")
            for bad in BAD:
                if slot in ("holidays", "weekend") and _valid_in_slot(slot, bad):
                    continue
                if _valid_in_slot(slot, bad):
                    continue
                trial = list(args)
                trial[position] = bad
                assert _refused(getattr(D, name)(*trial)), (name, position, bad)


def _rule_trials():
    """(label, rules) for every bad value in every rules field, every missing field, an unknown field and every holiday entry field."""
    base = VALID["add_period"][3]
    for field in (*D.RULE_FIELDS, "extra"):
        for bad in BAD:
            if not _valid_in_slot(field, bad):
                yield (field, bad), {**base, field: bad}
        if field in base:
            yield (field, "missing"), {k: v for k, v in base.items() if k != field}
    for field in (*D.HOLIDAY_FIELDS, "extra"):
        for bad in BAD:
            if not _valid_in_slot(f"holiday.{field}", bad):
                yield ("holiday", field, bad), {**base, "holidays": [{**HOLIDAY, field: bad}]}
        if field in ("date", "source"):
            yield ("holiday", field, "missing"), {**base, "holidays": [{k: v for k, v in HOLIDAY.items() if k != field}]}
    for bad in BAD:
        if type(bad) not in (list, tuple):
            yield ("holiday entry", bad), {**base, "holidays": [HOLIDAY, bad]}
    for weekend in (list(D.WEEKDAYS), ["saturday", "saturday"], ["Saturday"], ["sat"], [6]):
        yield ("weekend", tuple(weekend)), {**base, "weekend": weekend}


def test_every_bad_value_in_every_rules_field_is_refused():
    start, amount, unit, _ = VALID["add_period"]
    event, filed, period, _ = VALID["limitation_check"]
    for label, trial in _rule_trials():
        assert _refused(D.add_period(start, amount, unit, trial)), label
        assert _refused(D.limitation_check(event, filed, period, trial)), label


def test_every_bad_value_in_every_period_field_is_refused():
    event, filed, period, r = VALID["limitation_check"]
    for field in (*D.PERIOD_FIELDS, "extra"):
        for bad in BAD:
            if not _valid_in_slot(f"period.{field}", bad):
                assert _refused(D.limitation_check(event, filed, {**period, field: bad}, r)), (field, bad)
        if field in period:
            assert _refused(D.limitation_check(event, filed, {k: v for k, v in period.items() if k != field}, r)), (field, "missing")


def test_every_bad_holiday_in_working_days_between_is_refused():
    a, b, _, weekend = VALID["working_days_between"]
    for label, trial in _rule_trials():
        if label[0] in ("holiday", "holiday entry"):
            assert _refused(D.working_days_between(a, b, trial["holidays"], weekend)), label
        if label[0] == "weekend" and "weekend" in trial:
            assert _refused(D.working_days_between(a, b, [], trial["weekend"])), label


def test_random_junk_never_raises():
    rng = random.Random(7)
    for name, args in VALID.items():
        pool = BAD + list(args)
        for _ in range(2000):
            out = getattr(D, name)(*[rng.choice(pool) for _ in args])
            assert type(out) is dict and isinstance(out.get("ok"), bool), name


def test_limits_are_too_big():
    start, _, _, r = VALID["add_period"]
    for unit, most in D.MAX_AMOUNT.items():
        assert D.add_period("2000-01-01", most, unit, rules(roll="none"))["ok"] is True, unit
        assert D.add_period(start, most + 1, unit, r) == {"ok": False, "error": "too_big"}, unit
    assert D.add_period(start, 10 ** 5000, "days", r) == {"ok": False, "error": "too_big"}
    many = [HOLIDAY] * (D.MAX_HOLIDAYS + 1)
    assert D.add_period(start, 1, "days", rules(holidays=many)) == {"ok": False, "error": "too_big"}
    assert D.working_days_between("2026-01-01", "2026-01-02", many, []) == {"ok": False, "error": "too_big"}


def test_refusals_name_the_field_and_entry():
    start = "2026-12-01"
    assert D.add_period("2026-02-30", 1, "days", rules()) == {"ok": False, "error": "bad_date", "field": "start"}
    assert D.add_period(start, 1, "fortnights", rules()) == {"ok": False, "error": "bad_unit"}
    assert D.add_period(start, 0, "days", rules()) == {"ok": False, "error": "bad_amount"}
    assert D.add_period(start, 1, "days", rules(roll="later")) == {"ok": False, "error": "bad_rules", "field": "roll"}
    assert D.add_period(start, 1, "days", rules(source=" ")) == {"ok": False, "error": "bad_rules", "field": "source"}
    assert D.add_period(start, 1, "days", {**rules(), "extra": 1}) == {"ok": False, "error": "bad_rules", "field": "unknown"}
    bad_entry = rules(holidays=[HOLIDAY, {"date": "2026-02-30", "source": "s"}])
    assert D.add_period(start, 1, "days", bad_entry) == {"ok": False, "error": "bad_holiday", "index": 1, "field": "date"}
    assert D.add_period(start, 1, "days", rules(weekend=list(D.WEEKDAYS))) == {"ok": False, "error": "bad_weekend"}
    assert D.working_days_between(start, "x", [], []) == {"ok": False, "error": "bad_date", "field": "b"}


def test_the_module_is_plain_code():
    src = inspect.getsource(D)
    for word in ("float(", "import math", "import random", "import re", ".isdigit(", "fromisoformat", "requests", "urllib", "socket",
                 "subprocess", "os.environ", "getenv", "pathlib", "open(", "raise ", "today("):
        assert word not in src, word
    allowed = set(sys.stdlib_module_names) - {"os", "re", "math", "random", "socket", "subprocess", "urllib", "http", "pathlib", "shutil"}
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            assert all(a.name.split(".")[0] in allowed for a in node.names)
        if isinstance(node, ast.ImportFrom) and node.module != "core.court":
            assert node.module.split(".")[0] in allowed, node.module
