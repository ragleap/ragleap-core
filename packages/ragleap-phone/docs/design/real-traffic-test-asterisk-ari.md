# Runbook: a first run of the ARI adapter against Asterisk (planned, not run)

Status: planned. Written 2026-12-10. Nothing here was run. Every Asterisk command and every configuration line below that is not marked as taken from our own records is unverified: check each one against the Asterisk documentation for the installed version before relying on it. This complements real-traffic-test-asterisk.md (loopback runs on the UnicastRTP route, 2026-11-18 and 2026-11-19), whose rules apply here unchanged.

## What it would show, and what it would not
It would show whether the adapter core, the REST half and the event half (ari_adapter.py, ari_client.py, ari_events.py, all tested only with fakes and fake servers) work together against a real Asterisk on one machine: that ARI accepts the requests and the websocket, that the media channel and the bridge come up, that the endpoint receives audio from the address and port Asterisk reports, and that a hang-up seen over ARI ends our call. It would not show anything about a SIP phone, a PBX or a trunk, loss, jitter or sending audio back. One run on one machine proves little; repeat it and record each run.

## Setup
- A throwaway Linux machine, not a container (a container can change the source address and port of packets), with Asterisk 22.x built or installed as in real-traffic-test-asterisk.md. That record notes that Asterisk does not start with an empty configuration directory and lists the files it needed (modules.conf with autoload=yes, logger.conf with one console line, an empty asterisk.conf, extensions.conf with one test context).
- The HTTP server of Asterisk on loopback only: in http.conf, enabled=yes, bindaddr=127.0.0.1, bindport=8088. [unverified for this version]
- An ARI user in ari.conf: a general section with enabled=yes, and a section for the user (any name) with type=user, read_only=no and a password of your choice, long and random, never written into this repository. [unverified]
- A dialplan context named atest for the second leg: the extension s runs PlayTones(440), then Wait(15), then Hangup(). (PlayTones(440) was accepted in 22.12.0 without indications.conf, per the loopback record.)
- Python 3.10 or newer with this package and, for the event stream, the optional extra: pip install "ragleap-phone[ari]" (or the repository checkout with websockets installed). The extra is not published yet at the time of writing.

## The script
Save it outside the repository. The user and the password come from the environment (ARI_USER and ARI_PASSWORD), never from the file. It serves one call and stops.

    import asyncio
    import os

    from ragleap_phone.ari_adapter import AriExternalMediaAdapter
    from ragleap_phone.ari_client import AriHttpClient
    from ragleap_phone.ari_events import AriEventSource

    APP = "gabarial"


    async def main():
        user, secret = os.environ["ARI_USER"], os.environ["ARI_PASSWORD"]
        rest = AriHttpClient("http://127.0.0.1:8088/ari", user, secret)
        events = AriEventSource("ws://127.0.0.1:8088/ari/events", APP, user, secret)
        adapter = AriExternalMediaAdapter(rest, events, APP)

        async def on_call(call):
            frames = samples = crossings = peak = 0
            energy = 0.0
            last = 0
            async for frame in call.audio_in():
                frames += 1
                samples += frame.n_samples
                for x in frame.to_samples():
                    energy += x * x
                    peak = max(peak, abs(x))
                    if (x >= 0) != (last >= 0):
                        crossings += 1
                    last = x
            seconds = samples / 16000
            print("call ended: frames", frames, "samples", samples)
            print("content: rms", round((energy / max(samples, 1)) ** 0.5), "peak", peak, "tone estimate Hz", round(crossings / 2 / max(seconds, 1e-9)))
            print("endpoint counters", call.counts)
            await adapter.close()
            await events.close()

        try:
            await adapter.run(on_call)
        finally:
            print("adapter counters", adapter.counts, "last error", adapter.last_error)


    asyncio.run(main())

## The run
1. Start Asterisk with the configuration above (in the foreground, with the console).
2. Start the script. It waits for a caller.
3. In the Asterisk console, start a call that puts one leg in the Stasis application and runs the atest extension on the other: channel originate Local/s@atest application Stasis gabarial [unverified syntax; the Local channel behaviour, which leg enters the application and whether the tone reaches the bridge, was not checked]. If it does not behave, use a softphone registered to Asterisk instead and send it to the Stasis application; that adds SIP and is a different test.
4. Let it run for the 15 seconds of the tone. Write down everything Asterisk prints, the script output and the exact commands.

## Write down before the run (predictions)
Whether ARI accepts basic authentication on the REST requests; whether it accepts it on the websocket upgrade; whether the start event carries the channel id at channel.id; whether the externalMedia reply carries id; whether reading a channel variable answers with a value field; the number of frames and samples expected for a 15 second tone (the loopback record gives the 20 ms packet size and the 16 kHz output); whether wrong_source stays at 0; whether the hang-up of the Local leg ends the call through the end event. Record each miss.

## Write down after the run
Asterisk version and how it was installed; the counters of the endpoint (accepted, wrong_source, remote_not_set, resyncs, jump_dropped, long_gaps, fill_limited, ahead_of_clock, duplicate_or_late, queue_full) and of the adapter; the order of events Asterisk reported; whether the bridge and the media channel were gone at the end (core show channels, bridge show all); anything unexpected, unexplained or refused. Report negative results as results. If basic authentication is refused on the upgrade, do not put the credentials in the URL as a workaround without a decision: that puts them in logs.

## Safety
Loopback only. Never run this against a production Asterisk or a carrier trunk. Never put the ARI password in a file of the repository, in a command line (it shows in the process list) or in a log. Emergency calling is never supported.

## First result (2026-12-11, one run, the script as written before the content statistics were added)
Setup: a laptop under WSL2, Asterisk 22.12.0 built from source on 2026-11-17, Python 3.12.3, websockets 17.4, the repository at commit e796f5a, ARI and HTTP on 127.0.0.1:8088, the call started from the console with: channel originate Local/t@atest/n application Stasis gabarial. The atest context got an extension t that answers, plays PlayTones(440), waits 15 seconds and hangs up. Loopback only.

Observed:
- REST with basic authentication: 200 with credentials, 401 without.
- The script connected the event websocket with the credentials in a header only; events arrived, so the upgrade was accepted.
- During the call (core show channels verbose, 6 seconds in): a UnicastRTP channel in the Stasis application, the Local leg ;1 in the Stasis application, the Local leg ;2 in Wait(15), and one bridge of type stasis (technology simple_bridge) holding two channels.
- Script: calls_started 1, setup_failed 0, bad_channel_id 0, bad_event 0, remote_ended 1, cleanup_errors 0, stream_ended 0, last error None, ignored_while_busy 1.
- Endpoint: accepted 750, every other counter 0 (wrong_source 0, remote_not_set 0, queue_full 0); audio_in gave 751 frames and 240000 samples, which is exactly 15.00 seconds at 16 kHz.
- Afterwards: 0 active channels and no bridge.

Predictions, written before the run, and what happened: REST basic authentication accepted (70 percent): hit. Websocket upgrade accepted with the header alone (60 percent): hit. Start event with channel.id, externalMedia reply with id, variable reply with value, bridge reply with id (85 to 90 percent): hit. The tone reaches us through the bridge (65 percent): hit for the audio flow. wrong_source 0 and remote_not_set under 20 (80 percent): hit. A hang-up of the Local leg ends our call (80 percent): hit. Frames 740 to 750: miss, 751. The same pattern (packets plus one frame, the sample total exact) was seen in the check of the installed 0.1.0 wheel (50 packets, 51 frames); the cause is still unexplained, a guess is the end-of-call flush or the start of the resampler.

Unexpected: ignored_while_busy 1. A guess, not checked: the externalMedia channel enters the Stasis application itself and produces its own start event, which the adapter ignored because a call was in progress. It is harmless in this order of events; it should be counted separately.

What this run does not show: the audio content (240000 samples at the right pace could be silence; the script did not look at it), loss or jitter, a hold or transfer (an SSRC change), sending audio back, a SIP phone, a PBX or a trunk, Python 3.10 with the library version its lower bound is meant for, any other Asterisk version. One run on one machine.

## Second run: content statistics (done; see the further runs below)
The script above now also prints the level (rms), the peak and an estimate of the tone frequency from zero crossings. Predictions, written before the run: rms between 500 and 15000, estimate between 430 and 450 Hz, frames 751 again, the same counters as the first run. If the content is silence, that is a result: report it and do not work around it.

## Further runs (2026-12-11, 18 runs in total on one laptop, the first included)
Same machine, same Asterisk, same call command and the same 15 second PlayTones(440) tone in every run; the adapter code was not changed between runs, only the script that reads the audio. For a clean call the expected values are 749 or 750 accepted packets and 239680 to 240000 samples. Frames minus accepted packets was 1 in every clean run and 2 in every lossy run (an inference from counts: a gap in the timestamps produces one silence frame, the end of the call one more frame).

- Run 1 (the first script, no content check): 751 frames, 750 accepted, 240000 samples.
- Runs 2 to 5 (the script with the content line; run 2 was done in a new terminal window): accepted 719, 714, 717, 713; samples 239840, 239984, 239984, 239824; tone estimate 423, 419, 421, 419 Hz; rms about 4950 to 4970; the UDP receive error counters of the machine were 0 before and after runs 3 to 5.
- Runs 6 to 8 (a copy of that script that also looked for frames of exact zeros): accepted 711, 706, 709; samples 239952, 239840, 239712; tone estimate 418, 415, 417 Hz; it found no all-zero frame although the totals show that time was filled (a guess, not checked: the filled time is not exactly zero after filtering).
- Runs 9 to 11 (a script that looks for stretches of low-level samples, with a packet capture on the loopback interface): accepted 749, 749, 750; packets captured 749, 749, 750; largest interval between captured packets 0.021 s; tone estimate 440 Hz in all three; no quiet stretch.
- Runs 12 to 15 (the same script, no capture): accepted 750, 750, 749, 750; 440 Hz; no quiet stretch.
- Runs 16 to 18 (the script of runs 2 to 5 again, no capture): 751 frames, 750 accepted, 240000 samples and 440 Hz each time.

What it shows: in the last 10 runs the endpoint received the whole 15 seconds with nothing dropped, and in the 3 captured runs it accepted every packet Asterisk sent. Runs 2 to 8 lost 0.6 to 0.9 s of the tone each (about 31 to 44 packets), and the tone estimate dropped to 415 to 423 Hz with it (a 440 Hz tone with 0.7 s of silence gives about 419 Hz, a check on numbers already seen, not a prediction). The loss is not explained: it is not the script (the script of runs 2 to 5 was clean in runs 16 to 18), not the capture (runs 12 to 15 were clean without it), and not the receive queue of the kernel (its error counters stayed at 0 in runs 3 to 5). Nothing in these runs shows where the packets went; no gap was ever located in time. What differed between runs 2 to 8 and the later runs was the time and the state of the machine, which was not recorded.

Predictions and misses, all written before each run: run 2 (rms 500 to 15000, tone 430 to 450 Hz, 751 frames, counters as in run 1): rms hit; tone, frames and counters missed. Runs 3 to 5 (740 or more accepted with at least one below 750; samples 239800 to 240000; tone 420 to 440 Hz; kernel error counters unchanged): accepted missed (713 to 717), samples hit, tone missed twice, counters hit. Runs 6 to 8 (exactly one silent stretch of 9000 to 12500 samples): missed, the detector found none; samples hit twice and missed once; tone hit once and missed twice. Runs 9 to 11 (one quiet stretch of 0.7 to 0.9 s, and a hole in the capture at the same place): both missed, the alternative of about 750 captured packets and no gap (30 percent) is what happened. Runs 12 to 15 (all clean, 45 percent): hit. Runs 16 to 18 (all clean, 60 percent): hit.

Statements of mine that were wrong: after run 2 the call was described as run on a freshly started Asterisk, but the start command had printed that Asterisk was already running and it was not restarted; the early lossy runs were once counted as 5 of 5 (it was 7 of 8); the loss was explained as one contiguous gap (never located); the capture was suspected of hiding the loss (it did not). One unexplained episode: a process check said Asterisk was not running and the next command said it was already running.

What this does not show: loss or jitter on a real network, a hold or transfer, sending audio back, a SIP phone, a PBX or a trunk, Python 3.10 with the older library version, any other Asterisk version, and why runs 2 to 8 lost audio. The loss may come back. If it does, record the load of the machine and the time before each run, and capture the loopback traffic as in runs 9 to 11 to see whether Asterisk sent the packets.
