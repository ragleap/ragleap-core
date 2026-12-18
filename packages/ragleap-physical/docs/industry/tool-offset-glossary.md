# Simulated tool offset glossary

The [fake machine tool adapter](../../src/ragleap_physical/adapters/machine.py)
has one tool, `tool_1`. Its `set_tool_offset` command replaces one scalar
offset in micrometres (`um`). The simulated part error is wear minus offset
plus scatter. Changing the offset does not change the simulated wear or
replace the tool. Tool replacement is an operator-side simulation action,
not a bridge command.

| Term | Meaning on a CNC controller | What the simulator represents |
| --- | --- | --- |
| **Tool geometry offset** | Describes nominal tool geometry relative to the controller's reference. For example, a lathe can store separate X and Z geometry values for a tool. | No tool geometry table, axis-specific values, tool selection, or measured baseline geometry. |
| **Tool wear compensation** | A correction separate from the nominal geometry on controllers such as the Haas lathe. It accounts for small changes as a tool wears. | The closest analogy: the scalar offsets the effect of wear on the model's part error. It is the replacement value of that scalar, not an incremental correction or a controller wear-table entry. |
| **Cutter radius compensation** | Accounts for the cutter radius or tool nose geometry relative to the programmed path or profile. | No cutter geometry, toolpath, nose orientation, or radius compensation. |
| **Work offset** | Locates the workpiece coordinate origin relative to machine coordinates. It is separate from tool offsets. | No machine/workpiece coordinate frames or origin setting. |

The model does not represent controller-specific sign conventions, tool
tables, coordinate transforms, actual cutting forces, probes, collision
clearance, or machine motion. Its invented wear, scatter and gauge readings
are simulation inputs and outputs, not calibration evidence or operating
instructions. Simulated acceptance is not evidence that a real machine
command would be safe.

## References

- [Haas Lathe Operator's Manual: Part Setup](https://www.haascnc.com/service/online-operator-s-manuals/lathe-operator-s-manual/lathe---part-setup.html), tool geometry, wear and work offsets.
- [LinuxCNC: Tool Compensation](https://www.linuxcnc.org/docs/stable/html/gcode/tool-compensation.html), tool tables, tool length and cutter radius compensation.
