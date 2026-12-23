"""A proposal and an expected outcome use only the units that an observation reports after normalisation."""
import pytest

from ragleap_physical import ExpectedOutcome
from ragleap_physical.errors import ValidationError


def test_an_expected_outcome_refuses_a_unit_that_observations_never_report():
    for unit in ("deg", "mm", "bar", "deg/s", "mm/s"):
        with pytest.raises(ValidationError):
            ExpectedOutcome("joint_1", "pos", 0.4, 0.6, unit, 5.0)
    assert ExpectedOutcome("joint_1", "pos", 0.4, 0.6, "rad", 5.0).unit == "rad"
