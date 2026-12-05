# ragleap-phone 0.1.0: a loopback check of the published wheel (2026-12-04)

Status: a record of one run, not a test suite. Evidence tags: [measured] our own run, one run; [read] read in a file.

## What was run

[measured] The published ragleap-phone 0.1.0 wheel, installed in a fresh environment (Python 3.12.3, laptop, loopback only), not the repository source. A script started RtpMediaEndpoint on port 0 with a real UDP socket and the expected remote set in the configuration, then sent 50 G.711 mu-law RTP packets of 160 samples (a 440 Hz tone at 8 kHz, 1.0 s, one packet every 20 ms) from the expected remote, and 3 packets from another source port. The call's audio_in() was read to the end and the endpoint was closed.

## What it showed

- 51 frames, all at 16 kHz, 16,000 samples in total (1.00 s). The level of the output was within 1 percent of the input tone (rms 5626 against about 5657) in the first run.
- Counters: accepted 50, wrong_source 3, every other counter 0 (second run). The three packets from the other source were dropped and counted, and added no audio.
- No UDP socket was left listening after close().
- Seen from the installed wheel: the 8 kHz to 16 kHz resampling and the mu-law decode work on this path, and the source check of the endpoint works.

## What it does not show

One run on one machine on loopback with a synthetic tone. No packet loss, jitter, reordering, marker bit after a pause, sequence restart, long call, DTMF or real network; no spoofed source on a real network; no PBX or trunk. The 51st frame (50 packets would give 50) is not explained; an end-of-call flush is a guess. This does not change the status of the package: a pre-alpha media library, no signalling, never tried against a real PBX or trunk.

## Script

The script is a short asyncio program using only the public names RtpMediaEndpoint, EndpointConfig, rtp.build and g711.ulaw_encode, the counters of the call and audio_in(). It is not kept as a test because it needs the published wheel and real sockets; the repository tests cover the same rules with fakes and one loopback socket test (tests/test_udp.py).
