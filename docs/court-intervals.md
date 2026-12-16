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
