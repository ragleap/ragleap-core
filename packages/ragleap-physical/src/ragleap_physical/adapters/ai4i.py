"""Observe-only replay for the UCI AI4I 2020 predictive-maintenance CSV."""
from __future__ import annotations

import math
from typing import Any, Mapping, Union

from .csv_replay import Column, CsvError, CsvSpec, FakeCsvReplayAdapter, MAX_BYTES, MAX_ROWS


_SOURCE_HEADER = (
    "UDI,Product ID,Type,Air temperature [K],Process temperature [K],Rotational speed [rpm],"
    "Torque [Nm],Tool wear [min],Machine failure,TWF,HDF,PWF,OSF,RNF"
)
_REPLAY_HEADER = (
    "udi,product_id,product_type,air_temperature_k,process_temperature_k,rotational_speed_rpm,"
    "torque_nm,tool_wear_min,machine_failure,twf,hdf,pwf,osf,rnf"
)

# UDI is an ordered row identifier, not a source timestamp. One UDI step becomes one
# synthetic replay second. The temperatures and categorical labels are intentionally ignored.
AI4I_SPEC = CsvSpec(
    time_column="udi",
    columns=(
        Column("rotational_speed_rpm", "rotational_speed", "rad/s", 0.0, 400.0, 2.0 * math.pi / 60.0),
        Column("torque_nm", "torque", "N*m", 0.0, 100.0),
        Column("tool_wear_min", "tool_wear", "s", 0.0, 18_000.0, 60.0),
        Column("machine_failure", "machine_failure", "1", 0.0, 1.0),
        Column("twf", "tool_wear_failure", "1", 0.0, 1.0),
        Column("hdf", "heat_dissipation_failure", "1", 0.0, 1.0),
        Column("pwf", "power_failure", "1", 0.0, 1.0),
        Column("osf", "overstrain_failure", "1", 0.0, 1.0),
        Column("rnf", "random_failure", "1", 0.0, 1.0),
    ),
    time_scale=1.0,
    ignore=("product_id", "product_type", "air_temperature_k", "process_temperature_k"),
)


def _normalize_header(data: Union[bytes, bytearray, str], max_bytes: int) -> bytes:
    """Replace only the known source header so the strict shared CSV parser can validate it."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or not 1 <= max_bytes <= MAX_BYTES:
        raise CsvError(f"max_bytes must be an integer from 1 to {MAX_BYTES}")
    if isinstance(data, (bytes, bytearray, str)) and len(data) > max_bytes:  # before any copy
        raise CsvError(f"the data is larger than {max_bytes} bytes")
    if isinstance(data, (bytes, bytearray)):
        raw = bytes(data)
    elif isinstance(data, str):
        try:
            raw = data.encode("utf-8")
        except UnicodeEncodeError:
            raise CsvError("the data is not valid text") from None
    else:
        raise CsvError("the data must be bytes or text")
    if len(raw) > max_bytes:
        raise CsvError(f"the data is larger than {max_bytes} bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise CsvError("the data is not UTF-8") from None

    bom = "\ufeff" if text.startswith("\ufeff") else ""
    if bom:
        text = text[1:]
    header, separator, body = text.partition("\n")
    if header.endswith("\r"):
        header = header[:-1]
    if header != _SOURCE_HEADER:
        raise CsvError("the data does not have the expected AI4I 2020 header")
    return (bom + _REPLAY_HEADER + (separator + body if separator else "")).encode("utf-8")


class AI4IReplayAdapter(FakeCsvReplayAdapter):
    """Replay a local AI4I CSV as simulated observations; this adapter cannot control anything."""

    def __init__(
        self,
        data: Union[bytes, bytearray, str],
        *,
        seed: int = 0,
        max_bytes: int = MAX_BYTES,
        max_rows: int = MAX_ROWS,
    ) -> None:
        super().__init__(_normalize_header(data, max_bytes), AI4I_SPEC, seed=seed, max_bytes=max_bytes, max_rows=max_rows)

    def observe_raw(self) -> Mapping[str, Any]:
        raw = dict(super().observe_raw())
        source = dict(raw["source"])
        source["adapter"] = "ai4i_csv_replay"
        source["model_id"] = "uci_ai4i_2020"
        raw["source"] = source
        return raw
