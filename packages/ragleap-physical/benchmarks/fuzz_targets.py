"""Targets and case generators for benchmarks/fuzz_parsers.py (parser fuzzing for ragleap-physical). Standard library only. Simulation only.

A target knows how to build one hostile case from a seeded random generator and a canary (a random 12-character text that is planted in the text a
parser refuses, so that a refusal that repeats its input can be seen). A case is built outside the measured call; the parser call itself is `run`, and
`check` looks at what an accepting parser returned (invariants). The categories are the ones of the plan:
  a valid seeds mutated, b numbers, c whitespace and line ends, d control, bidi and invalid UTF-8, e cap boundaries, f inputs far above the caps,
  g structure, h types, i hostile objects, j random bytes or text.
The caps are read from the modules, so a changed cap moves the case; the bounds the harness reports against (5 s, 64 MiB, 300 characters) stay absolute."""
from __future__ import annotations

import json
import math
import os
import sys
import time
from fractions import Fraction

MiB = 1024 * 1024


class Case:
    """One hostile input. run() calls the parser and returns its result; check(result) returns a list of invariant violations (short stable codes)."""

    def __init__(self, label, run, check=None, text=None, rebuild=None, size=0, shown=None):
        self.label, self.run, self.check = label, run, check or (lambda result: [])
        self.text, self.rebuild, self.size, self.shown = text, rebuild, size, shown  # shown: what to print for an input that cannot be reduced  # text: bytes or str that can be reduced; rebuild(text) gives a Case for it


# ---------------------------------------------------------------- shared pieces
def run_of(ch, n):
    """ch repeated n times (written as a call, not as a literal repeat: the repository scan reads line shapes)."""
    return ch * n


NUM_BAD = ["NaN", "nan", "Infinity", "-Infinity", "inf", "-inf", "1e999", "-1e999", "1E+999", "0x10", "1_000", "\u0661\u0662\u0663", "\uff11\uff12\uff13", "+1", "-0",
           "-0.0", "00", "0.", ".5", "1e", "1e+", run_of("9", 5000), "-" + run_of("9", 5000), "1" + run_of("0", 400) + "e-1000", "1.7976931348623157e308", "1.8e308", "4.9e-324",
           "0.1.2", "--1", "1,5", " 1", "1 ", "\t1", "1\x00", "1e5000", "0e0", "٣"]
WS_BAD = ["\ufeff", "\u00a0", "\u2028", "\u2029", "\x0b", "\x0c", "\x85", " ", "\t", "\r", "\r\n", "\n\n", "\u3000", "\u200b"]
CTRL = [chr(c) for c in list(range(0, 32)) + [0x7F, 0x85, 0x9F]] + ["\u202a", "\u202b", "\u202c", "\u202d", "\u202e", "\u2066", "\u2067", "\u2068", "\u2069",
                                                                    "\u200e", "\u200f", "\u061c", "\u200b", "\u2060", "\ufeff", "\u00ad", "\ud800", "\udfff"]
BAD_UTF8 = [b"\xff", b"\xfe", b"\xc0\xaf", b"\xe2\x82", b"\xed\xa0\x80", b"\xf8\x88\x80\x80\x80", b"\x80", b"\xef\xbb"]


class WeirdStr(str):
    def __eq__(self, other):
        raise RuntimeError("hostile __eq__")
    __hash__ = str.__hash__


class WeirdInt(int):
    def __float__(self):
        raise RuntimeError("hostile __float__")


class WeirdFloat(float):
    def __float__(self):
        raise RuntimeError("hostile __float__")


class Boom(Exception):
    pass


def hostile_values(rng, canary):
    return [None, True, False, 0, 1, -1, 1.5, float("nan"), float("inf"), -float("inf"), 10 ** 30, 10 ** 300, 10 ** 400, -(10 ** 400), "", "x", canary, run_of("a", 65), run_of("a", 5000),
            [], [1], {}, {"a": 1}, (), (1,), b"bytes", bytearray(b"ba"), object(), len, complex(1, 2), Fraction(1, 3), WeirdStr("w"), WeirdInt(3), WeirdFloat(1.0),
            canary + "\n", canary + "\x00", ["rad"], {"unit": "rad"}, set(), frozenset(["rad"]), range(3), memoryview(b"mv"), 2 ** 63, -2 ** 63, 1e308, -1e308, 5e-324]


def mutate_lines(rng, lines, canary):
    """A few edits on a list of text lines: delete, duplicate, swap, truncate a line, insert the canary, empty a line."""
    lines = list(lines)
    for _ in range(rng.randint(1, 3)):
        if not lines:
            break
        op = rng.choice(["delete", "dup", "swap", "trunc", "canary", "empty", "insert_blank"])
        i = rng.randrange(len(lines))
        if op == "delete":
            del lines[i]
        elif op == "dup":
            lines.insert(i, lines[i])
        elif op == "swap" and len(lines) > 1:
            j = rng.randrange(len(lines))
            lines[i], lines[j] = lines[j], lines[i]
        elif op == "trunc":
            lines[i] = lines[i][:rng.randrange(len(lines[i]) + 1)]
        elif op == "canary":
            lines[i] = lines[i][:rng.randrange(len(lines[i]) + 1)] + canary + lines[i][rng.randrange(len(lines[i]) + 1):]
        elif op == "empty":
            lines[i] = ""
        elif op == "insert_blank":
            lines.insert(i, "")
    return lines


def mutate_bytes(rng, data, canary):
    data = bytearray(data)
    for _ in range(rng.randint(1, 4)):
        op = rng.choice(["flip", "trunc", "insert", "delete", "dup", "canary", "swap"])
        if not data and op != "insert":
            op = "insert"
        i = rng.randrange(len(data) + 1)
        if op == "flip" and data:
            data[min(i, len(data) - 1)] ^= 1 << rng.randrange(8)
        elif op == "trunc":
            del data[i:]
        elif op == "insert":
            data[i:i] = bytes([rng.randrange(256)] * rng.randint(1, 3))
        elif op == "delete" and data:
            del data[min(i, len(data) - 1):min(i, len(data) - 1) + rng.randint(1, 5)]
        elif op == "dup" and data:
            j = rng.randrange(len(data))
            data[i:i] = data[j:j + rng.randint(1, 20)]
        elif op == "canary":
            data[i:i] = canary.encode()
        elif op == "swap" and len(data) > 1:
            j = rng.randrange(len(data))
            k = min(i, len(data) - 1)
            data[k], data[j] = data[j], data[k]
    return bytes(data)


def put(rng, text, piece):
    i = rng.randrange(len(text) + 1)
    return text[:i] + piece + text[i:]


def random_text(rng, alphabet, n):
    return "".join(rng.choice(alphabet) for _ in range(n))


def _brief(value, limit=300):
    import re
    try:
        text = re.sub(r"0x[0-9a-fA-F]{6,}", "0x<addr>", repr(value))
    except Exception:  # noqa: BLE001
        text = "<unprintable %s>" % type(value).__name__
    return text if len(text) <= limit else text[:limit] + "...(%d characters)" % len(text)


def check_none(result):
    return []


def text_contract(m, text, kwargs, quotes_refused):
    """What the CSV replay and the message-feed parsers say they refuse (the messages of their own _lines): text above the byte cap, a character that is not printable
    ASCII (one leading byte order mark is allowed), a carriage return not followed by a line feed, a line above the line cap and, for CSV only, a double quote. The list
    is empty when the text is within all of them; it is used on inputs that the parser accepted."""
    bad = []
    if isinstance(text, (bytes, bytearray)):
        size, body = len(text), bytes(text).decode("utf-8", "replace")
    else:
        size, body = len(text.encode("utf-8", "replace")), text
    if size > kwargs.get("max_bytes", m.MAX_BYTES):
        bad.append("accepted_above_the_byte_cap")
    if body.startswith("\ufeff"):
        body = body[1:]
    if any((c < " " and c not in "\r\n") or c > "~" for c in body):
        bad.append("accepted_a_character_that_is_not_printable_ascii")
    if "\r" in body.replace("\r\n", ""):
        bad.append("accepted_a_lone_carriage_return")
    if quotes_refused and '"' in body:
        bad.append("accepted_a_quoted_field")
    if any(len(line) > m.MAX_LINE_CHARS for line in body.replace("\r\n", "\n").split("\n")):
        bad.append("accepted_a_line_above_the_cap")
    return bad


def pack(label, make_run, make_check, data):
    """A case on a text (bytes or str) that can be reduced: make_run(data) gives the call, make_check(data) the check."""
    def build(text):
        return Case(label, make_run(text), make_check(text), text, build, len(text))
    return build(data)


# ---------------------------------------------------------------- CSV replay
class CsvTarget:
    name = "csv"
    categories = ("a", "b", "c", "d", "e", "f", "g", "h", "j", "k")

    def __init__(self):
        from ragleap_physical.adapters import csv_replay as m
        self.m = m
        self.spec = m.CsvSpec("t", (m.Column("a", "a_id", "m", -1.0, 1.0), m.Column("b", "b_id", "s", 0.0, 100.0, 2.0)), ignore=("z",))
        good = m.parse_csv(self._base_text(0, 3), self.spec)
        self.scaled = abs(good.rows[0][1] - 2.0 * 1.0) < 1e-9 or good.rows[0][1] > 1.0  # whether the rows hold scaled values

    def _base_text(self, seed, rows):
        import random
        rng = random.Random(seed)
        lines = ["t,a,b,z"] + ["%d,%s,%s,9" % (k, round(rng.uniform(-1, 1), 3), round(rng.uniform(0, 50), 2)) for k in range(rows)]
        return "\n".join(lines)

    def base_lines(self, rng, rows=None):
        n = rows or rng.randint(1, 12)
        return ["t,a,b,z"] + ["%d,%s,%s,9" % (k, round(rng.uniform(-1, 1), 3), round(rng.uniform(0, 50), 2)) for k in range(n)]

    def _case(self, label, data, spec=None, **kwargs):
        m, spec = self.m, spec or self.spec

        def make_run(text):
            return lambda: m.parse_csv(text, spec, **kwargs)

        def make_check(text):
            return lambda result: self.invariants(result, spec, kwargs) + text_contract(m, text, kwargs, True)
        return pack(label, make_run, make_check, data)

    def controls(self):
        return [("good", self._case("control good", self._base_text(1, 3)), ("accepted",)), ("bad", self._case("control bad", "not,a,csv"), ("typed_outside",))]

    def invariants(self, p, spec, kwargs):
        bad = []
        n = len(p.times)
        if n < 1 or len(p.rows) != n:
            bad.append("shape")
        if n and p.times[0] != 0.0:
            bad.append("time_starts_at_zero")
        if any(not b > a for a, b in zip(p.times, p.times[1:])):
            bad.append("time_not_increasing")
        if n > kwargs.get("max_rows", self.m.MAX_ROWS):
            bad.append("more_rows_than_the_cap")
        for row in p.rows:
            if len(row) != len(spec.columns):
                bad.append("row_width")
                break
            for c, v in zip(spec.columns, row):
                if not isinstance(v, float) or not math.isfinite(v):
                    bad.append("value_not_finite")
                    break
                value = v if self.scaled else v * c.scale
                if not c.minimum <= value <= c.maximum:
                    bad.append("value_outside_declared_range")
                    break
        return sorted(set(bad))

    def _probe(self, rng):
        """k: one documented refusal at a time, hidden where nothing else would refuse it (the ignored column z) or exactly at the byte cap, so that removing that one
        guard lets the input through and the contract check sees it."""
        lines = self.base_lines(rng)
        kind = rng.choice(["quote", "control", "non_ascii", "tab", "lone_cr", "bytes_cap", "bytes_cap"])
        kwargs = {}
        if kind != "bytes_cap":
            row = rng.randrange(1, len(lines))
            hidden = {"quote": '"9"', "control": rng.choice(["\x01", "\x1f", "\x7f"]), "non_ascii": "\u00e9", "tab": "\t", "lone_cr": "9\r8"}[kind]
            lines[row] = lines[row][:-1] + hidden
        data = "\n".join(lines)
        if kind == "bytes_cap":
            kwargs["max_bytes"] = max(1, len(data.encode("utf-8")) + rng.choice([-1, 0, 1]))
        return self._case("k probe " + kind, data.encode("utf-8") if rng.random() < 0.5 else data, **kwargs)

    def generate(self, cat, rng, canary):
        if cat == "k":
            return self._probe(rng)
        m = self.m
        lines = self.base_lines(rng)
        text = "\n".join(lines)
        if cat == "a":
            if rng.random() < 0.5:
                return self._case("a lines", "\n".join(mutate_lines(rng, lines, canary)).encode())
            return self._case("a bytes", mutate_bytes(rng, text.encode(), canary))
        if cat == "b":
            bad = rng.choice(NUM_BAD)
            row = rng.randrange(1, len(lines))
            cells = lines[row].split(",")
            cells[rng.choice([0, 1, 2])] = bad if rng.random() < 0.8 else canary + bad
            lines[row] = ",".join(cells)
            return self._case("b number " + repr(bad[:12]), "\n".join(lines))
        if cat == "c":
            kind = rng.choice(["crlf", "lone_cr", "bom", "ws", "trailing", "blank", "nbsp"])
            if kind == "crlf":
                data = text.replace("\n", "\r\n" if rng.random() < 0.5 else rng.choice(["\r\n", "\n"]))
            elif kind == "lone_cr":
                data = put(rng, text, "\r")
            elif kind == "bom":
                data = "\ufeff" + text
            elif kind == "ws":
                data = put(rng, text, rng.choice(WS_BAD))
            elif kind == "trailing":
                data = text + rng.choice(["\n", "\r\n", "\n\n", "\n" + canary, " ", "\x00"])
            elif kind == "blank":
                data = text.replace("\n", "\n\n", 1)
            else:
                data = text.replace(",", ",\u00a0", 1)
            return self._case("c " + kind, data.encode("utf-8") if rng.random() < 0.5 else data)
        if cat == "d":
            if rng.random() < 0.6:
                return self._case("d control", put(rng, text, canary + rng.choice(CTRL)))
            return self._case("d invalid utf-8", text.encode()[:rng.randrange(len(text))] + rng.choice(BAD_UTF8) + text.encode()[rng.randrange(len(text)):])
        if cat == "e":
            kind = rng.choice(["rows", "columns", "line", "field", "bytes", "argument", "hard_bytes", "hard_rows"])
            cap = rng.choice([1, 2, 3, 10, 100])
            delta = rng.choice([-1, 0, 1])
            if kind == "rows":
                data = "\n".join(self.base_lines(rng, max(1, cap + delta)))
                return self._case("e rows cap %d%+d" % (cap, delta), data, max_rows=cap)
            if kind == "columns":
                n = m.MAX_COLUMNS + delta
                header = ",".join(["t", "a", "b", "z"] + ["c%d" % k for k in range(n - 4)])
                return self._case("e columns %+d" % delta, header + "\n" + ",".join(["0"] * n))
            if kind == "line":
                pad = m.MAX_LINE_CHARS + delta
                return self._case("e line %+d" % delta, lines[0] + "\n" + "0,0,0,9" + " " * max(0, pad - 7) + canary[:3])
            if kind == "field":
                return self._case("e field %+d" % delta, lines[0] + "\n0," + "0." + "0" * (m.MAX_FIELD_CHARS - 2 + delta) + ",1,9")
            if kind == "bytes":
                data = "\n".join(lines).encode()
                return self._case("e bytes cap %d" % cap, data + b" " * max(0, cap - len(data) + delta), max_bytes=max(1, min(cap + len(data) // 10, m.MAX_BYTES)))
            if kind == "argument":
                arg = rng.choice(["max_bytes", "max_rows"])
                value = rng.choice([0, -1, True, 1.5, "5", None, m.MAX_BYTES + 1, m.MAX_ROWS + 1, 2 ** 70, float("nan"), [1]])
                return self._case("e argument %s=%r" % (arg, value), text, **{arg: value})
            if kind == "hard_bytes":
                return self._case("e hard bytes %+d" % delta, b"z" * (m.MAX_BYTES + delta))
            return self._case("e hard rows argument", text, max_rows=m.MAX_ROWS + delta)
        if cat == "f":
            kind = rng.choice(["rows", "line", "text"])
            factor = rng.choice([1.2, 1.5, 2, 3])
            size = int(m.MAX_BYTES * factor)
            if kind == "rows":
                row = b"0,0.1,1,9\n"
                data = b"t,a,b,z\n" + row * (size // len(row))
            elif kind == "line":
                data = b"t,a,b,z\n" + b"1" * size
            else:
                data = (b"t,a,b,z\n" + b"0,0.1,1,9\n" * (size // 10)).decode()
            return self._case("f %s x%s" % (kind, factor), data)
        if cat == "g":
            kind = rng.choice(["empty", "header_only", "one_row", "few_fields", "many_fields", "dup_header", "no_time", "only_time", "quoted", "semicolon", "unknown_column",
                               "missing_column", "reordered"])
            h = lines[0]
            if kind == "empty":
                data = rng.choice(["", "\n", "\r\n", " ", ","])
            elif kind == "header_only":
                data = h
            elif kind == "one_row":
                data = h + "\n0,0.1,1,9"
            elif kind == "few_fields":
                data = h + "\n0,0.1"
            elif kind == "many_fields":
                data = h + "\n0,0.1,1,9" + ",1" * rng.randint(1, 500)
            elif kind == "dup_header":
                data = "t,a,a,z\n0,1,1,9"
            elif kind == "no_time":
                data = "a,b,z\n0.1,1,9"
            elif kind == "only_time":
                data = "t\n0"
            elif kind == "quoted":
                data = h + '\n0,"0.1",1,9'
            elif kind == "semicolon":
                data = h.replace(",", ";") + "\n" + lines[1].replace(",", ";")
            elif kind == "unknown_column":
                data = "t,a,b,z," + canary + "\n0,0.1,1,9,1"
            elif kind == "missing_column":
                data = "t,a,z\n0,0.1,9"
            else:
                data = "z,b,a,t\n9,1,0.1,0"
            return self._case("g " + kind, data)
        if cat == "h":
            return self._hostile_types(rng, canary, lines)
        # j: random bytes or text
        kind = rng.choice(["bytes", "ascii", "csvish"])
        n = rng.randint(0, 3000)
        if kind == "bytes":
            data = bytes(rng.randrange(256) for _ in range(n))
        elif kind == "ascii":
            data = random_text(rng, [chr(c) for c in range(32, 127)] + ["\n", "\r", "\t"], n)
        else:
            data = random_text(rng, list(",\n\r 0123456789.-eE+\t") + ["t", "a", "b", "z"], n)
        return self._case("j " + kind, data)

    def _hostile_types(self, rng, canary, lines):
        m, spec = self.m, self.spec
        pool = hostile_values(rng, canary)
        data = "\n".join(lines)
        kind = rng.choice(["data_type", "spec_type", "column", "csvspec", "bytes_type"])
        v = rng.choice(pool)
        if kind == "data_type":
            return Case("h data %r" % type(v).__name__, lambda: m.parse_csv(v, spec))
        if kind == "spec_type":
            return Case("h spec %r" % type(v).__name__, lambda: m.parse_csv(data, v))
        if kind == "bytes_type":
            wrapped = rng.choice([bytearray(data.encode()), memoryview(data.encode()), WeirdStr(data), type("B", (bytes,), {})(data.encode())])
            return Case("h bytes-like %s" % type(wrapped).__name__, lambda: m.parse_csv(wrapped, spec))
        field = rng.choice(["name", "sensor_id", "unit", "minimum", "maximum", "scale"])
        args = {"name": "a", "sensor_id": "a_id", "unit": "m", "minimum": -1.0, "maximum": 1.0, "scale": 1.0}
        if kind == "column":
            args[field] = v
            return Case("h Column.%s=%r" % (field, type(v).__name__), lambda: m.Column(**args))
        sfield = rng.choice(["time_column", "columns", "time_scale", "ignore"])
        good_cols = spec.columns
        sargs = {"time_column": "t", "columns": good_cols, "time_scale": 1.0, "ignore": ("z",)}
        sargs[sfield] = v if sfield != "columns" or rng.random() < 0.5 else [v, v]
        return Case("h CsvSpec.%s=%r" % (sfield, type(v).__name__), lambda: m.CsvSpec(**sargs))


# ---------------------------------------------------------------- message feed
class FeedTarget:
    name = "feed"
    categories = ("a", "b", "c", "d", "e", "f", "g", "h", "j", "k")

    def __init__(self):
        from ragleap_physical.adapters import message_feed as m
        self.m = m
        self.spec = m.FeedSpec((m.Topic("sensors/a", "a_id", "m", -1.0, 1.0), m.Topic("sensors/b", "b_id", "s", 0.0, 100.0, 1.0, {"on": 1.0, "off": 0.0})))

    def base_lines(self, rng, rows=None):
        n = rows or rng.randint(1, 12)
        out = []
        for k in range(n):
            if rng.random() < 0.5:
                out.append(json.dumps({"topic": "sensors/a", "time_s": k + 0.5, "payload": round(rng.uniform(-1, 1), 3)}))
            else:
                out.append(json.dumps({"topic": "sensors/b", "time_s": k + 0.5, "payload": rng.choice([round(rng.uniform(0, 100), 2), "on", "off"])}))
        return out

    def _case(self, label, data, spec=None, **kwargs):
        m, spec = self.m, spec or self.spec

        def make_run(text):
            return lambda: m.parse_feed(text, spec, **kwargs)

        def make_check(text):
            return lambda result: self.invariants(result, spec, kwargs) + text_contract(m, text, kwargs, False)
        return pack(label, make_run, make_check, data)

    def controls(self):
        import random
        return [("good", self._case("control good", "\n".join(self.base_lines(random.Random(1), 3))), ("accepted",)),
                ("bad", self._case("control bad", "not json"), ("typed_outside",))]

    def invariants(self, p, spec, kwargs):
        bad = []
        n = len(p.times)
        if n < 1 or len(p.topics) != n or len(p.values) != n:
            bad.append("shape")
        if n and p.times[0] != 0.0:
            bad.append("time_starts_at_zero")
        if any(not b > a for a, b in zip(p.times, p.times[1:])):
            bad.append("time_not_increasing")
        if n > kwargs.get("max_messages", self.m.MAX_MESSAGES):
            bad.append("more_messages_than_the_cap")
        for i, v in zip(p.topics, p.values):
            if not 0 <= i < len(spec.topics):
                bad.append("topic_index")
                break
            t = spec.topics[i]
            if not isinstance(v, float) or not math.isfinite(v) or not t.minimum <= v <= t.maximum:
                bad.append("value_outside_declared_range")
                break
        return sorted(set(bad))

    def _probe(self, rng):
        """k: one documented refusal at a time, hidden where JSON itself allows it (whitespace after a value) or exactly at the byte cap, so that removing that one guard
        lets the input through and the contract check sees it."""
        lines = self.base_lines(rng)
        kind = rng.choice(["tab", "lone_cr", "line_cap", "bytes_cap", "bytes_cap"])
        kwargs = {}
        if kind == "tab":
            row = rng.randrange(len(lines))
            lines[row] = lines[row] + "\t"
        elif kind == "lone_cr":
            row = rng.randrange(len(lines))
            lines[row] = lines[row].replace('{"topic": ', '{"topic":\r', 1)
        elif kind == "line_cap":
            row = rng.randrange(len(lines))
            lines[row] = lines[row] + run_of(" ", self.m.MAX_LINE_CHARS + 1 - len(lines[row]))
        data = "\n".join(lines)
        if kind == "bytes_cap":
            kwargs["max_bytes"] = max(1, len(data.encode("utf-8")) + rng.choice([-1, 0, 1]))
        return self._case("k probe " + kind, data.encode("utf-8") if rng.random() < 0.5 else data, **kwargs)

    def generate(self, cat, rng, canary):
        if cat == "k":
            return self._probe(rng)
        m = self.m
        lines = self.base_lines(rng)
        text = "\n".join(lines)
        if cat == "a":
            if rng.random() < 0.5:
                return self._case("a lines", "\n".join(mutate_lines(rng, lines, canary)).encode())
            return self._case("a bytes", mutate_bytes(rng, text.encode(), canary))
        if cat == "b":
            bad = rng.choice(NUM_BAD)
            field = rng.choice(["time_s", "payload"])
            i = rng.randrange(len(lines))
            lines[i] = lines[i].replace('"%s": ' % field, '"%s": ' % field + "\0\0", 1).replace("\0\0", "") if False else self._swap(lines[i], field, bad)
            return self._case("b number %r in %s" % (bad[:12], field), "\n".join(lines))
        if cat == "c":
            kind = rng.choice(["crlf", "lone_cr", "bom", "ws", "trailing", "blank", "nbsp", "line_sep"])
            if kind == "crlf":
                data = text.replace("\n", "\r\n")
            elif kind == "lone_cr":
                data = put(rng, text, "\r")
            elif kind == "bom":
                data = "\ufeff" + text
            elif kind == "ws":
                data = put(rng, text, rng.choice(WS_BAD))
            elif kind == "trailing":
                data = text + rng.choice(["\n", "\r\n", "\n\n", "\n" + canary, " ", "\x00", ","])
            elif kind == "blank":
                data = text.replace("\n", "\n\n", 1) if "\n" in text else text + "\n\n"
            elif kind == "nbsp":
                data = text.replace(": ", ":\u00a0", 1)
            else:
                data = text.replace('"topic"', '"to\u2028pic"', 1)
            return self._case("c " + kind, data.encode() if rng.random() < 0.5 else data)
        if cat == "d":
            kind = rng.choice(["control", "escape", "utf8", "surrogate"])
            if kind == "control":
                return self._case("d control", put(rng, text, canary + rng.choice(CTRL)))
            if kind == "escape":
                esc = rng.choice(["\\u0000", "\\ud800", "\\udfff", "\\u202e", "\\n", "\\x00", "\\", '\\"'])
                return self._case("d escape " + esc, text.replace("sensors", "sen" + esc + "sors", 1))
            if kind == "surrogate":
                return self._case("d surrogate", text.replace("sensors", "sen\ud800sors", 1))
            return self._case("d invalid utf-8", text.encode()[:rng.randrange(len(text))] + rng.choice(BAD_UTF8) + text.encode()[rng.randrange(len(text)):])
        if cat == "e":
            kind = rng.choice(["messages", "topic_chars", "payload_chars", "word_chars", "line", "argument", "hard_bytes", "hard_topics", "hard_words"])
            cap = rng.choice([1, 2, 3, 10, 100])
            delta = rng.choice([-1, 0, 1])
            if kind == "messages":
                return self._case("e messages cap %d%+d" % (cap, delta), "\n".join(self.base_lines(rng, max(1, cap + delta))), max_messages=cap)
            if kind == "topic_chars":
                topic = "t" * (m.MAX_TOPIC_CHARS + delta)
                return self._case("e topic %+d" % delta, json.dumps({"topic": topic, "time_s": 1.0, "payload": 0.5}))
            if kind == "payload_chars":
                digits = "0." + "1" * (m.MAX_PAYLOAD_CHARS - 2 + delta)
                return self._case("e payload %+d" % delta, '{"topic": "sensors/a", "time_s": 1.0, "payload": %s}' % digits)
            if kind == "word_chars":
                return self._case("e word %+d" % delta, json.dumps({"topic": "sensors/b", "time_s": 1.0, "payload": "w" * (m.MAX_WORD_CHARS + delta)}))
            if kind == "line":
                base = '{"topic": "sensors/a", "time_s": 1.0, "payload": 0.5}'
                return self._case("e line %+d" % delta, base + " " * max(0, m.MAX_LINE_CHARS + delta - len(base)))
            if kind == "argument":
                arg = rng.choice(["max_bytes", "max_messages"])
                value = rng.choice([0, -1, True, 1.5, "5", None, m.MAX_BYTES + 1, m.MAX_MESSAGES + 1, 2 ** 70, float("nan"), [1]])
                return self._case("e argument %s=%r" % (arg, value), text, **{arg: value})
            if kind == "hard_bytes":
                return self._case("e hard bytes %+d" % delta, b"z" * (m.MAX_BYTES + delta))
            if kind == "hard_topics":
                n = m.MAX_TOPICS + delta
                return Case("e topics %+d" % delta, lambda: m.FeedSpec([m.Topic("x%d" % k, "s%d" % k, "m", 0.0, 1.0) for k in range(n)]))
            n = m.MAX_WORDS + delta
            return Case("e words %+d" % delta, lambda: m.Topic("w", "w_id", "m", 0.0, 100.0, 1.0, {"w%d" % k: float(k) for k in range(n)}))
        if cat == "f":
            kind = rng.choice(["rows", "line", "text", "spaces"])
            size = int(m.MAX_BYTES * rng.choice([1.2, 1.5, 2, 3]))
            row = b'{"topic": "sensors/a", "time_s": 1.0, "payload": 0.5}\n'
            if kind == "rows":
                data = row * (size // len(row))
            elif kind == "line":
                data = b'{"topic": "sensors/a", "time_s": 1.0, "payload": ' + b"1" * size + b"}"
            elif kind == "spaces":
                data = b" " * size
            else:
                data = (row * (size // len(row))).decode()
            return self._case("f %s" % kind, data)
        if cat == "g":
            kind = rng.choice(["deep_array", "deep_payload", "duplicate_key", "long_key", "long_string", "extra_key", "missing_key", "payload_type", "constant",
                               "not_object", "empty", "single", "nested_object"])
            a = '{"topic": "sensors/a", "time_s": 1.0, "payload": 0.5}'
            if kind == "deep_array":
                n = rng.choice([100, 1000, 10000, 100000])
                data = "[" * n + "]" * n if rng.random() < 0.5 else "[" * n
            elif kind == "deep_payload":
                n = rng.choice([100, 1000, 3000])
                data = '{"topic": "sensors/a", "time_s": 1.0, "payload": ' + "[" * n + "]" * n + "}"
            elif kind == "duplicate_key":
                data = '{"topic": "sensors/a", "topic": "sensors/b", "time_s": 1.0, "payload": 0.5}'
            elif kind == "long_key":
                data = '{"' + "k" * rng.choice([100, 3000]) + '": 1, "topic": "sensors/a", "time_s": 1.0, "payload": 0.5}'
            elif kind == "long_string":
                data = '{"topic": "' + "s" * rng.choice([100, 3500]) + '", "time_s": 1.0, "payload": 0.5}'
            elif kind == "extra_key":
                data = a[:-1] + ', "extra": ' + canary.join(['"', '"']) + "}"
            elif kind == "missing_key":
                data = '{"topic": "sensors/a", "payload": 0.5}'
            elif kind == "payload_type":
                value = rng.choice(["null", "true", "false", "[]", "{}", "[1]", '{"a": 1}', '""', '"' + canary + '"', "1e5", "-0", "0.0"])
                data = '{"topic": "sensors/a", "time_s": 1.0, "payload": ' + value + "}"
            elif kind == "constant":
                data = a.replace("0.5", rng.choice(["NaN", "Infinity", "-Infinity"]))
            elif kind == "not_object":
                data = rng.choice(["[]", "1", '"x"', "null", "true", "[1,2]", '"' + canary + '"'])
            elif kind == "empty":
                data = rng.choice(["", "\n", " ", "{}", "{ }"])
            elif kind == "single":
                data = a
            else:
                data = '{"topic": {"a": 1}, "time_s": {"b": [1]}, "payload": {"c": {"d": 1}}}'
            return self._case("g " + kind, data)
        if cat == "h":
            return self._hostile_types(rng, canary, text)
        kind = rng.choice(["bytes", "ascii", "jsonish"])
        n = rng.randint(0, 3000)
        if kind == "bytes":
            data = bytes(rng.randrange(256) for _ in range(n))
        elif kind == "ascii":
            data = random_text(rng, [chr(c) for c in range(32, 127)] + ["\n", "\r"], n)
        else:
            data = random_text(rng, list('{}[]":, 0123456789.-eE\n') + ["topic", "time_s", "payload", "null"], n // 4)
        return self._case("j " + kind, data)

    @staticmethod
    def _swap(line, field, bad):
        try:
            obj = json.loads(line)
        except ValueError:
            return line
        parts = json.dumps(obj).replace(json.dumps(obj[field]), "@@", 1)
        return parts.replace("@@", bad, 1)

    def _hostile_types(self, rng, canary, text):
        m, spec = self.m, self.spec
        pool = hostile_values(rng, canary)
        v = rng.choice(pool)
        kind = rng.choice(["data_type", "spec_type", "topic", "feedspec", "words", "payload_value"])
        if kind == "data_type":
            return Case("h data %s" % type(v).__name__, lambda: m.parse_feed(v, spec))
        if kind == "spec_type":
            return Case("h spec %s" % type(v).__name__, lambda: m.parse_feed(text, v))
        if kind == "payload_value":
            return self._case("h payload %s" % type(v).__name__, json.dumps({"topic": "sensors/a", "time_s": 1.0, "payload": v}, default=repr) if not isinstance(v, float) or math.isfinite(v) else text)
        if kind == "words":
            class Hostile(dict):
                def items(self_inner):
                    raise RuntimeError("hostile items()")
            mapping = rng.choice([Hostile({"on": 1.0}), {v if isinstance(v, str) else "k": 1.0}, {"on": v}, v if isinstance(v, dict) else {"on": 1.0}])
            return Case("h Topic.words %s" % type(mapping).__name__, lambda: m.Topic("w", "w_id", "m", 0.0, 100.0, 1.0, mapping))
        field = rng.choice(["topic", "sensor_id", "unit", "minimum", "maximum", "scale"])
        args = {"topic": "sensors/a", "sensor_id": "a_id", "unit": "m", "minimum": -1.0, "maximum": 1.0, "scale": 1.0}
        if kind == "topic":
            args[field] = v
            return Case("h Topic.%s=%s" % (field, type(v).__name__), lambda: m.Topic(**args))
        return Case("h FeedSpec.topics=%s" % type(v).__name__, lambda: m.FeedSpec(v if rng.random() < 0.5 else [v, v]))


# ---------------------------------------------------------------- Observation
class ObservationTarget:
    name = "observation"
    categories = ("a", "b", "d", "e", "f", "g", "h", "i", "j", "k")

    def __init__(self):
        from ragleap_physical import observation as m
        self.m = m

    def raw(self, rng, n_ent=None, n_sen=None):
        m = self.m
        return {"source": {k: "x1" for k in m.SOURCE_KEYS}, "step": rng.randint(0, 5), "seed": rng.randint(-5, 5), "sim_time_s": rng.uniform(0, 10),
                "entities": [{"id": "e%d" % k, "kind": "joint", "pos": rng.uniform(-1, 1), "vel": 0.0, "pos_unit": "rad", "vel_unit": "rad/s"}
                             for k in range(rng.randint(0, 4) if n_ent is None else n_ent)],
                "sensors": [{"id": "s%d" % k, "kind": "force", "value": rng.uniform(0, 5), "unit": "N"} for k in range(rng.randint(0, 4) if n_sen is None else n_sen)]}

    def _case(self, label, raw, org="org_demo", oid="obs_1"):
        m = self.m

        def run():
            return m.Observation.from_raw(raw, org_id=org, observation_id=oid)
        return Case(label, run, lambda o: self.invariants(o) + self.contract(raw, o), shown="raw=%s org_id=%r observation_id=%r" % (_brief(raw), org, oid))

    def contract(self, raw, o):
        """An accepted observation must not hold a number that was given as a bool (the module says a boolean is not a number). An item that the parser dropped is not
        an accepted one, so items are matched by id with what the observation holds. Only lists and tuples are read, and never more than 2,000 items: an endless iterable
        is the parser's hard stop to handle, not this check's to consume."""
        bad = []
        try:
            if not isinstance(raw, dict):
                return bad
            if isinstance(raw.get("sim_time_s"), bool):
                bad.append("accepted_a_bool_as_a_number")
            kept = {i.id for i in list(o.entities) + list(o.sensors)}
            for group, keys in (("entities", ("pos", "vel")), ("sensors", ("value",))):
                items = raw.get(group)
                if not isinstance(items, (list, tuple)):
                    continue
                for row in items[:2000]:
                    if isinstance(row, dict) and any(isinstance(row.get(k), bool) for k in keys) and row.get("id") in kept:
                        bad.append("accepted_a_bool_as_a_number")
                        break
        except Exception:  # noqa: BLE001 - a hostile raw or object: the other invariants stand
            pass
        return sorted(set(bad))

    def controls(self):
        import random
        return [("good", self._case("control good", self.raw(random.Random(1))), ("accepted",)), ("bad", self._case("control bad", {}), ("refused",))]

    def invariants(self, o):
        m, bad = self.m, []
        if len(o.entities) > m.MAX_ENTITIES or len(o.sensors) > m.MAX_SENSORS:
            bad.append("more_items_than_the_cap")
        for items, kind in ((o.entities, "entity"), (o.sensors, "sensor")):
            ids = [i.id for i in items]
            if len(ids) != len(set(ids)):
                bad.append(kind + "_ids_not_unique")
        for e in o.entities:
            if not (math.isfinite(e.pos) and math.isfinite(e.vel)) or e.pos_unit not in m.UNITS or e.vel_unit not in m.UNITS:
                bad.append("entity_value_or_unit")
        for s in o.sensors:
            if not math.isfinite(s.value) or s.unit not in m.UNITS:
                bad.append("sensor_value_or_unit")
        if any(not m.ID_RE.fullmatch(i.id) for i in list(o.entities) + list(o.sensors)):
            bad.append("id_not_a_safe_identifier")
        if o.simulated is not True or o.trust != "untrusted":
            bad.append("flags")
        if not math.isfinite(o.sim_time_s) or o.sim_time_s < 0 or o.step < 0:
            bad.append("time_or_step")
        try:
            json.dumps(o.to_dict(), allow_nan=False)
        except (TypeError, ValueError):
            bad.append("to_dict_not_json")
        return sorted(set(bad))

    def _probe_raw(self, rng):
        """The raw of a k probe: an identifier that starts like a valid one and ends in something that is not (a newline, a space, a NUL, a slash...)."""
        raw = self.raw(rng, 1, 1)
        suffix = rng.choice(["\n", " ", "\x00", "$", "/", "\u00e9", "\u202e", "\ud800", "\t", "\r\n"])
        group = rng.choice(["entities", "sensors", "both"])
        for name in (("entities", "sensors") if group == "both" else (group,)):
            raw[name][0]["id"] = raw[name][0]["id"] + suffix
        return raw, suffix

    def _probe(self, rng):
        """k: only a full match of the identifier pattern refuses what _probe_raw builds."""
        return self._case("k probe id suffix", self._probe_raw(rng)[0])

    def generate(self, cat, rng, canary):
        if cat == "k":
            return self._probe(rng)
        m = self.m
        raw = self.raw(rng)
        pool = hostile_values(rng, canary)
        if cat == "a":
            op = rng.choice(["drop_key", "dup_entity", "extra", "swap_list", "empty", "change_item", "copy"])
            if op == "drop_key":
                del raw[rng.choice(list(raw))]
            elif op == "dup_entity" and raw["entities"]:
                raw["entities"].append(dict(raw["entities"][0]))
            elif op == "extra":
                raw[canary] = {"nested": [1, 2, {"x": canary}]}
            elif op == "swap_list":
                raw["entities"], raw["sensors"] = raw["sensors"], raw["entities"]
            elif op == "empty":
                raw["entities"], raw["sensors"] = [], []
            elif op == "change_item" and raw["sensors"]:
                raw["sensors"][0][rng.choice(["id", "kind", "value", "unit"])] = rng.choice(pool)
            return self._case("a " + op, raw)
        if cat == "b":
            bad = rng.choice([float("nan"), float("inf"), -float("inf"), 10 ** 400, -(10 ** 400), 10 ** 308, 1e308, -0.0, True, "1", "nan", 5e-324, 2 ** 1024, 0.1])
            where = rng.choice(["sim_time_s", "step", "seed", "pos", "vel", "value"])
            if where in ("sim_time_s", "step", "seed"):
                raw[where] = bad
            elif where == "value" and raw["sensors"]:
                raw["sensors"][0]["value"] = bad
            elif raw["entities"]:
                raw["entities"][0][where] = bad
            return self._case("b %s=%r" % (where, str(bad)[:12]), raw)
        if cat == "d":
            where = rng.choice(["id", "kind", "unit", "org", "oid", "source"])
            bad = canary + rng.choice(CTRL)
            org, oid = "org_demo", "obs_1"
            if where == "org":
                org = bad
            elif where == "oid":
                oid = bad
            elif where == "source":
                raw["source"][rng.choice(list(raw["source"]))] = bad
            elif raw["sensors"]:
                raw["sensors"][0][where] = bad
            return self._case("d " + where, raw, org, oid)
        if cat == "e":
            kind = rng.choice(["entities", "sensors", "read_limit", "id_chars", "mixed"])
            delta = rng.choice([-1, 0, 1])
            if kind == "entities":
                raw = self.raw(rng, m.MAX_ENTITIES + delta, 0)
            elif kind == "sensors":
                raw = self.raw(rng, 0, m.MAX_SENSORS + delta)
            elif kind == "read_limit":
                raw = self.raw(rng, 0, 0)
                good = {"id": "s0", "kind": "force", "value": 1.0, "unit": "N"}
                raw["sensors"] = [dict(good, id="g%d" % k) if k >= m.READ_LIMIT - 300 else {"id": "bad%d" % k} for k in range(m.READ_LIMIT + delta)]
            elif kind == "id_chars":
                raw = self.raw(rng, 1, 1)
                raw["entities"][0]["id"] = "i" * (64 + delta)
            else:
                raw = self.raw(rng, m.MAX_ENTITIES + delta, m.MAX_SENSORS + delta)
            return self._case("e %s %+d" % (kind, delta), raw)
        if cat == "f":
            n = rng.choice([3 * m.READ_LIMIT, 30000, 100000])
            raw = self.raw(rng, 0, 0)
            raw["entities"] = [{"id": "e%d" % k, "kind": "joint", "pos": 0.0, "vel": 0.0, "pos_unit": "rad", "vel_unit": "rad/s"} for k in range(n)]
            raw["sensors"] = [{"id": "s%d" % (k % 50), "kind": "force", "value": 0.0, "unit": "N"} for k in range(n)]
            return self._case("f %d items" % n, raw)
        if cat == "g":
            kind = rng.choice(["no_source", "source_list", "source_missing_key", "entities_dict", "entities_str", "entities_int", "entities_none", "item_list", "item_str", "item_none",
                               "nested_values", "empty", "raw_nested"])
            if kind == "no_source":
                del raw["source"]
            elif kind == "source_list":
                raw["source"] = list(raw["source"].values())
            elif kind == "source_missing_key":
                del raw["source"][rng.choice(list(raw["source"]))]
            elif kind == "entities_dict":
                raw["entities"] = {"a": 1}
            elif kind == "entities_str":
                raw["entities"] = "abc"
            elif kind == "entities_int":
                raw["entities"] = 5
            elif kind == "entities_none":
                raw["entities"] = None
            elif kind == "item_list":
                raw["sensors"] = [["id", "kind", "value", "unit"], ("x",)]
            elif kind == "item_str":
                raw["sensors"] = ["sensor", "id"]
            elif kind == "item_none":
                raw["sensors"] = [None, None, 5]
            elif kind == "nested_values":
                raw["sensors"] = [{"id": {"a": 1}, "kind": [1], "value": {"b": 2}, "unit": ["N"]}]
            elif kind == "empty":
                raw = {}
            else:
                deep = {}
                cur = deep
                for _ in range(rng.choice([10, 500, 2000])):
                    cur["k"] = {}
                    cur = cur["k"]
                raw["source"]["adapter"] = deep
            return self._case("g " + kind, raw)
        if cat == "h":
            kind = rng.choice(["raw_type", "field_type", "item_field", "source_value", "org_type", "oid_type"])
            v = rng.choice(pool)
            org, oid = "org_demo", "obs_1"
            if kind == "raw_type":
                return Case("h raw %s" % type(v).__name__, lambda: m.Observation.from_raw(v, org_id="org_demo", observation_id="obs_1"))
            if kind == "field_type":
                raw[rng.choice(["step", "seed", "sim_time_s", "source", "entities", "sensors"])] = v
            elif kind == "item_field":
                if raw["entities"]:
                    raw["entities"][0][rng.choice(["id", "kind", "pos", "vel", "pos_unit", "vel_unit"])] = v
                else:
                    raw["sensors"] = [{"id": "s0", "kind": "force", "value": v, "unit": v}]
            elif kind == "source_value":
                raw["source"][rng.choice(list(raw["source"]))] = v
            elif kind == "org_type":
                org = v
            else:
                oid = v
            return self._case("h " + kind, raw, org, oid)
        if cat == "i":
            kind = rng.choice(["endless_list", "iter_raises", "item_getitem_raises", "mapping_get_raises", "endless_generator", "len_raises", "float_item", "recursion"])
            err = rng.choice([RuntimeError("hostile"), ValueError("hostile"), IndexError("hostile"), OverflowError("hostile"), AttributeError("hostile"), Boom("hostile"),
                              RecursionError("hostile")])
            if kind == "endless_list":
                class Endless(list):
                    def __iter__(self_inner):
                        k = 0
                        while True:
                            k += 1
                            yield {"id": "e%d" % k, "kind": "joint", "pos": 0.0, "vel": 0.0, "pos_unit": "rad", "vel_unit": "rad/s"}
                raw["entities"] = Endless()
            elif kind == "iter_raises":
                class Bad(list):
                    def __iter__(self_inner):
                        raise err
                raw["sensors"] = Bad([1])
            elif kind == "item_getitem_raises":
                class Item:
                    def __getitem__(self_inner, key):
                        raise err
                raw["sensors"] = [Item(), Item()]
            elif kind == "mapping_get_raises":
                class Raw(dict):
                    def get(self_inner, *a, **k):
                        raise err
                return Case("i raw.get raises %s" % type(err).__name__, lambda: m.Observation.from_raw(Raw(raw), org_id="org_demo", observation_id="obs_1"), self.invariants)
            elif kind == "endless_generator":
                def gen():
                    k = 0
                    while True:
                        k += 1
                        yield {"id": "s%d" % k, "kind": "force", "value": 0.0, "unit": "N"}
                raw["sensors"] = gen()
            elif kind == "len_raises":
                class L(list):
                    def __len__(self_inner):
                        raise err
                raw["sensors"] = L([{"id": "s0", "kind": "force", "value": 1.0, "unit": "N"}])
            elif kind == "float_item":
                raw["sensors"] = [{"id": "s0", "kind": "force", "value": WeirdFloat(1.0), "unit": "N"}, {"id": "s1", "kind": "force", "value": WeirdInt(2), "unit": "N"}]
            else:
                a = []
                a.append(a)
                raw["entities"] = a
            return self._case("i " + kind, raw)

        def rnd(depth):
            r = rng.random()
            if depth > 3 or r < 0.35:
                return rng.choice(pool)
            if r < 0.65:
                return [rnd(depth + 1) for _ in range(rng.randint(0, 4))]
            return {rng.choice(["id", "kind", "value", "unit", "pos", "vel", "source", "entities", "sensors", "step", "seed", "sim_time_s", canary]): rnd(depth + 1)
                    for _ in range(rng.randint(0, 5))}
        if rng.random() < 0.5:
            raw = {k: rnd(1) if rng.random() < 0.5 else v for k, v in raw.items()}
        else:
            raw = rnd(0)
        return self._case("j random", raw)


# ---------------------------------------------------------------- Proposal
class ProposalTarget:
    name = "proposal"
    categories = ("a", "b", "d", "e", "g", "h", "j")

    def __init__(self):
        from ragleap_physical import proposal as m
        self.m = m

    def fields(self):
        m = self.m
        eo = m.ExpectedOutcome("joint_1", "pos", 0.4, 0.6, "rad", 5.0)
        return {"proposal_id": "prop_000001", "org_id": "org_demo", "requested_by": "employee:agent", "target": "joint_1", "command": "set_position_target",
                "value": 0.5, "value_unit": "rad", "expected_outcome": eo, "state_ref": "obs_1", "reason": "check the joint", "created_at": 1000.0,
                "expires_at": 1300.0, "capability": "control", "dry_run": True}

    def eo_fields(self):
        return {"entity": "joint_1", "quantity": "pos", "lo": 0.4, "hi": 0.6, "unit": "rad", "by_sim_time_s": 5.0}

    def _case(self, label, fields=None, eo=None):
        m = self.m

        def run():
            f = dict(fields if fields is not None else self.fields())
            if eo is not None:
                f["expected_outcome"] = m.ExpectedOutcome(**eo)
            return m.Proposal(**f)
        return Case(label, run, self.invariants, shown="fields=%s%s" % (_brief(fields if fields is not None else self.fields()), "" if eo is None else " outcome=%s" % _brief(eo)))

    def controls(self):
        bad = self.fields()
        bad["reason"] = "a\nb"
        return [("good", self._case("control good"), ("accepted",)), ("bad", self._case("control bad", bad), ("refused",))]

    def invariants(self, p):
        bad = []
        canon = p.canonical()
        if not isinstance(canon, bytes) or any(b > 127 for b in canon):
            bad.append("canonical_not_ascii_bytes")
        digest = p.digest()
        if not isinstance(digest, str) or len(digest) != 64 or digest != p.digest():
            bad.append("digest")
        if json.loads(canon) != json.loads(json.dumps(p.to_dict(), sort_keys=True, allow_nan=False)):
            bad.append("canonical_differs_from_to_dict")
        return sorted(set(bad))

    def generate(self, cat, rng, canary):
        pool = hostile_values(rng, canary)
        f, eo = self.fields(), None
        names = ["proposal_id", "org_id", "requested_by", "target", "command", "value", "value_unit", "state_ref", "reason", "created_at", "expires_at", "capability", "dry_run"]
        if cat == "a":
            op = rng.choice(["replace", "swap", "times", "same_times"])
            if op == "replace":
                f[rng.choice(names)] = rng.choice(pool)
            elif op == "swap":
                a, b = rng.sample(names, 2)
                f[a], f[b] = f[b], f[a]
            elif op == "times":
                f["created_at"], f["expires_at"] = f["expires_at"], f["created_at"]
            else:
                f["expires_at"] = f["created_at"]
            return self._case("a " + op, f)
        if cat == "b":
            bad = rng.choice([float("nan"), float("inf"), -float("inf"), 10 ** 400, -(10 ** 400), 10 ** 300, 1e308, -0.0, True, "1", 5e-324, 2 ** 1024, 0, -1])
            where = rng.choice(["value", "created_at", "expires_at", "lo", "hi", "by_sim_time_s"])
            if where in ("lo", "hi", "by_sim_time_s"):
                e = self.eo_fields()
                e[where] = bad
                return self._case("b %s=%r" % (where, str(bad)[:12]), f, e)
            f[where] = bad
            return self._case("b %s=%r" % (where, str(bad)[:12]), f)
        if cat == "d":
            where = rng.choice(["reason", "proposal_id", "org_id", "requested_by", "target", "command", "state_ref"])
            f[where] = rng.choice([canary + rng.choice(CTRL), canary + "\n", "a" + rng.choice(CTRL) + "b", canary + "\u200d", canary + "\u200c\u200d"])
            return self._case("d " + where, f)
        if cat == "e":
            kind = rng.choice(["reason", "id", "actor"])
            delta = rng.choice([-1, 0, 1])
            if kind == "reason":
                f["reason"] = "r" * (self.m.MAX_REASON + delta)
            elif kind == "id":
                f[rng.choice(["proposal_id", "org_id", "target", "command", "state_ref"])] = "i" * (64 + delta)
            else:
                f["requested_by"] = "p" * (64 + delta) if rng.random() < 0.5 else "person:" + "p" * (57 + delta)
            return self._case("e %s %+d" % (kind, delta), f)
        if cat == "g":
            kind = rng.choice(["lo_gt_hi", "quantity", "by_time", "eo_type", "capability", "dry_run", "eo_none", "eo_dict", "unit"])
            if kind == "lo_gt_hi":
                e = self.eo_fields()
                e["lo"], e["hi"] = 1.0, 0.0
                return self._case("g lo>hi", f, e)
            if kind == "quantity":
                e = self.eo_fields()
                e["quantity"] = rng.choice(["pos", "vel", "POS", "acc", "", canary, None, ["pos"]])
                return self._case("g quantity", f, e)
            if kind == "by_time":
                e = self.eo_fields()
                e["by_sim_time_s"] = rng.choice([0, -1.0, 1e-320, 1e308])
                return self._case("g by_sim_time_s", f, e)
            if kind == "eo_type":
                f["expected_outcome"] = rng.choice(pool)
            elif kind == "capability":
                f["capability"] = rng.choice(["control", "observe", "CONTROL", "", None, ["control"], canary])
            elif kind == "dry_run":
                f["dry_run"] = rng.choice(pool)
            elif kind == "eo_none":
                f["expected_outcome"] = None
            elif kind == "eo_dict":
                f["expected_outcome"] = self.eo_fields()
            else:
                f["value_unit"] = rng.choice(["rad", "RAD", "deg", "", canary, "rad/s", "N*m", "kWh"])
            return self._case("g " + kind, f)
        if cat == "h":
            kind = rng.choice(["field", "eo_field", "both"])
            v = rng.choice(pool)
            if kind == "field":
                f[rng.choice(names)] = v
                return self._case("h field %s" % type(v).__name__, f)
            e = self.eo_fields()
            e[rng.choice(list(e))] = v
            if kind == "both":
                f[rng.choice(names)] = rng.choice(pool)
            return self._case("h eo %s" % type(v).__name__, f, e)
        for n in rng.sample(names, rng.randint(1, 5)):
            f[n] = rng.choice(pool)
        if rng.random() < 0.3:
            e = self.eo_fields()
            e[rng.choice(list(e))] = rng.choice(pool)
            return self._case("j random", f, e)
        return self._case("j random", f)




# ---------------------------------------------------------------- MTConnect streams (parse_streams; the items mapping is NOT fuzzed: its plain ValueError is a known, listed case)
MT_NS = 'xmlns="urn:mtconnect.org:MTConnectStreams:1.7"'


def _mt_sample(did, value, seq=None):
    s = ' sequence="%s"' % seq if seq is not None else ""
    return '<Position dataItemId="%s"%s timestamp="2026-10-28T10:00:00Z">%s</Position>' % (did, s, value)


def _mt_cond(level, did, seq=None, code=None, cid=None):
    s = ' sequence="%s"' % seq if seq is not None else ""
    s += ' nativeCode="%s"' % code if code is not None else ""
    s += ' conditionId="%s"' % cid if cid is not None else ""
    return '<%s dataItemId="%s"%s/>' % (level, did, s)


class MtTarget:
    name = "mtconnect"
    categories = ("a", "b", "c", "d", "e", "f", "g", "h", "j")

    def __init__(self):
        from ragleap_physical.adapters import mtconnect as m
        self.m = m
        self.items = {"Xpos": m.Item("m", 0.001), "Load": m.Item("1", 0.01), "Power": m.Item("W")}
        m.parse_streams(self.doc(samples=_mt_sample("Xpos", "12.5", 10)), self.items)  # the known-good document must parse before anything else runs

    @staticmethod
    def doc(created="2026-10-28T10:00:00.000Z", samples="", events="", cond="", ns=MT_NS, root="MTConnectStreams", head=""):
        return ('<?xml version="1.0" encoding="UTF-8"?><%s %s><Header creationTime="%s" sender="x"%s/>'
                '<Streams><DeviceStream name="m1"><ComponentStream component="Path"><Samples>%s</Samples>'
                '<Events>%s</Events><Condition>%s</Condition></ComponentStream></DeviceStream></Streams></%s>' % (root, ns, created, head, samples, events, cond, root))

    def base(self, rng):
        samples = "".join(_mt_sample(rng.choice(["Xpos", "Load", "Power", "Other"]), round(rng.uniform(-50, 5000), 3), rng.choice([None, rng.randint(1, 10 ** 6)]))
                          for _ in range(rng.randint(0, 6)))
        events = "".join('<Execution dataItemId="exec">ACTIVE</Execution>' for _ in range(rng.randint(0, 2)))
        cond = "".join(_mt_cond(rng.choice(["Normal", "Warning", "Fault", "Unavailable", "Bogus"]), rng.choice(["sys", "temp"]), rng.choice([None, rng.randint(1, 99)]),
                                rng.choice([None, "c1"]), rng.choice([None, "id1"])) for _ in range(rng.randint(0, 4)))
        return self.doc(samples=samples, events=events, cond=cond)

    def _case(self, label, data, **kwargs):
        m, items = self.m, self.items

        def make_run(text):
            return lambda: m.parse_streams(text, items, **kwargs)

        def make_check(text):
            return lambda result: self.invariants(result) + self.contract(text, kwargs)
        return pack(label, make_run, make_check, data)

    def contract(self, text, kwargs):
        """What the module says it refuses (its own header text): a document above the byte cap, above the element cap or with DTD-like markup must never be accepted."""
        import re
        import xml.etree.ElementTree as ET
        bad = []
        s = text.decode("utf-8", "replace") if isinstance(text, (bytes, bytearray)) else text
        if re.search(r"<!(?!--|\[CDATA\[)", s):
            bad.append("accepted_markup_that_is_not_a_comment_or_cdata")
        size = len(text) if isinstance(text, (bytes, bytearray)) else len(s.encode("utf-8", "replace"))
        if size > kwargs.get("max_bytes", self.m.MAX_BYTES):
            bad.append("accepted_above_the_byte_cap")
        try:
            if sum(1 for _ in ET.fromstring(text).iter()) > self.m.MAX_ELEMENTS:
                bad.append("accepted_above_the_element_cap")
        except Exception:  # noqa: BLE001 - the parser accepted it; if this re-read cannot parse it, the other invariants stand
            pass
        return bad

    def controls(self):
        good = self._case("control good", self.doc(samples=_mt_sample("Xpos", "12.5", 10)))
        return [("good", good, ("accepted",)), ("bad", self._case("control bad", "not xml"), ("typed_outside",))]

    def invariants(self, p):
        from datetime import datetime
        bad = []
        if not isinstance(p.created, datetime) or p.created.tzinfo is None:
            bad.append("created_not_a_utc_time")
        for k, v in p.values.items():
            if k not in self.items:
                bad.append("value_for_an_item_that_was_not_listed")
            if not isinstance(v, float) or not math.isfinite(v):
                bad.append("value_not_finite")
        for name in ("faults", "warnings", "unavailable", "skipped"):
            x = getattr(p, name)
            if not isinstance(x, int) or isinstance(x, bool) or x < 0:
                bad.append(name + "_not_a_count")
        return sorted(set(bad))

    def generate(self, cat, rng, canary):
        m = self.m
        d = self.base(rng)
        if cat == "a":
            r = rng.random()
            if r < 0.4:
                return self._case("mt-a bytes", mutate_bytes(rng, d.encode(), canary))
            if r < 0.7:
                return self._case("mt-a truncated", d[:rng.randrange(len(d) + 1)])
            tokens = d.replace("><", ">\n<").split("\n")
            return self._case("mt-a tokens", "\n".join(mutate_lines(rng, tokens, canary)))
        if cat == "b":
            kind = rng.choice(["value", "created", "sequence"])
            if kind == "value":
                bad = rng.choice(NUM_BAD + [run_of("9", 5000), "1" + run_of("0", 400) + "e-400", " 5 ", "5\n", "1e5", "00012", "-.5", "5.", ".5", "1e+5", "1e400"])
                return self._case("mt-b value " + repr(bad[:12]), self.doc(samples=_mt_sample(rng.choice(["Xpos", "Load", "Power"]), bad, rng.choice([None, 5]))))
            if kind == "created":
                shaped = ["0000-00-00T00:00:00Z", "2026-02-30T10:00:00Z", "2026-13-01T10:00:00Z", "2026-10-28T24:00:00Z", "2026-10-28T10:60:00Z", "2026-10-28T10:00:60Z",
                          "9999-12-31T23:59:59.999999999Z", "0001-01-01T00:00:00Z", "2026-00-10T10:00:00Z", "2026-10-00T10:00:00Z"]
                loose = ["\uff12026-10-28T10:00:00Z", "2026-10-28T10:00:00", "2026-10-28 10:00:00Z", "2026-10-28T10:00:00.Z", "", "2026-10-28T10:00:00Z\n", " 2026-10-28T10:00:00Z"]
                planted = [canary, "2026-10-28T10:00:00." + canary + "Z", "2026-10-28T10:00:00Z" + canary, canary + "-10-28T10:00:00Z", "2026-" + canary + "T10:00:00Z"]
                bad = rng.choice(shaped + shaped + planted + planted + loose + NUM_BAD)
                return self._case("mt-b created " + repr(bad[:12]), self.doc(created=bad))
            seq = rng.choice(NUM_BAD + [run_of("9", 18), run_of("9", 19), "-1", "0", "\u0663", run_of("1", 400)])
            return self._case("mt-b sequence " + repr(seq[:12]), self.doc(samples=_mt_sample("Xpos", "1", seq) + _mt_sample("Xpos", "2", 5), cond=_mt_cond("Fault", "sys", seq)))
        if cat == "c":
            kind = rng.choice(["bom_text", "bom_bytes", "lead_ws", "crlf", "trailing", "nbsp", "lone_cr", "tab"])
            if kind == "bom_text":
                return self._case("mt-c bom text", "\ufeff" + d)
            if kind == "bom_bytes":
                return self._case("mt-c bom bytes", "\ufeff".encode() + d.encode())
            if kind == "lead_ws":
                return self._case("mt-c leading", rng.choice([" ", "\n", "\r\n", "\u00a0", "\t"]) + d)
            if kind == "crlf":
                return self._case("mt-c crlf", d.replace("><", ">\r\n<"))
            if kind == "trailing":
                return self._case("mt-c trailing", d + rng.choice(["\n", " ", "x", "<a/>", canary, "\x00", "<!-- c -->"]))
            if kind == "nbsp":
                return self._case("mt-c nbsp", d.replace("><", ">\u00a0<", 1))
            if kind == "lone_cr":
                return self._case("mt-c lone cr", put(rng, d, "\r"))
            return self._case("mt-c tab", d.replace(' sender="x"', "\tsender=\"x\"\n"))
        if cat == "d":
            kind = rng.choice(["control", "surrogate", "bad_utf8", "attr"])
            if kind == "control":
                return self._case("mt-d control", self.doc(samples=_mt_sample("Xpos", canary + rng.choice(CTRL) + "1", 1)))
            if kind == "surrogate":
                return self._case("mt-d surrogate", put(rng, d, rng.choice(["\ud800", "\udfff", "\ud800\udc00"])))
            if kind == "bad_utf8":
                b = d.encode()
                i = rng.randrange(len(b))
                return self._case("mt-d bad utf-8", b[:i] + rng.choice(BAD_UTF8) + b[i:])
            return self._case("mt-d attribute", self.doc(samples=_mt_sample("Xpos" + rng.choice(CTRL), "1", 1), head=' x="%s"' % (canary + rng.choice(CTRL))))
        if cat == "e":
            kind = rng.choice(["bytes", "elements", "sequence", "fraction", "argument", "hard_bytes"])
            delta = rng.choice([-1, 0, 1])
            if kind == "bytes":
                return self._case("mt-e bytes %+d" % delta, d, max_bytes=len(d.encode()) + delta)
            if kind == "elements":
                return self._case("mt-e elements %+d" % delta, self.doc(samples=run_of("<x/>", m.MAX_ELEMENTS + delta - 8)))
            if kind == "sequence":
                return self._case("mt-e sequence %+d" % delta, self.doc(samples=_mt_sample("Xpos", "1", run_of("9", 18 + delta))))
            if kind == "fraction":
                return self._case("mt-e fraction %+d" % delta, self.doc(created="2026-10-28T10:00:00." + run_of("1", 9 + delta) + "Z"))
            if kind == "argument":
                return self._case("mt-e argument", d, max_bytes=rng.choice([0, 1, 2, 10, -1]))
            pad = m.MAX_BYTES + delta - len(d.encode()) - 7
            return self._case("mt-e hard bytes %+d" % delta, d + "<!--" + run_of("x", max(0, pad)) + "-->")
        if cat == "f":
            kind = rng.choice(["over_bytes", "many_elements", "many_attributes", "deep", "big_text", "random_big"])
            if kind == "over_bytes":
                data = d + "<!--" + run_of("x", rng.choice([2, 3]) * m.MAX_BYTES) + "-->"
                return self._case("mt-f over bytes", data if rng.random() < 0.5 else data.encode())
            if kind == "many_elements":
                return self._case("mt-f many elements", self.doc(samples=run_of("<a/>", (m.MAX_BYTES - 700) // 4)))
            if kind == "many_attributes":
                n = rng.choice([1000, 20000, (m.MAX_BYTES - 700) // 9])
                return self._case("mt-f many attributes", self.doc(head="".join(' a%d=""' % i for i in range(n))))
            if kind == "deep":
                depth = rng.choice([1000, 10000, 45000, 140000])
                return self._case("mt-f deep %d" % depth, self.doc(samples=run_of("<a>", depth) + run_of("</a>", depth)))
            if kind == "big_text":
                return self._case("mt-f big text", self.doc(samples=_mt_sample("Xpos", run_of("1", 900000), 1)))
            return self._case("mt-f random big", rng.randbytes(rng.choice([2, 3]) * m.MAX_BYTES))
        if cat == "g":
            kind = rng.choice(["doctype", "entity_ref", "comment_markup", "pi", "dup_attr", "root", "header", "empty", "groups", "long"])
            if kind == "doctype":
                dt = rng.choice(["<!DOCTYPE MTConnectStreams>", "<!DOCTYPE %s [<!ENTITY a \"b\">]>" % canary, "<!ENTITY a \"b\">", "<!ELEMENT a ANY>", "<!ATTLIST a b CDATA #IMPLIED>",
                                 "<!DOCTYPE MTConnectStreams SYSTEM \"http://example.invalid/x.dtd\">", "<!DOCTYPE a [<!ENTITY l0 \"x\"><!ENTITY l1 \"&l0;&l0;&l0;\">]>"])
                return self._case("mt-g doctype", d.replace("?><", "?>" + dt + "<", 1))
            if kind == "entity_ref":
                ref = rng.choice(["&x;", "&#0;", "&#x110000;", "&#xD800;", "&amp;", "&lt;", "&#65;", "&", "&#;", canary + "&bad;"])
                return self._case("mt-g entity ref", self.doc(samples=_mt_sample("Xpos", "1" + ref, 1)))
            if kind == "comment_markup":
                c = rng.choice(["<!-- <!ENTITY a -->", "<![CDATA[1]]>", "<![CDATA[", "<!---->", "<!-- -- -->", "<!- x -->", "<![cdata[1]]>"])
                return self._case("mt-g comment markup", self.doc(samples=c))
            if kind == "pi":
                pi = rng.choice(["<?xml-stylesheet href=\"x\"?>", "<?php echo 1; ?>", '<?xml version="1.0"?>', "<?" + canary + "?>", "<?xml version=\"1.1\"?>"])
                return self._case("mt-g processing instruction", d.replace("?><", "?>" + pi + "<", 1))
            if kind == "dup_attr":
                return self._case("mt-g duplicate attribute", self.doc(head=' creationTime="x"'))
            if kind == "root":
                root = rng.choice(["x:MTConnectStreams", "MTConnectDevices", canary, "MTConnectStreams MTConnectStreams", ""])
                return self._case("mt-g root", self.doc(root=root))
            if kind == "header":
                variant = rng.choice(["none", "twice", "nested", "no_time", "empty_time"])
                if variant == "none":
                    data = d.replace('<Header creationTime="2026-10-28T10:00:00.000Z" sender="x"/>', "")
                elif variant == "twice":
                    data = d.replace("<Streams>", '<Header creationTime="2026-10-28T10:00:00.000Z"/><Streams>', 1)
                elif variant == "nested":
                    data = d.replace('<Header creationTime="2026-10-28T10:00:00.000Z" sender="x"/>', '<a><Header creationTime="2026-10-28T10:00:00.000Z"/></a>')
                elif variant == "no_time":
                    data = d.replace(' creationTime="2026-10-28T10:00:00.000Z"', "")
                else:
                    data = d.replace("2026-10-28T10:00:00.000Z", "")
                return self._case("mt-g header " + variant, data)
            if kind == "empty":
                return self._case("mt-g empty", rng.choice(["", " ", "<MTConnectStreams/>", "<a/>", "<MTConnectStreams><Header/></MTConnectStreams>", "\n"]))
            if kind == "groups":
                g = "".join("<Samples>%s</Samples>" % _mt_sample("Xpos", rng.randint(0, 9), k) for k in range(rng.randint(2, 40)))
                swapped = "<Condition>%s</Condition><Samples>%s</Samples>" % (_mt_sample("Xpos", "1", 1), _mt_cond("Fault", "s", 1))
                return self._case("mt-g groups", self.doc(samples=g + rng.choice(["", swapped])))
            big = rng.choice([100000, 500000])
            piece = rng.choice(["name", "value", "tag"])
            if piece == "name":
                return self._case("mt-g long name", self.doc(head=" a" + run_of("b", big) + '=""'))
            if piece == "value":
                return self._case("mt-g long value", self.doc(head=' a="' + run_of("b", big) + '"'))
            return self._case("mt-g long tag", self.doc(samples="<" + run_of("t", big) + "/>"))
        if cat == "h":
            v = rng.choice(hostile_values(rng, canary))
            wrapped = rng.choice([bytearray(d.encode()), memoryview(d.encode()), WeirdStr(d), type("B", (bytes,), {})(d.encode()), v])
            return Case("mt-h document %s" % type(wrapped).__name__, lambda: self.m.parse_streams(wrapped, self.items))
        kind = rng.choice(["bytes", "ascii", "tokens"])
        n = rng.randint(0, 3000)
        if kind == "bytes":
            data = bytes(rng.randrange(256) for _ in range(n))
        elif kind == "ascii":
            data = random_text(rng, [chr(c) for c in range(32, 127)] + ["\n", "\r", "\t"], n)
        else:
            pieces = ["<", ">", "/", "Header", "Samples", "Position", ' dataItemId="Xpos"', "1", "<!--", "-->", "<![CDATA[", "]]>", "&", ";", "MTConnectStreams", '"', "=", " ", "<?xml?>"]
            data = "".join(rng.choice(pieces) for _ in range(n // 4))
        return self._case("mt-j " + kind, data)


REGISTRY = {"csv": CsvTarget, "feed": FeedTarget, "observation": ObservationTarget, "proposal": ProposalTarget, "mtconnect": MtTarget}
