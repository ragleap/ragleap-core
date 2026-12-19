"""Forensic checkers for the AI court (stage C2): plain code, no model, no network, no files.

A judge can cite what these return. Every function takes plain data, returns a plain dict, never raises on bad input (it returns
{"ok": False, "error": <code>}), and refuses input that is too big, so a hostile document cannot make it slow.
Numbers are exact (fractions); nothing here uses float arithmetic for a result. The expression evaluator walks a small
whitelist of syntax nodes; it never runs the text. Regular expressions are not used on untrusted text.
"""
import ast
import difflib
import unicodedata
from datetime import datetime
from decimal import MAX_EMAX, MIN_EMIN, Decimal, localcontext
from fractions import Fraction

MAX_EXPRESSION = 500
MAX_NODES = 200
MAX_EXPONENT = 64
MAX_BITS = 20000
MAX_PLACES = 30
MAX_VALUES = 10000
MAX_EVENTS = 2000
MAX_TEXT = 5_000_000
MAX_ANSWER = 100_000
MAX_SENTENCES = 5000
MIN_QUOTE = 8
MAX_NUMBER_TEXT = 400
# Python refuses to turn an int of more than 4300 digits into text; stay well below that bit length before calling str()
MAX_TEXT_BITS = 13_000
MAX_RUN_DIGITS = 20_000     # the longest run of digits numbers_in() reads as a number; a longer run is returned with the value None

_PARSE_ERRORS = (SyntaxError, RecursionError, MemoryError, ValueError, OverflowError)


def _fail(code: str, **more) -> dict:
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _text(value) -> str:
    return value if isinstance(value, str) else ""


# ---------------------------------------------------------------- exact numbers

def decimal_string(value: Fraction, places: int = 12) -> str:
    """The value as a decimal with at most `places` digits (rounded half to even, trailing zeros removed)."""
    places = max(0, min(int(places), MAX_PLACES))
    value = Fraction(value)
    scaled = round(value * 10 ** places)
    if scaled.bit_length() > MAX_TEXT_BITS:
        # too many digits to print in full: scientific form with places + 1 significant digits
        with localcontext() as ctx:
            ctx.prec, ctx.Emax, ctx.Emin = places + 1, MAX_EMAX, MIN_EMIN
            return str(Decimal(value.numerator) / Decimal(value.denominator))
    sign = "-" if scaled < 0 else ""
    digits = str(abs(scaled)).rjust(places + 1, "0")
    whole, frac = (digits[:-places], digits[-places:].rstrip("0")) if places else (digits, "")
    return sign + whole + ("." + frac if frac else "")


def parse_number(text) -> Fraction | None:
    """An exact number from text such as "12", "-0.25", "3/4" or "1e3"; None if it is not a plain number."""
    if isinstance(text, Fraction):
        return text
    if isinstance(text, bool) or not isinstance(text, (str, int)):
        return None
    if isinstance(text, int) and text.bit_length() > MAX_NUMBER_TEXT * 4:
        return None  # more than MAX_NUMBER_TEXT digits; checked before str(), which raises on very large ints
    s = str(text).strip()
    if not s or len(s) > MAX_NUMBER_TEXT:
        return None
    if "e" in s.lower():
        mantissa, _, exp = s.lower().partition("e")
        # one optional sign, then decimal digits only: str.isdigit() also accepts superscripts, and int() raises on those
        if not exp[1:].isdecimal() if exp[:1] in ("+", "-") else not exp.isdecimal():
            return None
        if abs(int(exp)) > 30:
            return None
        try:
            return Fraction(mantissa) * Fraction(10) ** int(exp)
        except (ValueError, ZeroDivisionError):
            return None
    try:
        return Fraction(s)
    except (ValueError, ZeroDivisionError):
        return None


class _Eval(ast.NodeVisitor):
    def __init__(self, source: str):
        self.source = source

    def _check(self, value: Fraction) -> Fraction:
        if value.numerator.bit_length() + value.denominator.bit_length() > MAX_BITS:
            raise OverflowError("too_big")
        return value

    def visit_Expression(self, node):
        return self.visit(node.body)

    def visit_Constant(self, node):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError("not_a_number")
        literal = ast.get_source_segment(self.source, node)         # the written text, so 0.1 stays exactly 1/10
        value = parse_number(literal)
        if value is None:
            raise ValueError("not_a_number")
        return self._check(value)

    def visit_UnaryOp(self, node):
        value = self.visit(node.operand)
        if isinstance(node.op, ast.USub):
            return -value
        if isinstance(node.op, ast.UAdd):
            return value
        raise ValueError("operator_not_allowed")

    def visit_BinOp(self, node):
        left, right = self.visit(node.left), self.visit(node.right)
        op = node.op
        if isinstance(op, ast.Add):
            return self._check(left + right)
        if isinstance(op, ast.Sub):
            return self._check(left - right)
        if isinstance(op, ast.Mult):
            return self._check(left * right)
        if isinstance(op, ast.Div):
            return self._check(left / right)                          # a Fraction raises ZeroDivisionError for 0
        if isinstance(op, ast.Pow):
            if right.denominator != 1 or abs(right) > MAX_EXPONENT:
                raise ValueError("exponent_not_allowed")
            if (left.numerator.bit_length() + left.denominator.bit_length()) * abs(int(right)) > MAX_BITS:
                raise OverflowError("too_big")
            return self._check(left ** int(right))
        raise ValueError("operator_not_allowed")

    def visit_Call(self, node):
        name = node.func.id if isinstance(node.func, ast.Name) else ""
        if name not in ("abs", "min", "max") or node.keywords or not 1 <= len(node.args) <= 20:
            raise ValueError("function_not_allowed")
        args = [self.visit(arg) for arg in node.args]
        if name == "abs":
            if len(args) != 1:
                raise ValueError("function_not_allowed")
            return abs(args[0])
        return min(args) if name == "min" else max(args)

    def generic_visit(self, node):
        raise ValueError("syntax_not_allowed")


def calculate(expression, places: int = 12) -> dict:
    """Evaluate +, -, *, /, ** (whole exponent up to 64), parentheses, abs, min and max exactly.
    Returns {"ok": True, "exact": "7/3", "decimal": "2.333333333333"} or {"ok": False, "error": code}."""
    source = _text(expression).strip()
    if not source:
        return _fail("empty")
    if len(source) > MAX_EXPRESSION:
        return _fail("too_long")
    try:
        tree = ast.parse(source, mode="eval")
        if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
            return _fail("too_complex")
        value = _Eval(source).visit(tree)
    except ZeroDivisionError:
        return _fail("division_by_zero")
    except OverflowError:
        return _fail("too_big")
    except _PARSE_ERRORS as e:
        code = str(e) if str(e) in ("not_a_number", "operator_not_allowed", "exponent_not_allowed", "function_not_allowed",
                                    "syntax_not_allowed") else "not_an_expression"
        return _fail(code)
    exact = str(value.numerator) if value.denominator == 1 else "%d/%d" % (value.numerator, value.denominator)
    return {"ok": True, "exact": exact, "decimal": decimal_string(value, places)}


def check_equation(left, right, relative_tolerance=None) -> dict:
    """Is `left` equal to `right`? Both are expressions or numbers. With a tolerance such as "0.01" the two may differ by that share of
    the larger absolute value; without one they must be exactly equal."""
    a, b = calculate(str(left)), calculate(str(right))
    for r in (a, b):
        if not r["ok"]:
            return _fail("cannot_calculate", detail=r["error"])
    x, y = parse_number(a["exact"]), parse_number(b["exact"])
    diff = abs(x - y)
    if relative_tolerance is None:
        ok = diff == 0
    else:
        tol = parse_number(relative_tolerance)
        if tol is None or tol < 0:
            return _fail("bad_tolerance")
        ok = diff <= tol * max(abs(x), abs(y))
    return {"ok": ok, "left": a["decimal"], "right": b["decimal"], "difference": decimal_string(diff, 12), "exact": diff == 0}


# ---------------------------------------------------------------- units

_UNITS = {
    "length": {"m": Fraction(1), "km": Fraction(1000), "cm": Fraction(1, 100), "mm": Fraction(1, 1000), "mi": Fraction(1609344, 1000),
               "yd": Fraction(9144, 10000), "ft": Fraction(3048, 10000), "in": Fraction(254, 10000), "nmi": Fraction(1852)},
    "mass": {"kg": Fraction(1), "g": Fraction(1, 1000), "lb": Fraction(45359237, 100000000), "oz": Fraction(28349523125, 1000000000000)},
    "time": {"s": Fraction(1), "min": Fraction(60), "h": Fraction(3600), "day": Fraction(86400)},
    "speed": {"m/s": Fraction(1), "km/h": Fraction(1000, 3600), "mph": Fraction(1609344, 3600000), "kn": Fraction(1852, 3600)},
}
UNIT_NAMES = sorted(u for group in _UNITS.values() for u in group)


def convert(value, from_unit, to_unit, places: int = 12) -> dict:
    """Convert between units of the same kind (length, mass, time, speed) with exact factors."""
    number = parse_number(value)
    if number is None:
        return _fail("not_a_number")
    if not isinstance(from_unit, str) or not isinstance(to_unit, str):
        return _fail("unknown_unit")
    kinds = [k for k, group in _UNITS.items() if from_unit in group and to_unit in group]
    if not kinds:
        known_from = any(from_unit in g for g in _UNITS.values())
        known_to = any(to_unit in g for g in _UNITS.values())
        return _fail("dimension_mismatch" if known_from and known_to else "unknown_unit")
    group = _UNITS[kinds[0]]
    result = number * group[from_unit] / group[to_unit]
    return {"ok": True, "kind": kinds[0], "exact": str(result.numerator) if result.denominator == 1 else "%d/%d" % (
        result.numerator, result.denominator), "decimal": decimal_string(result, places)}


# ---------------------------------------------------------------- statistics

def describe(values, places: int = 12) -> dict:
    """Exact count, sum, mean, median, minimum, maximum and variance of a list of numbers, and the standard deviation as a decimal."""
    if not isinstance(values, (list, tuple)) or not values:
        return _fail("no_values")
    if len(values) > MAX_VALUES:
        return _fail("too_many_values")
    nums = [parse_number(v) for v in values]
    if any(n is None for n in nums):
        return _fail("not_a_number")
    n = len(nums)
    total = sum(nums, Fraction(0))
    mean = total / n
    ordered = sorted(nums)
    median = ordered[n // 2] if n % 2 else (ordered[n // 2 - 1] + ordered[n // 2]) / 2
    ss = sum(((x - mean) ** 2 for x in nums), Fraction(0))
    pop = ss / n
    samp = ss / (n - 1) if n > 1 else None

    def root(f):
        if f is None:
            return None
        with localcontext() as ctx:
            ctx.prec = 60
            return decimal_string(Fraction(Decimal(f.numerator).sqrt() / Decimal(f.denominator).sqrt()), places) if f else "0"

    d = lambda f: None if f is None else decimal_string(f, places)           # noqa: E731
    return {"ok": True, "count": n, "sum": d(total), "mean": d(mean), "median": d(median), "min": d(ordered[0]), "max": d(ordered[-1]),
            "variance_population": d(pop), "variance_sample": d(samp), "stdev_population": root(pop), "stdev_sample": root(samp)}


# ---------------------------------------------------------------- timelines

def _when(value):
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def check_timeline(events, constraints=None) -> dict:
    """Look for impossible things in a timeline. `events`: list of {"id", "start", optional "end", optional "actor"} with ISO times.
    `constraints`: list of {"first": id, "then": id, "min_gap_seconds": 0}: `then` must start at least that long after `first` ends
    (or starts, if it has no end). Findings: duplicate_id, bad_time, end_before_start, mixed_timezones, overlap, unknown_event,
    order_violation. An empty list of findings means only that none of these were found."""
    if not isinstance(events, (list, tuple)) or not events:
        return _fail("no_events")
    if len(events) > MAX_EVENTS:
        return _fail("too_many_events")
    findings, seen, parsed = [], set(), {}
    for ev in events:
        if not isinstance(ev, dict) or not isinstance(ev.get("id"), str) or not ev["id"]:
            return _fail("bad_event")
        eid = ev["id"]
        if eid in seen:
            findings.append({"code": "duplicate_id", "id": eid})
            continue
        seen.add(eid)
        start = _when(ev.get("start"))
        end = _when(ev.get("end")) if ev.get("end") not in (None, "") else None
        if start is None or (ev.get("end") not in (None, "") and end is None):
            findings.append({"code": "bad_time", "id": eid})
            continue
        parsed[eid] = (start, end, ev.get("actor") if isinstance(ev.get("actor"), str) else "")
    aware = {(s.tzinfo is not None) for s, e, a in parsed.values()} | {(e.tzinfo is not None) for s, e, a in parsed.values() if e}
    if len(aware) > 1:
        findings.append({"code": "mixed_timezones"})
        return {"ok": False, "findings": findings, "checked": len(parsed)}
    for eid, (s, e, a) in parsed.items():
        if e is not None and e < s:
            findings.append({"code": "end_before_start", "id": eid})
    by_actor = {}
    for eid, (s, e, a) in parsed.items():
        if a and e is not None and e >= s:
            by_actor.setdefault(a, []).append((s, e, eid))
    for actor, items in by_actor.items():
        items.sort()
        latest_end, latest_id = None, None
        for s, e, eid in items:
            if latest_end is not None and s < latest_end:
                findings.append({"code": "overlap", "actor": actor, "ids": [latest_id, eid]})
            if latest_end is None or e > latest_end:
                latest_end, latest_id = e, eid
    for c in (constraints or [])[:MAX_EVENTS]:
        if not isinstance(c, dict) or c.get("first") not in parsed or c.get("then") not in parsed:
            findings.append({"code": "unknown_event", "constraint": {k: c.get(k) for k in ("first", "then")} if isinstance(c, dict) else None})
            continue
        gap = c.get("min_gap_seconds", 0)
        if isinstance(gap, bool) or not isinstance(gap, (int, float)):
            findings.append({"code": "bad_constraint", "first": c["first"], "then": c["then"]})
            continue
        fs, fe, _a = parsed[c["first"]]
        ts, _te, _b = parsed[c["then"]]
        actual = (ts - (fe or fs)).total_seconds()
        if actual < gap:
            findings.append({"code": "order_violation", "first": c["first"], "then": c["then"], "gap_seconds": actual, "needed": gap})
    return {"ok": not findings, "findings": findings, "checked": len(parsed)}


# ---------------------------------------------------------------- quotes

_SWAP = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u00a0": " "}


def _normal(text: str):
    """Lower-cased text with one space for any run of white space and plain quotes and dashes, and where each kept character came from."""
    out, where, space = [], [], True
    for i, ch in enumerate(unicodedata.normalize("NFKC", text)):
        ch = _SWAP.get(ch, ch)
        if ch.isspace():
            if not space:
                out.append(" "); where.append(i); space = True
            continue
        out.append(ch.lower()); where.append(i); space = False
    while out and out[-1] == " ":
        out.pop(); where.pop()
    return "".join(out), where


def find_quote(quote, document, min_ratio: float = 0.9) -> dict:
    """Is this text really in the document? Case, white space, curly quotes and dashes do not matter; wording does.
    Found: {"found": True, "start", "end"} (positions in the document after Unicode normalisation of compatibility characters).
    Not found: {"found": False} and, when one sentence is close, {"near": {"ratio", "text"}} so a person can look."""
    q, doc = _text(quote), _text(document)
    if len(doc) > MAX_TEXT or len(q) > 20000:
        return _fail("too_big")
    nq, _ = _normal(q)
    nq = nq.strip("\"' ")                       # the quotation marks around a quote are not part of it
    if len(nq) < MIN_QUOTE:
        return _fail("quote_too_short")
    nd, where = _normal(doc)
    at = nd.find(nq)
    if at >= 0:
        return {"ok": True, "found": True, "start": where[at], "end": where[at + len(nq) - 1] + 1}
    best, best_text = 0.0, ""
    for sentence in [s for s in nd.replace("\n", ". ").split(". ") if s][:MAX_SENTENCES]:
        if abs(len(sentence) - len(nq)) > max(len(nq), len(sentence)) * 0.5:
            continue          # only a speed-up: such a pair could never reach the ratio (a mutant without it behaves the same)
        sm = difflib.SequenceMatcher(None, nq, sentence, autojunk=False)
        if sm.real_quick_ratio() < min_ratio or sm.quick_ratio() < min_ratio:
            continue
        ratio = sm.ratio()
        if ratio > best:
            best, best_text = ratio, sentence
    out = {"ok": True, "found": False}
    if best >= min_ratio:
        out["near"] = {"ratio": round(best, 3), "text": best_text[:300]}
    return out


# ---------------------------------------------------------------- numbers in text

def _read_decimal(chars):
    """The exact value of a run of decimal digit characters with at most one point, or None if the run has more than MAX_RUN_DIGITS digits.
    int() refuses a string of more than 4300 digits, so a long run is read in chunks of 1000."""
    whole, _, frac = "".join(chars).partition(".")
    digits = whole + frac
    if len(digits) > MAX_RUN_DIGITS:
        return None
    number = 0
    for k in range(0, len(digits), 1000):
        chunk = digits[k:k + 1000]
        number = number * 10 ** len(chunk) + int(chunk)
    return Fraction(number, 10 ** len(frac))


def numbers_in(text) -> list:
    """Every number written in the text as (value, start, end), read by hand (no regular expression).
    Handles 1,234,567 and 12.5 and a leading minus. The digits of a name such as S12 (an evidence id) are not figures; a number inside brackets is.
    Digits of any script are read (Arabic-Indic, full-width ...), so a figure cannot be hidden by writing it in other digits. Superscript,
    subscript and circled digits are read the same way when they stand alone, but not after a letter or a digit (m2 written with a superscript
    two, or 10 to the power 2, is a unit or an exponent, not a figure)."""
    s = _text(text)
    out, i, n = [], 0, len(s)
    while i < n:
        ch = s[i]
        if not ch.isdigit():
            i += 1
            continue
        if i and (s[i - 1].isalpha() or s[i - 1] == "_"):
            while i < n and (s[i].isalnum() or s[i] == "_"):
                i += 1
            continue
        if not ch.isdecimal():
            # a superscript, subscript or circled digit: skipped after a digit, otherwise read through its digit value
            j = i
            while j < n and s[j].isdigit() and not s[j].isdecimal():
                j += 1
            if not (i and s[i - 1].isdigit()):
                value = _read_decimal([str(unicodedata.digit(c)) for c in s[i:j]])
                if value is not None and i and s[i - 1] == "-" and (i < 2 or not s[i - 2].isalnum()):
                    value = -value
                out.append((value, i, j))
            i = j
            continue
        j, digits = i, []
        while j < n:
            c = s[j]
            if c.isdecimal():
                digits.append(c)
                j += 1
            elif c == "," and len(s[j + 1:j + 4]) == 3 and s[j + 1:j + 4].isdecimal() and not s[j + 4:j + 5].isdecimal():
                j += 1
            else:
                break
        if j + 1 < n and s[j] == "." and s[j + 1].isdecimal():
            digits.append(".")
            j += 1
            while j < n and s[j].isdecimal():
                digits.append(s[j])
                j += 1
        value = _read_decimal(digits)
        if value is not None and i and s[i - 1] == "-" and (i < 2 or not s[i - 2].isalnum()):
            value = -value
        out.append((value, i, j))
        i = j
    return out


def check_numbers(answer, evidence_texts, computed=()) -> dict:
    """Every figure in the answer must appear in the evidence or be a computed value. Returns the figures that do not."""
    a = _text(answer)
    if len(a) > MAX_ANSWER:
        return _fail("too_big")
    if not isinstance(evidence_texts, (list, tuple)) or sum(len(_text(t)) for t in evidence_texts) > MAX_TEXT:
        return _fail("too_big")
    known = set()
    for t in evidence_texts:
        known.update(abs(v) for v, _s, _e in numbers_in(t) if v is not None)
    for c in computed or ():
        v = parse_number(c)
        if v is not None:
            known.add(abs(v))
    findings, checked = [], 0
    for value, s, e in numbers_in(a):
        checked += 1
        if value is None:
            findings.append({"code": "unreadable_number", "text": a[s:s + 40], "position": s})      # never skipped: a figure that cannot be read cannot be supported
        elif abs(value) not in known:
            findings.append({"code": "unsupported_number", "text": a[s:e], "position": s})
    return {"ok": not findings, "checked": checked, "findings": findings}
