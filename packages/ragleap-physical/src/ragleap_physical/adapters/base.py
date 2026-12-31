"""Adapter interface. An adapter talks to one simulator. It never enforces safety: the bridge does."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Mapping, Optional


@dataclass(frozen=True)
class DryRun:
    """What would happen, computed on a copy. Nothing is changed."""

    final_pos: float
    max_abs_vel: float
    max_abs_force: float
    reached_time: bool
    per_joint: Optional[Mapping[str, tuple]] = None  # name -> (max |velocity|, max |force|) for every actuated joint
    site_min: Optional[tuple] = None  # lowest x, y, z reached by any tracked point, start included
    site_max: Optional[tuple] = None  # highest x, y, z reached by any tracked point, start included


class Adapter(ABC):
    """Small abstract class every simulator adapter implements.

    Refusal contract (checked by tests/test_adapter_conformance.py). A control adapter raises ``ValueError`` for a value that is
    not a finite number, and for an unknown target or command, and changes nothing. An observe-only adapter raises
    ``ValueError``, ``PermissionError`` or ``NotImplementedError`` from ``apply()`` and ``dry_run()`` and never returns.
    ``stop()`` and ``clear_stop()`` never raise, and the observation keeps the same entities after both.
    A stopped control adapter raises ``ValueError`` from ``apply()`` and changes nothing until ``clear_stop()`` is called
    (checked by tests/test_adapter_stop_refusal.py). The Bridge cannot stop a call it has already made: the adapter must refuse.
    ``Bridge.stop()`` calls ``refuse_commands()`` from any thread while an apply holds the bridge lock. After it returns, ``apply()``
    raises ``ValueError`` until ``clear_stop()``. A control adapter checks this and sets the command under one lock that
    ``refuse_commands()`` also takes, so a stop cannot land between the check and the write (issue 1339, checked by
    tests/test_stop_at_adapter_call.py).
    """

    # Internal Bridge hint: a per-call work limit, not an episode limit.
    # None leaves the budget unchanged for adapters with no separate cap.
    _max_steps_per_call: Optional[int] = None

    @property
    @abstractmethod
    def simulated(self) -> bool:
        """Exactly True for simulators. This version refuses anything else, including a truthy value that is not True and a flag that cannot be read."""

    def targets(self) -> Optional[list]:
        """Names of every joint this adapter can move, or None if it cannot say. The bridge needs them all in the envelope."""
        return None

    @abstractmethod
    def observe_raw(self) -> Mapping[str, Any]:
        """Return raw, untrusted state. The bridge sanitises it."""

    @abstractmethod
    def dry_run(self, target: str, command: str, value: float, until_sim_time_s: float, max_steps: int) -> DryRun:
        """Predict the effect of a command without applying it."""

    @abstractmethod
    def apply(self, target: str, command: str, value: float) -> None:
        """Set the command. Only the bridge calls this, after approval and envelope checks."""

    @abstractmethod
    def advance(self, to_sim_time_s: float, max_steps: int) -> bool:
        """Step the simulation. Return True if the time was reached within max_steps."""

    @abstractmethod
    def stop(self) -> None:
        """Go to the safe state (hold, zero velocity).

        The Bridge calls ``stop()`` only while it runs no other adapter call; a busy ``Bridge.stop()`` calls ``refuse_commands()``
        instead. An adapter that is driven without the Bridge is not promised to be safe to call from two threads.
        """

    def refuse_commands(self) -> None:
        """Refuse every ``apply()`` from now until ``clear_stop()``. Safe from any thread, never raises, changes no motion state.

        It must never block on a device: no device I/O, only setting an in-memory flag under a short lock. A busy
        ``Bridge.stop()`` waits for this call, so a call that blocks would hold up the stop.

        The default does nothing, so an adapter that keeps it can still receive a command that a stop overtook.
        Every control adapter in this package overrides it.
        """

    @abstractmethod
    def clear_stop(self) -> None:
        """Leave the stopped state. Operator only."""
