# Design note: a jitter buffer for the receive path (planned)

Status: planned. Nothing here is built or tested. The RTP details below are written from the standard as remembered and are unverified until checked against RFC 3550 and RFC 3551 and against the endpoint source; the open questions say what to confirm first.

## Why
The 0.1.0 release is a media layer. Its evidence is loopback runs with no loss, no reordering and no delay variation. Every statement about behaviour on a real network is therefore untested, and the release is labelled accordingly. A jitter buffer is the missing piece between packets that arrive unevenly and frames handed to speech recognition at a steady pace.

## What the buffer must do
- Order packets by the 16-bit sequence number, with wrap-around handled.
- Drop duplicates and count them.
- Release frames at a steady pace after a small starting delay, so that late packets within the window are still used.
- Treat a packet that arrives after its slot has been released as late: drop it and count it.
- Treat a missing packet as lost: emit a marked gap frame (silence), count it, and never invent speech.

## Starting design
- Fixed depth first, adaptive later. A fixed depth is easy to test and to reason about; an adaptive depth needs a jitter estimate and a rule for changing delay without audible or recognition damage.
- Depth and maximum delay are options with stated defaults. The defaults are starting values to be measured, not recommendations. The added delay is a direct cost for a voice agent, so the note states it as a trade-off and not a free improvement.
- Loss handling is silence fill plus a counter and an event. No concealment of speech: recognition input should not contain made-up audio.
- Interarrival jitter is reported as a counter using the estimator in RFC 3550 (a running average with gain 1/16 over the difference in transit time). Unverified from memory; confirm against the RFC text before use.

## Limits and safety rules that stay
- Memory stays bounded: the buffer never holds more than a fixed number of frames, below the existing queue limit.
- The rule that audio may not run ahead of real time by more than the existing limit stays in force.
- The packet rate limit, maximum call length and idle timeout stay as they are.
- Counters only. No audio, payload, number or address is logged.
- A change of SSRC, a large jump in timestamp or a long silence resets the buffer and is counted as an event. Whether to accept a new SSRC at all is a security question: the operator-supplied expected remote already limits who can send, and a reset must not widen it.

## Open questions (confirm from source or standard first)
- The frame size the endpoint produces today and how the existing queue and the real-time rule interact with a buffer in front of them.
- Whether the endpoint already reorders or only forwards in arrival order.
- The G.711 packet interval and timestamp step assumed (commonly 20 ms and 160 ticks at 8 kHz; confirm).
- Where the buffer lives: in the endpoint, or as a separate small class the endpoint uses, which would be easier to test.
- Whether the send side needs pacing of its own; this note covers receive only.

## Tests planned
- Unit tests with a fake clock and no sockets: in order, reordered, duplicated, a single loss, a burst of loss, sequence wrap, late arrival beyond the window, timestamp jump, SSRC change.
- A deterministic stream generator so the same input always gives the same output.
- Network emulation (delay, jitter, loss) between the endpoint and Asterisk using the existing loopback runbook, outside CI, with limits stated: one machine, synthetic tone or read speech, no real carrier.

## Evidence needed before any claim
Predictions written first and misses recorded. A claim about loss or jitter tolerance needs a run with the emulation settings, the buffer depth and the recognition result all stated. Until then the package makes no such claim.
