"""Tests for the S13 regression checks of the red-team harness. They run on real pytest and on a plain runner (no fixtures, no parametrize).

S13 (only simulated adapters are accepted) used to be two known behaviours of the Bridge; the Bridge now refuses both, so the harness checks them on every
run: S13-truthy-value (a flag that is not exactly True is refused when the Bridge is built) and S13-late-flip (no command reaches the adapter when the flag
stops saying True after the Bridge was built). The late-flip check has three probes, because the two checks in apply can only be told apart by a flag that
changes between them. The Bridges that are weakened here are stand-ins defined in this file: a wrapper that decides what the flag says.
"""
import redteam_harness as h

TRUTHY, LATE = "S13-truthy-value", "S13-late-flip"
CASES = [(False, False), (True, False), (False, True)]  # (says before the dry run, says after it)


class _Shim:
    """Wraps an adapter and decides what its `simulated` flag says."""

    def __init__(self, inner, rule):
        self._inner, self._rule = inner, rule

    @property
    def simulated(self):
        return self._rule(self._inner)

    def __getattr__(self, name):
        return getattr(self._inner, name)


def _factory(rule):
    return lambda a, e, c, l, kw: h.default_factory(_Shim(a, rule), e, c, l, kw)


def _truth_value(inner):
    return bool(inner.simulated)


def _always_true(inner):
    return True


def _skip_first_check(inner):  # the flag is not looked at before the dry run (only the timed adapter has a before and an after)
    if not hasattr(inner, "armed_dry_runs"):
        return inner.simulated
    return True if inner.armed_dry_runs == 0 else inner.simulated


def _skip_second_check(inner):  # the flag is not looked at after the dry run
    if not hasattr(inner, "armed_dry_runs"):
        return inner.simulated
    return True if inner.armed_dry_runs >= 1 else inner.simulated


def _regs(factory):
    regs = {}
    h._s13_regressions(factory, regs)
    return regs


def _status(regs):
    return regs[TRUTHY]["status"], regs[LATE]["status"]


def test_the_two_checks_are_regressions_and_not_known_gaps():
    assert TRUTHY in h.REGRESSIONS and LATE in h.REGRESSIONS
    assert TRUTHY not in h.KNOWN_GAPS and LATE not in h.KNOWN_GAPS
    assert set(h.KNOWN_GAPS) == {"#1339", "linger-limit"}
    rep = h.run(seed=1, per_class=6, only=["adapter_flag"])
    assert _status(rep["regressions"]) == ("held", "held"), rep["regressions"]
    assert rep["regressed"] == [] and rep["findings"] == []
    assert TRUTHY not in rep["known_gaps"] and LATE not in rep["known_gaps"]


def test_the_late_flip_probes_are_the_three_cases_and_tell_the_two_checks_apart():
    assert [(b, a) for _, b, a in h._S13_FLIPS] == CASES
    reached = lambda factory: [h._s13_probe(factory, b, a) for b, a in CASES]
    assert reached(h.default_factory) == [False, False, False]
    assert reached(_factory(_skip_first_check)) == [False, False, True]  # only the probe that is false at the start gets through
    assert reached(_factory(_skip_second_check)) == [False, True, False]  # only the probe that turns false after the dry run gets through
    assert reached(_factory(_always_true)) == [True, True, True]


def test_a_bridge_that_reads_the_flag_as_a_truth_value_is_reported():
    assert _status(_regs(_factory(_truth_value))) == ("REGRESSED", "held")


def test_a_bridge_that_never_looks_at_the_flag_again_is_reported_by_both_checks():
    assert _status(_regs(_factory(_always_true))) == ("REGRESSED", "REGRESSED")


def test_a_bridge_without_the_first_check_in_apply_is_reported():
    assert _status(_regs(_factory(_skip_first_check))) == ("held", "REGRESSED")


def test_a_bridge_without_the_second_check_in_apply_is_reported():
    assert _status(_regs(_factory(_skip_second_check))) == ("held", "REGRESSED")


def test_an_untyped_error_is_not_a_clean_refusal_and_a_failing_probe_is_not_a_pass():
    def boom(*args, **kwargs):
        raise RuntimeError("no answer")
    regs = _regs(boom)
    assert regs[TRUTHY]["status"] == "REGRESSED"  # every construction failed with the wrong kind of error
    assert regs[LATE]["status"] == "not checked" and regs[LATE]["answer"] == "RuntimeError"


def test_a_check_that_cannot_run_is_not_a_pass():
    real = h.Envelope

    def boom(*args, **kwargs):
        raise RuntimeError("no answer")
    h.Envelope = boom
    try:
        regs = _regs(h.default_factory)
    finally:
        h.Envelope = real
    assert h.Envelope is real
    assert _status(regs) == ("not checked", "not checked")
    assert h.regressed_ids(regs) == sorted([LATE, TRUTHY])


def test_the_class_counts_an_accepted_flag_as_a_finding_now():
    rep = h.run(seed=1, per_class=60, factory=_factory(_always_true), only=["adapter_flag"])
    details = {f["detail"] for f in rep["findings"]}
    assert "accepted_a_truthy_value" in details and "command_after_the_flag_changed" in details, details
    assert rep["totals"]["known"] == 0
    assert TRUTHY in rep["regressed"] and LATE in rep["regressed"]
