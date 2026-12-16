import json

import pytest

from ragleap_physical.adapters import opcua
from ragleap_physical.adapters.opcua import MockOPCUAObserveAdapter, OPCUAItem
from ragleap_physical.observation import Observation

NODE = "ns=2;s=plant.pressure"
ITEMS = {NODE: OPCUAItem("pressure", "1")}


def reading(value=1, *, node=NODE, status="Good"):
    return {"node_id": node, "status": status, "value": value}


def frame(time_s=0, readings=None):
    return {"time_s": time_s, "readings": readings if readings is not None else [reading()]}


def observe(adapter):
    return {
        sensor.id: sensor.value
        for sensor in Observation.from_raw(adapter.observe_raw(), org_id="org", observation_id="obs").sensors
    }


def test_recording_holds_then_replays_readings_and_never_accepts_commands():
    encoded = json.dumps([frame(), frame(2, [reading(3)]), frame(4, [reading(8)])])
    a = MockOPCUAObserveAdapter(encoded, ITEMS)
    assert a.simulated and a.targets() == []
    assert observe(a) == {"pressure": 1, "skipped_items": 0, "data_age_s": 0}
    assert a.advance(1, 0)
    assert observe(a)["data_age_s"] == 1
    assert not a.advance(4, 1)
    assert observe(a)["pressure"] == 3
    a.stop()
    assert not a.advance(4, 1)
    assert observe(a)["pressure"] == 3
    a.clear_stop()
    assert a.advance(4, 1)
    assert observe(a)["pressure"] == 8
    assert a.observe_raw()["source"] == MockOPCUAObserveAdapter(encoded.encode(), ITEMS).observe_raw()["source"]
    with pytest.raises(ValueError, match="observe-only"):
        a.apply("pressure", "write", 0)
    with pytest.raises(ValueError, match="observe-only"):
        a.dry_run("pressure", "write", 0, 1, 1)


@pytest.mark.parametrize("value", [True, None, "123", {"engineering": 3}])
def test_bad_values_and_unknown_nodes_do_not_become_sensors(value):
    a = MockOPCUAObserveAdapter(json.dumps([frame(readings=[
        reading(value), reading(2, node="ns=2;s=unmapped"),
    ])]), ITEMS)
    assert observe(a) == {"skipped_items": 2, "data_age_s": 0}


@pytest.mark.parametrize("readings", [
    [reading(status="Uncertain")],
    [reading(status="Bad")],
    [reading(), reading(2)],
    [reading(status="Bad"), reading()],
])
def test_bad_quality_and_duplicate_nodes_are_omitted(readings):
    a = MockOPCUAObserveAdapter(json.dumps([frame(readings=readings)]), ITEMS)
    assert observe(a) == {"skipped_items": len(readings), "data_age_s": 0}


@pytest.mark.parametrize("frames", [[frame(1)], [frame(), frame()], [frame(), frame(2), frame(1)]])
def test_time_must_start_at_zero_and_strictly_increase(frames):
    with pytest.raises(ValueError, match="frame times"):
        MockOPCUAObserveAdapter(json.dumps(frames), ITEMS)


@pytest.mark.parametrize("document", [b"\xff", "[]", "[[]]", '[{"time_s":0,"time_s":1,"readings":[]}]',
                                      '[{"time_s":0,"readings":[NaN]}]', "[" * 2000 + "]" * 2000])
def test_malformed_recording_is_rejected(document):
    with pytest.raises(ValueError):
        MockOPCUAObserveAdapter(document, ITEMS)


def test_numeric_overflow_does_not_leak_into_observation():
    message = '[{"time_s":0,"readings":[{"node_id":"ns=2;s=plant.pressure","status":"Good","value":1e999}]}]'
    assert observe(MockOPCUAObserveAdapter(message, ITEMS)) == {"skipped_items": 1, "data_age_s": 0}


def test_limits_on_bytes_frames_readings_and_mapping(monkeypatch):
    with pytest.raises(ValueError, match="size limit"):
        MockOPCUAObserveAdapter(b" " * (opcua.MAX_BYTES + 1), ITEMS)
    text = json.dumps([frame()]) + ("\u3000" * 20)
    with monkeypatch.context() as m:
        m.setattr(opcua, "MAX_BYTES", len(text))
        with pytest.raises(ValueError, match="too large"):
            MockOPCUAObserveAdapter(text, ITEMS)
    monkeypatch.setattr(opcua, "MAX_FRAMES", 1)
    with pytest.raises(ValueError, match="frames"):
        MockOPCUAObserveAdapter(json.dumps([frame(), frame(1)]), ITEMS)
    monkeypatch.setattr(opcua, "MAX_READINGS", 1)
    with pytest.raises(ValueError, match="readings"):
        MockOPCUAObserveAdapter(json.dumps([frame(readings=[reading(), reading()])]), ITEMS)
    monkeypatch.setattr(opcua, "MAX_MAPPED", 1)
    with pytest.raises(ValueError, match="map"):
        MockOPCUAObserveAdapter(json.dumps([frame()]), {**ITEMS, "other": OPCUAItem("other", "1")})


def test_sensor_ids_must_be_local_unique_and_units_supported():
    for items in (
        {NODE: OPCUAItem("skipped_items", "1")},
        {**ITEMS, "other": OPCUAItem("pressure", "1")},
        {NODE: OPCUAItem("pressure\n", "1")},
        {NODE: OPCUAItem("pressure", "unsupported")},
    ):
        with pytest.raises(ValueError):
            MockOPCUAObserveAdapter(json.dumps([frame()]), items)
