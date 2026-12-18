# AI4I 2020 CSV replay adapter

`AI4IReplayAdapter` replays the UCI AI4I 2020 predictive-maintenance CSV as simulated observations. It is local-only and observe-only; it does not download files, connect to equipment, predict failures, or control a machine.

## Use a local copy

Download `ai4i2020.csv` from the [UCI dataset record](https://archive.ics.uci.edu/dataset/601/ai4i%2B2020%2Bpredictive%2Bmaintenance%2Bdataset), then load it with the existing bounded file reader:

```python
from ragleap_physical.adapters.ai4i import AI4IReplayAdapter
from ragleap_physical.adapters.csv_replay import read_csv_file

data = read_csv_file("/path/to/ai4i2020.csv")
adapter = AI4IReplayAdapter(data)
observation = adapter.observe_raw()
```

The loader accepts the exact UCI header (including its optional leading UTF-8 byte-order mark), normalizes it, and delegates row parsing to the strict CSV replay parser. It refuses a different or reordered header. The file reader and parser enforce hard caps; the caller cannot raise the 5,000,000-byte and 100,000-row limits.

## Observations

The adapter emits rotational speed in rad/s, torque in N*m, tool wear in seconds, and the machine-failure flags as dimensionless values. It ignores product identifiers, product type, and temperature values. `targets()` is empty; `apply()` and `dry_run()` refuse.

The dataset has no timestamps. The adapter replays increasing UDI row order as one synthetic second per row. This is only a playback clock; it must not be treated as an observed sampling interval.

The dataset comparison, source links, stated license, and attribution are recorded in [the dated review](../research/2026-12-15-machine-condition-datasets.md). Tests use invented values and do not include UCI rows. See [`test_ai4i_replay_adapter.py`](../../tests/test_ai4i_replay_adapter.py).
