"""FakeMTConnectAdapter.advance() refuses a bad target time or step budget and then leaves the adapter untouched.

Same rule as the one-joint, arm and machine adapters (a ValueError, never an OverflowError, and no state change):
a refused call must not move the replay position, the time or the stop flag, and the adapter must keep working.
No pytest features are used, so the file also runs on a plain runner.
"""
import copy
from decimal import Decimal
from fractions import Fraction

from ragleap_physical.adapters.mtconnect import FakeMTConnectAdapter, Item
from ragleap_physical.observation import Observation

NS = 'xmlns="urn:mtconnect.org:MTConnectStreams:1.7"'
ITEMS = {"Xpos": Item("m", 0.001)}
BAD_TIMES = [float("nan"), float("inf"), float("-inf"), -1.0, -1, -1e-9, True, False, None, "5", "", b"5", [5.0], (5.0,),
             {"t": 5.0}, Decimal("5"), Fraction(5, 1), complex(5, 0), 10 ** 400, -(10 ** 400), 10 ** 309, 2 ** 1024]
BAD_STEPS = [float("nan"), float("inf"), float("-inf"), -1, -(10 ** 400), 1.5, 2.0, True, False, None, "3", b"3", [3],
             Decimal("3"), Fraction(3, 1), complex(3, 0)]


def document(second: int, value: float) -> str:
    return (f'<?xml version="1.0" encoding="UTF-8"?><MTConnectStreams {NS}><Header creationTime="2026-10-28T10:00:{second:02d}.000Z" '
            f'sender="x"/><Streams><DeviceStream name="m1"><ComponentStream component="Path"><Samples>'
            f'<Position dataItemId="Xpos" sequence="{second + 1}" timestamp="2026-10-28T10:00:{second:02d}Z">{value}</Position>'
            f'</Samples></ComponentStream></DeviceStream></Streams></MTConnectStreams>')


def make():
    return FakeMTConnectAdapter([document(0, 1.0), document(10, 2.0), document(20, 3.0)], ITEMS)


def make_single():
    """A replay with one document: nothing to step into, so a target time is applied without any step (the case of the conformance kit)."""
    return FakeMTConnectAdapter([document(0, 1.0)], ITEMS)


def state(adapter):
    return (adapter.idx, adapter.t, adapter.stopped, copy.deepcopy(adapter.observe_raw()))


def refused(fn) -> bool:
    try:
        fn()
    except ValueError:
        return True
    except Exception as exc:  # any other class is a failure of the contract
        raise AssertionError("expected ValueError, got " + type(exc).__name__ + ": " + str(exc))
    return False


def still_works(adapter):
    """The adapter reads, passes the observation check and still replays after a refused call."""
    Observation.from_raw(adapter.observe_raw(), org_id="org_demo", observation_id="obs_000001")
    assert adapter.advance(10.0, 5) is True and adapter.idx == 1 and adapter.t == 10.0


def test_a_bad_target_time_is_refused_with_value_error_and_nothing_changes():
    for bad in BAD_TIMES:
        adapter = make()
        before = state(adapter)
        assert refused(lambda: adapter.advance(bad, 5)), repr(bad)
        assert state(adapter) == before, repr(bad)
        still_works(adapter)


def test_a_bad_target_time_is_refused_after_the_replay_moved_and_when_stopped():
    for bad in BAD_TIMES:
        adapter = make()
        adapter.advance(10.0, 5)
        before = state(adapter)
        assert refused(lambda: adapter.advance(bad, 5)), repr(bad)
        assert state(adapter) == before, repr(bad)
        adapter.stop()
        before = state(adapter)
        assert refused(lambda: adapter.advance(bad, 5)), repr(bad)
        assert state(adapter) == before, repr(bad)


def test_a_bad_step_budget_is_refused_with_value_error_and_nothing_changes():
    for bad in BAD_STEPS:
        adapter = make()
        before = state(adapter)
        assert refused(lambda: adapter.advance(10.0, bad)), repr(bad)
        assert state(adapter) == before, repr(bad)
        still_works(adapter)


def test_a_refused_call_does_not_leave_a_time_the_observation_check_would_refuse():
    # the old behaviour: advance(inf) was accepted and every later observation was refused as not finite
    adapter = make()
    assert refused(lambda: adapter.advance(float("inf"), 5))
    assert adapter.t == 0.0
    Observation.from_raw(adapter.observe_raw(), org_id="org_demo", observation_id="obs_000001")


def test_good_values_keep_working():
    adapter = make()
    assert adapter.advance(0, 5) is True and adapter.idx == 0
    assert adapter.advance(10, 5) is True and adapter.idx == 1 and adapter.t == 10.0   # an integer time
    assert adapter.advance(20.0, 0) is False                                           # a zero budget moves nothing
    assert adapter.idx == 1 and adapter.t == 10.0
    assert adapter.advance(30.0, 5) is True and adapter.idx == 2 and adapter.t == 30.0  # the last values hold


def test_a_very_large_step_budget_is_accepted():
    # the envelope allows a huge budget (the bridge passes what is left of it), so there is no upper cap
    adapter = make()
    assert adapter.advance(20.0, 10 ** 400) is True and adapter.idx == 2
    assert adapter.advance(21.0, 10 ** 12) is True and adapter.t == 21.0


def test_the_bridge_path_still_replays_to_the_end():
    adapter = make()
    steps = 0
    while adapter.idx < 2 and steps < 10:
        adapter.advance(adapter.t + 10.0, 100)
        steps += 1
    assert adapter.idx == 2


def test_a_bad_target_time_is_refused_when_the_replay_has_no_document_left_to_step_into():
    # before the check, advance(10**400, 10) stored the huge integer as the time and every later read raised OverflowError,
    # and advance(inf, 10) stored infinity and every later observation was refused
    for bad in BAD_TIMES:
        adapter = make_single()
        before = state(adapter)
        assert refused(lambda: adapter.advance(bad, 5)), repr(bad)
        assert state(adapter) == before, repr(bad)
        Observation.from_raw(adapter.observe_raw(), org_id="org_demo", observation_id="obs_000001")
    adapter = make_single()
    assert adapter.advance(25.0, 5) is True and adapter.t == 25.0 and adapter.idx == 0


def test_at_the_last_document_a_bad_target_time_is_refused_and_the_replay_stays_readable():
    for bad in BAD_TIMES:
        adapter = make()
        adapter.advance(20.0, 10)
        assert adapter.idx == 2
        before = state(adapter)
        assert refused(lambda: adapter.advance(bad, 5)), repr(bad)
        assert state(adapter) == before, repr(bad)
        Observation.from_raw(adapter.observe_raw(), org_id="org_demo", observation_id="obs_000001")
