"""Persona lenses (#2190): junk in every argument position and every record field gives {"ok": False, "error": code}, never an exception.
Every lens here is INVENTED (the fictional naturalist Ada Thornwood)."""
import ast
import inspect
import random

from core.court import lenses as L
from tests.test_court_lenses import QUESTION, naturalist, registry


class Odd:
    """A value whose comparisons and hash raise: no check may lean on them."""

    def __eq__(self, other):
        raise RuntimeError("eq")

    def __lt__(self, other):
        raise RuntimeError("lt")

    __hash__ = None


class Loud(str):
    """Text by isinstance but not by exact type."""


JUNK = [None, "", " ", "x", "thornwood", "\ud800", "a\x00b", "line\nbreak", "x" * 100_000, 0, 1, -1, True, 2.5, float("nan"), float("inf"),
        10 ** 5000, -(10 ** 5000), b"x", bytearray(b"x"), [], [1], {}, {1: 2}, {"a": 1, 2: "b", None: [], (1,): {}}, [{}], [[[[[[]]]]]],
        {"x": {"y": {"z": [1, {"w": float("nan")}]}}}, (1,), set(), frozenset({"x"}), Odd(), [Odd()], {"citation": Odd(), "date": Odd()},
        object(), Loud("1871-12-31"), "1871-12-31", "9999-12-31", "0001-01-01", ["counts first"], [{"citation": "c", "date": "1860-01-01"}],
        {"text": "t", "date": "1999-01-01"}, [{"text": "t", "date": "1999-01-01"}], {"ok": True, "lens": None}, {"ok": True, "lens": Odd()}]


def ok_or_refusal(out):
    assert type(out) is dict and out["ok"] in (True, False), out
    if out["ok"] is False:
        assert type(out["error"]) is str


def junk_lens(rnd):
    rec = naturalist(text="t")
    for _ in range(rnd.randint(1, 3)):
        field = rnd.choice(list(L.FIELDS) + ["voice", 1, None, (1,)])
        rec[field] = rnd.choice(JUNK)
    if rnd.random() < 0.3:
        rec["sources"] = [{rnd.choice(["citation", "date", 1, None]): rnd.choice(JUNK), "date": rnd.choice(JUNK)}]
    return rec


def test_every_public_function_is_covered_here():
    public = sorted(n for n, f in inspect.getmembers(L, inspect.isfunction) if not n.startswith("_") and f.__module__ == L.__name__)
    assert public == sorted(BASE)


BASE = {"validate_lens": [naturalist()], "validate_registry": [registry(naturalist())], "check_quotation": ["plain words"], "label_output": [naturalist(), "plain words"],
        "build_instructions": [naturalist(), QUESTION, "1860-01-01", [{"text": "t", "date": "1860-01-01"}]]}


def test_every_argument_position_takes_every_junk_value():
    for name, args in BASE.items():
        for pos in range(len(args)):
            for value in JUNK:
                ok_or_refusal(getattr(L, name)(*[value if i == pos else a for i, a in enumerate(args)]))


def test_every_record_field_takes_every_junk_value():
    for field in L.FIELDS:
        for value in JUNK:
            rec = dict(naturalist(), **{field: value})
            for out in (L.validate_lens(rec), L.validate_registry(registry(rec)), L.build_instructions(rec, QUESTION)):
                ok_or_refusal(out)
    for field in L.SOURCE_FIELDS:
        for value in JUNK:
            rec = naturalist(sources=[dict(naturalist()["sources"][0], **{field: value})])
            ok_or_refusal(L.validate_lens(rec))
    for field in L.FACT_FIELDS:
        for value in JUNK:
            ok_or_refusal(L.build_instructions(naturalist(), QUESTION, facts=[dict({"text": "t", "date": "1860-01-01"}, **{field: value})]))


def test_junk_values_are_refused_where_a_value_is_required():
    for value in JUNK:
        for out in (L.validate_lens(value), L.validate_registry(value)):
            assert out["ok"] is False and type(out["error"]) is str
    assert L.validate_lens(naturalist(cutoff=Loud("1871-12-31")))["error"] == "bad_cutoff"
    assert L.check_quotation(Loud('"x," said Ada'))["error"] == "bad_draft"
    assert L.build_instructions(naturalist(), Loud(QUESTION))["error"] == "bad_question"
    assert L.label_output(naturalist(), Loud("plain words"))["error"] == "bad_draft"


def test_nothing_raises_on_random_junk():
    rnd = random.Random(2190)
    for _ in range(1500):
        lens = rnd.choice([rnd.choice(JUNK), naturalist(), junk_lens(rnd), {"ok": True, "lens": junk_lens(rnd)}])
        reg = rnd.choice([rnd.choice(JUNK), registry(*[junk_lens(rnd) for _ in range(rnd.randint(1, 3))]),
                          {"version": rnd.choice(JUNK), "lenses": rnd.choice(JUNK)}])
        facts = rnd.choice([None, rnd.choice(JUNK), [{"text": rnd.choice(JUNK), "date": rnd.choice(JUNK)} for _ in range(rnd.randint(0, 3))]])
        for out in (L.validate_lens(lens), L.validate_registry(reg), L.check_quotation(rnd.choice(JUNK)), L.label_output(lens, rnd.choice(JUNK)),
                    L.build_instructions(lens, rnd.choice(JUNK + [QUESTION]), rnd.choice(JUNK + [None]), facts)):
            ok_or_refusal(out)


def test_the_code_reads_no_model_no_network_no_database_and_no_clock():
    tree = ast.parse(inspect.getsource(L))
    imported = sorted({a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
                      | {f"{n.module}.{a.name}" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names})
    assert imported == ["datetime.date", "re"]
    called = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not called & {"now", "utcnow", "today", "time", "open", "urandom", "random"}


def test_the_answer_is_the_same_every_time():
    first = (L.build_instructions(naturalist(), QUESTION), L.build_instructions(naturalist(), QUESTION, "1900-01-01"),
             L.check_quotation('"x," said Ada. "y," she wrote.'), L.validate_registry(registry(naturalist(id="b"), naturalist(id="a"))))
    for _ in range(5):
        assert (L.build_instructions(naturalist(), QUESTION), L.build_instructions(naturalist(), QUESTION, "1900-01-01"),
                L.check_quotation('"x," said Ada. "y," she wrote.'), L.validate_registry(registry(naturalist(id="b"), naturalist(id="a")))) == first
    assert L.validate_registry(registry(naturalist(id="a"), naturalist(id="b"))) == first[3]
