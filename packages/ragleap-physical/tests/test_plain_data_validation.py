"""Plain data that is not what the API expects is refused with the module's own typed error, ValidationError.

Two gaps were found by fuzzing (found with plain values only; no hostile object is needed):
  * Observation.from_raw called raw.get("source") before it looked at the type of raw, so an int, a list or None raised AttributeError;
  * Proposal did not check expected_outcome or dry_run, so None, a dict, a set, a plain object or NaN were accepted and then broke canonical(), digest() or to_dict().
The digest of a valid proposal must not change: an approval binds to it, so one proposal is pinned here by its digest.
Public API only; standard library only."""
from ragleap_physical import observation as om
from ragleap_physical import proposal as pm
from ragleap_physical.errors import ValidationError

GOLDEN_DIGEST = "ed3141580de0de5e52a2112aefc32faf4d85b63ff800347acd9494839fa07915"  # computed from the code before the fix, for fields() below


def refused(call):
    try:
        call()
    except ValidationError as exc:
        return exc
    except BaseException as exc:  # noqa: BLE001
        raise AssertionError("raised %s, not ValidationError: %s" % (type(exc).__name__, str(exc)[:100]))
    raise AssertionError("the input was accepted; expected ValidationError")


def valid_raw():
    return {"source": {k: "x" for k in om.SOURCE_KEYS}, "step": 0, "seed": 0, "sim_time_s": 0.0,
            "entities": [{"id": "e1", "kind": "joint", "pos": 0.1, "vel": 0.0, "pos_unit": "rad", "vel_unit": "rad"}], "sensors": []}


def from_raw(raw):
    return lambda: om.Observation.from_raw(raw, org_id="org_demo", observation_id="obs_1")


def fields(**over):
    f = {"proposal_id": "prop_000001", "org_id": "org_demo", "requested_by": "employee:agent", "target": "joint_1", "command": "set_position_target", "value": 0.5,
         "value_unit": "rad", "expected_outcome": pm.ExpectedOutcome("joint_1", "pos", 0.4, 0.6, "rad", 5.0), "state_ref": "obs_1", "reason": "check the joint",
         "created_at": 1000.0, "expires_at": 1300.0, "capability": "control", "dry_run": True}
    f.update(over)
    return f


def use(**over):
    """Build the proposal and use it the way the bridge does."""
    def go():
        p = pm.Proposal(**fields(**over))
        p.canonical()
        p.digest()
        p.to_dict()
        return p
    return go


def test_a_valid_observation_is_still_accepted():
    obs = from_raw(valid_raw())()
    assert len(obs.entities) == 1 and obs.dropped == 0


def test_from_raw_refuses_anything_that_is_not_a_mapping():
    for raw in (5, 0, 1.5, True, [], [1, 2], (), "text", b"bytes", None, set(), object()):
        refused(from_raw(raw))


def test_a_mapping_without_the_required_keys_is_still_refused_with_validation_error():
    refused(from_raw({}))
    refused(from_raw({"source": 5}))


def test_a_valid_proposal_is_still_accepted_with_both_values_of_dry_run():
    assert use(dry_run=True)().dry_run is True
    assert use(dry_run=False)().dry_run is False
    assert use(dry_run=True)().digest() != use(dry_run=False)().digest()


def test_a_proposal_refuses_an_expected_outcome_that_is_not_an_expected_outcome():
    for bad in (None, {"entity": "joint_1"}, "outcome", [], 5, object()):
        refused(use(expected_outcome=bad))


def test_a_proposal_refuses_a_dry_run_that_is_not_a_boolean():
    for bad in (set(), object(), float("nan"), 1, 0, 2, 10 ** 30, "true", "", None, [], {}):
        refused(use(dry_run=bad))


def test_the_digest_of_a_known_valid_proposal_does_not_change():
    assert use()().digest() == GOLDEN_DIGEST, "the canonical form of a valid proposal changed: every approval binds to this digest"
