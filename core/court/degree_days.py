"""AI court checks for entomology and botany: accumulated degree days (part of #1984,
toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Inputs are exact: whole numbers, fractions or decimals written as text. A float is refused
because it is not exact.

A day is a record {date, min, max, ref}: the date as "YYYY-MM-DD", the day's minimum and maximum temperature in the stated unit, and a ledger
reference (E1, E2 ...) to the evidence the temperatures come from. Days must be consecutive. The base (lower developmental threshold), the
upper threshold and the required degree days for a stage are caller-supplied: published tables vary by species, study and population, so this
module holds no species table.

Exact and approximate: every degree day here is an exact fraction under its method. The methods themselves are models of a day's temperature
curve (a flat average, or a straight rise from min to max), so the result is exact arithmetic on an approximate model.

What this does and does not do: it computes what the temperatures give under stated assumptions. It never gives a time of death, it does not
identify a species, it does not correct for the scene or for larval mass heat, and it never names a person. A qualified expert signs anything
that names a person (#1996).
"""
from fractions import Fraction

from core.court import forensics, ledger, provenance, stats

MAX_DAYS = 1000
MAX_TEMPERATURE = 200
MAX_BITS = 64
HOURS_PER_DAY = 24
METHODS = ("average", "single_triangle")
UNITS = ("C", "F")
SCALES = ("days", "hours")
FIELDS = ("date", "min", "max", "ref")
FORMULAS = {
    "average": "degree days = max(0, (max + min) / 2 - base)",
    "single_triangle": ("temperature rises in a straight line from min to max over the day; degree days = the mean of max(0, T - base) over "
                        "that line, with T held at the upper threshold above it (horizontal cutoff) when an upper threshold is given"),
}
METHOD_ASSUMPTIONS = {
    "average": ["the day's mean temperature is (max + min) / 2", "a day whose mean is at or below the base adds 0, never less"],
    "single_triangle": ["the temperature rises in a straight line from the day's minimum to its maximum over 24 hours",
                        "above the upper threshold development goes on at the rate of the upper threshold (horizontal cutoff)"],
}
ASSUMPTIONS = [
    "every temperature is in the stated unit, and the base and the upper threshold are in the same unit",
    "the temperatures describe the place where development happened",
    "development rate depends on temperature only, linearly above the base",
]
NOTE_INPUTS = ("The temperatures, the base, the upper threshold and the required degree days are inputs. This code only does the arithmetic; "
               "it holds no species table.")
NOTE_UNCERTAINTY = ("The uncertainty is large. Weather station temperatures can differ from the scene, a larval mass makes its own heat, the "
                    "species must be identified by an expert, and published degree days vary by study and population.")
NOTE_NO_TOD = "This is not a time of death and it names no one. A qualified expert signs any finding that names a person (#1996)."
NOTE_HOURS = ("Degree hours here are 24 times the degree days of each day. They come from daily minimum and maximum temperatures, not from "
              "hourly readings.")


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _exact(raw):
    """An exact number, or None. Floats, bools, text that is not a plain ASCII number and anything with too many bits are refused."""
    if type(raw) not in (int, str, Fraction) or (type(raw) is int and raw.bit_length() > MAX_BITS) or (type(raw) is str and not raw.isascii()):
        return None
    value = forensics.parse_number(raw)
    if value is None or value.numerator.bit_length() > MAX_BITS or value.denominator.bit_length() > MAX_BITS:
        return None
    return value


def _temperature(raw):
    value = _exact(raw)
    return value if value is not None and abs(value) <= MAX_TEMPERATURE else None


def _choice(raw, options) -> bool:
    return type(raw) is str and raw in options


def _day(raw):
    """A date "YYYY-MM-DD" as an ordinal, or None."""
    if type(raw) is not str or len(raw) != 10:
        return None
    span = provenance._day_text(raw)
    return span[0] if span else None


def _iso(day) -> str:
    return provenance._iso(day)


def _plain_dict(raw, fields) -> bool:
    return type(raw) is dict and len(raw) == len(fields) and all(type(k) is str for k in raw) and set(raw) == set(fields)


def _read_days(temperatures):
    """The days as a list of dicts, or a refusal. Each day is checked; dates must follow each other with no gap."""
    if type(temperatures) not in (list, tuple):
        return None, _fail("bad_temperatures")
    if not temperatures:
        return None, _fail("empty_series")
    if len(temperatures) > MAX_DAYS:
        return None, _fail("too_big")
    days = []
    for index, raw in enumerate(temperatures):
        if not _plain_dict(raw, FIELDS):
            return None, _fail("bad_record", index=index)
        if type(raw["ref"]) is not str or not ledger._ref_ok(raw["ref"], "E"):
            return None, _fail("bad_ref", index=index)
        day = _day(raw["date"])
        if day is None:
            return None, _fail("bad_date", index=index)
        low, high = _temperature(raw["min"]), _temperature(raw["max"])
        if low is None:
            return None, _fail("bad_temperature", index=index, field="min")
        if high is None:
            return None, _fail("bad_temperature", index=index, field="max")
        if low > high:
            return None, _fail("min_above_max", index=index)
        if days and day != days[-1]["day"] + 1:
            return None, _fail("not_consecutive", index=index)
        days.append({"day": day, "ref": raw["ref"], "min": low, "max": high})
    return days, None


def _thresholds(base, method, unit, upper):
    """(base, upper) or a refusal."""
    if not _choice(method, METHODS):
        return None, None, _fail("bad_method")
    if not _choice(unit, UNITS):
        return None, None, _fail("bad_unit")
    low = _temperature(base)
    if low is None:
        return None, None, _fail("bad_base")
    if upper is None:
        return low, None, None
    if method == "average":
        return None, None, _fail("upper_not_used")
    high = _temperature(upper)
    if high is None or high <= low:
        return None, None, _fail("bad_upper")
    return low, high, None


def _triangle(tmin, tmax, base, upper):
    """Single triangle degree days, in the case order of the Oregon State page; min == max never reaches a division."""
    if upper is not None and tmin > upper:
        return upper - base
    if tmax < base:
        return Fraction(0)
    if tmin >= base and (upper is None or tmax <= upper):
        return (tmax + tmin) / 2 - base
    if tmin < base and (upper is None or tmax < upper):
        return (tmax - base) ** 2 / (2 * (tmax - tmin))
    if tmin >= base:
        return (tmax + tmin) / 2 - base - (tmax - upper) ** 2 / (2 * (tmax - tmin))
    return ((tmax - base) ** 2 - (tmax - upper) ** 2) / (2 * (tmax - tmin))


def _degree_days(day, base, upper, method):
    if method == "average":
        return max(Fraction(0), (day["min"] + day["max"]) / 2 - base)
    return _triangle(day["min"], day["max"], base, upper)


def _threshold_info(base, upper, unit, method):
    return {"method": method, "formula": FORMULAS[method], "unit": unit, "base": stats._num(base),
            "upper": stats._num(upper) if upper is not None else None}


# ---------------------------------------------------------------- accumulated degree days

def accumulated_degree_days(temperatures, base, method, unit, upper=None, scale="days") -> dict:
    """Degree days for each day and their running total from daily minimum and maximum temperatures above a base (the lower developmental
    threshold). `method` is "average" or "single_triangle"; an upper threshold is used only by the single triangle method (horizontal
    cutoff). `scale` "hours" gives degree hours: 24 times each day's degree days."""
    days, refusal = _read_days(temperatures)
    if refusal:
        return refusal
    low, high, refusal = _thresholds(base, method, unit, upper)
    if refusal:
        return refusal
    if not _choice(scale, SCALES):
        return _fail("bad_scale")
    factor = HOURS_PER_DAY if scale == "hours" else 1
    rows, total = [], Fraction(0)
    for day in days:
        value = _degree_days(day, low, high, method) * factor
        total += value
        rows.append({"date": _iso(day["day"]), "ref": day["ref"], "min": stats._num(day["min"]), "max": stats._num(day["max"]),
                     "value": stats._num(value), "running_total": stats._num(total)})
    name = "degree hours" if scale == "hours" else "degree days"
    return {"ok": True, "kind": "court_degree_days", **_threshold_info(low, high, unit, method), "scale": scale, "days": len(rows),
            "first_date": rows[0]["date"], "last_date": rows[-1]["date"], "rows": rows, "total": stats._num(total),
            "statement": f"Under these assumptions the calculation gives {forensics.decimal_string(total, 12)} {name} above the base.",
            "assumptions": ASSUMPTIONS + METHOD_ASSUMPTIONS[method],
            "notes": [NOTE_INPUTS, NOTE_UNCERTAINTY] + ([NOTE_HOURS] if scale == "hours" else []) + [NOTE_NO_TOD]}
