# Simulation-only parallel-jaw gripper

`FakeGripperAdapter` exposes one hinged-jaw opening angle in radians. The open target is the larger angle; the close target is the smaller angle. A fixed contact angle and linear stiffness predict contact force:

`force = stiffness × max(0, contact_angle − opening_angle)` in newtons, with stiffness in N/rad.

The adapter does not clamp force. `dry_run()` predicts peak force over the commanded movement, and the Bridge envelope rejects a proposal above its `force_max` before calling the adapter. Position and force limits apply to the gripper output. A human approval is still required before each command.

All parameters are invented. The model has no object motion, friction, finger geometry, compliance outside the contact spring, or real-device validation. It is not a physics engine or safety certification.
