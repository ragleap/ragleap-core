# Design note: a first backend adapter over Asterisk externalMedia (planned)

Status: planned. Nothing here is built or tested. Read on 2026-12-08: the Asterisk documentation page External Media and ARI (the whole page) and our own loopback records in real-traffic-test-asterisk.md, sections 5 to 7. The ARI reference pages for reading a channel variable and for the event websocket were not read: every request shape below that comes from them is marked unverified. The documentation page is licensed CC BY-SA 3.0; this note paraphrases it and copies none of it.

## What is known
From the documentation page [read]:
- A POST to /channels/externalMedia creates a channel. Required: the Stasis application name, the media destination as host:port (an IP address is better than a name: a name makes Asterisk do a synchronous DNS lookup that can delay the reply) and the format. There is no negotiation: Asterisk transcodes the bridge media to the format given.
- In the first release only UDP, RTP encapsulation, direction both and client mode are supported; in client mode Asterisk starts the connection to the external host. Other transports are expected; which Asterisk versions have them is not stated there.
- The new channel is an ordinary ARI channel: it is usually put in a bridge, deleting it hangs it up, and the application is subscribed to its events automatically.
- The driver underneath is UnicastRTP, which sets UNICASTRTP_LOCAL_ADDRESS and UNICASTRTP_LOCAL_PORT: the local address and port that media can be sent to.
From our own records [measured, Asterisk 22.12.0, loopback, one run per case, the UnicastRTP route started from the console, not through ARI]:
- Every packet came from exactly the address and port in those two variables, so the endpoint's source check works with the values the channel reports. The endpoint accepted all packets once expect_remote() was set.
- No telephone-event packets appeared on this route (only payload type 0), so the endpoint's receive-DTMF option does not apply to it. How digits would arrive (for example as ARI events) was not checked.
- core show channeltypes lists WebSocket and AudioSocket channel drivers. They were not evaluated.
Not tested: the externalMedia route itself, ARI, a hang-up from the signalling side, loss and jitter, any real PBX or trunk, Docker (one forum report, not checked, of no media with Asterisk in Docker).

## Planned sequence (inbound call first)
1. Start RtpMediaEndpoint on loopback and read local_address.
2. Open the ARI event connection for the Stasis application (a websocket; unverified shape).
3. On the event for a caller entering the application: create the externalMedia channel with external_host set to the endpoint's IP address and port, the format matching the endpoint's law (ulaw or alaw), and the application name.
4. Read UNICASTRTP_LOCAL_ADDRESS and UNICASTRTP_LOCAL_PORT of the new channel through ARI (request shape unverified) and call expect_remote() with them.
5. Put the caller and the external media channel in a bridge. Audio now flows through the endpoint's call object.
6. When Asterisk reports that the caller left, end our call object (hangup() ends our media only). When our call ends by timeout or by the application, delete the external media channel and then end the caller's channel only if the operator asked for that.

## Failure handling (planned)
- Channel creation fails or answers with something unexpected: no call object is handed on; an error event with a reason code, no payload.
- The variables are missing or are not an IP address and a port: delete the channel, error event.
- Packets arrive from another source (counted as wrong_source): after a short wait the adapter reads the counters and reports it as an error event instead of leaving a silent call.
- The ARI connection drops: end the call objects, do not reconnect silently.

## The event connection
The Python standard library has no websocket client. Options, none chosen: an optional extra that uses an established library (its licence must pass the allowlist first, and it would stay out of the core), a minimal client of our own (small, but framing and masking are security-sensitive and would need their own tests), or a separate worker process. The independence rule is that the core stays standard library only and heavy things are optional extras or isolated workers.

## Security rules for the adapter
- ARI user and password are never logged and never stored in the repository. ARI is expected on loopback; a non-loopback ARI address needs an explicit opt-in, as for the endpoint.
- Event content is data from outside: caller numbers and names are never logged and are not passed on unless the operator opts in; channel ids are checked against a strict character set before they are used in a request path.
- The expected remote still comes from the operator side of the setup (here the channel variables read over ARI), never from packets.
- Emergency calling is never supported. The adapter does no signalling of its own.

## Open questions
- Whether the adapter is a module of this package (as an optional extra) or a separate package.
- Several calls: the endpoint carries one call, so each call needs its own endpoint and port.
- Where digits come from.
- Whether a linear format would let the endpoint skip G.711.
- Outbound calls.
- Which Asterisk versions: only 22.12.0 was used.

## Evidence needed before any claim
One answered call through ARI and externalMedia on a stated Asterisk version with the endpoint counters written down; a hang-up from the signalling side; a loss and jitter run with the limits stated. Predictions first, misses recorded.
