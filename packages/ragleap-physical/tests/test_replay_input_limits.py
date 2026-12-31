"""Input limits of the replay adapters: no copy of oversized input, and replay times that stay in order."""
import tracemalloc

import pytest

from ragleap_physical.adapters.ai4i import AI4IReplayAdapter
from ragleap_physical.adapters.csv_replay import Column, CsvSpec, parse_csv
from ragleap_physical.adapters.message_feed import FeedSpec, Topic, parse_feed
from ragleap_physical.adapters.sim_recording import Channel, RecordingSpec, parse_recording


@pytest.mark.parametrize("make", [lambda n: bytearray(n), lambda n: "x" * n])
def test_oversized_input_is_refused_without_a_copy(make):
    data = make(20_000_000)
    tracemalloc.start()
    try:
        with pytest.raises(ValueError):
            AI4IReplayAdapter(data)
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 1_000_000


TIMES = ("-1000000", "0", "0.000000000001")


def _csv():
    return parse_csv("t,v\n" + "".join(f"{t},1\n" for t in TIMES), CsvSpec("t", [Column("v", "v", "1", 0, 2)]))


def _feed():
    lines = "".join('{"topic":"a","time_s":%s,"payload":1}\n' % t for t in TIMES)
    return parse_feed(lines, FeedSpec([Topic("a", "a", "1", 0, 2)]))


def _recording():
    rows = "".join('{"t":%s,"values":{"a":1}}\n' % t for t in TIMES)
    return parse_recording('{"channels":{"a":"1"}}\n' + rows, RecordingSpec([Channel("a", "1", 0, 2)]))


@pytest.mark.parametrize("parse", [_csv, _feed, _recording])
def test_accepted_replay_times_strictly_increase(parse):
    try:
        times = parse().times
    except ValueError:
        return  # refusing the file is fine too
    assert all(a < b for a, b in zip(times, times[1:]))
