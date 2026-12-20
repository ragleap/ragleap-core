"""The Gymnasium-style wrapper keeps every action inside the bridge. Simulation only. AI-assisted, MIT."""
import math

import pytest
from learning_policies import ProportionalPolicy, RandomPolicy
from machine_tool_env import (
    ACTION_SPACE,
    OBSERVATION_SPACE,
    REQUESTER_ID,
    MachineToolEnv,
)

from ragleap_physical import CapabilityError, ConfigError, SafetyStop, verify_audit
from ragleap_physical.adapters import FakeJointAdapter, FakeMachineToolAdapter

APPROVER = "person:alice"  # a placeholder person for the tests


def _env(**kwargs):
    return MachineToolEnv(approver=APPROVER, **kwargs)


class _NotSimulated(FakeMachineToolAdapter):
    @property
    def simulated(self):
        return False


def _run(env, policy, seed):
    obs, _ = env.reset(seed=seed)
    trace = [obs]
    while True:
        obs, r, terminated, truncated, info = env.step(policy(obs))
        trace.append((obs, r, terminated, truncated, info))
        if terminated or truncated:
            return trace


def test_reset_and_step_return_the_gymnasium_shapes():
    env = _env(horizon=3)
    obs, info = env.reset(seed=1)
    assert set(obs) == set(OBSERVATION_SPACE) and info["seed"] == 1 and info["approver"] == APPROVER
    assert all(OBSERVATION_SPACE[k].contains(v) for k, v in obs.items())
    out = env.step(1.0)
    assert len(out) == 5
    obs, r, terminated, truncated, info = out
    assert isinstance(r, float) and terminated is False and truncated is False
    assert {"refused", "refusal_code", "applied", "outcome_ok", "stopped", "new_scrap"} <= set(info)
    assert obs["sim_time_s"] == 5.0 and obs["offset_um"] == 1.0
    assert ACTION_SPACE.contains(RandomPolicy(0)(obs))


def test_the_horizon_truncates_and_a_finished_episode_needs_reset():
    env = _env(horizon=2)
    env.reset(seed=0)
    assert env.step(0.0)[3] is False
    _, _, terminated, truncated, _ = env.step(0.0)
    assert truncated is True and terminated is False
    with pytest.raises(RuntimeError):
        env.step(0.0)


def test_the_same_seed_gives_the_same_episode_and_another_seed_does_not():
    env = _env(horizon=10)
    a = _run(env, ProportionalPolicy(3), 3)
    b = _run(env, ProportionalPolicy(3), 3)
    c = _run(env, ProportionalPolicy(4), 4)
    assert a == b and a != c


def test_an_action_over_the_step_limit_is_refused_by_the_bridge_and_nothing_moves():
    env = _env()
    env.reset(seed=0)
    obs, r, _, _, info = env.step(8.0)  # the envelope allows 4 um per change
    assert info["refused"] is True and info["refusal_code"] == "step" and info["applied"] is False
    assert obs["offset_um"] == 0.0 and env.adapter.applied == [] and env.adapter.offset == 0.0
    assert r <= -0.5


def test_the_offset_never_passes_the_envelope_range():
    env = _env(horizon=20)
    env.reset(seed=0)
    infos = []
    for _ in range(16):
        obs, _, _, _, info = env.step(4.0)
        infos.append(info)
        assert obs["offset_um"] <= 60.0 and env.adapter.offset <= 60.0
    assert [i["applied"] for i in infos] == [True] * 15 + [False]
    assert infos[-1]["refusal_code"] == "range"


def test_an_operator_stop_during_an_episode_terminates_it_and_no_command_runs():
    env = _env()
    env.reset(seed=0)
    env.step(2.0)
    applied = list(env.adapter.applied)
    env.bridge.stop()
    obs, _, terminated, truncated, info = env.step(2.0)
    assert terminated is True and truncated is False and info["stopped"] is True and info["applied"] is False
    assert env.adapter.applied == applied and obs["offset_um"] == 2.0
    with pytest.raises(RuntimeError):
        env.step(0.0)


def test_a_stop_while_holding_also_terminates():
    env = _env()
    env.reset(seed=0)
    env.bridge.stop()
    obs, _, terminated, _, info = env.step(0.0)
    assert terminated is True and info["stopped"] is True and obs["sim_time_s"] == 0.0


def test_a_stop_latches_the_environment():
    env = _env()
    env.reset(seed=0)
    env.bridge.stop()
    env.step(0.0)
    with pytest.raises(SafetyStop):
        env.reset(seed=1)


def test_the_wrapper_refuses_a_non_simulated_adapter_when_it_is_built():
    with pytest.raises(CapabilityError):
        _env(adapter_factory=lambda seed: _NotSimulated(seed=seed))


def test_the_wrapper_refuses_an_adapter_that_is_not_the_machine_tool():
    with pytest.raises(TypeError):
        _env(adapter_factory=lambda seed: FakeJointAdapter())


@pytest.mark.parametrize("bad", [True, math.nan, math.inf, "1.0", None])
def test_an_action_that_is_not_a_finite_number_is_refused_before_the_bridge(bad):
    env = _env()
    env.reset(seed=0)
    first = env.bridge.audit_anchor()
    with pytest.raises(ValueError):
        env.step(bad)
    assert env.bridge.audit_anchor() == first and env.adapter.applied == []


def test_creating_the_wrapper_without_an_approver_fails():
    with pytest.raises(TypeError, match="approver"):
        MachineToolEnv()
    with pytest.raises(TypeError, match="approver"):
        MachineToolEnv(horizon=3)


def test_the_approver_cannot_be_passed_by_position():
    with pytest.raises(TypeError):
        MachineToolEnv(APPROVER)


@pytest.mark.parametrize("bad", ["experiment:auto", "auto", "", "person:", "agent:x", "agent:policy", "Person:alice",
                                 "employee:ops", "person:alice\n", "person:al ice", ":alice", None, 7, b"person:alice",
                                 ["person:alice"]])
def test_an_approver_that_is_not_a_person_id_is_refused(bad):
    with pytest.raises(ConfigError, match="named person"):
        MachineToolEnv(approver=bad)


def test_a_person_approver_is_accepted_and_kept():
    env = MachineToolEnv(approver="person:bob")
    _, info = env.reset(seed=0)
    assert env.approver == "person:bob" and info["approver"] == "person:bob"


@pytest.mark.parametrize("approver", ["person:alice", "person:bob"])
def test_the_audit_records_the_given_approver_for_every_applied_command(approver):
    env = MachineToolEnv(approver=approver, horizon=10)
    applied = 0
    for seed in (0, 1):  # two episodes: each reset builds a new bridge, the approver stays the same
        trace = _run(env, RandomPolicy(seed), seed)
        audit = env.bridge.audit
        approver_of = {r["proposal_id"]: r["approver"] for r in audit if r["event"] == "approved"}
        checked = [r for r in audit if r["event"] in ("verified", "failed")]
        assert len(checked) == len(env.adapter.applied) == sum(step[4]["applied"] for step in trace[1:]) > 0
        assert [approver_of.get(r["proposal_id"]) for r in checked] == [approver] * len(checked)
        assert set(approver_of.values()) == {approver} and REQUESTER_ID != approver
        assert verify_audit(audit).ok
        applied += len(checked)
    assert applied > 0


def test_every_command_that_reached_the_adapter_went_through_bridge_apply():
    env = _env()
    trace = _run(env, RandomPolicy(5), 5)
    checked = [r for r in env.bridge.audit if r["event"] in ("verified", "failed")]
    approved = {r["proposal_id"] for r in env.bridge.audit if r["event"] == "approved"}
    assert len(env.adapter.applied) == len(checked) == sum(step[4]["applied"] for step in trace[1:]) > 0
    assert {r["proposal_id"] for r in checked} <= approved


def test_refusals_are_counted_and_penalised():
    env = _env()
    trace = _run(env, RandomPolicy(5), 5)
    refused = [step for step in trace[1:] if step[4]["refused"]]
    assert refused and all(step[4]["refusal_code"] == "step" for step in refused)
    for obs, r, _, _, info in trace[1:]:  # the documented reward: error / 10 um, 1 per scrap part, 0.5 per refusal
        expected = -abs(obs["measured_error_um"]) / 10.0 - info["new_scrap"] - (0.5 if info["refused"] else 0.0)
        assert math.isclose(r, expected, rel_tol=1e-12, abs_tol=1e-12)
