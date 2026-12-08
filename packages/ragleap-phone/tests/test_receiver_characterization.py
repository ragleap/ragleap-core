"""Characterization of Receiver.handle() as it is on 2026-12-08 (docs/design/jitter-buffer.md).

These tests pin what the code does today, including weak points; they are not a statement that the behaviour is good. Each
expected value was written down before the first run. Hand-built packets only: this shows self-consistency, not interoperability.
"""

from ragleap_phone import rtp

PT = rtp.PAYLOAD_TYPES["ulaw"]
SSRC = 0x11223344
PAYLOAD = b"\xff" * 160


def pkt(seq, ts, ssrc=SSRC):
    return rtp.build(PT, seq, ts, ssrc, PAYLOAD)


def feed(rx, packets):
    """Return the list of gaps of accepted packets (None for a dropped one)."""
    out = []
    for p in packets:
        got = rx.handle(p)
        out.append(None if got is None else got[1])
    return out


def test_in_order_has_no_gaps():
    rx = rtp.Receiver(PT)
    assert feed(rx, [pkt(1, 0), pkt(2, 160), pkt(3, 320)]) == [0, 0, 0]
    assert rx.counts["accepted"] == 3


def test_single_loss_gives_one_packet_of_gap():
    rx = rtp.Receiver(PT)
    assert feed(rx, [pkt(1, 0), pkt(3, 320)]) == [0, 160]


def test_burst_loss_gap_covers_every_missing_packet():
    rx = rtp.Receiver(PT)
    assert feed(rx, [pkt(1, 0), pkt(10, 1440)]) == [0, 1280]


def test_reordered_packet_is_dropped_as_late_and_loses_audio():
    rx = rtp.Receiver(PT)
    # packet 3 arrives before packet 2: 3 is accepted with a gap that stands for 2, then 2 is dropped
    assert feed(rx, [pkt(1, 0), pkt(3, 320), pkt(2, 160)]) == [0, 160, None]
    assert rx.counts["duplicate_or_late"] == 1
    assert rx.counts["accepted"] == 2


def test_duplicate_is_dropped():
    rx = rtp.Receiver(PT)
    assert feed(rx, [pkt(1, 0), pkt(2, 160), pkt(2, 160)]) == [0, 0, None]
    assert rx.counts["duplicate_or_late"] == 1


def test_sequence_wrap_is_accepted():
    rx = rtp.Receiver(PT)
    assert feed(rx, [pkt(65535, 0), pkt(0, 160)]) == [0, 0]


def test_other_ssrc_is_dropped_and_the_first_stays_in_force():
    rx = rtp.Receiver(PT)
    assert feed(rx, [pkt(1, 0), pkt(2, 160, ssrc=0x55555555), pkt(2, 160)]) == [0, None, 0]
    assert rx.counts["ssrc_changed"] == 1


def test_long_gap_is_capped_and_counted():
    rx = rtp.Receiver(PT)
    assert feed(rx, [pkt(1, 0), pkt(100, 99 * 160)]) == [0, rx.max_gap * rtp.GAP_UNIT]
    assert rx.counts["long_gaps"] == 1


def test_large_jump_is_dropped_then_resynchronised_by_the_next_packet():
    rx = rtp.Receiver(PT)
    assert feed(rx, [pkt(1, 0), pkt(5000, 800000), pkt(5001, 800160)]) == [0, None, 0]
    assert rx.counts["jump_dropped"] == 1
    assert rx.counts["resyncs"] == 1
