# Design note: a jitter buffer for the receive path (planned)

Status: planned. An opt-in reorder buffer (reorder.py, EndpointConfig.reorder_depth, default 0 which changes nothing) is wired into the endpoint and tested with hand-built packets; it is not exported and has not been tried on a real network; an arrival jitter estimate (RtpCall.jitter_ms) is also built; nothing else in this note is built. The section on today's behaviour was read from rtp.py and endpoint.py on 2026-12-08; it is a reading of the code, not yet pinned by tests and not a measurement. Details from RFC 3550 are from memory and unverified. This note replaces an earlier version that was written before the source was read and was partly wrong.

## What the receive path does today (read from source)
- Receiver.handle() fixes the SSRC of the call at the first valid datagram. A packet with a different SSRC is counted as ssrc_changed and dropped; there is no reset.
- A sequence number up to MAX_DROPOUT (3000) ahead is accepted. One up to MAX_MISORDER (100) behind or equal is dropped and counted as duplicate_or_late; there is no reorder buffer. A larger jump is dropped until a second packet follows it consecutively, then the call resynchronises (counted as resyncs). Both limits are marked starting values.
- For an accepted packet the receiver returns a gap: the number of 8 kHz samples missing before it, from the timestamp difference, capped at 50 packets of 160 samples (longer gaps are counted as long_gaps). The gap cannot tell lost packets from silence suppression.
- The endpoint puts a silence frame of that length before the packet, limited by the rule that audio may not run ahead of real time by more than 2 s (fill_limited, ahead_of_clock). Frames go to a queue of 500 as they arrive; there is no pacing and no jitter estimate.
- The file states that it was tested with hand-built byte strings and not with real captures: this shows self-consistency, not interoperability.

## Consequences (reading, to be confirmed by tests)
- Loss already becomes silence. A buffer is not needed for that.
- A packet that arrives out of order costs real audio: the later packet is accepted with a gap that is filled with silence, and the earlier packet is then dropped as late. A small reorder buffer would keep that audio.
- If a backend changes SSRC during a call (for example after hold or transfer), all later packets are dropped until the idle timeout ends the call. Whether Asterisk does this is untested.
- No counter reports jitter, so nothing today can say how uneven the arrival was.

## What a first step could be
1. Pin today's behaviour with tests that fake the clock and use no sockets: in order, one loss, a burst of loss, reordered (1, 3, 2), duplicated, sequence wrap, a timestamp jump, an SSRC change. Write predictions first and record the misses.
2. Counters: the reorder buffer counts reordered packets (done). The arrival jitter estimate (the estimator of RFC 3550 section 6.4.1, read in the RFC on 2026-12-29) is RtpCall.jitter_ms, measured in arrival order before the buffer (done). Both were released in 0.2.0.
3. Only if the tests and a network-emulation run show a loss of audio: a small reorder buffer with a fixed depth of a few packets, an option with a stated default. The added delay is a cost for a voice agent and is stated as a trade-off.
4. Decide separately, as a security question, whether and how a new SSRC may be accepted. The operator-supplied expected remote already limits who can send; a change must not widen it.

## Rules that stay
- No concealment of speech: recognition input must not contain invented audio; silence fill stays.
- Memory stays bounded, below the existing queue limit; the real-time limit, packet rate limit, call length limit and idle timeout stay.
- Counters only. No audio, payload, number or address is logged.

## Open questions
- The jitter estimate takes its SSRC from the first audio packet it sees, not from the Receiver; if an unreadable first datagram has another SSRC, the estimate ignores the real packets. Same limit as in the buffer.
- Start of the stream: the buffer and the Receiver take the first packet that arrives as the start of the stream, so an earlier packet that arrives later is dropped as late. Seen in a simulation (benchmarks/phone/README.md). Not fixed; a fix would hold the first packets briefly and add delay at the start of a call.
- The buffer fixes its SSRC from the first datagram that looks like RTP, the Receiver from the first valid one. If an unreadable first datagram from the expected source has another SSRC, reordering is off for that call (it behaves as depth 0). A test pins this; whether to align the two is open.
- The values MAX_DROPOUT and MAX_MISORDER were never measured on a real network.
- Whether the buffer belongs in Receiver or in a separate class that is easier to test.
- Whether the send side needs pacing of its own; this note covers receive only.
- How to emulate delay, jitter and loss between the endpoint and Asterisk with the existing loopback runbook, outside CI, with limits stated (one machine, synthetic tone or read speech, no real carrier).

## Evidence needed before any claim
A claim about loss or jitter tolerance needs a run with the emulation settings, the buffer depth and the recognition result all stated. Until then the package makes no such claim.
