"""Oversized integer inputs use the energy adapter's documented validation errors."""

import pytest

from ragleap_physical.adapters.energy import FakeEnergySiteAdapter, MeterSpec
from ragleap_physical.errors import ValidationError


def test_advance_rejects_integer_above_float_range_without_mutating_state():
    adapter = FakeEnergySiteAdapter()

    with pytest.raises(ValidationError, match="to_sim_time_s"):
        adapter.advance(10**400, 1)

    assert (adapter.t, adapter.steps) == (0.0, 0)


def test_step_duration_rejects_integer_above_float_range_as_configuration_error():
    with pytest.raises(ValueError, match="step_s"):
        FakeEnergySiteAdapter(step_s=10**400)


def test_meter_power_rejects_integer_above_float_range_as_configuration_error():
    with pytest.raises(ValueError, match="run_w"):
        FakeEnergySiteAdapter(
            meters=[MeterSpec("oversized", 10**400, 1.0)]
        )
