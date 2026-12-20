"""AI court date arithmetic for deadlines and limitation periods (part of #1988, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Dates are whole days in the proleptic Gregorian calendar, written "YYYY-MM-DD".

The legal rule always comes from the caller, with its source as text: which day counts first, how a month end is handled, which days are
weekend days and holidays, and whether a deadline on such a day moves. This code does the date arithmetic under those stated rules, shows
every step and echoes every convention. It is not legal advice; a lawyer decides.
"""
import calendar
from datetime import date

from core.court import provenance

MAX_SOURCE = 500
MAX_NAME = 200
MAX_HOLIDAYS = 1000
MAX_AMOUNT = {"days": 36600, "weeks": 5230, "months": 1200, "years": 100}
MAX_SPAN_DAYS = 36600
MAX_ORDINAL = date.max.toordinal()
UNITS = ("days", "weeks", "months", "years")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
CHOICES = {
    "direction": ("after", "before"),
    "start_day": ("excluded", "included"),
    "count": ("every_day", "working_days_only"),
    "result": ("end_of_period", "day_beyond_period"),
    "month_end": ("last_day_of_month", "first_day_of_next_month"),
    "roll": ("none", "next_working_day", "previous_working_day"),
}
RULE_FIELDS = ("source", *CHOICES, "weekend", "holidays")
HOLIDAY_FIELDS = ("date", "source", "name")

NOTE_ADVICE = "This is date arithmetic under the rules the caller supplied. It is not legal advice; a lawyer decides."
NOTE_SOURCE = ("The rule and its source are inputs from the caller. This code does not check that the source says what the rules say, that "
               "it is in force or that it applies to the case.")
NOTE_TIME = ("Only whole days are counted. The time of day a deadline ends, court office hours and days the office is closed or cannot be "
             "reached are not modelled unless the caller lists those days as holidays.")
NOTE_LIMITATION = ("This compares two dates under the stated rules. It never says whether a claim can go ahead; a lawyer decides, and the "
                   "items in not_modelled can change the answer.")
NOT_MODELLED = [
    "tolling or suspension of the period",
    "a discovery rule: the period starting when the harm was or could have been discovered",
    "minority: a claimant under age when the period would start",
    "disability or incapacity of a party",
    "agreements between the parties that extend or shorten the period",
    "an acknowledgment or part payment that restarts the period",
    "fraud, concealment or mistake",
    "court orders, extensions of time and relief from sanctions",
    "the time of day of the filing and court office hours",
]
PERIOD_FIELDS = ("amount", "unit")
ASSUMPTIONS = [
    "every date is a whole day in the proleptic Gregorian calendar, years 1 to 9999",
    "a working day is a day that is not a listed weekend day and not a listed holiday; no other day is treated as a holiday",
    "the conventions in the rules are the caller's, taken from the stated source; none is a default of this code",
]


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _text(raw, limit) -> bool:
    return type(raw) is str and 0 < len(raw) <= limit and raw.strip() != ""


def _day(raw):
    """The ordinal of a "YYYY-MM-DD" text with ASCII digits, or None."""
    if type(raw) is not str or len(raw) != 10:
        return None
    read = provenance._day_text(raw)
    return None if read is None else read[0]


def _iso(day) -> str:
    return date.fromordinal(day).isoformat()


def _weekday(day) -> int:
    return date.fromordinal(day).weekday()


def _show(day) -> str:
    return f"{_iso(day)} ({WEEKDAYS[_weekday(day)].capitalize()})"


def _in_range(day) -> bool:
    return 1 <= day <= MAX_ORDINAL


def _plain_dict(raw, allowed) -> bool:
    return type(raw) is dict and all(type(k) is str for k in raw) and set(raw) <= set(allowed)


def _read_weekend(raw):
    """(frozenset of weekday numbers, names in week order) or a refusal. All seven days is refused: no day would be a working day."""
    if type(raw) not in (list, tuple) or len(raw) > len(WEEKDAYS):
        return _fail("bad_weekend")
    numbers = []
    for name in raw:
        if type(name) is not str or name not in WEEKDAYS or WEEKDAYS.index(name) in numbers:
            return _fail("bad_weekend")
        numbers.append(WEEKDAYS.index(name))
    if len(numbers) == len(WEEKDAYS):
        return _fail("bad_weekend")
    return {"ok": True, "days": frozenset(numbers), "names": [WEEKDAYS[n] for n in sorted(numbers)]}


def _read_holiday(index, raw):
    if not _plain_dict(raw, HOLIDAY_FIELDS) or "date" not in raw or "source" not in raw:
        return _fail("bad_holiday", index=index)
    day = _day(raw["date"])
    if day is None:
        return _fail("bad_holiday", index=index, field="date")
    if not _text(raw["source"], MAX_SOURCE):
        return _fail("bad_holiday", index=index, field="source")
    if "name" in raw and not _text(raw["name"], MAX_NAME):
        return _fail("bad_holiday", index=index, field="name")
    echo = {"date": _iso(day), "source": raw["source"], **({"name": raw["name"]} if "name" in raw else {})}
    return {"ok": True, "day": day, "echo": echo}


def _read_holidays(raw):
    """Holidays in list order with their ordinals, or a refusal. The same date may be listed twice (two sources); it counts once."""
    if type(raw) not in (list, tuple):
        return _fail("bad_holidays")
    if len(raw) > MAX_HOLIDAYS:
        return _fail("too_big")
    read = []
    for index, item in enumerate(raw):
        one = _read_holiday(index, item)
        if not one["ok"]:
            return one
        read.append(one)
    return {"ok": True, "list": read, "days": frozenset(h["day"] for h in read)}


def _read_rules(raw):
    """The rules with every field checked, or a refusal naming the field."""
    if type(raw) is not dict or not all(type(k) is str for k in raw):
        return _fail("bad_rules")
    for field in RULE_FIELDS:
        if field not in raw:
            return _fail("bad_rules", field=field)
    if len(raw) != len(RULE_FIELDS):
        return _fail("bad_rules", field="unknown")
    if not _text(raw["source"], MAX_SOURCE):
        return _fail("bad_rules", field="source")
    for field, allowed in CHOICES.items():
        if type(raw[field]) is not str or raw[field] not in allowed:
            return _fail("bad_rules", field=field)
    weekend = _read_weekend(raw["weekend"])
    if not weekend["ok"]:
        return weekend
    holidays = _read_holidays(raw["holidays"])
    if not holidays["ok"]:
        return holidays
    return {"ok": True, **{f: raw[f] for f in ("source", *CHOICES)}, "weekend": weekend, "holidays": holidays}


def _conventions(rules) -> dict:
    return {**{f: rules[f] for f in CHOICES}, "weekend": list(rules["weekend"]["names"]),
            "holidays": [dict(h["echo"]) for h in rules["holidays"]["list"]]}


def _working(day, weekend, holidays) -> bool:
    return _weekday(day) not in weekend and day not in holidays


def _why_not_working(day, weekend, holidays) -> str:
    return "a listed holiday" if day in holidays else "a weekend day"


def _add_months(start, months, month_end, steps):
    """The day `months` calendar months from `start` (negative goes back), applying the month-end rule, or None out of range."""
    first = date.fromordinal(start)
    total = first.year * 12 + first.month - 1 + months
    year, month = total // 12, total % 12 + 1
    if not 1 <= year <= 9999:
        return None
    last = calendar.monthrange(year, month)[1]
    if first.day <= last:
        return date(year, month, first.day).toordinal()
    steps.append(f"{year:04d}-{month:02d}-{first.day:02d} does not exist; month_end {month_end} applies")
    end_of_month = date(year, month, last).toordinal()
    return end_of_month if month_end == "last_day_of_month" else end_of_month + 1


def _count_working(start, amount, sign, rules, steps):
    """The day on which the `amount`-th working day is counted, or None out of range."""
    weekend, holidays = rules["weekend"]["days"], rules["holidays"]["days"]
    day = start if rules["start_day"] == "included" else start + sign
    counted = 0
    while _in_range(day):
        if _working(day, weekend, holidays):
            counted += 1
            if counted == amount:
                steps.append(f"counting working days only, working day {amount} is {_show(day)}")
                return day
        day += sign
    return None


def _period_end(start, amount, unit, rules, steps):
    """The last day of the period, or None out of range."""
    sign = 1 if rules["direction"] == "after" else -1
    included = rules["start_day"] == "included"
    if unit in ("days", "weeks"):
        days = amount * (7 if unit == "weeks" else 1)
        if rules["count"] == "working_days_only":
            return _count_working(start, days, sign, rules, steps)
        end = start + sign * (days - 1 if included else days)
        if _in_range(end):
            steps.append(f"counting every day, day {days} is {_show(end)}")
            return end
        return None
    months = amount * (12 if unit == "years" else 1)
    landing = _add_months(start, sign * months, rules["month_end"], steps)
    if landing is None:
        return None
    end = landing - sign if included else landing
    if not _in_range(end):
        return None
    if included:
        steps.append(f"{months} calendar months from {_iso(start)} land on {_iso(landing)}; with the start day included the period ends one "
                     f"day earlier in the counting direction")
    steps.append(f"the period ends on {_show(end)}")
    return end


def _roll(day, rules, steps):
    """The day after the roll rule, or None out of range. The loop ends: at most len(holidays) + 7 steps reach a working day."""
    weekend, holidays = rules["weekend"]["days"], rules["holidays"]["days"]
    if rules["roll"] == "none" or _working(day, weekend, holidays):
        return day
    step = 1 if rules["roll"] == "next_working_day" else -1
    moved = day
    while _in_range(moved) and not _working(moved, weekend, holidays):
        steps.append(f"{_show(moved)} is {_why_not_working(moved, weekend, holidays)}")
        moved += step
    if not _in_range(moved):
        return None
    steps.append(f"roll {rules['roll']} gives {_show(moved)}")
    return moved


def _compute(start, amount, unit, rules):
    """(period end, result, steps), or a refusal when a date leaves the years 1 to 9999."""
    steps = [f"start {_show(start)}, {amount} {unit} {rules['direction']}, start day {rules['start_day']}"]
    end = _period_end(start, amount, unit, rules, steps)
    if end is None:
        return _fail("out_of_range")
    result = end
    if rules["result"] == "day_beyond_period":
        result = end + (1 if rules["direction"] == "after" else -1)
        if not _in_range(result):
            return _fail("out_of_range")
        steps.append(f"result day_beyond_period: the next day in the counting direction is {_show(result)}")
    rolled = _roll(result, rules, steps)
    if rolled is None:
        return _fail("out_of_range")
    return {"ok": True, "end": end, "before_roll": result, "result": rolled, "steps": steps}


def _read_amount(amount, unit):
    if type(amount) is not int or amount < 1:
        return _fail("bad_amount")
    if type(unit) is not str or unit not in UNITS:
        return _fail("bad_unit")
    if amount > MAX_AMOUNT[unit]:
        return _fail("too_big")
    return None


def _checked_period(start, amount, unit, rules):
    """The checked rules and the computation, or a refusal."""
    refusal = _read_amount(amount, unit)
    if refusal is not None:
        return refusal
    read = _read_rules(rules)
    if not read["ok"]:
        return read
    if read["count"] == "working_days_only" and unit != "days":
        return _fail("bad_rules", field="count")
    done = _compute(start, amount, unit, read)
    return done if not done["ok"] else {**done, "rules": read}


def add_period(start, amount, unit, rules) -> dict:
    """The day `amount` days, weeks, months or years after (or before) `start` under the conventions in `rules`, with every step.

    `rules` has exactly the fields source, direction, start_day, count, result, month_end, roll, weekend and holidays; none has a default.
    """
    day = _day(start)
    if day is None:
        return _fail("bad_date", field="start")
    done = _checked_period(day, amount, unit, rules)
    if not done["ok"]:
        return done
    read, result = done["rules"], done["result"]
    summary = f"Under these stated rules the calculation gives {_show(result)}."
    return {"ok": True, "kind": "court_deadline", "start": _iso(day), "amount": amount, "unit": unit, "source": read["source"],
            "conventions": _conventions(read), "period_end": _iso(done["end"]), "result": _iso(result),
            "result_weekday": WEEKDAYS[_weekday(result)], "rolled_days": abs(result - done["before_roll"]), "steps": list(done["steps"]),
            "summary": summary, "assumptions": list(ASSUMPTIONS), "notes": [NOTE_ADVICE, NOTE_SOURCE, NOTE_TIME]}


def _weekend_days_in(first, span, weekend) -> int:
    """Days in `span` days from `first` that fall on a weekend day, by whole weeks and a remainder."""
    weeks, rest = divmod(span, 7)
    start = _weekday(first)
    return weeks * len(weekend) + sum(1 for i in range(rest) if (start + i) % 7 in weekend)


def working_days_between(a, b, holidays, weekend) -> dict:
    """Working days from `a` to `b` (a not after b), counted three ways: both ends included, `a` excluded, and both ends excluded.

    `holidays` is a list of {date, source, name (optional)}; `weekend` is a list of weekday names, for example ["friday", "saturday"].
    """
    first, last = _day(a), _day(b)
    if first is None:
        return _fail("bad_date", field="a")
    if last is None:
        return _fail("bad_date", field="b")
    if first > last:
        return _fail("bad_range")
    span = last - first + 1
    if span > MAX_SPAN_DAYS:
        return _fail("too_big")
    read_holidays = _read_holidays(holidays)
    if not read_holidays["ok"]:
        return read_holidays
    read_weekend = _read_weekend(weekend)
    if not read_weekend["ok"]:
        return read_weekend
    days, listed = read_weekend["days"], read_holidays["list"]
    weekend_days = _weekend_days_in(first, span, days)
    inside = sorted((h for h in listed if first <= h["day"] <= last), key=lambda h: h["day"])
    on_working = [h for h in inside if _weekday(h["day"]) not in days]
    holiday_dates = len({h["day"] for h in on_working})
    both = span - weekend_days - holiday_dates
    working = frozenset(h["day"] for h in on_working)
    start_excluded = both - (1 if _working(first, days, working) else 0)
    both_excluded = start_excluded - (1 if last > first and _working(last, days, working) else 0)
    steps = [f"calendar days from {_show(first)} to {_show(last)}, both included: {span}",
             f"weekend days ({', '.join(read_weekend['names']) or 'none'}): {weekend_days}",
             f"listed holiday dates on other days: {holiday_dates}", f"working days: {span} - {weekend_days} - {holiday_dates} = {both}"]
    summary = (f"Under these stated rules the calculation gives {both} working days from {_iso(first)} to {_iso(last)} with both ends included, "
               f"{start_excluded} with {_iso(first)} excluded and {both_excluded} with both ends excluded.")
    return {"ok": True, "kind": "court_working_days", "from": _iso(first), "to": _iso(last), "calendar_days": span,
            "weekend": list(read_weekend["names"]), "weekend_days": weekend_days,
            "working_days": {"both_ends_included": both, "start_excluded": start_excluded, "both_ends_excluded": both_excluded},
            "holidays_on_working_days": [dict(h["echo"]) for h in on_working],
            "holidays_on_weekend_days": [dict(h["echo"]) for h in inside if _weekday(h["day"]) in days],
            "steps": steps, "summary": summary, "assumptions": list(ASSUMPTIONS), "notes": [NOTE_ADVICE, NOTE_SOURCE]}


def limitation_check(event_date, filed_date, period, rules) -> dict:
    """Whether `filed_date` is before, on or after the last day of a limitation period computed by add_period from `event_date`.

    `period` is {"amount": ..., "unit": ...}; `rules` are the add_period rules, counted after the event. `margin_days` is the last day minus
    the filing date: positive before it, 0 on it, negative after it.
    """
    event, filed = _day(event_date), _day(filed_date)
    if event is None:
        return _fail("bad_date", field="event_date")
    if filed is None:
        return _fail("bad_date", field="filed_date")
    if type(period) is not dict or len(period) != len(PERIOD_FIELDS) or not _plain_dict(period, PERIOD_FIELDS):
        return _fail("bad_period")
    if _plain_dict(rules, RULE_FIELDS) and type(rules.get("direction")) is str and rules["direction"] == "before":
        return _fail("bad_rules", field="direction")
    done = _checked_period(event, period["amount"], period["unit"], rules)
    if not done["ok"]:
        return done
    read, last = done["rules"], done["result"]
    margin = last - filed
    position = "before" if margin > 0 else ("on" if margin == 0 else "after")
    tail = {"before": f"before it by {margin} days", "on": "on that day", "after": f"after it by {-margin} days"}[position]
    summary = f"Under these stated rules the computed last day is {_show(last)} and the filing date {_iso(filed)} is {tail}."
    notes = [NOTE_ADVICE, NOTE_LIMITATION, NOTE_SOURCE, NOTE_TIME]
    if filed < event:
        notes.append("The filing date is before the event date.")
    return {"ok": True, "kind": "court_limitation_check", "event_date": _iso(event), "filed_date": _iso(filed),
            "period": {"amount": period["amount"], "unit": period["unit"]}, "source": read["source"], "conventions": _conventions(read),
            "last_day": _iso(last), "filing_position": position, "margin_days": margin, "steps": list(done["steps"]), "summary": summary,
            "not_modelled": list(NOT_MODELLED), "assumptions": list(ASSUMPTIONS), "notes": notes}
