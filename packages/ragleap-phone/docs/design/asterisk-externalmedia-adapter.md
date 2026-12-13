# Design note: a first backend adapter over Asterisk externalMedia (planned)

Status: the adapter core (ari_adapter.py), the REST half of an ARI client (ari_client.py, urllib only) and the event stream half (ari_events.py, optional extra ari with the websockets library) are built. The core is tested with fakes; the REST half against a fake ARI server on loopback over real sockets; the event stream with a fake connection and, when the extra is installed, against a real websocket server on loopback. Nothing is exported. The three halves were run together against Asterisk 22.12.0 in 18 runs on one laptop over loopback (runs 2 to 8 lost 0.6 to 0.9 s of audio for a reason not found; runs 9 to 18 were clean); one SIP call from SIPp through the PJSIP stack of Asterisk also worked once (real-traffic-test-asterisk-sip.md) (real-traffic-test-asterisk-ari.md). The rest is planned. Read on 2026-12-08: the Asterisk documentation page External Media and ARI (the whole page) and our own loopback records in real-traffic-test-asterisk.md, sections 5 to 7. The ARI reference pages themselves were not read; on 2026-12-08 the ARI requests were read only in secondary sources (see the section ARI requests), and the response shapes are unverified. The documentation page is licensed CC BY-SA 3.0; this note paraphrases it and copies none of it.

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
2. Open the ARI event connection for the Stasis application (a websocket; see the section ARI requests).
3. On the event for a caller entering the application: create the externalMedia channel with external_host set to the endpoint's IP address and port, the format matching the endpoint's law (ulaw or alaw), and the application name.
4. Read UNICASTRTP_LOCAL_ADDRESS and UNICASTRTP_LOCAL_PORT of the new channel through ARI (see the section ARI requests) and call expect_remote() with them.
5. Put the caller and the external media channel in a bridge. Audio now flows through the endpoint's call object.
6. When Asterisk reports that the caller left, end our call object (hangup() ends our media only). When our call ends by timeout or by the application, delete the external media channel and then end the caller's channel too, unless the operator passes hangup_caller=False (decided 2026-12-13: the default is True; in the SIP test the caller stayed up on a silent line after our side ended by its idle timeout; not re-run since the change).

## ARI requests (read in secondary sources on 2026-12-08)
- Credentials: an ARI user is defined in ari.conf, and the same credentials serve the REST interface and the websocket [read, Asterisk documentation on broadcast channels].
- Events: an external application opens a websocket on the ARI events resource and names its application (a GET to /ari/events with an app parameter; a subscribe-all option exists) [read, Asterisk documentation on outbound websockets]. The same page says that upcoming releases can instead make Asterisk open the websocket connection to the application. Either direction needs a websocket implementation on our side, a client or a server; the standard library has neither.
- Reading a channel variable: a GET on the variable resource of the channel, with the channel id in the path and the variable name as a required query parameter [third-party client library documentation, not the Asterisk reference]. The response is a Variable object; the name of its value field is unverified (from memory).
- Hang up: a DELETE on the channel resource [same third-party library].
- An example client passes the credentials as an api_key query parameter. Credentials in a URL end up in access logs and error messages: the adapter never logs a request URL and prefers HTTP basic authentication if Asterisk accepts it (unverified).
- Read on 2026-12-09 in the Asterisk reference pages: the bridge calls (create with a list of type attributes that includes mixing, addChannel with a required channel parameter and an error for a channel that is not in a Stasis application, delete), hanging up a channel (a DELETE on it), externalMedia (since 16.6 and 17.1; parameters app, external_host, format and an optional channelId; it returns a Channel) and that reading a channel variable returns a Variable.
- Observed in 18 runs on Asterisk 22.12.0 (2026-12-11, real-traffic-test-asterisk-ari.md): the REST requests accepted basic authentication (200 with, 401 without); the websocket upgrade was accepted with the header alone; the start event carried channel.id; the externalMedia reply carried id; the variable reply carried value; the bridge reply carried id. One machine and one Asterisk version prove little. Still not read in the reference: the Variable and Bridge models, the event websocket, and which Asterisk versions have each feature.

## Event stream (decided 2026-12-10)
The websocket comes from an optional extra, ari, which installs the websockets library (BSD-3-Clause, releases with provenance attestations, an asyncio client). It is imported only when an event source is used, so importing ragleap_phone never needs it and the core stays standard library only. Read on 2026-12-10: the newest release (17.4, 2026-10-30) requires Python 3.11 or newer; in a probe on Python 3.10 (a throwaway environment on the build host) pip resolved 16.1.1, which lists no runtime requirements, offers the client in websockets.asyncio.client, and whose connect takes additional_headers, proxy and open_timeout among its options. Rules in ari_events.py: no credentials in the URL (basic authentication in a header; ARI accepted it on the upgrade in one run on 22.12.0); proxy=None is passed so that proxy settings from the environment are not used (the meaning of that option was taken from its name and from memory, not read); the library's own logger is replaced by a silent one because a library may log request headers at debug level, and a test checks the client side with the real library; messages must be text JSON objects of at most 64 KiB; errors are short codes only; the module fails closed when the installed library lacks an option it needs. The lower bound of the extra (15) is from memory.

## Failure handling (planned)
- Channel creation fails or answers with something unexpected: no call object is handed on; an error event with a reason code, no payload.
- The variables are missing or are not an IP address and a port: delete the channel, error event.
- Packets arrive from another source (counted as wrong_source): after a short wait the adapter reads the counters and reports it as an error event instead of leaving a silent call.
- The ARI connection drops: end the call objects, do not reconnect silently.

## The event connection
The Python standard library has no websocket client. Options, none chosen: an optional extra that uses an established library (its licence must pass the allowlist first, and it would stay out of the core), a minimal client of our own (small, but framing and masking are security-sensitive and would need their own tests), or a separate worker process. The independence rule is that the core stays standard library only and heavy things are optional extras or isolated workers.

## Security rules for the adapter
- ARI user and password are never logged and never stored in the repository, and no request URL is logged (some clients put the credentials in the query string). ARI is expected on loopback; a non-loopback ARI address needs an explicit opt-in, as for the endpoint.
- Event content is data from outside: caller numbers and names are never logged and are not passed on unless the operator opts in; channel ids are checked against a strict character set before they are used in a request path.
- The expected remote still comes from the operator side of the setup (here the channel variables read over ARI), never from packets.
- Emergency calling is never supported. The adapter does no signalling of its own.

## Open questions
- DTMF from a SIP caller: Asterisk consumed the telephone-event packets in the SIP test (inferred, not checked), so digits would have to come from ARI events (ChannelDtmfReceived, shape from memory). Mapping them to dtmf events on the call is planned, not built; it needs the digit validated, the existing rate limit and backlog, and a decision whether digits from callers are accepted at all (they have no integrity, never for PINs).
- The REST half and the event stream half of the ARI client are written (ari_client.py, ari_events.py); the event stream needs the optional extra ari. Run 18 times against Asterisk 22.12.0 on one laptop (see the runbook); the event shapes seen were as assumed; the other versions are untried. The event shapes the core assumes (StasisStart, StasisEnd and ChannelDestroyed carrying a channel id) come from memory and secondary sources.
- Whether the adapter is a module of this package (as an optional extra) or a separate package.
- Several calls: the endpoint carries one call, so each call needs its own endpoint and port.
- Where digits come from.
- Whether a linear format would let the endpoint skip G.711.
- Outbound calls.
- Which Asterisk versions: only 22.12.0 was used.

## Evidence needed before any claim
One answered call through ARI and externalMedia on a stated Asterisk version with the endpoint counters written down; a hang-up from the signalling side; a loss and jitter run with the limits stated. Predictions first, misses recorded.
