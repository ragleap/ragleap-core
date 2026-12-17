# Exact intervals (offline arithmetic foundation)

`core.court.intervals.combine_intervals(left, right, operation)` combines two closed
intervals under +, -, *, or /. Each input has `low`, `high`, and `source`.
Supply exact integers, decimal strings or fraction strings. `source` must be a
caller-provided evidence locator or reference-table citation; it is retained, not
verified. For example, multiplying [1/3, 2/3] by [3, 6] gives [1, 4] when
every pair of input values is considered possible. This does not assert
statistical independence. A divisor containing zero is rejected.

Bounds are serialized as reduced exact fractions or integers, without rounding.
This offline helper does not infer uncertainty from significant figures, track
units, authenticate evidence, or change the proof gate. It is not wired into
court execution and cannot produce a verdict.

## Opt-in simple unit intervals

`core.court.dimensions.combine_dimensioned_intervals(left, right, operation)`
is separate from `combine_intervals` and `forensics.convert`. Add a `unit`
to each input and use `+` or `-` to combine intervals of the same dimension.
Units are the lowercase ASCII labels supported by the existing converter for
length, mass and time. Mixed dimensions, unknown units, compound units
(including speed), and multiply/divide are not supported by this API.

```python
from core.court.dimensions import combine_dimensioned_intervals

result = combine_dimensioned_intervals(
    {"low": "2", "high": "4", "unit": "cm", "source": "synthetic A, p. 2"},
    {"low": "30", "high": "31", "unit": "m", "source": "synthetic B, p. 1"},
    "+",
)
assert (result["low"], result["high"], result["unit"]) == ("1501/50", "776/25", "m")
```

The result uses the input unit with the larger scale, independent of order:
the example spans 30.02–31.04 m. Exact reduced rational strings are
authoritative. The API retains each input’s original unit, exact original
bounds, and source locator in operand order. Bounds accept integers,
`Fraction` instances, or ASCII integer, decimal or fraction strings, not
floats. It does not verify source locators, infer dimensions from source
text, or integrate with an evidence or inference workflow.
