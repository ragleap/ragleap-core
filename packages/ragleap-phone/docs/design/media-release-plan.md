# ragleap-phone: what a media-only first release would be (proposal, 2026-12-01)

Status: proposal for the owner. Nothing here changes code, workflows or the README. Evidence tags: [read] read in a file; [tested] covered by the unit tests; [plan] an intention; [unread] not read.

## 1. Where the package stands

[read] Version 0.0.0, not released. Modules: frame, adapter, resample, g711, audiopath, rtp, endpoint, udp (standard library only). Tests: 245 passed, 1 skipped on a clean checkout of main [tested, fakes and loopback only]. CI has one job, ragleap-phone-tests (Python 3.10 and 3.12), including the check that the copied filters match ragleap-voice. There is no release tag pattern, no publish job and no wheel smoke job. The README says "planned". docs/HANDOVER.md sets five phases, each done only with evidence: 0 design, 1 Twilio behind an adapter, 2 a self-hosted SIP backend with a real answered call, 3 local speech through ragleap-voice, 4 an on-premises guide.

One real-traffic run exists: Asterisk 22.12.0 on loopback, synthetic tone, the UnicastRTP route only, one run per case (docs/design/real-traffic-test-asterisk.md). Never tested: a real PBX or trunk, packet loss, jitter, hang-up from the signalling side, SRTP.

## 2. What a media-only 0.1.0 would contain

The media layer as it is: frames, the sample-rate converter, G.711, RTP packet parsing and building, and a one-call UDP endpoint (loopback by default, operator-supplied remote address, rate limits, no logging of audio or addresses). Documented as a media library that a signalling backend feeds, not as a phone product. A README that says so, names the Asterisk loopback run and its limits, and drops the word "planned" only if that is the truth of the release.

## 3. What stays out, and is said so

SIP signalling (hangup() ends our media only), several calls and port allocation, sending DTMF, SRTP, RTCP, a jitter buffer, any backend adapter (jambonz, LiveKit, Asterisk, WebSocket), the Twilio adapter, local speech wiring. Emergency calling is never supported.

## 4. Release wiring needed (protected files, owner merges) [plan]

Modelled on the ragleap-voice job in .github/workflows/release.yml [read]: a ragleap-phone-v* tag glob; a ragleap-phone entry in the package choice; a publish-ragleap-phone job (Python 3.11, check that the tag equals the pyproject version and that the package's own version agrees, build, check one wheel and one sdist, the licence file and no runtime dependencies, smoke test in a clean environment, TestPyPI on dispatch and PyPI only on a tag push); and a wheel smoke job in ci.yml. The voice job's manifest and lock checks do not apply. Open: whether the package exposes __version__ and a command line (the pyproject beyond name, version and Python floor was not read), so the smoke test may be an import and nothing more. Also needed: the PyPI trusted-publishing entry and the environments for the new name, which only the owner can set up [unread: how that is done].

## 5. Evidence still missing before anyone calls it working

A real PBX or trunk call; loss, reordering, uneven bursts and the marker bit after a pause; hang-up from the signalling side; SRTP; the externalMedia route; a call longer than the 10 s idle timeout rule; recognition accuracy on real 8 kHz audio. Simulated telephone audio is the only recognition evidence (ragleap-voice benchmarks: the 8 kHz mu-law path alone cost no measurable accuracy; noise plus that path did).

## 6. Decisions for the owner

1. Is a media-only release acceptable at all? It departs from the HANDOVER rule that phase 2 needs a real answered call. If yes, the label must be a media library, pre-alpha.
2. Which self-hosted backend first: Asterisk (a loopback run exists), jambonz or LiveKit SIP.
3. A throwaway server or trunk for a real-call test costs money; nothing is planned without the owner's go.
4. Moving the Twilio code behind the adapter needs the team that owns channels/voice.
