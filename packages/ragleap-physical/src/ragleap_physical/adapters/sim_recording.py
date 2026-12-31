"""An observe-only replay of a recorded simulator run (for example ROS 2 or Gazebo data you exported), standard library only.

It replays the rows of a recording as observations. It never connects to anything: there is no network code, no URL, no ROS
import and no command. It does not read ROS 2 bags (MCAP or sqlite3) or Gazebo logs; those must first be exported to the format
below with a tool you run yourself. The recording's bytes are given to the constructor (``read_recording`` reads a file inside a
directory you name, with a size cap, for you). The adapter has no target, ``apply()`` and ``dry_run()`` refuse, and it is meant
for the Observe level of the capability model.

The format is JSON Lines. The first line names every channel and its unit, and each later line is one row::

    {"channels": {"joint_1.position": "rad", "joint_1.velocity": "rad/s"}}
    {"t": 0.0, "values": {"joint_1.position": 0.0, "joint_1.velocity": 0.0}}
    {"t": 0.1, "values": {"joint_1.position": 0.01, "joint_1.velocity": 0.1}}

The caller's ``RecordingSpec`` is the authority, not the file: it declares every channel with its unit, scale and value range.
The file is untrusted and the parser refuses what it does not understand:

* the header must name exactly the declared channels, each with its declared unit. An unknown channel, a missing channel and a
  unit that differs from the declaration are refused;
* every row is a flat object with exactly the keys ``t`` and ``values``, and ``values`` holds every declared channel, once;
* numbers are JSON numbers. ``NaN``, ``Infinity``, booleans, null, text, nesting, repeated keys and numbers longer than 32
  characters are refused, and every value must lie inside its declared range after scaling;
* ``t`` is in seconds and must strictly increase from one row to the next;
* caps (all with a hard upper limit that the caller cannot raise): bytes, rows, channels, characters per line and the time span;
* printable ASCII only, with ``\\n`` or ``\\r\\n`` line endings and no blank line;
* an error message never repeats text from the file, only the line number and the declared channel name.

Nothing is guessed: a file that fails any check is refused as a whole, before the first row is replayed. Time is ``t`` relative to
the first row. An observation shows the latest row at or before the replay time. After the last row the last values hold,
``recording_ended`` is 1, and ``data_age_s`` keeps growing; ``data_stale`` is 1 whenever the shown row is older than the declared
``stale_after_s``. The replay is a model, not a machine: the same file always gives the same observations.
"""
from __future__ import annotations

import bisect
import hashlib
import json
import math
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ..observation import ident
from .base import Adapter, DryRun
from .csv_replay import (
    _BAD_TEXT_RE,
    _LONE_CR_RE,
    ALLOWED_UNITS,
    MAX_SCALE,
    MAX_SPAN_S,
    CsvError,
    _count,
    _number,
    read_csv_file,
)

MAX_BYTES = 5_000_000  # hard caps: the caller may ask for less, never for more
MAX_ROWS = 100_000
MAX_CHANNELS = 64
MAX_CHANNEL_CHARS = 48
MAX_NUMBER_CHARS = 32
MAX_LINE_CHARS = 8192  # 64 channels of 48 characters, each with a 32-character number, fit on one line
MAX_ABS_TIME_S = 1.0e12
AGE_ID, ENDED_ID, STALE_ID = "data_age_s", "recording_ended", "data_stale"
RESERVED_IDS = frozenset({AGE_ID, ENDED_ID, STALE_ID})
HEADER_KEYS = frozenset({"channels"})
ROW_KEYS = frozenset({"t", "values"})
_EPS = 1e-9


class RecordingError(CsvError):
    """The recording, its description or its path was refused. The message never repeats text from the file."""


def _rec_number(value: Any, what: str) -> float:
    try:
        return _number(value, what)
    except CsvError as err:
        raise RecordingError(str(err)) from None


def _rec_count(value: Any, what: str, hard: int) -> int:
    try:
        return _count(value, what, hard)
    except CsvError as err:
        raise RecordingError(str(err)) from None


@dataclass(frozen=True)
class Channel:
    """One recorded channel that becomes a sensor of the same name: ``value * scale`` is in ``unit`` and lies in ``[minimum, maximum]``."""

    name: str
    unit: str
    minimum: float
    maximum: float
    scale: float = 1.0

    def __post_init__(self) -> None:
        try:
            ident(self.name, "channel")
        except ValueError:
            raise RecordingError("a channel name is not a safe identifier") from None
        if len(self.name) > MAX_CHANNEL_CHARS:
            raise RecordingError(f"a channel name is longer than {MAX_CHANNEL_CHARS} characters")
        if self.name in RESERVED_IDS:
            raise RecordingError("a channel name is reserved")
        if not isinstance(self.unit, str) or self.unit not in ALLOWED_UNITS:
            raise RecordingError("a unit is not one the observation accepts")
        low, high = _rec_number(self.minimum, "minimum"), _rec_number(self.maximum, "maximum")
        scale = _rec_number(self.scale, "scale")
        if not low < high:
            raise RecordingError("minimum must be below maximum")
        if scale == 0.0 or abs(scale) > MAX_SCALE:
            raise RecordingError(f"scale must not be zero and must be at most {MAX_SCALE:g} in size")
        for field, number in (("minimum", low), ("maximum", high), ("scale", scale)):
            object.__setattr__(self, field, number)


@dataclass(frozen=True)
class RecordingSpec:
    """What the recording is allowed to contain. A row older than ``stale_after_s`` seconds is flagged as stale."""

    channels: Sequence[Channel]
    stale_after_s: float = 1.0

    def __post_init__(self) -> None:
        if isinstance(self.channels, (str, bytes)) or not isinstance(self.channels, (list, tuple)):
            raise RecordingError("channels must be a list or a tuple")
        channels = tuple(self.channels)
        if not 1 <= len(channels) <= MAX_CHANNELS or not all(isinstance(c, Channel) for c in channels):
            raise RecordingError(f"channels must hold 1 to {MAX_CHANNELS} Channel objects")
        if len({c.name for c in channels}) != len(channels):
            raise RecordingError("channel names must be unique")
        stale = _rec_number(self.stale_after_s, "stale_after_s")
        if not 0.0 < stale <= MAX_SPAN_S:
            raise RecordingError(f"stale_after_s must be above 0 and at most {MAX_SPAN_S:g}")
        object.__setattr__(self, "channels", channels)
        object.__setattr__(self, "stale_after_s", stale)

    def fingerprint(self) -> dict:
        return {"stale_after_s": self.stale_after_s,
                "channels": [[c.name, c.unit, c.scale, c.minimum, c.maximum] for c in self.channels]}


@dataclass(frozen=True)
class Recording:
    times: tuple  # seconds, relative to the first row, strictly increasing
    rows: tuple  # one tuple of floats per row, in the order of ``spec.channels``


def _text(data: bytes | bytearray | str, max_bytes: int) -> str:
    if isinstance(data, (bytes, bytearray)):
        if len(data) > max_bytes:
            raise RecordingError(f"the data is larger than {max_bytes} bytes")
        try:
            return bytes(data).decode("utf-8")
        except UnicodeDecodeError:
            raise RecordingError("the data is not UTF-8") from None
    if isinstance(data, str):
        if len(data) > max_bytes:  # checked before encoding, so a huge text is never copied
            raise RecordingError(f"the text has more than {max_bytes} characters")
        try:
            size = len(data.encode("utf-8"))
        except UnicodeEncodeError:  # a lone surrogate: Python's own error would carry the whole text in its arguments
            raise RecordingError("the data is not valid text") from None
        if size > max_bytes:
            raise RecordingError(f"the data is larger than {max_bytes} bytes")
        return data
    raise RecordingError("the data must be bytes or text")


def _lines(data: bytes | bytearray | str, max_bytes: int) -> list:
    text = _text(data, max_bytes)
    if _BAD_TEXT_RE.search(text):
        raise RecordingError("the data holds a character that is not printable ASCII")
    if _LONE_CR_RE.search(text):
        raise RecordingError("a carriage return must be followed by a line feed")
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()  # one final line end is fine
    if any(line == "" for line in lines):
        raise RecordingError("the data must not hold a blank line")
    if any(len(line) > MAX_LINE_CHARS for line in lines):
        raise RecordingError(f"a line is longer than {MAX_LINE_CHARS} characters")
    return lines


def _no_repeat(pairs: list) -> dict:
    out = {}
    for key, value in pairs:
        if key in out:
            raise RecordingError("a key is repeated")
        out[key] = value
    return out


def _refuse_constant(_name: str) -> Any:
    raise RecordingError("NaN and Infinity are not accepted")


def _plain_number(text: str) -> float:
    if len(text) > MAX_NUMBER_CHARS:
        raise RecordingError(f"a number is longer than {MAX_NUMBER_CHARS} characters")
    return float(text)


def _object(line: str, n: int) -> dict:
    try:
        obj = json.loads(line, object_pairs_hook=_no_repeat, parse_constant=_refuse_constant,
                         parse_int=_plain_number, parse_float=_plain_number)
    except RecordingError as err:
        raise RecordingError(f"line {n}: {err}") from None
    except (ValueError, RecursionError):
        raise RecordingError(f"line {n}: not a valid JSON object") from None
    if not isinstance(obj, dict):
        raise RecordingError(f"line {n}: not a JSON object")
    return obj


def _check_header(line: str, spec: RecordingSpec) -> None:
    obj = _object(line, 1)
    if set(obj) != HEADER_KEYS or not isinstance(obj["channels"], dict):
        raise RecordingError("line 1: the header must be an object with exactly the key channels, holding an object")
    named = obj["channels"]
    declared = {c.name: c.unit for c in spec.channels}
    if not set(named) <= set(declared):
        raise RecordingError("line 1: the header names a channel that was not declared")
    for name, unit in declared.items():
        if name not in named:
            raise RecordingError(f"line 1, {name}: the declared channel is not in the header")
        if named[name] != unit:
            raise RecordingError(f"line 1, {name}: the unit differs from the declared unit")


def _row(line: str, n: int, spec: RecordingSpec) -> tuple:
    obj = _object(line, n)
    if set(obj) != ROW_KEYS or not isinstance(obj["values"], dict):
        raise RecordingError(f"line {n}: a row must be an object with exactly the keys t and values, values an object")
    t, given = obj["t"], obj["values"]
    # the parse hooks turn every JSON number into a float, so a boolean, null or text is not a float and is refused here
    if not isinstance(t, float) or not math.isfinite(t) or abs(t) > MAX_ABS_TIME_S:
        raise RecordingError(f"line {n}: t is not a usable number of seconds")
    if len(given) != len(spec.channels) or not set(given) <= {c.name for c in spec.channels}:
        raise RecordingError(f"line {n}: values must hold every declared channel and nothing else")
    out = []
    for c in spec.channels:
        raw = given[c.name]
        if not isinstance(raw, float) or not math.isfinite(raw):
            raise RecordingError(f"line {n}, {c.name}: not a finite number")
        v = raw * c.scale
        if not math.isfinite(v) or not c.minimum <= v <= c.maximum:
            raise RecordingError(f"line {n}, {c.name}: outside the declared range")
        out.append(v)
    return t, tuple(out)


def parse_recording(data: bytes | bytearray | str, spec: RecordingSpec, *, max_bytes: int = MAX_BYTES,
                    max_rows: int = MAX_ROWS) -> Recording:
    """Parse and check the whole recording against ``spec``. Raises ``RecordingError`` for anything it does not understand."""
    if not isinstance(spec, RecordingSpec):
        raise RecordingError("spec must be a RecordingSpec")
    max_bytes, max_rows = _rec_count(max_bytes, "max_bytes", MAX_BYTES), _rec_count(max_rows, "max_rows", MAX_ROWS)
    lines = _lines(data, max_bytes)
    if not 2 <= len(lines) <= max_rows + 1:
        raise RecordingError(f"the recording must have a header and 1 to {max_rows} rows")
    _check_header(lines[0], spec)
    times: list[float] = []
    rows = []
    first = last = 0.0
    for n, line in enumerate(lines[1:], start=2):
        t, values = _row(line, n, spec)
        if n == 2:
            first = t
        elif t <= last:
            raise RecordingError(f"line {n}: t does not increase")
        last = t
        if t - first > MAX_SPAN_S:
            raise RecordingError(f"line {n}: the recording spans more than {MAX_SPAN_S:g} seconds")
        if times and t - first <= times[-1]:  # two file times can round to one replay time
            raise RecordingError(f"line {n}: t does not increase")
        times.append(t - first)
        rows.append(values)
    return Recording(tuple(times), tuple(rows))


def read_recording(directory: str | os.PathLike[str], name: str, max_bytes: int = MAX_BYTES) -> bytes:
    """Read the regular file ``name`` inside ``directory``, at most ``max_bytes``.

    ``name`` is relative: an absolute path, a ``..`` part, and a path that resolves outside ``directory`` (through a link, for
    example) are refused. The last part must not be a link, and a directory, a pipe or a larger file is not read.
    """
    max_bytes = _rec_count(max_bytes, "max_bytes", MAX_BYTES)
    if not isinstance(directory, (str, os.PathLike)) or not isinstance(name, str) or not name:
        raise RecordingError("the directory must be a path and the name a non-empty string")
    if "\x00" in name or os.path.isabs(name) or ".." in re.split(r"[\\/]", name):
        raise RecordingError("the name must be a relative path without '..'")
    try:
        base = os.path.realpath(os.fspath(directory))
        target = os.path.realpath(os.path.join(base, name))
        inside = os.path.commonpath([base, target]) == base and target != base
    except (OSError, ValueError, TypeError):
        raise RecordingError("the path could not be resolved") from None
    if not inside:
        raise RecordingError("the name resolves outside the directory")
    try:
        return read_csv_file(os.path.join(base, name), max_bytes)
    except CsvError as err:
        raise RecordingError(str(err)) from None


class SimRecordingReplayAdapter(Adapter):
    """Replays the rows of one recorded simulator run. Observe only: no entity, sensors only, no command.

    ``advance(t)`` moves the replay clock to ``t`` seconds after the first row. The observation shows the latest row at or before
    the clock, how old it is, whether the recording has ended, and whether the row is older than ``stale_after_s``.
    """

    def __init__(self, data: bytes | bytearray | str, spec: RecordingSpec, *, seed: int = 0,
                 max_bytes: int = MAX_BYTES, max_rows: int = MAX_ROWS) -> None:
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError("seed must be an integer")  # noqa: TRY004 (the other replay adapters raise ValueError here)
        parsed = parse_recording(data, spec, max_bytes=max_bytes, max_rows=max_rows)
        self._spec, self._times, self._rows, self.seed = spec, parsed.times, parsed.rows, seed
        self.idx, self.t, self.stopped = 0, 0.0, False
        raw = bytes(data) if isinstance(data, (bytes, bytearray)) else data.encode("utf-8")
        model = {"spec": spec.fingerprint(), "data": hashlib.sha256(raw).hexdigest()}
        self._model_sha = hashlib.sha256(json.dumps(model, sort_keys=True).encode()).hexdigest()

    @property
    def simulated(self) -> bool:
        return True

    def targets(self) -> list | None:
        return []  # nothing here can move

    def ended(self) -> bool:
        """True once the replay clock is past the last row."""
        return self.t > self._times[-1] + _EPS

    def observe_raw(self) -> Mapping[str, Any]:
        age = self.t - self._times[self.idx]
        sensors = [{"id": c.name, "kind": "sample", "value": v, "unit": c.unit}
                   for c, v in zip(self._spec.channels, self._rows[self.idx])]
        sensors.append({"id": AGE_ID, "kind": "timer", "value": age, "unit": "s"})
        sensors.append({"id": ENDED_ID, "kind": "flag", "value": 1.0 if self.ended() else 0.0, "unit": "1"})
        sensors.append({"id": STALE_ID, "kind": "flag", "value": 1.0 if age > self._spec.stale_after_s else 0.0, "unit": "1"})
        return {
            "source": {"adapter": "sim_recording_replay", "adapter_version": "0.0.1", "engine_version": "none",
                       "model_id": "sim_recording", "model_sha256": self._model_sha},
            "sim_time_s": self.t, "step": self.idx, "seed": self.seed, "entities": [], "sensors": sensors,
        }

    def dry_run(self, target: str, command: str, value: float, until_sim_time_s: float, max_steps: int) -> DryRun:
        raise PermissionError("this adapter is observe-only: it replays a recording and has no command")

    def apply(self, target: str, command: str, value: float) -> None:
        raise PermissionError("this adapter is observe-only: it replays a recording and has no command")

    def advance(self, to_sim_time_s: float, max_steps: int) -> bool:
        to = _rec_number(to_sim_time_s, "to_sim_time_s")
        if isinstance(max_steps, bool) or not isinstance(max_steps, int) or max_steps < 0:
            raise ValueError("max_steps must be a non-negative integer")
        if self.stopped:
            return self.t >= to - _EPS
        due = bisect.bisect_right(self._times, to + _EPS) - 1  # the latest row at or before ``to``
        if due > self.idx:
            self.idx = min(due, self.idx + max_steps)
            self.t = max(self.t, self._times[self.idx])
        if self.idx >= due:
            self.t = max(self.t, to)  # caught up: the last values hold until the next row
        return self.t >= to - _EPS

    def stop(self) -> None:
        self.stopped = True

    def clear_stop(self) -> None:
        self.stopped = False
