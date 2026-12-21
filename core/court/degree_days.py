"""AI court checks for entomology and botany: accumulated degree days, a development window and taxon list comparison (part of #1984,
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
identify a species, it does not correct for the scene or for larval mass heat, and it never names a person. A taxon list comparison is a
signal for an expert, not evidence of where anything came from. A qualified expert signs anything that names a person or a source (#1996).
"""
import unicodedata
from fractions import Fraction

from core.court import forensics, ledger, provenance, stats

MAX_DAYS = 1000
MAX_TEMPERATURE = 200
MAX_BITS = 64
MAX_REQUIRED = 100000
MAX_SOURCE = 500
MAX_TAXA = 5000
MAX_NAME = 200
HOURS_PER_DAY = 24
METHODS = ("average", "single_triangle")
UNITS = ("C", "F")
SCALES = ("days", "hours")
FIELDS = ("date", "min", "max", "ref")
REQUIRED_FIELDS = ("low", "high", "base", "unit", "source")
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
NOTE_TAXA = ("A taxon list comparison is a signal for an expert. A taxon missing from the reference list does not show that the sample came "
             "from elsewhere, and a taxon on it does not show that the sample came from that region.")
NOTE_NAMES = ("Names are compared as text after normalization only. Synonyms, authors, misspellings and names at different ranks (a genus and "
              "a species in it) are not linked.")
NOTE_SIGNER = "This names no person and no source. A qualified expert signs any finding that does (#1996)."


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


def _text(raw, limit):
    """Stripped non-blank text of at most `limit` characters, or None."""
    if type(raw) is not str or len(raw) > limit or not raw.strip():
        return None
    return raw.strip()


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


# ---------------------------------------------------------------- development window

def _required(raw, unit):
    """The required degree days {low, high, base, unit, source}, or a refusal."""
    if not _plain_dict(raw, REQUIRED_FIELDS):
        return None, _fail("bad_required_add")
    low, high = _exact(raw["low"]), _exact(raw["high"])
    if low is None or high is None or not 0 < low <= high <= MAX_REQUIRED:
        return None, _fail("bad_required_add")
    if not _choice(raw["unit"], UNITS):
        return None, _fail("bad_unit")
    if raw["unit"] != unit:
        return None, _fail("unit_mismatch")
    source = _text(raw["source"], MAX_SOURCE)
    if source is None:
        return None, _fail("missing_source")
    return {"low": low, "high": high, "base": raw["base"], "source": source}, None


def _window(totals, low, high):
    """(earliest index, latest index, earliest bounded) over the totals from each day to the stated date, or None when even the first day
    falls short. A start on day i, at any moment in it, gives a total between totals[i + 1] and totals[i]."""
    latest = max((i for i in range(len(totals) - 1) if totals[i] >= low), default=None)
    if latest is None:
        return None
    earliest = min(i for i in range(len(totals) - 1) if totals[i + 1] <= high)
    return earliest, latest, not (earliest == 0 and totals[0] <= high)


def development_window(temperatures, unit, required_add, by_date, method="average", upper=None) -> dict:
    """The range of start dates from which the stated degree days could be reached by the end of `by_date`.

    `required_add` is {low, high, base, unit, source}: the degree days a stage needs, as an interval from a published table, with the base it
    was measured above, its unit and its source. The temperatures must be in the same unit. A start on a day counts the whole day when it is
    at the start of the day and part of it otherwise; `by_date` counts in full."""
    days, refusal = _read_days(temperatures)
    if refusal:
        return refusal
    if not _choice(unit, UNITS):
        return _fail("bad_unit")
    need, refusal = _required(required_add, unit)
    if refusal:
        return refusal
    base, high_threshold, refusal = _thresholds(need["base"], method, unit, upper)
    if refusal:
        return refusal
    end = _day(by_date)
    if end is None:
        return _fail("bad_by_date")
    if not days[0]["day"] <= end <= days[-1]["day"]:
        return _fail("date_not_in_series")
    used = days[:end - days[0]["day"] + 1]
    values = [_degree_days(day, base, high_threshold, method) for day in used]
    totals = [Fraction(0)] * (len(values) + 1)
    for i in range(len(values) - 1, -1, -1):
        totals[i] = totals[i + 1] + values[i]
    found = _window(totals, need["low"], need["high"])
    rows = [{"date": _iso(day["day"]), "ref": day["ref"], "value": stats._num(values[i]), "total_to_by_date": stats._num(totals[i]),
             "possible_start": found is not None and found[0] <= i <= found[1]} for i, day in enumerate(used)]
    out = {"ok": True, "kind": "court_development_window", **_threshold_info(base, high_threshold, unit, method), "by_date": _iso(end),
           "required": {"low": stats._num(need["low"]), "high": stats._num(need["high"]), "source": need["source"]},
           "total_from_first_day": stats._num(totals[0]), "rows": rows,
           "assumptions": ASSUMPTIONS + METHOD_ASSUMPTIONS[method] + [
               "the required degree days were measured above the same base and with a comparable method",
               "a start part way through a day adds part of that day's degree days, between none and all of them",
               "development is complete at the end of the stated date"],
           "notes": [NOTE_INPUTS, NOTE_UNCERTAINTY, NOTE_NO_TOD]}
    if found is None:
        return {**out, "reached": False, "earliest_start": None, "earliest_in_series": None, "latest_start": None, "earliest_bounded": False,
                "statement": ("Under these assumptions the temperatures given do not reach the lower bound by the stated date. Temperatures from "
                              "earlier days are needed.")}
    earliest, latest, bounded = found
    a, b = _iso(used[earliest]["day"]), _iso(used[latest]["day"])
    statement = (f"Under these assumptions the development could have started between {a} and {b}." if bounded else
                 f"Under these assumptions the development could have started on or before {b}. The temperatures given do not go back far "
                 f"enough to bound the earliest start.")
    return {**out, "reached": True, "earliest_start": a if bounded else None, "earliest_in_series": a, "latest_start": b,
            "earliest_bounded": bounded, "statement": statement}


# ---------------------------------------------------------------- taxon lists

def _normalize(raw):
    """A taxon name compared as text: Unicode NFC, spaces collapsed, case folded. None if it is not a non-blank name."""
    if type(raw) is not str or len(raw) > MAX_NAME:
        return None
    name = unicodedata.normalize("NFC", " ".join(unicodedata.normalize("NFC", raw).split()).casefold())
    return name or None


def _names(raw, which):
    """(unique names, sorted repeated names) or a refusal. `which` is "observed" or "reference"."""
    if type(raw) not in (list, tuple):
        return None, None, _fail("bad_observed") if which == "observed" else _fail("bad_reference")
    if not raw:
        return None, None, _fail("empty_list")
    if len(raw) > MAX_TAXA:
        return None, None, _fail("too_big")
    seen, repeated = set(), set()
    for index, item in enumerate(raw):
        name = _normalize(item)
        if name is None:
            return None, None, _fail("bad_name", list=which, index=index)
        (repeated if name in seen else seen).add(name)
    return seen, sorted(repeated), None


def list_compare(observed, reference, source) -> dict:
    """Compare an observed pollen or plant taxon list with a regional reference list from `source`: taxa in both, observed only and
    reference only, by exact set arithmetic on normalized names."""
    seen, seen_twice, refusal = _names(observed, "observed")
    if refusal:
        return refusal
    listed, listed_twice, refusal = _names(reference, "reference")
    if refusal:
        return refusal
    cited = _text(source, MAX_SOURCE)
    if cited is None:
        return _fail("missing_source")
    both = sorted(seen & listed)
    return {"ok": True, "kind": "court_taxon_lists", "source": cited, "in_both": both, "observed_only": sorted(seen - listed),
            "reference_only": sorted(listed - seen), "counts": {"observed": len(seen), "reference": len(listed), "in_both": len(both)},
            "share_of_observed_on_reference": stats._num(Fraction(len(both), len(seen))),
            "repeated": {"observed": seen_twice, "reference": listed_twice},
            "normalization": "Unicode NFC, runs of spaces collapsed to one, case folded",
            "statement": f"Under these assumptions the calculation gives {len(both)} of {len(seen)} observed taxa on the reference list.",
            "assumptions": ["each name is identified to the rank written, by a qualified expert",
                            "the reference list is complete for the region and period it covers", "the two lists use the same naming"],
            "notes": [NOTE_TAXA, NOTE_NAMES, NOTE_SIGNER]}
