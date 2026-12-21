# Simulator recording replay (observe only)

`adapters/sim_recording.py` holds `SimRecordingReplayAdapter`. It replays a recorded simulator run, for example joint data you exported from a ROS 2 or Gazebo simulation, as observations. Pre-alpha, simulation only. It needs the standard library only. There is no ROS import, no network code and no robot behind it.

The adapter is observe-only. `targets()` is empty, and `apply()` and `dry_run()` refuse with `PermissionError`. It is meant for the Observe level of the capability model. Even a Control-level bridge cannot change anything through it.

How it relates to the other replay adapters:

- `FakeCsvReplayAdapter` ([guide](csv-replay-adapter.md)) replays a CSV file with a declared header. If your export is already CSV with one time column, use it.
- `FakeMessageFeedAdapter` ([guide](message-feed-adapter.md)) replays one value per line, each on its own topic, at its own time.
- This adapter replays rows that hold every channel at one time, checks that the recording names the same channels and units as your declaration, and says when the recording has ended or its data is stale.

## The format

JSON Lines. The first line names every channel and its unit. Each later line is one row: a time `t` in seconds and one number per channel.

```text
{"channels": {"joint_1.position": "rad", "joint_1.velocity": "rad/s"}}
{"t": 12.0, "values": {"joint_1.position": 0.0, "joint_1.velocity": 0.0}}
{"t": 12.25, "values": {"joint_1.position": 0.1, "joint_1.velocity": 0.4}}
```

Your `RecordingSpec` is the authority, not the file. It declares each channel's name, unit, value range and an optional scale, and the time after which a row counts as stale. A channel becomes a sensor with the same name. Units are the ones the observation accepts (`rad`, `rad/s`, `m`, `m/s`, `N`, `N*m`, `s`, `kg`, `1`, `um`, `W`, `kWh`). Use `scale` to convert, for example `0.001` when the recording counts millimetres and you declare `m`.

## An example

The rows below are invented.

```python
import json
from pathlib import Path

from ragleap_physical import Bridge, Capability, Envelope
from ragleap_physical.adapters.sim_recording import Channel, RecordingSpec, SimRecordingReplayAdapter, read_recording

NOMINAL = {
    "envelope_version": 0, "allowed_commands": ["set_position_target"],
    "targets": {"nominal": {"pos_min": -1.0, "pos_max": 1.0, "vel_max": 1.0, "force_max": 1.0}},
    "rate": {"max_commands_per_s": 1}, "episode": {"max_sim_time_s": 60, "max_steps": 1000},
    "on_violation": "reject",
}
SPEC = RecordingSpec(
    [Channel("joint_1.position", "rad", -3.2, 3.2), Channel("joint_1.velocity", "rad/s", -10.0, 10.0)],
    stale_after_s=0.5,
)

rows = [{"channels": {"joint_1.position": "rad", "joint_1.velocity": "rad/s"}},
        {"t": 12.0, "values": {"joint_1.position": 0.0, "joint_1.velocity": 0.0}},
        {"t": 12.25, "values": {"joint_1.position": 0.1, "joint_1.velocity": 0.4}},
        {"t": 13.0, "values": {"joint_1.position": 0.4, "joint_1.velocity": 0.4}}]
Path("recordings").mkdir(exist_ok=True)
Path("recordings/run1.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))

adapter = SimRecordingReplayAdapter(read_recording("recordings", "run1.jsonl"), SPEC)
bridge = Bridge(adapter, Envelope(NOMINAL), org_id="org_demo", max_capability=Capability.OBSERVE)
adapter.advance(0.3, 100)  # 0.3 s after the first row: the row at 0.25 s is shown
print({s.id: round(s.value, 6) for s in bridge.observe().sensors})
adapter.advance(5.0, 100)  # past the last row: the last values hold
print({s.id: round(s.value, 6) for s in bridge.observe().sensors})
```

It prints:

```text
{'joint_1.position': 0.1, 'joint_1.velocity': 0.4, 'data_age_s': 0.05, 'recording_ended': 0.0, 'data_stale': 0.0}
{'joint_1.position': 0.4, 'joint_1.velocity': 0.4, 'data_age_s': 4.0, 'recording_ended': 1.0, 'data_stale': 1.0}
```

The envelope above limits nothing, because the adapter has no target. The guard is the Observe level: the bridge refuses to propose anything.

## Time, the end of the recording and stale data

- Replay time is `t` relative to the first row. The replay starts on the first row.
- `advance(t, max_steps)` moves the replay clock to `t` seconds after the first row. It shows the latest row at or before the clock, and replays at most `max_steps` rows in one call. The clock never goes back. Replay follows the simulated clock only: nothing waits for real time.
- `data_age_s` is how old the shown row is.
- After the last row the last values hold, `recording_ended` becomes 1 and `data_age_s` keeps growing. `recording_ended` is 0 while the clock is on the last row.
- `data_stale` is 1 when the shown row is older than `stale_after_s` (default 1 s). A row exactly that old is not stale.
- `stop()` holds the replay: `advance()` does nothing until `clear_stop()`.
- The names `data_age_s`, `recording_ended` and `data_stale` are reserved and cannot be channel names.

## What the parser refuses

The recording is untrusted. It is checked as a whole before the first row is replayed, and a recording that fails any check is refused with `RecordingError` (a `CsvError`, so a `ValueError`).

- **Declared channels only.** The header must name exactly the declared channels. An unknown channel, a missing channel and a unit that differs from the declared unit are refused. Each row's `values` must hold every declared channel and nothing else.
- **Exact shape.** The header has only the key `channels`. A row has only the keys `t` and `values`, and `values` is a flat object. Repeated keys, at either level, are refused.
- **Plain numbers.** Values and `t` are JSON numbers. `NaN`, `Infinity`, numbers that overflow to infinity, booleans, null, text, lists and nested objects are refused. A number's text has at most 32 characters, so a huge integer is refused before it is converted.
- **Declared ranges.** Every value, after scaling, must lie between its declared minimum and maximum.
- **Time moves forward.** `t` must strictly increase, its size is at most 1e12 seconds, and a recording spans at most 10,000,000 seconds.
- **Plain text.** Printable ASCII only, lines end with `\n` or `\r\n`, and there is no blank line.
- **Caps that the caller cannot raise.** At most 5,000,000 bytes, 100,000 rows, 64 channels, 48 characters per channel name and 8,192 characters per line. A caller may ask for lower byte and row caps. The widest allowed row (64 channels, each with a 48-character name and a 32-character number) fits under the line cap; a test checks it.
- **Messages never repeat file text.** An error names the line number and the declared channel name, nothing else.

## Reading a file

`read_recording(directory, name)` reads the file `name` inside `directory`. An absolute name, a `..` part, and a name that resolves outside the directory (through a link, for example) are refused. The last part must not be a link, and a directory, a pipe or a file above the byte cap is not read. The adapter itself never opens a path.

## From a ROS 2 bag or a Gazebo log: [unverified]

This adapter does not read ROS 2 bags (MCAP or sqlite3) or Gazebo logs. Reading them needs ROS libraries, and this package has no dependency on them. You export the topics you want with a tool you run yourself, then write the rows in the format above.

[unverified] One way, not tried here: play the bag with `ros2 bag play`, record the topics you need with `ros2 topic echo --csv`, then convert the CSV to JSON Lines with a short script of your own. Pick the fields you need (for example one entry of `position` in `sensor_msgs/msg/JointState`), give each a channel name, and merge them onto one time base. This package has no such converter, and no export from a real bag or Gazebo log has been tested with it. The command names come from memory of the ROS 2 tools; check them against the documentation of your ROS 2 release.

## What it does not cover

- ROS 2 bags (MCAP or sqlite3), Gazebo logs and any other binary or ROS message format.
- TF frames, transforms, coordinate frames and timestamps from message headers.
- Message types other than scalar numbers: no strings, arrays, images, point clouds or poses as one value.
- Units outside the list above (for example degrees or kelvin), except through a scale into an accepted unit.
- Channels sampled at different rates in one recording. Every row must hold every channel; resample first, outside this package.
- Any real-time pacing. Replay moves only when `advance()` is called.
- Any control. There is no command, no target and no write path.
- What a number means. The adapter checks no physics beyond the declared ranges.
- Any real robot, machine or simulator run. Every recording in the tests is invented.

## Versions

Written and tested on macOS (arm64) with Python 3.12.13 and 3.10.20, using only the standard library. No ROS 2 or Gazebo installation was used or needed.

AI-assisted: the adapter, its tests and this guide were written with the help of an AI model and checked by the contributor.
