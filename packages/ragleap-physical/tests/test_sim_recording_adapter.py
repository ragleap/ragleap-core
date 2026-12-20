"""The parser and the file reader for recorded simulator runs (adapters/sim_recording.py). No ROS install, no network, no hardware.

Every recording is a small invented file written into tmp_path by the test itself."""
import ast
import json
import os
from pathlib import Path

import pytest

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


def refuse(text, spec=SPEC, **kw):
    with pytest.raises(RecordingError) as info:
        parse_recording(text, spec, **kw)
    return str(info.value)


# ---- every refusal of the recording
def test_a_value_that_is_not_a_plain_json_number_is_refused():
    for bad in ('"0.1"', "true", "false", "null", "[0.1]", '{"x": 1}'):
        rec = jl(HEADER) + f'{{"t": 0, "values": {{"{POS}": {bad}, "{VEL}": 0}}}}\n'
        assert POS in refuse(rec), bad


def test_nan_and_infinity_are_refused_in_a_value_and_in_t():
    for word in ("NaN", "Infinity", "-Infinity"):
        refuse(jl(HEADER) + f'{{"t": 0, "values": {{"{POS}": {word}, "{VEL}": 0}}}}\n')
        refuse(jl(HEADER) + f'{{"t": {word}, "values": {{"{POS}": 0, "{VEL}": 0}}}}\n')


def test_a_number_that_overflows_to_infinity_is_refused():
    refuse(jl(HEADER) + f'{{"t": 0, "values": {{"{POS}": 1e999, "{VEL}": 0}}}}\n')
    refuse(jl(HEADER) + f'{{"t": 1e999, "values": {{"{POS}": 0, "{VEL}": 0}}}}\n')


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
    refuse(GOOD.replace("joint_1.position", "joint_1.positiön"))
    refuse(GOOD.encode("utf-8") + b"\xff\n")
    refuse(GOOD.replace("\n", "\r", 1))
    refuse(GOOD.replace("\n", "\n\n", 1))
    refuse(GOOD + "\t\n")
    refuse(GOOD + "\ud800")  # a lone surrogate
    refuse(12345)


def test_an_oversized_recording_is_refused_as_bytes_and_as_text():
    text = GOOD
    refuse(text, max_bytes=len(text) - 1)
    refuse(text.encode(), max_bytes=len(text) - 1)
    parse_recording(text, SPEC, max_bytes=len(text))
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


def test_a_recording_error_is_a_csv_error_and_a_value_error():
    assert issubclass(RecordingError, CsvError) and issubclass(RecordingError, ValueError)


# ---- the description of the recording
def test_a_channel_description_must_be_valid():
    for args in (("bad name", "rad", 0, 1), ("x" * (NAME + 1), "rad", 0, 1), ("data_age_s", "s", 0, 1),
                 ("recording_ended", "1", 0, 1), ("data_stale", "1", 0, 1), ("a", "deg", 0, 1), ("a", "rad", 1, 1),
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
    for name in ("../secret.jsonl", "a/../../secret.jsonl", str(tmp_path / "secret.jsonl"), "", "a\x00b", ".", "..\\secret.jsonl"):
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
    assert imported == {"__future__", "collections", "dataclasses", "json", "math", "os", "re", "typing"}, imported
    calls = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert not calls & {"eval", "exec", "compile", "__import__", "open"}
