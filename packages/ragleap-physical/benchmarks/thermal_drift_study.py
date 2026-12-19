"""Small deterministic study of an invented additive thermal-drift term."""
from __future__ import annotations

from ragleap_physical import Bridge, Capability, Envelope, EnvelopeViolation, ExpectedOutcome
from ragleap_physical.adapters import FakeMachineToolAdapter

SEEDS = range(1, 6)
DRIFT_RATES = (0.0, 0.08, 0.2, 0.5, 1.0)
PARTS = 150
MEASURE_EVERY = 5
CORRECTION_THRESHOLD_UM = 3.0
MAX_CORRECTION_UM = 4.0


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def _bridge(adapter: FakeMachineToolAdapter, clock: Clock) -> Bridge:
    config = {
        "envelope_version": 0,
        "allowed_commands": ["set_tool_offset"],
        "targets": {"tool_1": {"offset_min": -60.0, "offset_max": 60.0, "step_max": 4.0, "min_gap_s": 5.0}},
        "episode": {"max_sim_time_s": 100_000, "max_steps": 1_000_000},
        "rate": {"max_commands_per_s": 5},
        "on_violation": "reject",
    }
    return Bridge(adapter, Envelope(config), org_id="org_demo", max_capability=Capability.CONTROL,
                  clock=clock, max_pending=1000)


def run_case(*, seed: int, drift_rate: float, correct: bool) -> dict[str, int]:
    """Run the same approved offset controller with one invented drift rate."""
    adapter = FakeMachineToolAdapter(seed=seed, thermal_drift_um_per_part=drift_rate)
    clock = Clock()
    bridge = _bridge(adapter, clock)
    refused = 0
    while adapter.t < PARTS:
        before = adapter.t
        next_reading = (int(adapter.t) // MEASURE_EVERY + 1) * MEASURE_EVERY
        adapter.advance(next_reading, 1000)
        clock.t += adapter.t - before
        if not correct:
            continue
        observation = bridge.observe()
        sensors = {sensor.id: sensor.value for sensor in observation.sensors}
        if sensors["measurement_age"] == 0 and abs(sensors["measured_error"]) > CORRECTION_THRESHOLD_UM:
            step = max(-MAX_CORRECTION_UM, min(MAX_CORRECTION_UM, sensors["measured_error"]))
            value = observation.entity("tool_1").pos + step
            try:
                proposal = bridge.propose(
                    requested_by="employee:quality",
                    target="tool_1",
                    command="set_tool_offset",
                    value=value,
                    unit="um",
                    expected_outcome=ExpectedOutcome(
                        "tool_1", "pos", value - 0.01, value + 0.01, "um", observation.sim_time_s + 1.0
                    ),
                )
                bridge.approve(proposal, "person:alice")
                bridge.apply(proposal)
            except EnvelopeViolation:
                refused += 1
    return {"scrap": adapter.scrap, "applied": len(adapter.applied), "refused": refused}


def run_study() -> dict[tuple[float, bool], int]:
    """Return total scrap counts for each drift rate, with and without correction."""
    result: dict[tuple[float, bool], int] = {}
    for rate in DRIFT_RATES:
        for correct in (False, True):
            result[(rate, correct)] = sum(
                run_case(seed=seed, drift_rate=rate, correct=correct)["scrap"] for seed in SEEDS
            )
    return result


def main() -> None:
    import sys

    results = run_study()
    print("Invented thermal drift; CPython", sys.version.split()[0])
    print("Five seeds (1-5), 150 parts each; lower scrap is better")
    print("drift_um_per_part | no_correction_scrap | approved_controller_scrap")
    for rate in DRIFT_RATES:
        print("%16.2f | %19d | %24d" % (rate, results[(rate, False)], results[(rate, True)]))


if __name__ == "__main__":
    main()
