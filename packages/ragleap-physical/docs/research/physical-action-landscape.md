# Landscape: human approval and physical-action checks

**Read on:** 2026-12-16; the Microsoft Agent Framework, MoveIt planning scene, SARA shield,
safe-control-gym, OPC UA StatusCode, PROV-O, Open Policy Agent, in-toto and SP 800-92 entries on 2026-12-22. Recheck the changing documentation by 2027-03-16.

**Purpose.** This is a scoped map of published standards, protocols, and software
that sit near human approval, robot limits, outcome checks, or audit records. It
is not legal advice, a safety assessment, a conformance report, or evidence that
any system is safe.

**Method and limits.** The entries below summarize the linked public pages that
were opened. For ISO and IEC standards, only the publisher's catalogue pages
were read; the full standards were not. Software documentation describes
features, not certification. A feature not mentioned on a page is not assumed
to be absent from the software.

## Human approval

1. **[Model Context Protocol, Tools (2026-07-28)](https://modelcontextprotocol.io/specification/2026-07-28/server/tools).**
   The specification says applications should keep a human able to deny tool
   invocations and recommends making exposed tools and invocations visible. It
   does not prescribe or implement a particular approval interface.

2. **[OpenAI Agents SDK, guardrails and human review](https://developers.openai.com/api/docs/guides/agents/guardrails-approvals).**
   A tool can be configured to pause a run for an application's approval or
   rejection. The application owns that decision and the guide does not define
   physical actuator limits or guarantee a safe machine state.

3. **[LangGraph, human-in-the-loop middleware](https://docs.langchain.com/oss/python/langchain/human-in-the-loop).**
   A policy can interrupt a tool call, persist graph state, and resume after a
   human approves, edits, or rejects. This is a general workflow mechanism, not
   a physical safety controller.

4. **[Microsoft Agent Framework, tool approval](https://learn.microsoft.com/en-us/agent-framework/agents/tools/tool-approval).**
    A function tool can be marked as needing approval: the agent returns a request and the caller sends
    the person's decision in a later run. The page does not discuss actuator limits or physical results.

## Risk analysis and physical limits

5. **[ISO 12100:2010 catalogue page](https://www.iso.org/standard/51528.html).**
   ISO describes a machinery-design methodology for risk assessment and risk
   reduction. The catalogue page says the edition is current and under
   revision; the standard text was not read, and this library has not performed
   an ISO risk assessment.

6. **[ISO 10218-1:2025 catalogue page](https://www.iso.org/standard/73933.html).**
   This edition addresses safety requirements for industrial robots as
   partly-completed machinery. Only the catalogue scope was read; this survey
   does not assess a robot against the standard.

7. **[ISO 10218-2:2025 catalogue page](https://www.iso.org/standard/73934.html).**
   This edition addresses industrial robot applications and cells, including
   their integration and lifecycle. Only the catalogue scope was read; the
   library does not commission or validate a robot cell.

8. **[ISO/TS 15066:2016 catalogue page](https://www.iso.org/standard/62996.html).**
   ISO describes requirements for collaborative industrial robot systems and
   their work environment, supplementing ISO 10218. The catalogue lists it as
   published and to be revised; the standard text was not read. This library
   makes no collaborative-robot or contact-safety claim.

9. **[IEC 61508-1:2010 catalogue page](https://webstore.iec.ch/en/publication/5515).**
   IEC describes the standard as covering electrical, electronic, and
   programmable electronic systems used to carry out safety functions. Only
   the catalogue page was read. This library is not a safety-related system
   and makes no safety-integrity claim.

10. **[MoveIt Servo, realtime servoing](https://moveit.picknik.ai/main/doc/examples/realtime_servo/realtime_servo_tutorial.html).**
   The documentation describes singularity and collision checks that scale
   velocities, joint position and velocity limits, and stop behavior for
   selected status codes. These are documented software behaviors; they do not
   establish certification or suitability for every robot and environment.

11. **[ros2_control, joint limiting](https://docs.ros.org/en/lyrical/p/hardware_interface/doc/joint_limiting.html).**
    The documentation describes position, velocity, acceleration, deceleration,
    jerk, and effort limits, with configuration at controller and interface
    levels. It documents command limiting, not agent-level human approval or
    an independent safety function.

12. **[Nav2 Collision Monitor](https://docs.nav2.org/lyrical/configuration_and_development/configuration_guide/core_servers/collision_monitor/configuring_collision_monitor_node).**
    Sensor-based stop, slowdown, velocity-limit, and time-to-collision models
    are documented. The page explicitly says this CPU-level node does not
    provide hard real-time safety certification.

13. **[MoveIt, planning scene and collision checking](https://moveit.picknik.ai/main/doc/concepts/kinematics.html).**
    Collision checking is configured in a planning scene against a model. The pages read do not describe a
    safety-rated stop.

14. **[SARA shield](https://arxiv.org/abs/2412.10180).**
    A research framework that uses reachability analysis to limit a manipulator's contact energy near
    people. Its guarantees depend on its human and robot models; it is not an approval workflow.

15. **[safe-control-gym](https://github.com/learnsyslab/safe-control-gym).**
    Cart-pole and quadrotor simulation environments with safety constraints, for evaluating learning-based
    control. The README does not present it as a runtime shield for a deployed robot.

## Outcome feedback and verification

16. **[ROS 2 Actions design](https://design.ros2.org/articles/actions.html).**
    An action server can accept or reject a goal, send progress feedback, and
    return a succeeded, failed, or canceled result. A result reports the
    server's outcome; it is not, by itself, an independent read-back of the
    physical system's final state.

17. **[ros2_control joint_trajectory_controller](https://control.ros.org/jazzy/doc/ros2_controllers/joint_trajectory_controller/doc/userdoc.html).**
    The controller can compare state feedback with path and goal tolerances and
    abort and hold when tolerances are violated. The documentation notes that
    the topic interface does not provide the same completion notification as
    the action interface. Behavior still depends on the configured hardware
    state interfaces.

18. **[OPC UA Part 4, StatusCode](https://reference.opcfoundation.org/specs/OPC-10000-4/7.38).**
    A status code is the server's report of how an operation went. The text read does not say that it
    verifies a physical state change.

## Audit and risk records

19. **[OPC UA Part 2, Security Model](https://reference.opcfoundation.org/specs/OPC-10000-2/4).**
    The opened section describes audit records for successful and unsuccessful
    connections, security negotiations, configuration and system changes, user
    interactions, and rejected sessions. It also describes correlating client
    and server records. The specification's record model does not prove that a
    particular deployment enables, retains, or protects every record.

20. **[OpenTelemetry Logs Data Model](https://opentelemetry.io/docs/specs/otel/logs/data-model/).**
    The stable data model standardizes fields such as timestamps, trace and span
    IDs, severity, body, resource, and attributes for logs from different
    sources. The model does not guarantee storage retention or tamper resistance.

21. **[NIST AI Risk Management Framework 1.0](https://nvlpubs.nist.gov/nistpubs/ai/nist.ai.100-1.pdf).**
    NIST presents a voluntary, cross-sector framework that includes documenting
    human oversight roles and AI risks. It is not a robot safety standard and
    does not certify an implementation.

22. **[W3C PROV-O](https://www.w3.org/TR/prov-o/).**
    A 2013 Recommendation with terms for exchanging provenance. It does not define storage, retention,
    access control or tamper evidence.

23. **[Open Policy Agent, decision logs](https://www.openpolicyagent.org/docs/management-decision-logs).**
    OPA can report policy decisions with their inputs and results, with masking. The page does not describe
    the log as complete or immutable.

24. **[in-toto Attestation Framework](https://github.com/in-toto/attestation/blob/main/spec/README.md).**
    Authenticated metadata about software artifacts for supply-chain policy. It is not a record of machine
    actions.

25. **[NIST SP 800-92, log management](https://csrc.nist.gov/pubs/sp/800/92/final).**
    The 2006 guide is high level. A Revision 1 draft of October 2023 says it will replace it
    ([draft](https://csrc.nist.gov/pubs/sp/800/92/r1/ipd)). Recheck its status at the next review.

## What RagLeap does and does not claim

The current `ragleap-physical` bridge accepts simulated adapters only. Its
documented proposal path binds a named person's approval to the exact proposal,
checks expiry and single use, rechecks the envelope against fresh state before
apply, and compares the final simulated observation with the expected outcome.
See [the proposal lifecycle](../design/physical-action-proposals.md) and
[the safety invariants](../safety-invariants.md).

Those boundaries differ in scope from a general agent-tool interrupt or a
robot controller's motion limits; this survey does **not** claim that RagLeap
is unique or safer than those systems. Its audit records are kept in memory with a
size limit and an optional sink. They are hash-chained, which makes a change tamper-evident, not
tamper-proof; noticing a cut-off end needs an anchor kept outside the log. This is not a demonstrated
durable audit store. Nothing in this comparison validates real hardware, and none
of these software checks replaces an independent safety-rated system.
