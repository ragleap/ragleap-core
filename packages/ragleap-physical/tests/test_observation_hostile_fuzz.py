"""Deterministic standard-library fuzzing of untrusted observation payloads."""
import random

import pytest

from ragleap_physical.errors import ValidationError
from ragleap_physical.observation import MAX_ENTITIES, MAX_SENSORS, READ_LIMIT, Observation


SOURCE = {
    "adapter": "fake",
    "adapter_version": "1",
    "engine_version": "none",
    "model_id": "fuzz_model",
    "model_sha256": "abc123",
}
ORG_ID = "org_demo"
OBSERVATION_ID = "obs_000001"


def entity(identifier="e1", **overrides):
    item = {
        "id": identifier,
        "kind": "joint",
        "pos": 0.5,
        "vel": 0.0,
        "pos_unit": "rad",
        "vel_unit": "rad/s",
    }
    item.update(overrides)
    return item


def sensor(identifier="s1", **overrides):
    item = {"id": identifier, "kind": "temperature", "value": 20.0, "unit": "1"}
    item.update(overrides)
    return item


def nested_value(depth):
    value = "leaf"
    for _ in range(depth):
        value = [value]
    return value


def assert_bounded_observation(raw):
    try:
        observation = Observation.from_raw(raw, org_id=ORG_ID, observation_id=OBSERVATION_ID)
    except ValidationError:
        return
    except Exception as exc:
        pytest.fail(f"untrusted input raised {type(exc).__name__}, not ValidationError: {exc!r}")

    assert len(observation.entities) <= MAX_ENTITIES
    assert len(observation.sensors) <= MAX_SENSORS
    assert observation.dropped >= 0
    assert isinstance(observation.truncated, bool)
    assert len({item.id for item in observation.entities}) == len(observation.entities)
    assert len({item.id for item in observation.sensors}) == len(observation.sensors)

    rendered = observation.to_dict()
    assert len(rendered["entities"]) <= MAX_ENTITIES
    assert len(rendered["sensors"]) <= MAX_SENSORS
    assert len(rendered["source"]) == len(SOURCE)


def test_seeded_hostile_payloads_fail_cleanly_or_stay_within_observation_limits():
    rng = random.Random(0x1119)
    huge_integer = 10**400
    long_text = "x" * 4096
    deep = nested_value(2_000)

    # Pin the important hostile classes as well as varying their placement below.
    duplicate = {"source": SOURCE, "step": 0, "seed": 0, "sim_time_s": 0.0,
                 "entities": [entity("same"), entity("same")], "sensors": [sensor()]}
    duplicate_observation = Observation.from_raw(duplicate, org_id=ORG_ID, observation_id=OBSERVATION_ID)
    assert duplicate_observation.entities == ()
    assert duplicate_observation.dropped == 2
    assert_bounded_observation(duplicate)
    oversized = {"source": SOURCE, "step": 0, "seed": 0, "sim_time_s": 0.0,
                 "entities": [entity(f"e{i}") for i in range(MAX_ENTITIES + 8)],
                 "sensors": [sensor(f"s{i}") for i in range(MAX_SENSORS + 8)]}
    assert_bounded_observation(oversized)
    oversized_observation = Observation.from_raw(oversized, org_id=ORG_ID, observation_id=OBSERVATION_ID)
    assert oversized_observation.truncated
    assert len(oversized_observation.entities) == MAX_ENTITIES
    assert len(oversized_observation.sensors) == MAX_SENSORS

    read_capped = {"source": SOURCE, "step": 0, "seed": 0, "sim_time_s": 0.0,
                   "entities": [None] * (READ_LIMIT + 1), "sensors": [None] * (READ_LIMIT + 1)}
    capped_observation = Observation.from_raw(read_capped, org_id=ORG_ID, observation_id=OBSERVATION_ID)
    assert capped_observation.truncated
    assert capped_observation.dropped == READ_LIMIT * 2

    odd_values = [None, True, [], {}, 1.25, float("nan"), float("inf"), -huge_integer, long_text, deep]
    raw_roots = [None, [], "not-a-mapping", 17, {"unexpected": "shape"}]
    entity_values = [
        entity(),
        entity(huge_integer),
        entity("long", kind=long_text),
        entity("nested", pos=deep),
        entity("bad_unit", pos_unit={"unit": "rad"}),
        "not-an-entity",
        None,
        {},
        [deep],
    ]
    sensor_values = [
        sensor(),
        sensor(huge_integer),
        sensor("long", kind=long_text),
        sensor("nested", value=deep),
        sensor("bad_unit", unit=["N"]),
        "not-a-sensor",
        None,
        {},
        [deep],
    ]

    for iteration in range(256):
        if iteration % 17 == 0:
            assert_bounded_observation(rng.choice(raw_roots))
            continue

        source = dict(SOURCE)
        if iteration % 7 == 0:
            source[rng.choice(list(SOURCE))] = rng.choice(odd_values)
        raw = {
            "source": source if iteration % 11 else rng.choice(odd_values),
            "step": rng.choice([iteration, 0, -1, True, "1", huge_integer]),
            "seed": rng.choice([iteration, 0, False, "seed", huge_integer]),
            "sim_time_s": rng.choice([float(iteration), 0.0, -1.0, float("nan"), huge_integer]),
            "entities": rng.choice([
                [rng.choice(entity_values) for _ in range(rng.randrange(0, 40))],
                tuple(rng.choice(entity_values) for _ in range(rng.randrange(0, 40))),
                rng.choice(odd_values),
                [entity(f"e{n}") for n in range(READ_LIMIT + 4)] if iteration % 13 == 0 else [],
            ]),
            "sensors": rng.choice([
                [rng.choice(sensor_values) for _ in range(rng.randrange(0, 40))],
                tuple(rng.choice(sensor_values) for _ in range(rng.randrange(0, 40))),
                rng.choice(odd_values),
            ]),
            "ignored_nested_data": deep if iteration % 3 == 0 else long_text,
        }
        assert_bounded_observation(raw)
