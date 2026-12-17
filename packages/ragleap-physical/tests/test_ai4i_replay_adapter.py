"""The AI4I fixture is invented; it uses the public source header but copies no dataset rows."""
import math

import pytest

from ragleap_physical.adapters.ai4i import AI4IReplayAdapter
from ragleap_physical.adapters.csv_replay import CsvError, read_csv_file


HEADER = (
    "UDI,Product ID,Type,Air temperature [K],Process temperature [K],Rotational speed [rpm],"
    "Torque [Nm],Tool wear [min],Machine failure,TWF,HDF,PWF,OSF,RNF"
)
SYNTHETIC = (
    "\ufeff" + HEADER + "\r\n"
    "1,M00001,M,298.0,308.0,1200,40.0,0,0,0,0,0,0,0\r\n"
    "2,M00002,L,299.0,309.0,1500,42.5,3,1,1,0,0,0,0\r\n"
)


def values(adapter):
    return {sensor["id"]: sensor["value"] for sensor in adapter.observe_raw()["sensors"]}


def test_source_header_is_normalized_and_units_are_converted():
    adapter = AI4IReplayAdapter(SYNTHETIC)
    observed = adapter.observe_raw()

    assert observed["source"]["model_id"] == "uci_ai4i_2020"
    assert observed["sim_time_s"] == 0.0
    assert values(adapter) == {
        "rotational_speed": pytest.approx(1200 * 2 * math.pi / 60),
        "torque": 40.0,
        "tool_wear": 0.0,
        "machine_failure": 0.0,
        "tool_wear_failure": 0.0,
        "heat_dissipation_failure": 0.0,
        "power_failure": 0.0,
        "overstrain_failure": 0.0,
        "random_failure": 0.0,
        "data_age_s": 0.0,
    }


def test_row_order_is_replayed_as_synthetic_time_not_source_wall_clock():
    adapter = AI4IReplayAdapter(SYNTHETIC)
    assert adapter.advance(1.0, 1) is True
    observed = values(adapter)
    assert observed["rotational_speed"] == pytest.approx(1500 * 2 * math.pi / 60)
    assert observed["torque"] == 42.5
    assert observed["tool_wear"] == 180.0
    assert observed["machine_failure"] == observed["tool_wear_failure"] == 1.0
    assert observed["data_age_s"] == 0.0
    assert adapter.observe_raw()["sim_time_s"] == 1.0


def test_replay_is_observe_only():
    adapter = AI4IReplayAdapter(SYNTHETIC)
    assert adapter.simulated is True
    assert adapter.targets() == []
    with pytest.raises(ValueError, match="observe-only"):
        adapter.apply("rotational_speed", "set_position_target", 1.0)
    with pytest.raises(ValueError, match="observe-only"):
        adapter.dry_run("rotational_speed", "set_position_target", 1.0, 1.0, 1)


def test_unknown_or_reordered_source_headers_are_refused_without_echoing_them():
    with pytest.raises(CsvError, match="expected AI4I 2020 header") as exc:
        AI4IReplayAdapter(SYNTHETIC.replace("Product ID", "Private Label"))
    assert "Private Label" not in str(exc.value)

    reordered = HEADER.replace("UDI,Product ID", "Product ID,UDI")
    with pytest.raises(CsvError, match="expected AI4I 2020 header"):
        AI4IReplayAdapter(SYNTHETIC.replace(HEADER, reordered))


def test_existing_csv_file_reader_applies_the_strict_size_cap(tmp_path):
    path = tmp_path / "ai4i.csv"
    # Write the exact CRLF bytes on every platform; Windows text mode would
    # translate the existing \r\n sequences a second time.
    path.write_bytes(SYNTHETIC.encode("utf-8"))
    assert AI4IReplayAdapter(read_csv_file(path)).observe_raw()["step"] == 0
    with pytest.raises(CsvError, match="data is larger"):
        AI4IReplayAdapter(SYNTHETIC, max_bytes=len(SYNTHETIC.encode("utf-8")) - 1)
