"""A stop that arrives while clear_stop() runs stays on, and the audit does not call the stop cleared. Simulation only."""
import threading

from helpers import make

from ragleap_physical.adapters import FakeJointAdapter


class StopDuringClear(FakeJointAdapter):
    """Calls Bridge.stop() from another thread while the Bridge is inside clear_stop()."""

    bridge = None

    def clear_stop(self):
        super().clear_stop()
        if self.bridge is not None:
            worker = threading.Thread(target=self.bridge.stop, daemon=True)
            worker.start()
            worker.join(10)
            assert not worker.is_alive()


def events(bridge):
    return [record["event"] for record in bridge.audit]


def test_an_overtaken_clear_is_not_recorded_as_cleared():
    adapter = StopDuringClear()
    bridge, _, _ = make(adapter=adapter)
    bridge.stop()
    adapter.bridge = bridge
    bridge.clear_stop()
    assert adapter.stopped
    assert "stop_clear_overtaken" in events(bridge)
    assert "stop_cleared" not in events(bridge)


def test_a_clear_with_no_new_stop_is_still_recorded_as_cleared():
    bridge, adapter, _ = make()
    bridge.stop()
    bridge.clear_stop()
    assert not adapter.stopped
    assert "stop_cleared" in events(bridge)
    assert "stop_clear_overtaken" not in events(bridge)
