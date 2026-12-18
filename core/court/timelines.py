"""AI court mathematics: a timeline solver for windows, durations, gaps and journeys (#1980, part of the toolkit #1973).

Plain code, standard library only. Statements about events ("between 10:00 and 10:30", "about an hour, at most 90 minutes", "at least
20 minutes after", a journey at a stated speed) become difference constraints x_v - x_u <= c on whole numbers of microseconds, so every
answer is exact. Bellman-Ford says whether the statements can all hold; a negative cycle, cut down by a deletion pass, names statements
that cannot all hold together; a Floyd-Warshall closure gives the windows and the orders that are still open. Every function returns a dict
with "ok" and never raises; a refusal is {"ok": False, "error": code}. A conflict between statements is a result, not a refusal.
Events and statements are put in order of id first, so the whole result is the same for any order of the input.

What this does and does not do: it does arithmetic on the statements it is given and says what follows from them. Journeys use
geometry.feasible_travel: the model of the Earth is a sphere within half a percent, the speed limit is the caller's assumption, and a
journey that depends on the model error is "unclear", never a conflict. It says nothing about who was where.
"""
import string
from datetime import datetime, timedelta, timezone
from fractions import Fraction

from core.court import forensics, geometry

MAX_EVENTS = 100
MAX_STATEMENTS = 400
MAX_ID = 64
MAX_SOURCE = 500
MAX_ACTOR = 100
MAX_TIME_TEXT = 32
MAX_SECONDS = 10 ** 9
MAX_SPEED = 10 ** 6
US = 10 ** 6                                     # microseconds in a second
WIDEN = Fraction(1, 10 ** 14)                    # covers the 15-digit rounding of the distances of feasible_travel
NO_BOUND = 2 ** 100                              # "no path" in the closure; real path sums stay below 2 ** 70
POINTS = ("start", "end")
KEYS = {"at": ("event", "point", "earliest", "latest"), "duration": ("event", "min_seconds", "max_seconds"),
        "gap": ("first", "then", "min_seconds", "max_seconds", "from_point", "to_point"), "same": ("first", "then", "point"),
        "travel": ("first", "then", "max_speed_mps")}
NEEDED = {"at": ("event", "point"), "duration": ("event",), "gap": ("first", "then"), "same": ("first", "then", "point"),
          "travel": ("first", "then")}                  # a missing speed is refused as bad_speed
SUMMARY = {
    "satisfiable": "Under these statements a consistent timeline exists, and every order and bound is settled.",
    "unsatisfiable": "Under these statements no consistent timeline exists: the listed statements cannot all hold together.",
    "underdetermined": "Under these statements a consistent timeline exists, but the listed orders or bounds are still open.",
}
ALIBI = {
    "possible": "Under these statements and this speed limit, being at both places is possible.",
    "impossible": "Under these statements and this speed limit, being at both places is not possible: in each order the listed statements "
                  "cannot all hold together.",
    "unclear": "Under these statements and this speed limit, being at both places cannot be settled: it depends on the true distance, which "
               "the model of the Earth gives only within half a percent.",
}
CONFLICT_NOTE = ("A conflict shows that the listed statements cannot all be true together. It does not show which one is wrong, or why. "
                 "There may be other conflicts.")
INPUT_NOTE = ("The times, durations, places and the speed limit are inputs from the case file; this code only does the arithmetic. "
              "It says nothing about who was where.")
SAME_PLACE_NOTE = ("The shortest travel time between the two places is 0, so no journey is needed: only the other statements limit "
                   "being at both.")
CALENDAR_NOTE = ("In at least one order no timeline lies inside the years 1 to 9999, the range this code can write; that order is "
                 "unclear, not impossible, because a limit of this code is no evidence.")
EDGE_NOTE = ("With the longest travel times every timeline falls outside the years 1 to 9999, so the timeline shown uses the shortest "
             "travel times and the journeys are listed as open.")
TRAVEL_ASSUMPTIONS = ["the speed limit is the caller's assumption", "the route is not shorter than the great circle",
                      "the Earth is a sphere within half a percent"]

_DIGITS = "0123456789"
_ID_FIRST = string.ascii_letters + string.digits
_ID_REST = _ID_FIRST + "-_"
_ORIGIN = {False: datetime(1, 1, 1), True: datetime(1, 1, 1, tzinfo=timezone.utc)}


class _Refused(Exception):
    """Carries a refusal from deep inside the reading code to the public function, which returns it."""

    def __init__(self, result):
        super().__init__(result["error"])
        self.result = result


def _fail(code, **more):
    """A refusal: {"ok": False, "error": code} and any detail that is not None."""
    out = {"ok": False, "error": code}
    out.update((k, v) for k, v in more.items() if v is not None)
    return out


def _micro(delta: timedelta) -> int:
    """A timedelta as a whole number of microseconds (no float on the way)."""
    return (delta.days * 86400 + delta.seconds) * US + delta.microseconds


_LAST = _micro(datetime.max - datetime.min)       # 9999-12-31T23:59:59.999999, counted from 0001-01-01T00:00


# ---------------------------------------------------------------- reading the input

def _id(raw) -> bool:
    """1 to 64 characters: an ASCII letter or digit, then also - and _."""
    return type(raw) is str and 0 < len(raw) <= MAX_ID and raw[0] in _ID_FIRST and all(c in _ID_REST for c in raw)


def _text(raw, limit) -> bool:
    """A text of at most `limit` characters that is not blank."""
    return type(raw) is str and len(raw) <= limit and raw.strip() != ""


def _number(raw):
    """An exact number from a whole number, a Fraction or text, or None. Exact types only (a subclass can lie about itself). A whole number
    never reaches forensics.parse_number, which raises for one of more than 4300 digits; the range checks of the callers refuse a huge one.
    A float or a bool is refused."""
    if type(raw) is int:
        return Fraction(raw)
    if type(raw) is Fraction:
        return raw if raw.numerator.bit_length() <= 4096 and raw.denominator.bit_length() <= 4096 else None
    return forensics.parse_number(raw) if type(raw) is str else None


def _seconds(raw, low, index) -> int:
    """A number of seconds from `low` up to 1000000000 that is a whole number of microseconds, as microseconds."""
    v = _number(raw)
    if v is None or not low <= v <= MAX_SECONDS or (v * US).denominator != 1:
        raise _Refused(_fail("bad_seconds", index=index))
    return int(v * US)


def _digits(text) -> bool:
    """Not empty and ASCII digits only."""
    return text != "" and all(c in _DIGITS for c in text)


def _shape(text) -> bool:
    """YYYY-MM-DDTHH:MM, optional :SS, optional . and 1 to 6 digits, optional Z or +HH:MM / -HH:MM. Checked by hand at fixed places, ASCII
    digits only, so the quirks of datetime.fromisoformat (and their differences between Python versions) never matter."""
    if not 16 <= len(text) <= MAX_TIME_TEXT:
        return False
    if not all(_digits(c) if w == "d" else c == w for c, w in zip(text, "dddd-dd-ddTdd:dd")):
        return False
    rest = text[16:]
    if rest[:1] == ":":
        if not _digits(rest[1:3]) or rest[1:3] > "59":                 # no second 60: leap seconds are not counted
            return False
        rest = rest[3:]
        if rest[:1] == ".":
            n = 1
            while n < len(rest) and rest[n] in _DIGITS:
                n += 1
            if not 2 <= n <= 7:
                return False
            rest = rest[n:]
    if rest not in ("", "Z"):
        if len(rest) != 6 or rest[0] not in "+-" or not _digits(rest[1:3]) or rest[3] != ":" or not _digits(rest[4:6]):
            return False
        if rest[1:3] > "23" or rest[4:6] > "59":
            return False
    return text[11:13] <= "23" and text[14:16] <= "59"


def _time(raw, index):
    """(microseconds from 0001-01-01T00:00, has a zone). Times with a zone count from 0001-01-01T00:00 UTC."""
    when = forensics._when(raw) if type(raw) is str and _shape(raw) else None
    if when is None:
        raise _Refused(_fail("bad_time", index=index))
    aware = when.tzinfo is not None
    return _micro(when - _ORIGIN[aware]), aware


def _place(raw):
    """(latitude, longitude) as exact numbers in range, or None."""
    if type(raw) not in (list, tuple) or len(raw) != 2:
        return None
    lat, lon = _number(raw[0]), _number(raw[1])
    if lat is None or lon is None or not -90 <= lat <= 90 or not -180 <= lon <= 180:
        return None
    return lat, lon


def _speed(raw, index):
    """A speed above 0 and at most 1000000 metres per second."""
    v = _number(raw)
    if v is None or not 0 < v <= MAX_SPEED:
        raise _Refused(_fail("bad_speed", index=index))
    return v


def _point(k, which) -> int:
    """Point 0 is the calendar origin; event k has its start at 1 + 2k and its end at 2 + 2k."""
    return 1 + 2 * k + (which == "end")


def _read_events(raw):
    """The events in order of id, and the position of each id in that order."""
    if type(raw) not in (list, tuple) or not raw:
        raise _Refused(_fail("no_events"))
    if len(raw) > MAX_EVENTS:
        raise _Refused(_fail("too_many_events"))
    events, index = [], {}
    for i, e in enumerate(raw):
        if type(e) is not dict or not all(type(k) is str for k in e) or not set(e) <= {"id", "actor", "place"} or not _id(e.get("id")):
            raise _Refused(_fail("bad_event", index=i))
        if "actor" in e and not _text(e["actor"], MAX_ACTOR):
            raise _Refused(_fail("bad_event", index=i))
        place = _place(e["place"]) if "place" in e else None
        if "place" in e and place is None:
            raise _Refused(_fail("bad_place", index=i))
        if e["id"] in index:
            raise _Refused(_fail("duplicate_id", index=i))
        index[e["id"]] = i
        events.append({"id": e["id"], "actor": e.get("actor"), "place": place})
    events.sort(key=lambda e: e["id"])
    return events, {e["id"]: k for k, e in enumerate(events)}


def _leg(case, a, b, speed, index):
    """(lower, upper) travel time in microseconds from the place of event a to the place of event b, from the shortest and the longest
    distance of geometry.feasible_travel, widened by 10^-14 and rounded outward, so that rounding can only weaken a constraint."""
    ea, eb = case["events"][a], case["events"][b]
    if ea["actor"] is None or ea["actor"] != eb["actor"] or ea["place"] is None or eb["place"] is None:
        raise _Refused(_fail("bad_travel", index=index, detail="both events need a place and the same actor"))
    key = (ea["place"], eb["place"], speed)
    if key not in case["cache"]:
        r = geometry.feasible_travel(*ea["place"], *eb["place"], "1", speed)
        if not r.get("ok"):
            raise _Refused(_fail("bad_travel", index=index, detail="geometry refused the journey: %s" % r.get("error")))
        shortest, longest = _number(r["shortest_possible_m"]), _number(r["longest_possible_m"])
        if shortest is None or longest is None:
            raise _Refused(_fail("bad_travel", index=index, detail="a distance could not be read"))
        low, high = shortest * (1 - WIDEN) / speed * US, longest * (1 + WIDEN) / speed * US
        low, high = low.numerator // low.denominator, -(-high.numerator // high.denominator)
        if high > MAX_SECONDS * US:
            raise _Refused(_fail("bad_travel", index=index, detail="the journey would take more than 1000000000 seconds"))
        case["cache"][key] = (low, high)
    return case["cache"][key]


def _read(events, statements):
    """The case: events, names of the statements, the constraints (u, v, c, tag) meaning x_v - x_u <= c, and the journeys. A tag is the
    place of a statement in id order, or -1 - k for the built-in rule of event k that its end is not before its start."""
    evs, index = _read_events(events)
    if type(statements) not in (list, tuple):
        raise _Refused(_fail("bad_statements"))
    if len(statements) > MAX_STATEMENTS:
        raise _Refused(_fail("too_many_statements"))
    case = {"events": evs, "names": [], "cons": [(_point(k, "end"), _point(k, "start"), 0, -1 - k) for k in range(len(evs))],
            "legs": [], "aware": None, "times": [], "cache": {}}
    seen, checked = set(), []
    for i, s in enumerate(statements):
        if type(s) is not dict or not all(type(k) is str for k in s) or not _id(s.get("id")):
            raise _Refused(_fail("bad_statement", index=i))
        if s["id"] in seen:
            raise _Refused(_fail("duplicate_id", index=i))
        seen.add(s["id"])
        if not _text(s.get("source"), MAX_SOURCE):
            raise _Refused(_fail("bad_source", index=i))
        kind = s.get("kind")
        if type(kind) is not str or kind not in KEYS or not set(s) - {"id", "source", "kind"} <= set(KEYS[kind]) or not set(NEEDED[kind]) <= set(s):
            raise _Refused(_fail("bad_statement", index=i))
        for key in ("event", "first", "then"):
            if key in s and (type(s[key]) is not str or s[key] not in index):
                raise _Refused(_fail("unknown_event", index=i))
        for key in ("point", "from_point", "to_point"):
            if key in s and (type(s[key]) is not str or s[key] not in POINTS):
                raise _Refused(_fail("bad_statement", index=i))
        checked.append((s["id"], i))
    for tag, (_, i) in enumerate(sorted(checked)):                     # tags follow id order; a refusal still names the input position
        s = statements[i]
        case["names"].append({"id": s["id"], "source": s["source"]})
        _constraints(case, s, tag, i, index)
    return case


def _constraints(case, s, tag, i, index):
    """The constraints of one statement, tagged `tag`; a refusal names its input position `i`."""
    kind, add = s["kind"], case["cons"].append
    if kind == "at":
        if "earliest" not in s and "latest" not in s:
            raise _Refused(_fail("bad_statement", index=i))
        p, bounds = _point(index[s["event"]], s["point"]), {}
        for key in ("earliest", "latest"):
            if key in s:
                us, aware = _time(s[key], i)
                if case["aware"] is not None and case["aware"] != aware:
                    raise _Refused(_fail("mixed_timezones", index=i))
                case["aware"], bounds[key] = aware, us
                case["times"].append(us)
        if len(bounds) == 2 and bounds["earliest"] > bounds["latest"]:
            raise _Refused(_fail("bad_bounds", index=i))
        if "earliest" in bounds:
            add((p, 0, -bounds["earliest"], tag))
        if "latest" in bounds:
            add((0, p, bounds["latest"], tag))
    elif kind in ("duration", "gap"):
        if "min_seconds" not in s and "max_seconds" not in s:
            raise _Refused(_fail("bad_statement", index=i))
        if kind == "duration":
            u, v, low = _point(index[s["event"]], "start"), _point(index[s["event"]], "end"), 0
        else:
            u, v, low = _point(index[s["first"]], s.get("from_point", "end")), _point(index[s["then"]], s.get("to_point", "start")), -MAX_SECONDS
        lo = _seconds(s["min_seconds"], low, i) if "min_seconds" in s else None
        hi = _seconds(s["max_seconds"], low, i) if "max_seconds" in s else None
        if lo is not None and hi is not None and lo > hi:
            raise _Refused(_fail("bad_bounds", index=i))
        if lo is not None:
            add((v, u, -lo, tag))
        if hi is not None:
            add((u, v, hi, tag))
    elif kind == "same":
        a, b = _point(index[s["first"]], s["point"]), _point(index[s["then"]], s["point"])
        add((a, b, 0, tag))
        add((b, a, 0, tag))
    else:
        first, then = index[s["first"]], index[s["then"]]
        low, high = _leg(case, first, then, _speed(s.get("max_speed_mps"), i), i)
        case["legs"].append((tag, first, then, low, high))


# ---------------------------------------------------------------- the arithmetic

def _system(case, strict, extra=()):
    """All constraints; a journey adds start of `then` - end of `first` >= its lower (relaxed) or upper (strict) travel time."""
    return case["cons"] + [(_point(then, "start"), _point(first, "end"), -(high if strict else low), tag)
                           for tag, first, then, low, high in case["legs"] + list(extra)]


def _pred_cycle(pred, cons):
    """The constraints of a cycle in the graph of predecessors, or None. Such a cycle always has a negative length."""
    state = [0] * len(pred)                             # 0 not seen, 1 on the current walk, 2 done
    for start in range(len(pred)):
        walk, v = [], start
        while v is not None and state[v] == 0:
            state[v] = 1
            walk.append(v)
            v = None if pred[v] is None else cons[pred[v]][0]
        if v is not None and state[v] == 1:
            cycle, w = [], v
            while True:
                cycle.append(pred[w])
                w = cons[pred[w]][0]
                if w == v:
                    return cycle
        for w in walk:
            state[w] = 2
    return None


def _solve(n, cons, top=0):
    """Bellman-Ford on whole numbers: (positions, None) when the constraints hold together, else (None, indices of the constraints of a
    negative cycle). The origin starts at 0 and every other point at `top`, as if a source had edges of those lengths, so each point ends
    as late as the constraints allow but not later than `top` unless they force it. The edges are taken forward in point order, then
    backward (Yen), so a pass follows long chains; the loop ends because a negative cycle always shows up as a cycle of predecessors."""
    order = sorted((i for i, c in enumerate(cons) if c[0] <= c[1]), key=lambda i: cons[i][0])
    order += sorted((i for i, c in enumerate(cons) if c[0] > c[1]), key=lambda i: -cons[i][0])
    dist, pred = [0] + [top] * (n - 1), [None] * n
    while True:
        changed = False
        for i in order:
            u, v, c, _ = cons[i]
            if dist[u] + c < dist[v]:
                dist[v], pred[v], changed = dist[u] + c, i, True
        if not changed:
            return dist, None
        cycle = _pred_cycle(pred, cons)
        if cycle is not None:
            return None, cycle


def _conflict(case, cons, cycle):
    """An irreducible conflict: the statements of the cycle, then each one in order of id is dropped when the rest (with every built-in
    rule) still conflicts. The events are found the same way among the rules of a cycle of what is left. Both lists are in id order."""
    n = 1 + 2 * len(case["events"])
    rules = [c for c in cons if c[3] < 0]
    keep = sorted({cons[i][3] for i in cycle if cons[i][3] >= 0}, key=lambda t: case["names"][t]["id"])
    for tag in list(keep):
        rest = set(keep) - {tag}
        if _solve(n, rules + [c for c in cons if c[3] in rest])[1] is not None:
            keep = [t for t in keep if t != tag]
    mine = [c for c in cons if c[3] >= 0 and c[3] in set(keep)]
    both = mine + rules
    _, cycle = _solve(n, both)
    events = sorted({-1 - both[i][3] for i in cycle if both[i][3] < 0})
    for k in list(events):
        rest = set(events) - {k}
        if _solve(n, mine + [c for c in rules if -1 - c[3] in rest])[1] is not None:
            events = [e for e in events if e != k]
    return {"statements": [case["names"][t] for t in keep], "events": [case["events"][k]["id"] for k in events]}


def _closure(n, cons):
    """Floyd-Warshall on whole numbers: D[u][v] is the largest value x_v - x_u can take, or at least NO_BOUND / 2 when there is no limit."""
    d = [[NO_BOUND] * n for _ in range(n)]
    for i in range(n):
        d[i][i] = 0
    for u, v, c, _ in cons:
        d[u][v] = min(d[u][v], c)
    for k in range(n):
        dk = d[k]
        for i in range(n):
            dik = d[i][k]
            if dik < NO_BOUND // 2:
                d[i] = [s if (s := dik + b) < a else a for a, b in zip(d[i], dk)]
    return d


def _calendar(case, us):
    """Microseconds from the calendar origin as ISO text (UTC when the times have a zone); None when there is none or it is out of range."""
    if us is None or not 0 <= us <= _LAST:
        return None
    return (_ORIGIN[case["aware"]] + timedelta(microseconds=us)).isoformat()


def _seconds_text(us) -> str:
    """Microseconds as exact seconds: "3600", "1/2"."""
    return str(Fraction(us, US))


def _timeline(case, dist):
    """The timeline as rows: seconds from its earliest point and, when an `at` statement exists, calendar times."""
    base, calendar = min(dist[1:]), case["aware"] is not None
    rows = []
    for k, e in enumerate(case["events"]):
        s, t = dist[_point(k, "start")], dist[_point(k, "end")]
        rows.append({"event": e["id"], "start": _calendar(case, s - dist[0]) if calendar else None,
                     "end": _calendar(case, t - dist[0]) if calendar else None,
                     "start_seconds": _seconds_text(s - base), "end_seconds": _seconds_text(t - base)})
    return rows


def _travel_rows(case, legs):
    """The shortest and longest travel time of each journey statement."""
    return [{"id": case["names"][tag]["id"], "shortest_seconds": _seconds_text(low), "longest_seconds": _seconds_text(high)}
            for tag, _, _, low, high in legs]


def _placed(case, systems, top):
    """The first of `systems` that has a timeline inside the years 1 to 9999, as (positions, its place in the list); (None, None) when
    none has. Without calendar times there is no range to keep."""
    n = 1 + 2 * len(case["events"])
    inside = [] if case["aware"] is None else [c for p in range(1, n) for c in ((0, p, _LAST, None), (p, 0, 0, None))]
    for k, cons in enumerate(systems):
        dist, cycle = _solve(n, cons + inside, top)
        if cycle is None:
            return dist, k
    return None, None


def _assumptions(case, travel):
    """What the result takes for granted about times, zones and journeys."""
    out = []
    if case["aware"] is None:
        out.append("No statement gives a calendar time: the timeline is relative, in seconds from its earliest point.")
    elif case["aware"]:
        out.append("Times with a zone are compared as instants and written in UTC.")
    else:
        out.append("Times without a zone are read as one clock that never jumps: a daylight-saving change inside the period is not known here.")
    out.append("Leap seconds are not counted: every day has 86400 seconds.")
    if travel:
        out += TRAVEL_ASSUMPTIONS
    return out


def _answer(case):
    """The result of solve_timeline for a case that has been read."""
    n = 1 + 2 * len(case["events"])
    top = max(case["times"], default=0)
    relaxed = _system(case, False)
    result = {"ok": True, "timeline": None, "windows": [], "open": [], "conflict": None, "travel": _travel_rows(case, case["legs"]),
              "assumptions": _assumptions(case, case["legs"]), "notes": [INPUT_NOTE]}
    _, cycle = _solve(n, relaxed)
    if cycle is not None:
        result.update(status="unsatisfiable", summary=SUMMARY["unsatisfiable"], conflict=_conflict(case, relaxed, cycle))
        result["notes"].append(CONFLICT_NOTE)
        return result
    systems, travel_open = [relaxed], []
    if case["legs"]:
        strict = _system(case, True)
        _, strict_cycle = _solve(n, strict)
        if strict_cycle is not None:
            travel_open = [{"kind": "travel", "statements": _conflict(case, strict, strict_cycle)["statements"]}]
        else:
            systems.insert(0, strict)
    dist, used = _placed(case, systems, top)
    if dist is None:
        raise _Refused(_fail("out_of_range"))
    if used == 1:
        travel_open = [{"kind": "travel", "statements": [case["names"][leg[0]] for leg in case["legs"]]}]
        result["notes"].append(EDGE_NOTE)
    d = _closure(n, relaxed)
    evs = case["events"]
    orders = []
    for a in range(len(evs)):
        for b in range(a + 1, len(evs)):
            sa, ea, sb, eb = _point(a, "start"), _point(a, "end"), _point(b, "start"), _point(b, "end")
            forced = d[sb][ea] <= 0 or d[sa][eb] <= 0 or (d[ea][sb] < 0 and d[eb][sa] < 0)       # a before b, b before a, or an overlap
            if not forced:
                orders.append({"kind": "order", "events": [evs[a]["id"], evs[b]["id"]]})
    bounds, windows = [], []
    if case["aware"] is not None:
        for k, e in enumerate(evs):
            row = {"event": e["id"]}
            for which in POINTS:
                p = _point(k, which)
                earliest = -d[p][0] if d[p][0] < NO_BOUND // 2 else None
                latest = d[0][p] if d[0][p] < NO_BOUND // 2 else None
                row[which] = {"earliest": _calendar(case, earliest), "latest": _calendar(case, latest)}
                for side, value in (("earliest", earliest), ("latest", latest)):
                    if value is None:
                        bounds.append({"kind": "bound", "event": e["id"], "point": which, "side": side})
                    elif row[which][side] is None:
                        result["notes"].append("out_of_range: the %s %s of %s lies outside the years 1 to 9999 and is shown as None."
                                               % (side, which, e["id"]))
            windows.append(row)
    result.update(timeline=_timeline(case, dist), windows=windows, open=orders + bounds + travel_open)
    status = "underdetermined" if result["open"] else "satisfiable"
    result.update(status=status, summary=SUMMARY[status])
    return result


def solve_timeline(events, statements) -> dict:
    """Can these statements about these events all hold together? `status` is `satisfiable` (a timeline exists and every order and bound
    is settled), `underdetermined` (a timeline exists; `open` lists the orders, calendar bounds and journeys that are not settled) or
    `unsatisfiable` (`conflict` names statements that cannot all hold together, an irreducible set). Also: one consistent `timeline`, the
    tightest `windows` of every point, and the travel times of each journey."""
    try:
        return _answer(_read(events, statements))
    except _Refused as refused:
        return refused.result


# ---------------------------------------------------------------- the alibi check

def _direction(case, journey):
    """One order of the two events: `impossible` (the cautious travel time already conflicts), `possible` (even the longest travel time
    fits, with a timeline inside the calendar) or `unclear` (only the shortest time fits, or no timeline lies inside the years 1 to 9999)."""
    n, top = 1 + 2 * len(case["events"]), max(case["times"], default=0)
    _, first, then, low, high = journey
    out = {"first": case["events"][first]["id"], "then": case["events"][then]["id"], "shortest_seconds": _seconds_text(low),
           "longest_seconds": _seconds_text(high), "conflict": None, "timeline": None, "note": None}
    relaxed = _system(case, False, [journey])
    _, cycle = _solve(n, relaxed)
    if cycle is not None:
        out.update(verdict="impossible", conflict=_conflict(case, relaxed, cycle))
        return out
    strict = _system(case, True, [journey])
    systems = [relaxed] if _solve(n, strict)[1] is not None else [strict, relaxed]
    dist, used = _placed(case, systems, top)
    if dist is None:                                   # a range limit of this code is no evidence: unclear, not impossible
        out.update(verdict="unclear", note=CALENDAR_NOTE)
    else:
        out.update(verdict="possible" if systems[used] is strict else "unclear", timeline=_timeline(case, dist))
    return out


def _alibi(events, statements, first, second, max_speed_mps, source):
    """The result of check_alibi."""
    case = _read(events, statements)
    ids = [e["id"] for e in case["events"]]
    if type(first) is not str or type(second) is not str or first not in ids or second not in ids:
        raise _Refused(_fail("unknown_event"))
    if first == second:
        raise _Refused(_fail("same_event"))
    speed = _speed(max_speed_mps, None)
    if not _text(source, MAX_SOURCE):
        raise _Refused(_fail("bad_source"))
    a, b = ids.index(first), ids.index(second)
    used, name = {x["id"] for x in case["names"]}, "journey"
    while name in used:
        name += "_"
    tag = len(case["names"])
    case["names"].append({"id": name, "source": source})
    journeys = [(tag, a, b, *_leg(case, a, b, speed, None)), (tag, b, a, *_leg(case, b, a, speed, None))]
    result = {"ok": True, "conflict": None, "directions": [], "travel": _travel_rows(case, case["legs"]),
              "assumptions": _assumptions(case, True), "notes": [INPUT_NOTE]}
    relaxed = _system(case, False)
    _, cycle = _solve(1 + 2 * len(ids), relaxed)
    if cycle is not None:
        result.update(verdict="not_checked", summary=SUMMARY["unsatisfiable"], conflict=_conflict(case, relaxed, cycle))
        result["notes"].append(CONFLICT_NOTE)
        return result
    if min(j[3] for j in journeys) == 0:
        result.update(verdict="possible", summary=ALIBI["possible"])
        result["notes"].append(SAME_PLACE_NOTE)
        return result
    result["directions"] = [_direction(case, j) for j in journeys]
    found = [x["verdict"] for x in result["directions"]]
    verdict = "possible" if "possible" in found else "unclear" if "unclear" in found else "impossible"
    result.update(verdict=verdict, summary=ALIBI[verdict])
    if any(x["conflict"] for x in result["directions"]):
        result["notes"].append(CONFLICT_NOTE)
    if any(x["note"] for x in result["directions"]):
        result["notes"].append(CALENDAR_NOTE)
    return result


def check_alibi(events, statements, first, second, max_speed_mps, source) -> dict:
    """Can the one actor of the events `first` and `second` be at both, moving no faster than `max_speed_mps` (the caller's assumption,
    with its `source`)? Both orders are tried. `verdict` is `possible`, `unclear` (it depends on the model error of the Earth),
    `impossible` (in each order the statements cannot all hold), or `not_checked` when the statements conflict without the journey. When
    the shortest travel time between the two places is 0 no journey is added. `first` and `second` must differ (`same_event`)."""
    try:
        return _alibi(events, statements, first, second, max_speed_mps, source)
    except _Refused as refused:
        return refused.result
