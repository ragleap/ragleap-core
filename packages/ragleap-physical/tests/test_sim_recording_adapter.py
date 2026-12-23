"""The observe-only replay of a recorded simulator run (adapters/sim_recording.py). No ROS install, no network, no hardware.

Every recording is a small invented file written into tmp_path by the test itself."""
import ast
import json
import math
import os
import re
from pathlib import Path

import pytest
from helpers import Clock, cfg, propose

from ragleap_physical import (
    Bridge,
    Capability,
    CapabilityError,
    Envelope,
    PhysicalError,
)
from ragleap_physical.adapters import sim_recording
from ragleap_physical.adapters.csv_replay import CsvError
from ragleap_physical.adapters.sim_recording import (
    MAX_BYTES,
    MAX_CHANNEL_CHARS,
    MAX_CHANNELS,
    MAX_LINE_CHARS,
    MAX_NUMBER_CHARS,
    MAX_ROWS,
    MAX_SPAN_S,
    Channel,
    RecordingError,
    RecordingSpec,
    SimRecordingReplayAdapter,
    parse_recording,
    read_recording,
)

DOC = Path(__file__).resolve().parents[1] / "docs" / "industry" / "sim-recording-replay.md"

# The hard caps, written out here and in the guide, so a raised constant is caught instead of moving the test with it.
BYTES, ROWS, CHANNELS, NAME, NUMBER, LINE, SPAN = 5_000_000, 100_000, 64, 48, 32, 8192, 10_000_000

POS, VEL = "joint_1.position", "joint_1.velocity"
SPEC = RecordingSpec([Channel(POS, "rad", -3.2, 3.2), Channel(VEL, "rad/s", -10.0, 10.0)], stale_after_s=0.5)
HEADER = {"channels": {POS: "rad", VEL: "rad/s"}}


def jl(*objs):
    return "".join(json.dumps(o) + "\n" for o in objs)


def r(t, pos=0.0, vel=0.0):
    return {"t": t, "values": {POS: pos, VEL: vel}}


# Recorded times start at 12.0 s on purpose: replay time is relative to the first row.
GOOD = jl(HEADER, r(12.0, 0.0, 0.0), r(12.25, 0.1, 0.4), r(13.0, 0.4, 0.4))


def write(tmp_path, text, name="run.jsonl"):
    path = tmp_path / name
    path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
    return path


def from_file(tmp_path, text=GOOD, spec=SPEC, **kw):
    write(tmp_path, text)
    return SimRecordingReplayAdapter(read_recording(tmp_path, "run.jsonl"), spec, **kw)


def values(a):
    return {s["id"]: s["value"] for s in a.observe_raw()["sensors"]}


def refuse(text, spec=SPEC, **kw):
    with pytest.raises(RecordingError) as info:
        parse_recording(text, spec, **kw)
    return str(info.value)


def close(a, b):
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)


# ---- replay order and timing
def test_the_replay_starts_at_the_first_row_and_time_is_relative_to_it(tmp_path):
    a = from_file(tmp_path)
    raw = a.observe_raw()
    assert raw["sim_time_s"] == 0.0 and raw["step"] == 0 and raw["entities"] == []
    assert values(a) == {POS: 0.0, VEL: 0.0, "data_age_s": 0.0, "recording_ended": 0.0, "data_stale": 0.0}


def test_the_observation_shows_the_latest_row_at_or_before_the_replay_time(tmp_path):
    a = from_file(tmp_path)
    seen = []
    for t in (0.1, 0.25, 0.3, 0.999, 1.0):
        assert a.advance(t, 100) is True
        v = values(a)
        seen.append((a.idx, v[POS]))
        assert close(v["data_age_s"], t - (0.0, 0.25, 1.0)[a.idx])
    assert seen == [(0, 0.0), (1, 0.1), (1, 0.1), (1, 0.1), (2, 0.4)]


def test_one_long_advance_lands_on_the_same_row_as_many_short_ones(tmp_path):
    a, b = from_file(tmp_path), SimRecordingReplayAdapter(GOOD, SPEC)
    a.advance(0.6, 100)
    for k in range(1, 7):
        b.advance(k / 10, 100)
    assert a.observe_raw() == b.observe_raw()


def test_max_steps_limits_the_rows_replayed_in_one_call(tmp_path):
    a = from_file(tmp_path)
    assert a.advance(1.0, 1) is False and a.idx == 1 and a.t == 0.25
    assert a.advance(1.0, 0) is False and a.idx == 1
    assert a.advance(1.0, 1) is True and a.idx == 2 and a.t == 1.0


def test_time_never_goes_back(tmp_path):
    a = from_file(tmp_path)
    a.advance(1.0, 10)
    assert a.advance(0.1, 10) is True and a.t == 1.0 and a.idx == 2


def test_the_same_recording_gives_the_same_model_hash_and_another_does_not(tmp_path):
    sha = lambda a: a.observe_raw()["source"]["model_sha256"]
    one, two = from_file(tmp_path), SimRecordingReplayAdapter(GOOD.encode(), SPEC)
    assert sha(one) == sha(two)
    assert sha(SimRecordingReplayAdapter(GOOD.replace("0.4,", "0.5,", 1), SPEC)) != sha(one)
    assert sha(SimRecordingReplayAdapter(GOOD, RecordingSpec(SPEC.channels, stale_after_s=0.6))) != sha(one)


def test_a_scale_converts_the_recorded_number_into_the_declared_unit():
    spec = RecordingSpec([Channel(POS, "m", -1.0, 1.0, 0.001)])  # the recording counts millimetres
    a = SimRecordingReplayAdapter(jl({"channels": {POS: "m"}}, {"t": 0, "values": {POS: 250}}), spec)
    assert values(a)[POS] == 0.25


def test_crlf_line_ends_are_accepted():
    a = SimRecordingReplayAdapter(GOOD.replace("\n", "\r\n"), SPEC)
    assert a.advance(1.0, 10) and values(a)[POS] == 0.4


# ---- end of the recording and stale data
def test_after_the_last_row_the_values_hold_and_the_recording_says_it_ended(tmp_path):
    a = from_file(tmp_path)
    a.advance(1.0, 10)
    assert values(a)["recording_ended"] == 0.0  # the clock is on the last row, not past it
    assert a.advance(5.0, 10) is True
    v = values(a)
    assert (v[POS], v[VEL], v["recording_ended"]) == (0.4, 0.4, 1.0)
    assert close(v["data_age_s"], 4.0) and v["data_stale"] == 1.0
    assert a.ended() is True


def test_a_row_older_than_stale_after_s_is_flagged_and_a_new_row_clears_the_flag(tmp_path):
    rec = jl(HEADER, r(0.0), r(2.0))
    a = from_file(tmp_path, rec)
    a.advance(0.5, 10)
    assert values(a)["data_stale"] == 0.0  # exactly at the bound is not stale
    a.advance(0.51, 10)
    assert values(a)["data_stale"] == 1.0 and values(a)["recording_ended"] == 0.0
    a.advance(2.0, 10)
    assert values(a)["data_stale"] == 0.0


def test_a_one_row_recording_ends_as_soon_as_the_clock_moves(tmp_path):
    a = from_file(tmp_path, jl(HEADER, r(3.0, 1.0, 2.0)))
    assert values(a)["recording_ended"] == 0.0
    a.advance(0.01, 10)
    assert values(a)["recording_ended"] == 1.0 and values(a)[POS] == 1.0


# ---- observe only
def test_there_is_no_command_and_nothing_is_a_target(tmp_path):
    a = from_file(tmp_path)
    assert a.simulated is True and a.targets() == []
    before = a.observe_raw()
    for call in (lambda: a.apply("joint_1", "set_position_target", 0.1),
                 lambda: a.dry_run("joint_1", "set_position_target", 0.1, 1.0, 10),
                 lambda: a.apply(POS, "set_position_target", 0.1)):
        with pytest.raises(PermissionError):
            call()
    assert a.observe_raw() == before


def test_an_observe_bridge_reads_but_never_proposes_and_the_core_accepts_the_observation(tmp_path):
    a = from_file(tmp_path)
    b = Bridge(a, Envelope(cfg()), org_id="org_demo", max_capability=Capability.OBSERVE, clock=Clock())
    obs = b.observe()
    assert obs.dropped == 0 and not obs.truncated and len(obs.sensors) == 5
    a.advance(0.3, 10)
    assert {s.id: s.value for s in b.observe().sensors}[POS] == 0.1
    with pytest.raises(CapabilityError):
        propose(b)


def test_even_a_control_bridge_cannot_change_the_replay(tmp_path):
    a = from_file(tmp_path)
    b = Bridge(a, Envelope(cfg()), org_id="org_demo", max_capability=Capability.CONTROL, clock=Clock())
    with pytest.raises((PhysicalError, ValueError, PermissionError)):  # fail closed at whichever step first refuses
        p = propose(b)
        b.approve(p, "person:alice")
        b.apply(p)
    assert a.t == 0.0 and a.idx == 0


def test_stop_holds_the_replay_and_clear_stop_lets_it_go_on(tmp_path):
    a = from_file(tmp_path)
    assert a.stop() is None
    assert a.advance(5.0, 10) is False and a.idx == 0 and a.t == 0.0
    assert a.clear_stop() is None
    assert a.advance(5.0, 10) is True and a.idx == 2 and a.t == 5.0
    b = Bridge(from_file(tmp_path), Envelope(cfg()), org_id="org_demo", max_capability=Capability.OBSERVE, clock=Clock())
    b.stop()
    b.clear_stop()


def test_advance_refuses_a_time_or_step_count_that_is_not_one(tmp_path):
    a = from_file(tmp_path)
    for to in (float("nan"), float("inf"), True, "1", None, 10**400):
        with pytest.raises(ValueError):
            a.advance(to, 10)
    for steps in (-1, True, 1.5, "1", None):
        with pytest.raises(ValueError):
            a.advance(1.0, steps)
    assert a.idx == 0 and a.t == 0.0


# ---- every refusal of the recording
def test_a_value_that_is_not_a_plain_json_number_is_refused():
    for bad in ('"0.1"', "true", "false", "null", "[0.1]", '{"x": 1}'):
        rec = jl(HEADER) + f'{{"t": 0, "values": {{"{POS}": {bad}, "{VEL}": 0}}}}\n'
        assert POS in refuse(rec), bad


def test_nan_and_infinity_are_refused_in_a_value_and_in_t():
    for word in ("NaN", "Infinity", "-Infinity"):
        for rec in (jl(HEADER) + f'{{"t": 0, "values": {{"{POS}": {word}, "{VEL}": 0}}}}\n',
                    jl(HEADER) + f'{{"t": {word}, "values": {{"{POS}": 0, "{VEL}": 0}}}}\n'):
            assert "NaN and Infinity are not accepted" in refuse(rec)


def test_a_number_that_overflows_to_infinity_is_refused():
    assert "not a finite number" in refuse(jl(HEADER) + f'{{"t": 0, "values": {{"{POS}": 1e999, "{VEL}": 0}}}}\n')
    assert "t is not a usable" in refuse(jl(HEADER) + f'{{"t": 1e999, "values": {{"{POS}": 0, "{VEL}": 0}}}}\n')


def test_a_huge_integer_is_refused_by_its_length():
    big = "9" * (NUMBER + 1)
    refuse(jl(HEADER) + f'{{"t": 0, "values": {{"{POS}": {big}, "{VEL}": 0}}}}\n')
    refuse(jl(HEADER) + f'{{"t": {big}, "values": {{"{POS}": 0, "{VEL}": 0}}}}\n')
    refuse(jl(HEADER) + '{{"t": 0, "values": {{"{}": 0.{}, "{}": 0}}}}\n'.format(POS, "1" * NUMBER, VEL))  # a long float too
    ok = jl(HEADER) + '{{"t": {}, "values": {{"{}": 0, "{}": 0}}}}\n'.format("1" * NUMBER, POS, VEL)
    with pytest.raises(RecordingError, match="t is not a usable"):  # 32 digits pass the length check, then |t| > 1e12 is refused
        parse_recording(ok, SPEC)


def test_a_boolean_or_text_time_is_refused():
    for bad in ("true", '"0"', "null", "[0]"):
        assert "t is not a usable" in refuse(jl(HEADER) + f'{{"t": {bad}, "values": {{"{POS}": 0, "{VEL}": 0}}}}\n')


def test_every_value_must_lie_in_its_declared_range_after_scaling():
    assert "outside the declared range" in refuse(jl(HEADER, r(0.0, 3.3)))
    assert "outside the declared range" in refuse(jl(HEADER, r(0.0, 0.0, -10.5)))
    parse_recording(jl(HEADER, r(0.0, 3.2, -10.0)), SPEC)  # the bounds themselves are inside


def test_time_must_strictly_increase():
    assert "t does not increase" in refuse(jl(HEADER, r(1.0), r(0.5)))
    assert "t does not increase" in refuse(jl(HEADER, r(1.0), r(1.0)))


def test_the_time_span_cap():
    parse_recording(jl(HEADER, r(5.0), r(5.0 + SPAN)), SPEC)
    assert "spans more than" in refuse(jl(HEADER, r(5.0), r(5.0 + SPAN + 1)))


def test_an_unknown_channel_is_refused_in_the_header_and_in_a_row():
    assert "not declared" in refuse(jl({"channels": {POS: "rad", VEL: "rad/s", "joint_2.position": "rad"}}, r(0.0)))
    row = {"t": 0, "values": {POS: 0, VEL: 0, "joint_2.position": 0}}
    assert "every declared channel and nothing else" in refuse(jl(HEADER, row))
    row = {"t": 0, "values": {POS: 0, "joint_2.position": 0}}  # same count, one name swapped
    assert "every declared channel and nothing else" in refuse(jl(HEADER, row))


def test_a_missing_channel_is_refused_in_the_header_and_in_a_row():
    assert "is not in the header" in refuse(jl({"channels": {POS: "rad"}}, r(0.0)))
    assert "every declared channel and nothing else" in refuse(jl(HEADER, {"t": 0, "values": {POS: 0}}))


def test_a_unit_that_differs_from_the_declaration_is_refused():
    for unit in ("deg", "m", "", 1, None):
        msg = refuse(jl({"channels": {POS: unit, VEL: "rad/s"}}, r(0.0)))
        assert msg == f"line 1, {POS}: the unit differs from the declared unit"


def test_the_header_and_the_rows_must_have_exactly_their_keys():
    refuse(jl(r(0.0)))  # no header: a row where the header should be
    refuse(jl({"channels": {POS: "rad", VEL: "rad/s"}, "extra": 1}, r(0.0)))
    refuse(jl({"channels": [POS, VEL]}, r(0.0)))
    refuse(jl(HEADER, {"t": 0, "values": {POS: 0, VEL: 0}, "frame": 1}))
    refuse(jl(HEADER, {"values": {POS: 0, VEL: 0}}))
    refuse(jl(HEADER, {"t": 0, "values": [0, 0]}))
    refuse(jl(HEADER, [0, 0]))
    refuse(jl(HEADER) + "{not json}\n")
    refuse(jl(HEADER))  # a header and no row


def test_a_repeated_key_is_refused_at_both_levels():
    refuse(jl(HEADER) + f'{{"t": 0, "t": 1, "values": {{"{POS}": 0, "{VEL}": 0}}}}\n')
    refuse(jl(HEADER) + f'{{"t": 0, "values": {{"{POS}": 0, "{POS}": 1, "{VEL}": 0}}}}\n')
    refuse(f'{{"channels": {{"{POS}": "rad", "{POS}": "rad", "{VEL}": "rad/s"}}}}\n' + jl(r(0.0)))


def test_text_that_is_not_plain_printable_ascii_is_refused():
    # each check is asserted by its own message: later checks would refuse most of these inputs too, with another reason
    assert "printable ASCII" in refuse(GOOD.replace("joint_1.position", "joint_1.positi\u00f6n"))
    assert "printable ASCII" in refuse(GOOD + "\t\n")
    assert "not UTF-8" in refuse(GOOD.encode("utf-8") + b"\xff\n")
    assert "carriage return" in refuse(GOOD.replace("\n", "\r", 1))
    assert "blank line" in refuse(GOOD.replace("\n", "\n\n", 1))
    assert "not valid text" in refuse(GOOD + "\ud800")  # a lone surrogate
    assert "bytes or text" in refuse(12345)


def test_an_oversized_recording_is_refused_as_bytes_and_as_text():
    text = GOOD
    assert "more than" in refuse(text, max_bytes=len(text) - 1) and "characters" in refuse(text, max_bytes=len(text) - 1)
    assert "larger than" in refuse(text.encode(), max_bytes=len(text) - 1)
    parse_recording(text, SPEC, max_bytes=len(text))
    wide = GOOD + "\u00e9" * 10  # 10 characters, 20 bytes: only the UTF-8 size is above the cap
    assert "larger than" in refuse(wide, max_bytes=len(GOOD) + 15)
    refuse("{" * (BYTES + 1))
    for cap in (BYTES + 1, 0, True, 1.5):
        refuse(text, max_bytes=cap)


def test_the_row_cap_holds_and_cannot_be_raised_above_the_hard_cap():
    rec = jl(HEADER, r(0.0), r(1.0), r(2.0))
    parse_recording(rec, SPEC, max_rows=3)
    assert "1 to 2 rows" in refuse(rec, max_rows=2)
    for cap in (ROWS + 1, 0, True):
        refuse(rec, max_rows=cap)


def test_the_line_cap_holds_and_the_widest_allowed_row_fits_under_it():
    names = [f"c{str(k).zfill(NAME - 1)}" for k in range(CHANNELS)]
    spec = RecordingSpec([Channel(n, "1", -1.0, 1.0) for n in names])
    num = "-0." + "1" * (NUMBER - 3)
    assert len(num) == NUMBER
    row = '{{"t": 0, "values": {{{}}}}}'.format(", ".join(f'"{n}": {num}' for n in names))
    assert len(row) <= LINE
    rec = json.dumps({"channels": {n: "1" for n in names}}) + "\n" + row + "\n"
    assert len(parse_recording(rec, spec).rows[0]) == CHANNELS
    pad = jl(HEADER) + '{{"t": 0, "values": {{"{}": 0, "{}": 0}}{}}}\n'.format(POS, VEL, " " * LINE)
    assert "longer than" in refuse(pad)


def test_an_error_message_never_repeats_text_from_the_file():
    mark = "MARKERtext"
    cases = [
        jl({"channels": {POS: "rad", VEL: "rad/s", mark: "rad"}}, r(0.0)),
        jl({"channels": {POS: mark, VEL: "rad/s"}}, r(0.0)),
        jl(HEADER, {"t": 0, "values": {POS: 0, mark: 0}}),
        jl(HEADER, {"t": mark, "values": {POS: 0, VEL: 0}}),
        jl(HEADER, {"t": 0, "values": {POS: mark, VEL: 0}}),
        jl(HEADER) + mark + "\n",
        jl(HEADER, {"t": 0, "values": {POS: 0, VEL: 0}, mark: 1}),
    ]
    for rec in cases:
        with pytest.raises(RecordingError) as info:
            parse_recording(rec, SPEC)
        assert mark not in str(info.value) and all(mark not in str(x) for x in info.value.args)


def test_every_refusal_is_a_recording_error_and_so_a_csv_error_and_a_value_error():
    assert issubclass(RecordingError, CsvError) and issubclass(RecordingError, ValueError)
    with pytest.raises(RecordingError):
        SimRecordingReplayAdapter(jl(HEADER, r(1.0), r(0.5)), SPEC)


# ---- the description of the recording
def test_a_channel_description_must_be_valid():
    for args in (("bad name", "rad", 0, 1), ("x" * (NAME + 1), "rad", 0, 1), ("data_age_s", "s", 0, 1),
                 ("recording_ended", "1", 0, 1), ("data_stale", "1", 0, 1), ("a", "furlongs", 0, 1), ("a", "rad", 1, 1),
                 ("a", "rad", 0, float("nan")), ("a", "rad", True, 1), ("a", "rad", 0, 10**400)):
        with pytest.raises(RecordingError):
            Channel(*args)
    for scale in (0.0, 1e13, float("inf")):
        with pytest.raises(RecordingError):
            Channel("a", "rad", 0, 1, scale)
    Channel("x" * NAME, "rad", 0, 1)


def test_a_recording_description_must_be_valid():
    a = Channel("a", "rad", 0, 1)
    for channels in ([], "a", [a, a], [object()], [Channel(f"c{k}", "1", 0, 1) for k in range(CHANNELS + 1)]):
        with pytest.raises(RecordingError):
            RecordingSpec(channels)
    for stale in (0.0, -1.0, float("nan"), True, SPAN + 1.0):
        with pytest.raises(RecordingError):
            RecordingSpec([a], stale_after_s=stale)
    with pytest.raises(RecordingError):
        parse_recording(GOOD, {"channels": []})
    with pytest.raises(ValueError):
        SimRecordingReplayAdapter(GOOD, SPEC, seed=True)


def test_the_hard_caps_are_the_ones_the_guide_states():
    assert (MAX_BYTES, MAX_ROWS, MAX_CHANNELS, MAX_CHANNEL_CHARS, MAX_NUMBER_CHARS, MAX_LINE_CHARS, MAX_SPAN_S) == (
        BYTES, ROWS, CHANNELS, NAME, NUMBER, LINE, float(SPAN))


# ---- reading a recording from a directory
def test_a_recording_is_read_from_inside_the_directory(tmp_path):
    (tmp_path / "runs").mkdir()
    write(tmp_path, GOOD, "runs/a.jsonl")
    assert read_recording(tmp_path, "runs/a.jsonl") == GOOD.encode()
    assert read_recording(str(tmp_path / "runs"), "a.jsonl") == GOOD.encode()


def test_a_name_that_leaves_the_directory_is_refused(tmp_path):
    inside = tmp_path / "in"
    inside.mkdir()
    write(tmp_path, GOOD, "secret.jsonl")
    for name in ("../secret.jsonl", "a/../../secret.jsonl", str(tmp_path / "secret.jsonl"), "a\x00b", "..\\secret.jsonl"):
        with pytest.raises(RecordingError, match="relative path without"):  # refused before the path is resolved
            read_recording(inside, name)
    for name in ("", "."):
        with pytest.raises(RecordingError):
            read_recording(inside, name)
    for name in (None, 5, b"run.jsonl"):
        with pytest.raises(RecordingError):
            read_recording(inside, name)


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links need a POSIX system here")
def test_a_link_out_of_the_directory_and_a_link_as_the_file_are_refused(tmp_path):
    inside = tmp_path / "in"
    inside.mkdir()
    secret = write(tmp_path, GOOD, "secret.jsonl")
    os.symlink(tmp_path, inside / "up")
    os.symlink(secret, inside / "link.jsonl")
    write(inside, GOOD, "real.jsonl")
    os.symlink(inside / "real.jsonl", inside / "local_link.jsonl")
    for name in ("up/secret.jsonl", "link.jsonl", "local_link.jsonl"):
        with pytest.raises(RecordingError):
            read_recording(inside, name)


def test_a_directory_a_missing_file_and_a_file_above_the_cap_are_refused(tmp_path):
    (tmp_path / "sub").mkdir()
    write(tmp_path, GOOD)
    for name in ("sub", "missing.jsonl"):
        with pytest.raises(RecordingError):
            read_recording(tmp_path, name)
    with pytest.raises(RecordingError):
        read_recording(tmp_path, "run.jsonl", max_bytes=len(GOOD) - 1)
    with pytest.raises(RecordingError):
        read_recording(tmp_path, "run.jsonl", max_bytes=BYTES + 1)


# ---- nothing else is in the module
def test_the_module_imports_only_the_standard_library_it_needs_and_has_no_network_or_ros_code():
    tree = ast.parse(Path(sim_recording.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            imported.add((node.module or "").split(".")[0])
    assert imported == {"__future__", "bisect", "collections", "dataclasses", "hashlib", "json", "math", "os", "re", "typing"}, imported
    calls = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert not calls & {"eval", "exec", "compile", "__import__", "open"}


# ---- the guide stays true
def test_the_guide_example_runs_and_the_guide_says_what_it_must(tmp_path, monkeypatch):
    text = DOC.read_text(encoding="utf-8")
    code = re.findall(r"```python\n(.*?)```", text, re.DOTALL)
    assert len(code) == 1
    monkeypatch.chdir(tmp_path)
    printed = []
    exec(compile(code[0], str(DOC), "exec"), {"print": lambda *a: printed.append(a)})  # noqa: S102 (the guide is ours)
    assert printed == [({POS: 0.1, VEL: 0.4, "data_age_s": 0.05, "recording_ended": 0.0, "data_stale": 0.0},),
                       ({POS: 0.4, VEL: 0.4, "data_age_s": 4.0, "recording_ended": 1.0, "data_stale": 1.0},)]
    squashed = re.sub(r"\s+", " ", text)
    for phrase in ("observe-only", "simulation only", "[unverified]", "does not read ROS 2 bags", "Gazebo logs", "TF",
                   "real-time pacing", "AI-assisted", "5,000,000 bytes", "100,000 rows", "64 channels", "8,192 characters"):
        assert phrase in squashed, phrase


# ---- guards in the JSON line reader that other checks do not mask


@pytest.mark.parametrize("bare", ["5", "null", "\"text\"", "[1, 2]"])
def test_a_line_that_is_json_but_not_an_object_is_refused(bare):
    # without the isinstance check in _object the header or row check would fail with a raw TypeError
    assert "not a JSON object" in refuse(jl(HEADER) + bare + "\n")
    assert "not a JSON object" in refuse(bare + "\n" + jl(r(0.0)))


def test_deep_nesting_inside_the_line_cap_is_refused_not_a_crash():
    # 4000 nested brackets fit under the line cap; some Python versions raise RecursionError in json, which must be refused
    deep = "[" * 4000 + "]" * 4000
    assert len(deep) <= LINE
    message = refuse(jl(HEADER) + deep + "\n")
    assert "not a valid JSON object" in message or "not a JSON object" in message
