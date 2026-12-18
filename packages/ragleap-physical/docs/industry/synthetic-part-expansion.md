# Synthetic part expansion in the gauge

The opt-in adapter `ragleap_physical.adapters.thermal_machine.ThermalFakeMachineToolAdapter`
runs the built-in machine-tool simulation and adds a fixed offset to fresh
gauge readings. Set the keyword-only `part_temperature_delta_c` (zero by
default); other options are forwarded to the base simulator. The reading is the
reference-temperature part error plus existing gauge noise and an invented
linear bias (0.25 µm for each °C of difference from the reference). The
simulation accepts differences from −100 °C through +100 °C to keep this toy
model bounded. Neither the coefficient nor the range describes a real
material, process, or operating limit.

The temperature offset changes only the reading when the gauge samples a
part. It is added after ordinary gauge noise; the study does not combine it
with gauge quantization, drift, or other measurement models. It does not
change wear, the reference-temperature scrap decision, the
RNG, or the bridge and its commands. There is no temperature sensor or
automatic offset control. A comparison can subtract
`synthetic_part_expansion_um(estimated_delta_c)` from a sampled reading.

With the same random seed, a simulated +20 °C part reads 5 µm above the
reference case. The tested correction is compared against that matched cold
gauge reading, not against the real size of a part:

| Estimated difference (°C) | Remaining absolute error (µm) | Compared with no correction |
| ---: | ---: | --- |
| +20 | 0 | Improves |
| +10 | 2.5 | Improves |
| 0 | 5 | No change |
| −20 | 10 | Worsens |

For example, from the package directory after an editable install:

```python
from ragleap_physical.adapters.thermal_machine import ThermalFakeMachineToolAdapter

tool = ThermalFakeMachineToolAdapter(measure_every=1, part_temperature_delta_c=20)
tool.advance(1, max_steps=1)
print(tool.observe_raw()["sensors"][0])  # measured_error
```

Run `python -m pytest tests/test_simulated_part_expansion.py` from this
package directory. These are software simulations only; no real part,
material coefficient, or hardware was tested.
