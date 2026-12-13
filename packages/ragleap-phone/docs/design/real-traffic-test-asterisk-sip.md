# Runbook: a SIP call from SIPp through Asterisk into the ARI adapter (planned, not run)

Status: planned. Written 2026-12-12. Nothing in this runbook was run. Facts marked verified were seen in command output on the test laptop on 2026-12-12; facts marked read come from the sources named; everything else is unverified and must be checked before it is relied on. This continues real-traffic-test-asterisk-ari.md (18 runs through a Local channel pair, which does not speak SIP).

## What it would show, and what it would not
It would show a real SIP call (an INVITE that offers a codec, an answer, media, a BYE) through the PJSIP stack of Asterisk into the same adapter: that a call entering the Stasis application through SIP reaches the same code path as the Local pair, that Asterisk converts the codec of the caller to the format given to externalMedia, and that a hang-up that arrives as a SIP BYE ends our call. It would not show anything about a SIP phone, a PBX or a trunk, NAT, authentication, SRTP, loss or jitter, other Asterisk versions, or sending audio back. One run proves little; repeat it and record each run.

## What was read on 2026-12-12
- [verified, laptop] Asterisk 22.12.0 built from source; the build contains chan_pjsip and the res_pjsip modules (including the identify-by-IP and the SDP and RTP modules); nothing listened on UDP 5060.
- [verified, laptop] The distribution package sip-tester 1:3.7.2-1build3 (apt-get download, nothing installed from it for this check) contains /usr/bin/sipp, an audio sample /usr/share/sip-tester/g711a.pcap (73184 bytes) and twelve DTMF samples dtmf_2833_*.pcap; it contains no scenario files, so scenarios such as uac_pcap, if they exist, are inside the binary [unverified].
- [verified, laptop] Its copyright file names GPL-2+ for three groups of files, BSD-3-clause for one and zlib/libpng for one; which group carries which was not read. SIPp is run here as a separate test program; it is neither shipped nor imported. This is not legal advice.
- [read] The Asterisk documentation shows PJSIP configuration with transport, endpoint, auth and aor sections and complete example files (res_pjsip Configuration Examples). A third-party write-up of the same kind of test (Asterisk 22 on Ubuntu 24.04, an endpoint identified by IP address, a call placed with SIPp from the same package version, audio counted on the wire in both directions) was used as a pattern.
- Whether the content of g711a.pcap is speech or a tone is not known.

## Setup (laptop, one command per line, each starts with true; as before)
1. Install SIPp (asks for the sudo password): sudo apt-get install -y sip-tester
2. A new file /etc/asterisk/pjsip.conf (the command refuses to overwrite an existing one) with a transport on 127.0.0.1:5060, an endpoint named caller (context from-caller, codecs alaw and ulaw, direct_media=no) and an identify section matching the address 127.0.0.1:
   [ ! -e /etc/asterisk/pjsip.conf ] && printf '[transport-udp]\ntype=transport\nprotocol=udp\nbind=127.0.0.1:5060\n\n[caller]\ntype=endpoint\ncontext=from-caller\ndisallow=all\nallow=alaw,ulaw\ndirect_media=no\n\n[caller-ip]\ntype=identify\nendpoint=caller\nmatch=127.0.0.1\n' | sudo tee /etc/asterisk/pjsip.conf >/dev/null
3. A dialplan context that answers and hands the call to the application. The extension is 1000, not t, which is the special timeout extension of Asterisk. The answer is needed because a call that enters Stasis through SIP is not answered by itself [unverified]:
   printf '\n[from-caller]\nexten => 1000,1,Answer()\n same => n,Stasis(gabarial)\n' | sudo tee -a /etc/asterisk/extensions.conf >/dev/null
4. Reload and look: sudo asterisk -rx 'module reload res_pjsip.so'; sudo asterisk -rx 'dialplan reload'; sudo asterisk -rx 'pjsip show endpoints'; sudo asterisk -rx 'pjsip show transports' [the reload commands are unverified for this version]
5. Before the first run read the built-in scenario: sipp -sd uac_pcap | head -80. If it does not exist, stop: a scenario file has to be written from the SIPp documentation, which was not read.

## The run
The ARI script is the one from real-traffic-test-asterisk-ari.md, unchanged (it needs ARI_USER and ARI_PASSWORD in the environment, as there). It serves one call and stops. SIPp is started a few seconds later from the directory of its sample, so that the relative path of the audio file in the built-in scenario resolves [unverified]: cd /usr/share/sip-tester and then sipp -sn uac_pcap -nostdin -s 1000 -i 127.0.0.1 -p 5080 -mp 6000 -m 1 127.0.0.1:5060 (service 1000, local address 127.0.0.1 and port 5080 so that it does not clash with port 5060, media port 6000, one call). While the call is up, take: core show channels verbose, bridge show all and the listening UDP sockets (ss -lnu): the RTP sockets that Asterisk opens for the SIP leg may listen on all addresses [unverified]; write down which.

## Write down before the run (predictions)
Whether SIPp reports one successful call; whether the caller's channel appears as a PJSIP channel in the Stasis application and is bridged with the externalMedia channel; the number of packets our endpoint accepts (the sample is about 73 KB, so roughly 340 packets of 20 ms if it is G.711 with 160-byte payloads [an estimate from the file size]); that wrong_source and remote_not_set stay 0; that the BYE from SIPp ends our call (remote_ended 1) and that nothing is left in core show channels afterwards; the value of ignored_while_busy (it was 1 in the Local runs); and the audio level. The tone estimate printed by the script is meaningless if the sample is speech.

## Write down after the run
The Asterisk version; the output of the SIPp run (calls, successes, failures, the messages if traced); the endpoint and adapter counters; the order of events Asterisk reported; the packets of both legs if a capture of the loopback interface was taken (as in runs 9 to 11 of the ARI runbook); the listening sockets; anything unexpected, unexplained or refused. Report negative results as results. If a run loses audio again, record the time and the load of the machine before the run.

## Safety
Loopback only; SIP is bound to 127.0.0.1. Never run this against a production Asterisk or a carrier trunk. No SIP authentication is configured: the identify by address is only acceptable because nothing but the laptop can reach 127.0.0.1. Remove pjsip.conf and the from-caller context when the tests are finished. Emergency calling is never supported.

## Not decided
Whether to add authentication to a later run; whether to use a softphone (baresip is available as a package, 1.0.0-4build14) for a call with a human voice; how to send audio back from the adapter into the call.
