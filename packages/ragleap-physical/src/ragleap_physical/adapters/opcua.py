"""Replay normalized, recorded OPC UA-style values. This is not a protocol client."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Mapping

from ..errors import ValidationError
from ..observation import finite, ident, unit
from .base import Adapter, DryRun

MAX_BYTES = 128 * 1024
MAX_FRAMES = 256
MAX_READINGS = 128
MAX_MAPPED = 64
_META_IDS = {"skipped_items", "data_age_s"}


@dataclass(frozen=True)
class OPCUAItem:
    """Local name and unit for a recorded node. The input does not set these."""

    sensor_id: str
    unit: str


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("recording has a duplicate JSON key")
        result[key] = value
    return result


def _no_constant(_value):
    raise ValueError("recording contains a non-JSON number")


class MockOPCUAObserveAdapter(Adapter):
    """Replay one bounded JSON recording without network, writes or commands.

    Each frame contains a relative `time_s` and a list of `readings` with
    `node_id`, normalized `status` and numeric `value`. Only allowlisted
    nodes with status `Good` and finite values appear in observations.
    """

    def __init__(self, recording: bytes | str, items: Mapping[str, OPCUAItem], *, seed: int = 0):
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError("seed must be an integer")
        if not isinstance(items, Mapping) or not 1 <= len(items) <= MAX_MAPPED:
            raise ValueError(f"items must map 1 to {MAX_MAPPED} node IDs")
        ids = set(_META_IDS)
        for mapped_node, item in items.items():
            if not isinstance(mapped_node, str) or not 1 <= len(mapped_node) <= 128 or not isinstance(item, OPCUAItem):
                raise ValueError("invalid node mapping")
            key = ident(item.sensor_id, "sensor_id")
            unit(item.unit)
            if key in ids:
                raise ValueError("sensor IDs must be unique and not reserved")
            ids.add(key)

        if not isinstance(recording, (bytes, str)) or len(recording) > MAX_BYTES:
            raise ValueError("recording must be UTF-8 bytes or text within the size limit")
        try:
            data = recording.encode("utf-8") if isinstance(recording, str) else recording
            if len(data) > MAX_BYTES:
                raise ValueError("recording is too large")
            frames = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_no_constant)
        except (UnicodeError, RecursionError, json.JSONDecodeError):
            raise ValueError("recording is not a valid UTF-8 JSON document") from None
        if not isinstance(frames, list) or not 1 <= len(frames) <= MAX_FRAMES:
            raise ValueError(f"recording must have 1 to {MAX_FRAMES} frames")

        self._frames = []
        self._items = dict(items)
        self.seed = seed
        previous = None
        for frame in frames:
            if not isinstance(frame, dict):
                raise ValueError("each frame must be an object")
            time_s = finite(frame.get("time_s"), "time_s")
            if not 0 <= time_s <= 1e9 or (previous is None and time_s != 0) or (
                previous is not None and time_s <= previous
            ):
                raise ValueError("frame times must start at zero and strictly increase up to 1e9")
            previous = time_s
            readings = frame.get("readings")
            if not isinstance(readings, list) or len(readings) > MAX_READINGS:
                raise ValueError(f"each frame must have at most {MAX_READINGS} readings")
            values: dict[str, float] = {}
            seen = set()
            skipped = 0
            for reading in readings:
                node_id = reading.get("node_id") if isinstance(reading, dict) else None
                if not isinstance(node_id, str) or node_id not in self._items:
                    skipped += 1
                    continue
                node = node_id
                if node in seen:
                    if node in values:
                        values.pop(node)
                        skipped += 1
                    skipped += 1
                    continue
                seen.add(node)
                if reading.get("status") != "Good":
                    skipped += 1
                    continue
                try:
                    values[node] = finite(reading.get("value"), "value")
                except ValidationError:
                    skipped += 1
            self._frames.append((time_s, values, skipped))

        mapping = {k: [v.sensor_id, v.unit] for k, v in self._items.items()}
        spec = [hashlib.sha256(data).hexdigest(), mapping]
        self._model_sha = hashlib.sha256(json.dumps(spec, sort_keys=True).encode("utf-8")).hexdigest()
        self._idx = 0
        self._time = 0.0
        self._stopped = False

    @property
    def simulated(self) -> bool:
        return True

    def targets(self) -> list:
        return []

    def observe_raw(self) -> Mapping[str, Any]:
        time_s, values, skipped = self._frames[self._idx]
        sensors = [
            {"id": item.sensor_id, "kind": "sample", "value": values[node], "unit": item.unit}
            for node, item in sorted(self._items.items(), key=lambda pair: pair[1].sensor_id)
            if node in values
        ]
        sensors.extend([
            {"id": "skipped_items", "kind": "count", "value": skipped, "unit": "1"},
            {"id": "data_age_s", "kind": "timer", "value": self._time - time_s, "unit": "s"},
        ])
        return {
            "source": {"adapter": "fake", "adapter_version": "0.0.1", "engine_version": "none",
                       "model_id": "opcua_replay", "model_sha256": self._model_sha},
            "sim_time_s": self._time, "step": self._idx, "seed": self.seed, "entities": [], "sensors": sensors,
        }

    def dry_run(self, target: str, command: str, value: float, until_sim_time_s: float, max_steps: int) -> DryRun:
        raise ValueError("this adapter is observe-only: it has no command")

    def apply(self, target: str, command: str, value: float) -> None:
        raise ValueError("this adapter is observe-only: it has no command")

    def advance(self, to_sim_time_s: float, max_steps: int) -> bool:
        time_s = finite(to_sim_time_s, "to_sim_time_s")
        if time_s < 0 or isinstance(max_steps, bool) or not isinstance(max_steps, int) or max_steps < 0:
            raise ValueError("advance requires non-negative time and a non-negative integer step budget")
        moved = 0
        while self._idx + 1 < len(self._frames) and self._frames[self._idx + 1][0] <= time_s:
            if self._stopped or moved == max_steps:
                return False
            self._idx += 1
            self._time = self._frames[self._idx][0]
            moved += 1
        if not self._stopped:
            self._time = max(self._time, time_s)
        return self._time >= time_s

    def stop(self) -> None:
        self._stopped = True

    def clear_stop(self) -> None:
        self._stopped = False
