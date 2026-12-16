# Landscape survey: approval, safety envelopes, outcome checks and audit

**Scope:** a short comparison of public standards, documentation and open-source
projects related to AI-proposed actions in simulated or physical systems. This
is not an exhaustive literature review, a safety assessment, or evidence that
any system is safe for real machinery.

**Method:** Prepared by @AmDeep with AI-assisted source discovery. Each entry
links to the primary specification, project or documentation page checked on
2026-12-16. Descriptions are limited to what those sources say. This survey has
not had an independent domain-expert review.

## Human approval of proposed actions

1. **LangGraph Human-in-the-Loop middleware**
   ([documentation](https://docs.langchain.com/oss/python/langchain/human-in-the-loop)).
   Pauses selected tool calls for approval, editing, rejection or a human
   response, then resumes from saved graph state. The documented pattern needs a
   checkpointer for persistence; it governs agent tool flow, not the actuator
   or physical consequences of a call.

2. **OpenAI Agents SDK human-in-the-loop**
   ([documentation](https://openai.github.io/openai-agents-python/beta/human_in_the_loop/)).
   Interrupts a run for review of sensitive tool calls and supports approval
   policies and serialized state. The documentation warns that approval is not
   atomic with tool side effects or an exactly-once guarantee; applications
   still need idempotency or destination-side reconciliation.

3. **Microsoft Agent Framework tool approval**
   ([documentation](https://learn.microsoft.com/en-us/agent-framework/agents/tools/tool-approval?pivots=programming-language-python)).
   Shows how a tool can require approval and how the caller returns an approval
   or rejection to resume the agent. The approval response is tied to the
   originating agent session; this is a framework workflow, not a machine-side
   safety interlock.

4. **NIST AI Risk Management Framework (AI RMF 1.0)**
   ([framework](https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.100-1.PDF);
   [Govern playbook](https://airc.nist.gov/airmf-resources/playbook/govern)).
   Provides voluntary, organization-level outcomes and guidance for roles,
   governance and human-AI oversight. It is deliberately non-prescriptive and
   does not define a per-action approval protocol or actuator control.

## Safety envelopes and limit checking

5. **ros2_control joint limiting**
   ([documentation](https://control.ros.org/rolling/doc/ros2_control/hardware_interface/doc/joint_limiting.html)).
   Describes enabling command-limit handling globally, per joint or per command
   interface. It is a controller-framework feature; configuration must match
   the robot and its interfaces, and the documentation is not a claim of
   machine-level safety certification.

6. **Nav2 Collision Monitor**
   ([documentation](https://docs.nav2.org/rolling/configuration_and_development/configuration_guide/core_servers/collision_monitor/configuring_collision_monitor_node)).
   Uses configured zones and incoming sensor data to stop, slow or limit
   navigation commands when obstacle conditions trigger. It depends on the
   robot's sensor data, geometry and configuration; it is not a replacement for
   a certified safety system.

7. **MoveIt motion planning and collision checking**
   ([concepts](https://moveit.ai/documentation/concepts/)).
   Provides motion planning against a planning scene with collision and
   kinematic-constraint checks. MoveIt relies on separately configured robot
   state and controller components; a plan accepted by the planner is not
   proof that the physical robot followed it or that a safety-rated stop exists.

8. **SARA Shield**
   ([project and paper links](https://github.com/TUMcps/sara-shield)).
   An open-source human-robot collaboration safety framework that uses
   reachability analysis for configured robot, human and sensing assumptions.
   Its claims are tied to that model and setup; it is not a general AI-agent
   approval workflow or a plug-in guarantee for arbitrary robots.

9. **Safe Control Gym**
   ([project](https://github.com/learnsyslab/safe-control-gym)).
   Provides physics-based benchmark environments and safety constraints for
   evaluating learning-based controllers. It is an evaluation environment, not
   by itself a runtime shield for a deployed robot.

## Verifying the outcome of an action

10. **ROS 2 actions**
    ([design](https://design.ros2.org/articles/actions.html)).
    Define goals, feedback, cancellation and server-reported terminal results
    for long-running operations. A successful action result reports what the
    action server returned; it does not independently establish the resulting
    world state.

11. **OPC UA service and method results**
    ([Part 4, Service Sets](https://reference.opcfoundation.org/specs/OPC-10000-4/5);
    [StatusCode](https://reference.opcfoundation.org/specs/OPC-10000-4/7.38)).
    Defines service-level and operation-level status codes, including results
    for method calls. Those codes describe the server's processing result; an
    application that needs to prove a physical state change still needs an
    appropriate state readback and a defined postcondition.

12. **Agent Completion Verifier**
    ([project](https://github.com/Luca-1304/agent-completion-verifier)).
    Evaluates whether an agent's completion claim matches specified observable
    state, including selected local files and GitHub conditions. The project
    explicitly limits what that observation proves: it does not establish
    causality, authorization, permanence or production safety.

## Audit trails and provenance

13. **W3C PROV-O**
    ([Recommendation](https://www.w3.org/TR/prov-o/)).
    Defines an ontology for representing and exchanging provenance across
    systems. It supplies terms and relationships, not a storage service,
    retention policy, access control or tamper-evident log.

14. **OpenTelemetry Logs Data Model**
    ([specification](https://opentelemetry.io/docs/specs/otel/logs/data-model/)).
    Defines a common structure for log records and the fields used to transfer
    and interpret them. A data model does not itself ensure that events are
    complete, retained, access-controlled or immutable.

15. **Open Policy Agent decision logs**
    ([documentation](https://www.openpolicyagent.org/docs/latest/management-decision-logs)).
    Can report policy decision events, including policy input and result, for
    auditing and offline debugging; it also documents masking and filtering.
    Delivery and retention depend on the configured service and limits, so
    decision logging alone is not an immutable audit archive.

16. **in-toto Attestation Framework**
    ([specification](https://github.com/in-toto/attestation/blob/main/spec/README.md)).
    Defines authenticated metadata about software artifacts through predicates,
    statements, envelopes and bundles. Its stated focus is software supply
    chain evidence, not a runtime record of a machine action.

17. **NIST SP 800-92, Guide to Computer Security Log Management**
    ([publication](https://csrc.nist.gov/publications/detail/sp/800/92/final);
    [PDF](https://nvlpubs.nist.gov/nistpubs/Legacy/SP/nistspecialpublication800-92.pdf)).
    Gives organizational guidance for planning, operating and maintaining
    security log management. It does not prescribe a particular logging
    product, a physical-action schema or a fixed retention period.

## What RagLeap does differently today

- The pre-alpha `ragleap-physical` package combines a human approval flow with
  a deterministic bridge and a configured envelope around **simulated**
  adapters. It checks proposals before approval and checks again before apply.
- The agent-facing tools cannot approve or apply actions. The bridge records
  proposal, approval, apply and refusal events and checks expected outcomes
  against adapter observations.
- These are integration choices, not a claim that the individual ideas are
  new. The audit list is in memory with an optional sink; this does not provide
  tamper-evident durable storage by itself. Adapter observations are not an
  independent measurement of real-world state.
- No comparison in this survey supports using this pre-alpha package on real
  hardware or treating it as a safety certification.
