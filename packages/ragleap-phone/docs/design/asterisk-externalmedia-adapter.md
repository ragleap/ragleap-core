# Design note: a first backend adapter over Asterisk externalMedia (planned)

Status: planned. Nothing here is built or tested. Read on 2026-12-08 from the Asterisk documentation page External Media and ARI and from forum reports; forum reports are third-party statements.

## What the documentation says
- The externalMedia resource creates a channel whose media goes to an address the application names. The format is required; there is no negotiation, and Asterisk transcodes the bridge media into that format.
- In the first release only direction both is supported.
- The transport underneath is the UnicastRTP channel driver, which sets the channel variables UNICASTRTP_LOCAL_ADDRESS and UNICASTRTP_LOCAL_PORT.
- A third-party client library shows a websocket transport option. Not checked against Asterisk documentation; version support unknown.

## What it means for this package
- RtpMediaEndpoint drops every datagram until expect_remote() is called. An adapter must therefore create the channel, read Asterisk's local address and port, and call expect_remote() before audio is expected.
- The format ulaw maps to the existing G.711 path. Whether a linear format could skip the codec is unverified.
- Hang-up, answer and ring state arrive as ARI events. They belong in the adapter, not in the media endpoint, so the core stays standard library only. ARI needs an HTTP and websocket client, so the adapter would be an optional extra or a separate worker.

## Rules that stay
- Loopback by default; the operator supplies the expected remote; no audio, payload, number or address in logs; rate limit, call length limit and idle timeout stay as they are.
- ARI credentials are never logged or stored in the repository.

## Not decided
- Whether the adapter is a module in this package or a separate package.
- How the Asterisk host and ports are allocated when there is more than one call (the endpoint handles one call today).
- How to test without a real trunk: a local Asterisk with a loopback call, as in the existing runbook, is the first step. A real answered call needs a trunk and is Antony's decision.
- A jitter buffer is not built. Until one exists, loss and reordering are untested claims, and the release stays labelled a media library.

## Evidence needed before any claim
One answered call through the adapter on a stated Asterisk version; hang-up from the signalling side; a loss and jitter run with the limits stated. Predictions first, misses recorded.
