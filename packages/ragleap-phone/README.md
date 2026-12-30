# ragleap-phone

**Status: pre-alpha, version 0.4.0. A media library, not a phone product.** It handles the audio of one call over RTP once something else (a PBX, a SIP server) has set the call up. It does not place or answer calls by itself, and it has never been tried against a real PBX or trunk.

## What it has

Standard library only, no runtime dependencies, Python 3.10 or newer (the test suite was run on Linux, macOS and Windows with Python 3.10 to 3.15 by contributors, one run each; on Python 3.13 and later the two G.711 tests that compare against the standard library audioop module are skipped, because audioop was removed in 3.13, so that cross-check runs only on 3.10 to 3.12):

- `Frame`, a frozen audio frame (16-bit PCM, mono) that carries its own sample rate and timestamp.
- `Resampler`: 16 kHz to and from 8 kHz and 48 kHz (windowed-sinc filters copied from ragleap-voice, checked against them by a test).
- G.711 mu-law and A-law, and the inbound and outbound audio paths built on them. The mu-law encoder and the A-law tables are not verified against the standard.
- RTP packet parsing and building for G.711 (static payload types 0 and 8) with a receiver that drops late and duplicate packets, fills loss gaps with silence and resynchronises after sequence restarts by fixed rules.
- An opt-in reorder buffer (EndpointConfig.reorder_depth, off by default) and an arrival jitter estimate (RtpCall.jitter_ms, the RFC 3550 estimator): tested with hand-built packets, two simulations and one run over loopback sockets, not on a real network.
- `RtpMediaEndpoint`: one call over UDP. It listens on 127.0.0.1 unless the operator opts in to another address, and the operator supplies the expected remote address. Rate limit, idle timeout (10 s) and maximum call length are built in. No audio, payload, number or address is logged.
- Receiving DTMF (RFC 4733, or from the ARI event in the experimental adapter), off by default and without integrity: do not use it for PINs.
- The adapter interfaces (`Adapter`, `Call`, `Capabilities`, `Event`) that a signalling backend would implement. No backend is supported; one experimental Asterisk adapter exists (see "Experimental: Asterisk over ARI" below).

## What it does not have

SIP signalling (hangup() ends only our media), several calls at once, sending DTMF, SRTP, RTCP, a jitter buffer that smooths arrival times (only the opt-in reorder buffer exists), any supported backend adapter (jambonz, LiveKit, WebSocket), Twilio behind the adapter, and anything for Asterisk beyond the experimental modules described below. Media is not encrypted or authenticated. Emergency calling will never be supported.

## Experimental: Asterisk over ARI

Three modules let an Asterisk server hand the audio of one call to `RtpMediaEndpoint`: `ragleap_phone.ari_adapter` (the call sequence), `ragleap_phone.ari_client` (HTTP requests, standard library only) and `ragleap_phone.ari_events` (the event stream, needs the optional extra: `pip install "ragleap-phone[ari]"`, which installs `websockets` 16 or newer). They are not exported from the package: import them from their own submodules. They were run against Asterisk 22.12.0 on one laptop over loopback (a Local channel pair, 18 runs, and a few SIP calls from SIPp) and nowhere else. `hangup_caller` defaults to True so that the caller's channel is deleted when our side ends first; that default was run once against Asterisk. With `accept_dtmf=True` (off by default) the digits of the caller arrive as `dtmf` events; one run with one digit. Not tested: a real network, a SIP phone, a PBX or trunk, NAT, authentication, SRTP, more than one digit from a SIP caller, several calls, other Asterisk versions. There is no adapter for jambonz, LiveKit, WebSocket or Twilio.

## Evidence

- 329 unit tests pass with 1 skipped on a clean checkout (fakes and loopback sockets only; the skipped one is the opt-in real-socket test).
- One run against Asterisk 22.12.0 on loopback with a synthetic tone, the UnicastRTP route only, one run per case. Details and limits: docs/design/real-traffic-test-asterisk.md in the repository.
- Not tested: a real PBX or trunk, packet loss and jitter on a real network (the reorder buffer was only simulated and run once over loopback sockets), SRTP, real calls of any length.
- For speech recognition on telephone-quality audio, ragleap-voice has simulated measurements only: an 8 kHz mu-law path alone cost no measurable accuracy on clean read speech, while noise together with that path did.

## More

The goal is phone calls for RagLeap without Twilio, as independent of any single provider as possible. Speech stays in ragleap-voice. The plan, decisions and conventions are in docs/HANDOVER.md and docs/design/media-release-plan.md in the repository (packages/ragleap-phone at github.com/ragleap/ragleap-core). The call for contributors, country by country, is issue 814 in the ragleap-core repository.
