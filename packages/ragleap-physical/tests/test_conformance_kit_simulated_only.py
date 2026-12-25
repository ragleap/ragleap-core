"""The conformance kit runs simulators only (S13): no command reaches an adapter that does not say it is simulated."""
import pytest

from ragleap_physical.adapters import FakeJointAdapter
from ragleap_physical.conformance import check_adapter


def counting(flag):
    calls = []

    class Flagged(FakeJointAdapter):
        @property
        def simulated(self):
            if isinstance(flag, Exception):
                raise flag
            return flag

        def apply(self, *a):
            calls.append("apply")
            return super().apply(*a)

        def dry_run(self, *a):
            calls.append("dry_run")
            return super().dry_run(*a)

    return Flagged, calls


@pytest.mark.parametrize("flag", [False, 1, "yes", RuntimeError("unreadable")], ids=["false", "one", "text", "raises"])
def test_an_adapter_that_is_not_simulated_gets_no_command(flag):
    cls, calls = counting(flag)

    results = check_adapter(cls)

    assert [(r.check_id, r.outcome) for r in results] == [("setup.plan", "fail")]
    assert "simulated" in results[0].detail
    assert calls == []


def test_every_adapter_from_the_factory_is_checked_not_only_the_first():
    cls, calls = counting(False)
    made = []

    def factory():
        made.append(1)
        return FakeJointAdapter() if len(made) == 1 else cls()

    results = check_adapter(factory)

    assert calls == []
    assert {r.outcome for r in results} == {"fail", "skip"}
