# Recorded OPC UA-style values (simulation only)

`MockOPCUAObserveAdapter` replays synthetic or previously normalized recordings
already supplied by the caller. It does not browse, discover, connect to, or
write to a server. It does not parse the OPC UA wire protocol, NodeSet XML,
native historian exports or numeric OPC UA StatusCodes. No real server or device
has been tested.

The input is UTF-8 JSON, at most 128 KiB. It contains up to 256 frames with
strictly increasing relative seconds (first frame at zero), each with up to 128
readings. Normalize site exports to this project's small fixture format before
passing them in. Each node is matched against a caller-supplied map (at most 64
nodes) and becomes a local sensor name and unit only if its status is exactly
`Good` and its value is a finite JSON number. Unknown nodes, unsupported values,
non-good quality or duplicate mapped nodes are counted as skipped. Neither
unmapped identifiers nor status text is emitted. The mock uses only the current
frame's values, not older values for nodes missing in that frame.

```python
from ragleap_physical.adapters.opcua import MockOPCUAObserveAdapter, OPCUAItem

recording = """
[
  {"time_s":0,"readings":[{"node_id":"ns=2;s=plant.power","status":"Good","value":12}]},
  {"time_s":5,"readings":[{"node_id":"ns=2;s=plant.power","status":"Good","value":14}]}
]
"""
adapter = MockOPCUAObserveAdapter(recording, {"ns=2;s=plant.power": OPCUAItem("power", "W")})
adapter.advance(5, 1)
print(adapter.observe_raw()["sensors"])  # power: 14 W, no skipped items, data age 0 s
```

The step budget counts frame transitions. Between frames the latest frame
holds and `data_age_s` increases. This is a fixture mock, not an OPC UA client,
safety interlock, or claim of protocol conformance.
