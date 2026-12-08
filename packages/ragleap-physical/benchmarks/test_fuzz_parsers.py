"""Tests of the parser fuzzing harness itself (benchmarks/fuzz_parsers.py and fuzz_targets.py). Standard library only. Simulation only.

These tests check the harness, not the parsers: the planted behaviours are classified as planted, the classification and the report are stable, and the
controls refuse to read a result when they fail. They do not assert that the parsers have no finding: that is what the default and deep tiers are for.
All bounds here are absolute numbers, none is taken from the module under test. The whole file is meant to stay under 10 s on a hosted Linux runner."""
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import fuzz_parsers as fp  # noqa: E402
import fuzz_targets as ft  # noqa: E402

ONE = "csv"  # the target used by the tests that need any one real target
CANARY = "0123456789ab"


class Swap:
    """Replace a module attribute for the length of a with-block (the file does not use fixtures, so it runs on any runner)."""

    def __init__(self, module, name, value):
        self.module, self.name, self.value = module, name, value

    def __enter__(self):
        self.old = getattr(self.module, self.name)
        setattr(self.module, self.name, self.value)

    def __exit__(self, *exc):
        setattr(self.module, self.name, self.old)


def _raise(exc):
    try:
        raise exc
    except BaseException as caught:  # noqa: BLE001
        return caught


# ---- the planted behaviours: the harness must not be blind
def test_planted_behaviours_are_classified_as_planted_with_a_one_second_bound():
    out = fp.run_controls(1.0, names=())
    assert set(out) == {"planted_" + c for c in ("ok", "refused", "typed_outside", "untyped", "leak", "long", "invariant", "after_accept", "memory", "hang", "crash")}
    failed = {k: v for k, v in out.items() if not v}
    detail = []
    if failed:  # show what the harness really saw, so that a failure can be read without a second run
        records, _ = fp.drive("_planted", 0, "quick", bound=1.0)
        detail = [(r["cat"], r["outcome"], r["findings"], r["elapsed"]) for r in records if "planted_" + r["cat"] in failed]
    assert not failed, (failed, detail)


# ---- classification
def test_a_physical_error_is_refused_and_an_other_error_is_untyped():
    from ragleap_physical.errors import ValidationError
    primary, findings, chain = fp.classify_exception(_raise(ValidationError("nope")), CANARY)
    assert (primary, findings, chain) == ("refused", [], False)
    primary, findings, chain = fp.classify_exception(_raise(KeyError("k")), CANARY)
    assert primary == "untyped" and [f[0] for f in findings] == ["untyped"]


def test_a_documented_error_class_that_is_not_a_physical_error_is_typed_outside_and_not_a_finding():
    from ragleap_physical.adapters.csv_replay import CsvError
    primary, findings, _ = fp.classify_exception(_raise(CsvError("nope")), CANARY)
    assert primary == "typed_outside" and findings == []


def test_memory_error_is_a_memory_finding_and_not_an_untyped_one():
    primary, findings, _ = fp.classify_exception(_raise(MemoryError()), CANARY)
    assert primary == "memory" and [f[0] for f in findings] == ["memory"]


def test_a_canary_in_the_message_or_in_the_arguments_is_a_leak():
    from ragleap_physical.errors import ValidationError
    _, findings, _ = fp.classify_exception(_raise(ValidationError("bad " + CANARY)), CANARY)
    assert [f[0] for f in findings] == ["leak"]
    _, findings, _ = fp.classify_exception(_raise(ValidationError("fixed", CANARY)), CANARY)
    assert [f[0] for f in findings] == ["leak"]


def test_a_canary_only_in_the_exception_chain_is_counted_and_is_not_a_finding():
    from ragleap_physical.errors import ValidationError

    def chained():
        try:
            raise KeyError(CANARY)
        except KeyError:
            raise ValidationError("fixed text")

    def suppressed():
        try:
            raise KeyError(CANARY)
        except KeyError:
            raise ValidationError("fixed text") from None
    primary, findings, chain = fp.classify_exception(_raise_from(chained), CANARY)
    assert (primary, findings, chain) == ("refused", [], True)
    primary, findings, chain = fp.classify_exception(_raise_from(suppressed), CANARY)
    assert (primary, findings, chain) == ("refused", [], False)


def _raise_from(fn):
    try:
        fn()
    except BaseException as caught:  # noqa: BLE001
        return caught


def test_a_message_of_300_characters_is_fine_and_one_of_301_is_a_finding():
    from ragleap_physical.errors import ValidationError
    _, findings, _ = fp.classify_exception(_raise(ValidationError(ft.run_of("m", 300))), CANARY)
    assert findings == []
    _, findings, _ = fp.classify_exception(_raise(ValidationError(ft.run_of("m", 301))), CANARY)
    assert [f[0] for f in findings] == ["long_message"]


# ---- fingerprints, reduction
def test_one_defect_gets_one_fingerprint_whatever_the_numbers_names_and_escapes():
    a = fp._norm("'utf-8' codec can't encode character '\\ud800' in position 5: surrogates not allowed")
    b = fp._norm("'utf-8' codec can't encode character '\\udfff' in position 4077: surrogates not allowed")
    assert a == b
    assert fp._norm("could not convert string to float: 'abc'") == fp._norm("could not convert string to float: 'x1'")
    assert fp._norm("can't find 'abc' in 'xyz'") == fp._norm("can't find 'defg' in 'w'")  # an apostrophe inside a word must not break the pairing of quotes
    assert fp._norm("value 12 is bad") != fp._norm("value is bad too")


def test_ddmin_shrinks_to_the_needed_piece_and_stops_in_time():
    small = fp.ddmin("aaaaXbbbbbbbbbbbbbbbbbbbbbbbb", lambda t: "X" in t, seconds=2.0)
    assert small == "X"
    small = fp.ddmin(b"zzzzQzzzz", lambda t: b"Q" in t, seconds=2.0)
    assert small == b"Q"
    assert fp.ddmin("abc", lambda t: False, seconds=2.0) == "abc"


def test_a_memory_address_never_reaches_a_printed_input_a_fingerprint_or_the_report_hash():
    assert "0x7f" not in fp.show(object()) and "0x<addr>" in fp.show(object())
    assert fp._norm("<object object at 0x7f5d6a328f40> is bad") == fp._norm("<object object at 0x7fac6dff4f40> is bad")
    assert fp.scrub_addresses("0xff") == "0xff"  # short hex numbers are not addresses

    def report(address):
        rec = {"idx": 0, "cat": "a", "i": 0, "outcome": "untyped", "findings": [["untyped", "untyped:planted@x.py:f", "KeyError: <object object at %s>" % address, "KeyError"]],
               "chain": False, "peak": 0, "elapsed": 0.0, "size": 0, "label": "a planted", "class": "KeyError", "extra": ""}
        with Swap(fp, "drive", lambda *a, **k: ([rec], {"rlimit": "not set", "workers": 1})):
            return fp.run("quick", (1,), (ONE,), 5.0, 0, controls=False, confirm=False, reduce=False)["report_sha256"]
    assert report("0x7f0000001000") == report("0x7f0000002000")


# ---- determinism
def test_the_same_seed_gives_the_same_case_and_another_seed_another_one():
    target = fp.load_target(ONE)
    first = [fp.build_case(target, 1, "a", i)[0] for i in range(8)]
    again = [fp.build_case(target, 1, "a", i)[0] for i in range(8)]
    other = [fp.build_case(target, 2, "a", i)[0] for i in range(8)]
    assert [(c.label, c.text) for c in first] == [(c.label, c.text) for c in again]
    assert [(c.label, c.text) for c in first] != [(c.label, c.text) for c in other]


def test_the_same_seed_gives_the_same_report_hash_without_the_controls():
    one = fp.run("quick", (1,), (ONE,), 5.0, 0, controls=False)
    two = fp.run("quick", (1,), (ONE,), 5.0, 0, controls=False)
    assert one["report_sha256"] == two["report_sha256"] and one["controls_ok"] is True


# ---- exit codes and what the CLI accepts
def test_a_failed_control_gives_exit_code_2_and_no_result_is_read():
    failed = {"planted_hang": False}
    with Swap(fp, "run_controls", lambda *a, **k: failed):
        rep = fp.run("quick", (1,), (ONE,), 5.0, 0)
        assert rep["controls_ok"] is False and rep["targets"] == {} and rep["findings"] == []
        assert fp.main(["--tier", "quick", "--seeds", "1", "--targets", ONE, "--rlimit-mb", "0"]) == 2


def test_the_planted_target_cannot_be_chosen_from_the_command_line():
    assert "_planted" not in fp.ALL_TARGETS and "_planted" not in ft.REGISTRY
    with pytest.raises(SystemExit):
        fp.main(["--targets", "_planted"])


def test_all_five_targets_are_known_to_the_engine_and_to_the_generators():
    assert set(fp.ALL_TARGETS) == {"csv", "feed", "observation", "proposal", "mtconnect"}
    assert set(ft.REGISTRY) == set(fp.ALL_TARGETS)


def test_a_known_finding_is_listed_but_does_not_count_as_new():
    fingerprint = "untyped:planted fingerprint@somewhere.py:fn"
    rec = {"idx": 0, "cat": "a", "i": 0, "outcome": "untyped", "findings": [["untyped", fingerprint, "KeyError: k", "KeyError"]], "chain": False, "peak": 0,
           "elapsed": 0.0, "size": 0, "label": "a planted", "class": "KeyError", "extra": ""}
    with Swap(fp, "drive", lambda *a, **k: ([rec], {"rlimit": "not set", "workers": 1})):
        rep = fp.run("quick", (1,), (ONE,), 5.0, 0, controls=False, confirm=False, reduce=False)
        fid = fp.finding_id(ONE, fingerprint)
        assert rep["new_findings"] == [fid] and rep["findings"][0]["known"] is False
        with Swap(fp, "KNOWN_FINDINGS", {fid: "planted note"}):
            rep = fp.run("quick", (1,), (ONE,), 5.0, 0, controls=False, confirm=False, reduce=False)
            assert rep["new_findings"] == [] and rep["findings"][0]["known"] is True


# ---- the two classes of finding: plain-data (counted) and hostile-object (informational)
def _record(i, fingerprint, hostile, kind="untyped"):
    return {"idx": i, "cat": "a", "i": i, "outcome": kind, "findings": [[kind, fingerprint, "KeyError: k", "KeyError"]], "chain": False, "peak": 0, "elapsed": 0.0,
            "size": 0, "label": "a planted", "class": "KeyError", "extra": "", "hostile": hostile, "site": ""}


def _run_with(records):
    with Swap(fp, "drive", lambda *a, **k: (records, {"rlimit": "not set", "workers": 1})):
        return fp.run("quick", (1,), (ONE,), 5.0, 0, controls=False, confirm=False, reduce=False)


def test_the_tables_are_well_formed_and_do_not_overlap():
    import re
    both = set(fp.KNOWN_FINDINGS) & set(fp.HOSTILE_OBJECT_FINDINGS)
    assert not both
    for table in (fp.KNOWN_FINDINGS, fp.HOSTILE_OBJECT_FINDINGS):
        assert table
        for fid, entry in table.items():
            assert re.fullmatch(r"F-[0-9a-f]{8}", fid), fid
            assert set(entry) == {"target", "kind", "file", "seed", "case", "minimal", "note"}, fid
            assert entry["target"] in fp.ALL_TARGETS and entry["kind"] in fp.FINDING_KINDS, fid
            assert isinstance(entry["seed"], int) and isinstance(entry["case"], int) and entry["minimal"] and entry["note"] and entry["file"].endswith(".py"), fid


def test_a_plain_data_finding_that_is_not_known_counts_and_a_hostile_object_one_does_not():
    rep = _run_with([_record(0, "untyped:plain only@x.py:f", False)])
    assert rep["new_findings"] != [] and rep["findings"][0]["threat"] == "plain-data"
    rep = _run_with([_record(0, "untyped:hostile only@x.py:f", True)])
    assert rep["new_findings"] == [] and rep["findings"][0]["threat"] == "hostile-object" and rep["informational_not_in_table"] == [rep["findings"][0]["id"]]
    assert "never change the exit code" in rep["threat_note"] and "informational" in fp.table(rep)


def test_one_plain_data_case_among_hostile_ones_makes_the_finding_plain_data():
    rep = _run_with([_record(0, "untyped:mixed@x.py:f", True), _record(1, "untyped:mixed@x.py:f", False), _record(2, "untyped:mixed@x.py:f", True)])
    assert rep["findings"][0]["threat"] == "plain-data" and rep["findings"][0]["plain_cases"] == 1 and rep["new_findings"] != []


def test_a_hostile_object_finding_that_is_in_its_table_is_known_and_a_plain_one_in_the_other_table_is_not():
    fingerprint = "untyped:planted hostile@x.py:f"
    fid = fp.finding_id(ONE, fingerprint)
    with Swap(fp, "HOSTILE_OBJECT_FINDINGS", {fid: {}}):
        rep = _run_with([_record(0, fingerprint, True)])
        assert rep["findings"][0]["known"] is True and rep["informational_not_in_table"] == []
        rep = _run_with([_record(0, fingerprint, False)])  # a plain-data case reaches it: the hostile-object table does not cover it
        assert rep["findings"][0]["known"] is False and rep["new_findings"] == [fid]


def test_the_hostile_flag_comes_from_the_planted_error_text_and_the_site_from_the_frame():
    def hostile():
        raise RuntimeError("hostile __eq__")

    def plain():
        raise KeyError("k")

    def typed():
        from ragleap_physical.adapters.csv_replay import CsvError
        raise CsvError("nope")
    assert fp.execute(ft.Case("t", hostile), CANARY)["hostile"] is True
    assert fp.execute(ft.Case("t", plain), CANARY)["hostile"] is False
    rec = fp.execute(ft.Case("t", typed), CANARY)
    assert rec["outcome"] == "typed_outside" and rec["site"].endswith(":typed")


def test_the_report_says_where_each_typed_outside_error_was_raised():
    rec = {"idx": 0, "cat": "a", "i": 0, "outcome": "typed_outside", "findings": [], "chain": False, "peak": 0, "elapsed": 0.0, "size": 0, "label": "a planted",
           "class": "CsvError", "extra": "", "hostile": False, "site": "csv_replay.py:_number"}
    rep = _run_with([rec, dict(rec, i=1, idx=1)])
    assert rep["targets"][ONE]["typed_outside_sites"] == {"CsvError at csv_replay.py:_number": 2}
    assert "csv_replay.py:_number=2" in fp.table(rep)


# ---- the real targets: known-good input accepted, known-bad input refused
@pytest.mark.parametrize("name", ["csv", "feed", "observation", "proposal", "mtconnect"])
def test_every_target_accepts_its_known_good_input_and_refuses_its_known_bad_input(name):
    target = fp.load_target(name)
    controls = target.controls()
    assert len(controls) == 2
    for label, case, expect in controls:
        rec = fp.execute(case, "000000000000")
        assert rec["outcome"] in expect and rec["findings"] == [], (name, label, rec["outcome"], rec["findings"])


@pytest.mark.parametrize("name", ["csv", "feed", "observation", "proposal", "mtconnect"])
def test_every_target_builds_a_case_for_every_category_without_the_parser_failing_to_import(name):
    target = fp.load_target(name)
    for cat in target.categories:
        case, canary = fp.build_case(target, 1, cat, 0)
        assert case.label and len(canary) == 12


# ---- the contract checks of the text parsers and of the observation target
class Limits:
    """Small absolute caps, so that the tests do not depend on the constants of the modules."""
    MAX_BYTES = 10
    MAX_LINE_CHARS = 5


def test_the_text_contract_accepts_clean_text_and_flags_each_thing_the_parsers_refuse():
    contract = lambda text, quotes=True, **kw: ft.text_contract(Limits, text, kw, quotes)  # noqa: E731
    assert contract("ab\ncd\r\nef") == [] and contract(b"ab\ncd") == [] and contract("\ufeffab") == []
    assert contract(ft.run_of("x", 11), max_bytes=100) == ["accepted_a_line_above_the_cap"] and "accepted_above_the_byte_cap" in contract(b"abcdefghijk")
    assert contract("a" * 6) == ["accepted_a_line_above_the_cap"] and contract("a" * 5) == []
    assert contract("a\x00b") == ["accepted_a_character_that_is_not_printable_ascii"] and contract("a\u00e9") == ["accepted_a_character_that_is_not_printable_ascii"]
    assert contract("\ufeff\ufeffa") == ["accepted_a_character_that_is_not_printable_ascii"]
    assert contract("a\rb") == ["accepted_a_lone_carriage_return"] and contract("a\r\nb") == []
    assert contract('a"b') == ["accepted_a_quoted_field"] and contract('a"b', quotes=False) == []
    assert contract("\ud800") == ["accepted_a_character_that_is_not_printable_ascii"]


def _held(*ids):
    from types import SimpleNamespace
    items = [SimpleNamespace(id=i) for i in ids]
    return SimpleNamespace(entities=[], sensors=items)


def test_the_observation_contract_flags_a_bool_that_became_a_number_and_not_one_that_was_dropped():
    target = object.__new__(ft.ObservationTarget)  # no import of the package is needed for this check
    flagged = ["accepted_a_bool_as_a_number"]
    assert target.contract({"sensors": [{"id": "s0", "value": True}]}, _held("s0")) == flagged
    assert target.contract({"entities": [{"id": "e0", "pos": 1.0, "vel": False}]}, __import__("types").SimpleNamespace(entities=[__import__("types").SimpleNamespace(id="e0")], sensors=[])) == flagged
    assert target.contract({"sim_time_s": True}, _held()) == flagged
    assert target.contract({"sensors": [{"id": "s0", "value": True}]}, _held("other")) == []  # the item was dropped: it is not in what the parser accepted
    assert target.contract({"sensors": [{"id": "s0", "value": 1.0}]}, _held("s0")) == [] and target.contract(5, _held()) == []


def test_the_observation_contract_never_consumes_an_endless_iterable_and_ignores_a_hostile_raw():
    target = object.__new__(ft.ObservationTarget)
    taken = []

    def endless():
        for _ in range(10_000):  # not truly endless, so that a check that keeps reading fails this test and does not hang the run
            taken.append(1)
            yield {"id": "s", "value": 1.0}
        raise AssertionError("the check kept reading")
    assert target.contract({"sensors": endless(), "entities": endless()}, _held()) == [] and not taken

    class Hostile(dict):
        def get(self, *a, **k):
            raise RuntimeError("hostile")
    assert target.contract(Hostile(), _held()) == []


# ---- category k: isolated probes (each input breaks exactly one documented guard and nothing else)
def _stub_target(cls):
    from types import SimpleNamespace
    target = object.__new__(cls)
    target.m = SimpleNamespace(MAX_BYTES=5_000_000, MAX_LINE_CHARS=4096, parse_csv=None, parse_feed=None)
    target.spec = None
    return target


def _as_text(data):
    return data.decode("utf-8") if isinstance(data, bytes) else data


def test_category_k_is_the_last_one_of_the_three_text_and_object_targets_so_that_no_older_case_moves():
    for cls in (ft.CsvTarget, ft.FeedTarget, ft.ObservationTarget):
        assert cls.categories[-1] == "k" and cls.categories.count("k") == 1
    assert "k" not in ft.ProposalTarget.categories and "k" not in ft.MtTarget.categories


def test_each_csv_probe_breaks_exactly_one_guard():
    import random
    from types import SimpleNamespace
    m = SimpleNamespace(MAX_BYTES=5_000_000, MAX_LINE_CHARS=4096)
    target = _stub_target(ft.CsvTarget)
    expect = {"quote": ["accepted_a_quoted_field"], "control": ["accepted_a_character_that_is_not_printable_ascii"], "non_ascii": ["accepted_a_character_that_is_not_printable_ascii"],
              "tab": ["accepted_a_character_that_is_not_printable_ascii"], "lone_cr": ["accepted_a_lone_carriage_return"], "bytes_cap": []}
    seen = set()
    for i in range(300):
        case = target._probe(random.Random("csv|1|k|%d" % i))
        kind = case.label[len("k probe "):]
        seen.add(kind)
        assert ft.text_contract(m, _as_text(case.text), {}, True) == expect[kind], (kind, case.text)
    assert seen == set(expect)


def test_each_feed_probe_breaks_exactly_one_guard_and_stays_valid_json():
    import json
    import random
    from types import SimpleNamespace
    m = SimpleNamespace(MAX_BYTES=5_000_000, MAX_LINE_CHARS=4096)
    target = _stub_target(ft.FeedTarget)
    expect = {"tab": ["accepted_a_character_that_is_not_printable_ascii"], "lone_cr": ["accepted_a_lone_carriage_return"], "line_cap": ["accepted_a_line_above_the_cap"], "bytes_cap": []}
    seen = set()
    for i in range(300):
        case = target._probe(random.Random("feed|1|k|%d" % i))
        kind = case.label[len("k probe "):]
        seen.add(kind)
        text = _as_text(case.text)
        assert ft.text_contract(m, text, {}, False) == expect[kind], (kind, text[:80])
        for line in text.split("\n"):
            json.loads(line)  # nothing but the one guard may refuse it
    assert seen == set(expect)


def test_an_observation_probe_gives_an_identifier_that_ends_in_something_a_safe_identifier_does_not_have():
    import random
    from types import SimpleNamespace
    target = _stub_target(ft.ObservationTarget)
    target.m = SimpleNamespace(SOURCE_KEYS=("adapter", "adapter_version", "engine_version", "model_id", "model_sha256"))
    suffixes, groups = set(), set()
    for i in range(300):
        raw, suffix = target._probe_raw(random.Random("obs|1|k|%d" % i))
        suffixes.add(suffix)
        changed = [name for name in ("entities", "sensors") if raw[name][0]["id"].endswith(suffix) and len(raw[name][0]["id"]) > len(suffix)]
        assert changed, (suffix, raw["entities"][0]["id"], raw["sensors"][0]["id"])
        groups.add(tuple(changed))
    assert len(suffixes) == 10 and groups == {("entities",), ("sensors",), ("entities", "sensors")}


# ---- the contract checks of the XML target
def test_the_xml_contract_flags_what_the_module_says_it_refuses():
    t = fp.load_target("mtconnect")
    assert "accepted_markup_that_is_not_a_comment_or_cdata" in t.contract("<!DOCTYPE a><a/>", {})
    assert "accepted_above_the_byte_cap" in t.contract("<a/>", {"max_bytes": 1})
    assert t.contract("<a><!-- c --><![CDATA[x]]></a>", {}) == []
