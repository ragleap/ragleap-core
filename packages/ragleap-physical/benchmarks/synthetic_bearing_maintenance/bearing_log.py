"""Invented bearing-maintenance logs, simulation only. AI-assisted, MIT.

Adapted from our issue #1151 feasibility prototype, not a real machine model.
"""
from dataclasses import dataclass
from random import Random
from typing import Sequence

STEPS = 120
HORIZON = 5
SCENARIOS = ("healthy", "wear", "load_shift", "sensor_spike", "weak_wear")


@dataclass(frozen=True)
class Sample:
    t_s: int
    vibration_m_s: float
    load: float


@dataclass(frozen=True)
class Evaluation:
    t_s: int
    wear: float
    maintenance: bool
    positive: bool | None


def generate(seed: int, scenario: str) -> tuple[tuple[Sample, ...], tuple[Evaluation, ...]]:
    """Return telemetry and a separate evaluation record for each sample.

    Every parameter is invented. Labels use current/future latent wear and
    are unavailable to a predictor. The last five labels are unknown.
    """
    if type(seed) is not int or not 0 <= seed <= 2**32 - 1:
        raise ValueError("seed outside allowed range")
    if scenario not in SCENARIOS:
        raise ValueError("unknown scenario")
    rng = Random(seed)
    onset = rng.randint(20, 35)
    samples, wear_values = [], []
    for i in range(STEPS):
        load = 0.4 + rng.uniform(-0.08, 0.08)
        if scenario in ("load_shift", "weak_wear") and 45 <= i < 95:
            load += 0.4
        wear = min(1.0, max(0.0, (i - onset) * 0.022)) if scenario in ("wear", "weak_wear") and i < 95 else 0.0
        sensitivity = 0.003 if scenario == "weak_wear" else 0.009
        signal = 0.002 + 0.006 * load + sensitivity * wear + rng.gauss(0, 0.0007)
        if scenario == "sensor_spike" and i in (35, 70, 71):
            signal += 0.014
        samples.append(Sample(i * 60, round(max(0.0, signal), 8), round(load, 8)))
        wear_values.append(wear)
    evaluation = tuple(
        Evaluation(i * 60, wear, i == 95 and scenario in ("wear", "weak_wear"),
                   any(v >= 0.65 for v in wear_values[i:i + HORIZON + 1]) if i + HORIZON < STEPS else None)
        for i, wear in enumerate(wear_values)
    )
    return tuple(samples), evaluation


def telemetry_csv(rows: Sequence[Sample]) -> bytes:
    """Serialize only typed telemetry. No evaluation data or ignored columns."""
    if not isinstance(rows, Sequence):
        raise ValueError("telemetry must be a sequence")
    if not 1 <= len(rows) <= STEPS:
        raise ValueError("row count outside allowed range")
    last = -1
    output = ["t_s,vibration_m_s,load"]
    for row in rows:
        if type(row) is not Sample:
            raise ValueError("only telemetry samples are accepted")
        if type(row.t_s) is not int or not last < row.t_s <= (STEPS - 1) * 60:
            raise ValueError("invalid time")
        if type(row.vibration_m_s) not in (int, float) or not 0 <= row.vibration_m_s <= 0.1:
            raise ValueError("invalid vibration")
        if type(row.load) not in (int, float) or not 0 <= row.load <= 1:
            raise ValueError("invalid load")
        output.append(f"{row.t_s},{row.vibration_m_s:.8f},{row.load:.8f}")
        last = row.t_s
    return ("\n".join(output) + "\n").encode("ascii")


def make_replay(telemetry: bytes):
    """Reuse the upstream observe-only adapter; no new CSV parser or write path."""
    from ragleap_physical.adapters.csv_replay import Column, CsvSpec, FakeCsvReplayAdapter

    spec = CsvSpec("t_s", (
        Column("vibration_m_s", "vibration", "m/s", 0.0, 0.1),
        Column("load", "load", "1", 0.0, 1.0),
    ))
    return FakeCsvReplayAdapter(telemetry, spec, max_rows=STEPS)
