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
            frames = samples = 0
            async for frame in call.audio_in():
                frames += 1
                samples += frame.n_samples
            print("call ended: frames", frames, "samples", samples)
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
