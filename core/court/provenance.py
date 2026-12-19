"""AI court history checks: gaps and overlaps in the ownership or custody history of an object (part of #1988, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Dates are whole days (date ordinals) and shares are exact fractions.

An entry says that one holder (an opaque id) held the object from one date to another, citing a piece of evidence in the ledger (E1, E2 ...).
A date may be uncertain: "1938" is any day of 1938, "1938-05" any day of May 1938, {"earliest": "1938", "latest": "1939-06"} any day from
1 January 1938 to 30 June 1939. Each date of each entry is read on its own (the readings are independent), and only readings where `from` is
not after `to` are used. A day is in a certain gap when no entry covers it under any reading, and in a possible gap when some reading leaves
it uncovered but not every one.

What this does and does not do: it does arithmetic on the entries it is given. A gap means no record was found for that period; it is a
signal for a researcher, not evidence of theft, loss or wrongdoing. An overlap means two records claim the same days for different holders;
it does not say which record is wrong. It never names a person; a qualified human expert signs anything that names a holder or a match.
"""
import calendar
import string
from datetime import date
from fractions import Fraction

from core.court import ledger, stats

MAX_ENTRIES = 500
MAX_ID = 64
MAX_REPORTED = 1000
MIN_YEAR = 1
MAX_YEAR = 9999
FIELDS = ("ref", "holder", "from", "to")
BOUNDS = ("earliest", "latest")

GAP_NOTE = ("A gap means no record was found for that period in the entries given. It is a signal for a researcher, not evidence of theft, "
            "loss or wrongdoing.")
OVERLAP_NOTE = ("An overlap means two records claim the same days for different holders. It does not show which record is wrong, or why.")
HOLDER_NOTE = ("Holders are opaque ids. This code never names a person; a qualified human expert signs any finding that names a holder or a "
               "match (#1996).")
INPUT_NOTE = "The entries, their dates and the period are inputs from the case file; this code only does the arithmetic."
ASSUMPTIONS = [
    "every date is a whole day in the proleptic Gregorian calendar, years 1 to 9999; a date from another calendar must be converted first",
    ("a year means any day of that year and a month any day of that month; {earliest, latest} means any day from the first day of earliest "
     "to the last day of latest"),
    "an entry covers every day from its from date to its to date, both included",
    "each date of each entry is read on its own: a transfer date that two records share is not linked between them",
    "only readings where from is not after to are used",
    "one shared day between two holders is read as a hand-over, not an overlap: an overlap needs at least two shared days",
    "an overlap is listed only when at least one shared day lies inside the period, and only the shared days inside the period are shown",
    "the period is the caller's choice and is read from the first day of start to the last day of end",
]

_DIGITS = "0123456789"
_ID_FIRST = string.ascii_letters + string.digits
_ID_REST = _ID_FIRST + "-_"


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _id(raw) -> bool:
    """1 to 64 characters: an ASCII letter or digit, then also - and _."""
    return type(raw) is str and 0 < len(raw) <= MAX_ID and raw[0] in _ID_FIRST and all(c in _ID_REST for c in raw)


def _digits(text) -> bool:
    return text != "" and all(c in _DIGITS for c in text)


def _day_text(raw):
    """(first day, last day) as ordinals for "YYYY", "YYYY-MM" or "YYYY-MM-DD" with ASCII digits, or None."""
    if type(raw) is not str or len(raw) not in (4, 7, 10) or not _digits(raw[:4]):
        return None
    year = int(raw[:4])
    if not MIN_YEAR <= year <= MAX_YEAR:
        return None
    if len(raw) == 4:
        return date(year, 1, 1).toordinal(), date(year, 12, 31).toordinal()
    if raw[4] != "-" or not _digits(raw[5:7]) or not 1 <= int(raw[5:7]) <= 12:
        return None
    month = int(raw[5:7])
    if len(raw) == 7:
        return date(year, month, 1).toordinal(), date(year, month, calendar.monthrange(year, month)[1]).toordinal()
    if raw[7] != "-" or not _digits(raw[8:10]) or not 1 <= int(raw[8:10]) <= calendar.monthrange(year, month)[1]:
        return None
    day = date(year, month, int(raw[8:10])).toordinal()
    return day, day


def _date(raw):
    """(earliest day, latest day) of a date text or an {earliest, latest} pair of date texts, or None."""
    if type(raw) is not dict:
        return _day_text(raw)
    if len(raw) != 2 or not all(type(k) is str for k in raw) or set(raw) != set(BOUNDS):
        return None
    low, high = _day_text(raw["earliest"]), _day_text(raw["latest"])
    if low is None or high is None or low[0] > high[1]:
        return None
    return low[0], high[1]


def _read_entry(index, raw):
    """The entry as a dict of ordinals, or a refusal."""
    if type(raw) is not dict or len(raw) != len(FIELDS) or not all(type(k) is str for k in raw) or set(raw) != set(FIELDS):
        return _fail("bad_entry", index=index)
    if type(raw["ref"]) is not str or not ledger._ref_ok(raw["ref"], "E"):
        return _fail("bad_ref", index=index)
    if not _id(raw["holder"]):
        return _fail("bad_holder", index=index)
    begin, end = _date(raw["from"]), _date(raw["to"])
    if begin is None:
        return _fail("bad_date", index=index, field="from")
    if end is None:
        return _fail("bad_date", index=index, field="to")
    return {"ok": True, "index": index, "ref": raw["ref"], "holder": raw["holder"], "from": begin, "to": end}


def _read_period(start, end):
    first, last = _day_text(start), _day_text(end)
    if first is None or last is None or first[0] > last[1]:
        return None
    return first[0], last[1]


def _iso(day) -> str:
    return date.fromordinal(day).isoformat()


def _range(low, high):
    return {"from": _iso(low), "to": _iso(high), "days": high - low + 1}


def _union(spans):
    """Merged day ranges, in date order; [a, b] and [b + 1, c] merge."""
    merged = []
    for low, high in sorted(spans):
        if merged and low <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], high)
        else:
            merged.append([low, high])
    return [tuple(m) for m in merged]


def _minus(period, covered):
    """The days of `period` outside the merged ranges `covered`."""
    out, cursor = [], period[0]
    for low, high in covered:
        if low > cursor:
            out.append((cursor, min(low - 1, period[1])))
        cursor = max(cursor, high + 1)
    if cursor <= period[1]:
        out.append((cursor, period[1]))
    return [r for r in out if r[0] <= r[1]]


def _clip(span, period):
    low, high = max(span[0], period[0]), min(span[1], period[1])
    return (low, high) if low <= high else None


def _days(ranges) -> int:
    return sum(high - low + 1 for low, high in ranges)


def _shared(a, b, period):
    """The days of the period two full spans share, or None. They must share at least two days in all (one shared day is a hand-over) and
    at least one of them inside the period."""
    if a is None or b is None:
        return None
    low, high = max(a[0], b[0]), min(a[1], b[1])
    return _clip((low, high), period) if high - low >= 1 else None


def _inconsistent(entry):
    """A row when `from` is after `to` under every reading (certain) or under some (possible), else None."""
    (fe, fl), (te, tl) = entry["from"], entry["to"]
    if fe > tl:
        return {"kind": "certain", "entry": entry["index"], "ref": entry["ref"], "reason": "from is after to under every reading of the dates"}
    if fl > te:
        return {"kind": "possible", "entry": entry["index"], "ref": entry["ref"],
                "reason": "from is after to under some readings of the dates; only the readings where it is not are used"}
    return None


def _spans(entry):
    """(certain span, possible span), not clipped. The certain span is covered under every reading (None when no day is), the possible span
    under some."""
    (fe, fl), (te, tl) = entry["from"], entry["to"]
    low, high = min(fl, tl), max(te, fe)
    return ((low, high) if low <= high else None), (fe, tl)


def _overlaps(used, period):
    """Rows for pairs of different holders that share at least two days, one of them inside the period, under some reading, in order of
    entry index."""
    rows, total = [], 0
    for i, a in enumerate(used):
        for b in used[i + 1:]:
            if a["holder"] == b["holder"]:
                continue
            some = _shared(a["full_possible"], b["full_possible"], period)
            if some is None:
                continue
            total += 1
            if len(rows) < MAX_REPORTED:
                every = _shared(a["full_certain"], b["full_certain"], period)
                rows.append({"kind": "certain" if every else "possible", "entries": [a["index"], b["index"]], "refs": [a["ref"], b["ref"]],
                             "holders": [a["holder"], b["holder"]], "shared_under_every_reading": _range(*every) if every else None,
                             "shared_under_some_reading": _range(*some)})
    return rows, total


def _read_all(entries):
    if type(entries) not in (list, tuple):
        return _fail("bad_entries")
    if len(entries) > MAX_ENTRIES:
        return _fail("too_big")
    read = []
    for index, raw in enumerate(entries):
        one = _read_entry(index, raw)
        if not one["ok"]:
            return one
        read.append(one)
    return {"ok": True, "entries": read}


def provenance_gaps(object_id, entries, start, end) -> dict:
    """Gaps, overlaps and inconsistent entries in the history of one object inside the period from `start` to `end`.

    `entries` is a list of {ref, holder, from, to}: `ref` cites the ledger (E1, E2 ...), `holder` is an opaque id, and `from` and `to` are
    dates ("1938", "1938-05", "1938-05-12" or {"earliest": ..., "latest": ...}). `start` and `end` are date texts chosen by the caller. A day
    is in a certain gap when no entry covers it under any reading of the dates, in a possible gap when some reading leaves it uncovered but
    not every one. The documented share is given twice, as exact fractions: the days covered under every reading and the days covered under some.
    """
    if not _id(object_id):
        return _fail("bad_object")
    checked = _read_all(entries)
    if not checked["ok"]:
        return checked
    period = _read_period(start, end)
    if period is None:
        return _fail("bad_period")

    inconsistent, used, outside = [], [], []
    for entry in checked["entries"]:
        row = _inconsistent(entry)
        if row is not None:
            inconsistent.append(row)
            if row["kind"] == "certain":
                continue
        full_certain, full_possible = _spans(entry)
        possible = _clip(full_possible, period)
        if possible is None:
            outside.append(entry["index"])
            continue
        certain = _clip(full_certain, period) if full_certain is not None else None
        used.append({**entry, "certain": certain, "possible": possible, "full_certain": full_certain, "full_possible": full_possible})

    widest = _union([e["possible"] for e in used])
    narrowest = _union([e["certain"] for e in used if e["certain"] is not None])
    certain_gaps = _minus(period, widest)
    possible_gaps = [g for r in _minus(period, narrowest) for g in _minus(r, certain_gaps)]
    gaps = sorted([(g, "certain") for g in certain_gaps] + [(g, "possible") for g in possible_gaps])
    overlaps, overlap_total = _overlaps(used, period)

    total = period[1] - period[0] + 1
    every, some = _days(narrowest), _days(widest)
    certain_days, possible_days = _days(certain_gaps), _days(possible_gaps)
    summary = (f"Under these assumptions the calculation gives {certain_days} of {total} days in the period with no record found under every "
               f"reading of the dates, and {possible_days} more days with no record found under some readings. {every} days are covered "
               f"under every reading and {some} under some reading.")
    notes = [GAP_NOTE, HOLDER_NOTE, INPUT_NOTE]
    if overlaps:
        notes.append(OVERLAP_NOTE)
    return {"ok": True, "kind": "court_provenance_gaps", "object": object_id, "period": _range(*period),
            "entries": len(checked["entries"]), "entries_used": len(used), "entries_outside_period": outside,
            "gaps": [{"kind": kind, **_range(*g)} for g, kind in gaps],
            "gap_days": {"certain": certain_days, "possible": possible_days},
            "overlaps": overlaps, "overlaps_total": overlap_total, "overlaps_truncated": overlap_total > len(overlaps),
            "inconsistent": inconsistent,
            "documented_days": {"under_every_reading": every, "under_some_reading": some},
            "documented_share": {"under_every_reading": stats._num(Fraction(every, total)), "under_some_reading": stats._num(Fraction(some, total))},
            "summary": summary, "assumptions": list(ASSUMPTIONS), "notes": notes}
