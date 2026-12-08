"""Tests of the opt-in reorder buffer (docs/design/jitter-buffer.md). Expected values were written down before the first run.
Hand-built packets and a caller-supplied time: this shows self-consistency, not behaviour on a real network."""

import struct

import pytest

from ragleap_phone import reorder, rtp

PT = rtp.PAYLOAD_TYPES["ulaw"]
SSRC = 0x11223344
PAYLOAD = b"\xff" * 160


def pkt(seq, ssrc=SSRC):
    return rtp.build(PT, seq, (seq * 160) & 0xFFFFFFFF, ssrc, PAYLOAD)


def seqs(datagrams):
    return [struct.unpack("!H", d[2:4])[0] for d in datagrams]


def counts_with(**kw):
    c = dict.fromkeys(reorder.COUNTERS, 0)
    c.update(kw)
    return c


def test_depth_zero_passes_everything_through():
    buf = reorder.ReorderBuffer(0)
    for s in (1, 3, 2):
        d = pkt(s)
        assert buf.push(d, 0.0) == [d]
    assert buf.release_due(1.0) == [] and buf.flush() == []
    assert buf.counts == counts_with()


def test_in_order_is_not_held():
    buf = reorder.ReorderBuffer(3)
    assert [seqs(buf.push(pkt(s), 0.0)) for s in (1, 2, 3)] == [[1], [2], [3]]
    assert buf.counts == counts_with()


def test_reordered_pair_is_put_in_order():
    buf = reorder.ReorderBuffer(3)
    assert seqs(buf.push(pkt(1), 0.0)) == [1]
    assert buf.push(pkt(3), 0.0) == []
    assert seqs(buf.push(pkt(2), 0.0)) == [2, 3]
    assert buf.counts == counts_with(held=1, reordered=1)


def test_longer_reorder_is_put_in_order():
    buf = reorder.ReorderBuffer(3)
    assert seqs(buf.push(pkt(1), 0.0)) == [1]
    assert buf.push(pkt(4), 0.0) == []
    assert buf.push(pkt(3), 0.0) == []
    assert seqs(buf.push(pkt(2), 0.0)) == [2, 3, 4]
    assert buf.counts == counts_with(held=2, reordered=1)


def test_duplicate_of_a_held_packet_is_dropped_and_counted():
    buf = reorder.ReorderBuffer(3)
    buf.push(pkt(1), 0.0)
    assert buf.push(pkt(3), 0.0) == []
    assert buf.push(pkt(3), 0.0) == []
    assert seqs(buf.push(pkt(2), 0.0)) == [2, 3]
    assert buf.counts == counts_with(held=1, duplicate=1, reordered=1)


def test_late_packet_passes_through_for_the_receiver_to_count():
    buf = reorder.ReorderBuffer(3)
    buf.push(pkt(1), 0.0)
    buf.push(pkt(2), 0.0)
    assert seqs(buf.push(pkt(2), 0.0)) == [2]
    assert buf.counts == counts_with(late=1)


def test_missing_packet_is_given_up_after_the_wait():
    buf = reorder.ReorderBuffer(3)
    assert seqs(buf.push(pkt(1), 0.0)) == [1]
    assert buf.push(pkt(3), 0.0) == []
    assert buf.release_due(0.05) == []
    assert seqs(buf.release_due(0.07)) == [3]
    assert buf.counts["gaps_given_up"] == 1
    assert seqs(buf.push(pkt(2), 0.08)) == [2]
    assert buf.counts["late"] == 1


def test_missing_packet_is_given_up_when_the_buffer_is_full():
    buf = reorder.ReorderBuffer(2)
    assert seqs(buf.push(pkt(1), 0.0)) == [1]
    assert buf.push(pkt(3), 0.0) == []
    assert buf.push(pkt(4), 0.0) == []
    assert seqs(buf.push(pkt(5), 0.0)) == [3, 4, 5]
    assert buf.counts == counts_with(held=3, gaps_given_up=1)


def test_sequence_wrap_is_ordered():
    buf = reorder.ReorderBuffer(3)
    assert seqs(buf.push(pkt(65535), 0.0)) == [65535]
    assert buf.push(pkt(1), 0.0) == []
    assert seqs(buf.push(pkt(0), 0.0)) == [0, 1]
    assert buf.counts == counts_with(held=1, reordered=1)


def test_large_jump_resets_the_expected_sequence():
    buf = reorder.ReorderBuffer(3)
    assert seqs(buf.push(pkt(1), 0.0)) == [1]
    assert seqs(buf.push(pkt(5000), 0.0)) == [5000]
    assert seqs(buf.push(pkt(5001), 0.0)) == [5001]
    assert buf.counts == counts_with(jumps=1)


def test_large_jump_flushes_held_packets_first():
    buf = reorder.ReorderBuffer(3)
    assert seqs(buf.push(pkt(1), 0.0)) == [1]
    assert buf.push(pkt(3), 0.0) == []
    assert seqs(buf.push(pkt(5000), 0.0)) == [3, 5000]
    assert buf.counts == counts_with(held=1, gaps_given_up=1, jumps=1)


def test_other_ssrc_passes_through_and_does_not_move_state():
    buf = reorder.ReorderBuffer(3)
    assert seqs(buf.push(pkt(1), 0.0)) == [1]
    assert seqs(buf.push(pkt(9, ssrc=0x55555555), 0.0)) == [9]
    assert seqs(buf.push(pkt(2), 0.0)) == [2]
    assert buf.counts == counts_with(other_ssrc=1)


def test_invalid_datagram_passes_through():
    buf = reorder.ReorderBuffer(3)
    for bad in (b"\x00\x01", bytes(12)):
        assert buf.push(bad, 0.0) == [bad]
    assert seqs(buf.push(pkt(1), 0.0)) == [1]
    assert buf.counts == counts_with()


def test_flush_releases_everything_in_order():
    buf = reorder.ReorderBuffer(3)
    buf.push(pkt(1), 0.0)
    assert buf.push(pkt(3), 0.0) == []
    assert buf.push(pkt(4), 0.0) == []
    assert seqs(buf.flush()) == [3, 4]
    assert buf.counts["gaps_given_up"] == 1
    assert buf.flush() == [] and buf.pending == 0


def test_depth_is_validated():
    for bad in (-1, 11, True, 1.5, "2"):
        with pytest.raises(ValueError):
            reorder.ReorderBuffer(bad)
    reorder.ReorderBuffer(0)
    reorder.ReorderBuffer(10)


def test_held_packets_never_exceed_depth():
    buf = reorder.ReorderBuffer(2)
    buf.push(pkt(1), 0.0)
    assert buf.push(pkt(3), 0.0) == [] and buf.pending == 1
    assert buf.push(pkt(5), 0.0) == [] and buf.pending == 2
    assert seqs(buf.push(pkt(7), 0.0)) == [3]
    assert buf.pending == 2
    assert buf.counts["gaps_given_up"] == 1


def test_reordered_stream_through_the_receiver_keeps_all_audio():
    buf = reorder.ReorderBuffer(3)
    rx = rtp.Receiver(PT)
    gaps = []
    for s in (1, 3, 2):
        for d in buf.push(pkt(s), 0.0):
            got = rx.handle(d)
            gaps.append(None if got is None else got[1])
    assert gaps == [0, 0, 0]
    assert rx.counts["accepted"] == 3
    assert rx.counts["duplicate_or_late"] == 0
