# Reorder buffer under synthetic jitter (ragleap-phone, 2026-12-08)

What this is: a seeded simulation of the opt-in reorder buffer (EndpointConfig.reorder_depth) against the receive path of RtpCall. What it is not: a measurement on a network, and not a measurement of recognition quality.

Run, from the repository root:
- PYTHONPATH=packages/ragleap-phone/src python3 benchmarks/phone/reorder_sim.py
- PYTHONPATH=packages/ragleap-phone/src python3 benchmarks/phone/reorder_sim.py where

## Result (one run on a 1 vCPU host, Python 3.10, three seeds of 500 packets, about 75 s)
Percent of the packets that arrived which reached the audio path ("kept"). Delays are uniform and independent per packet. Depth d adds at most d times 20 ms of wait.

| Jitter, loss | d=0 | d=1 | d=2 | d=3 | d=5 | d=10 |
|---|---|---|---|---|---|---|
| 0 ms, 0% | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 |
| 20 ms, 0% | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 |
| 40 ms, 0% | 88.6 | 99.9 | 99.9 | 99.9 | 99.9 | 99.9 |
| 60 ms, 0% | 75.5 | 94.9 | 99.9 | 99.9 | 99.9 | 99.9 |
| 100 ms, 0% | 59.5 | 77.0 | 91.3 | 98.6 | 99.6 | 99.6 |
| 40 ms, 2% | 88.3 | 99.9 | 99.9 | 99.9 | 99.9 | 99.9 |
| 60 ms, 2% | 75.9 | 95.9 | 99.9 | 99.9 | 99.9 | 99.9 |
| 100 ms, 2% | 59.8 | 77.2 | 91.7 | 98.4 | 99.6 | 99.6 |

The rows at 0 ms and 20 ms with 2% loss are 100.0 at every depth. Largest rate_limited in a run: 0; largest queue_full in a run: 1 (the simulation does not read the audio queue, so it fills; this does not change the percentage).

## Predictions and misses
Written before the run. Hits: 0 ms and 20 ms; 40 ms and 60 ms at depth 0 and 3; 100 ms at depth 10; loss changes the fractions by about 1 point at most. Misses: at 100 ms depth 0 was predicted 60 to 72 and came out 59.5 (slightly worse); at 100 ms depth 3 was predicted 85 to 95 and came out 98.6 (better). The swap model used for the prediction underestimated the effect of a small buffer at heavy jitter.

## What the run shows
- Today's receiver (depth 0) drops a packet that arrives after a later one. In this model that is 11 percent of arrived packets at 40 ms of jitter and about 40 percent at 100 ms.
- Depth 3 (at most 60 ms of added wait) keeps 99.9 percent at 40 and 60 ms and 98.6 percent at 100 ms.

## Known limits of the buffer seen here
- Start of the stream: the buffer, like the receiver, takes the first packet that arrives as the start. If a later packet arrives first, the earlier ones are passed on as late and dropped (packet 0 is lost in every 100 ms run; with packet 2 arriving first, packet 1 is lost). This is why depth 10 stays at 99.6 percent. Not fixed; a fix would hold the first packets briefly and so add delay at the start of a call.
- Wait shorter than the jitter spread: at depth 3 and 100 ms of jitter a few packets per run are lost in the middle of the stream. Hypothesis, not tested: the wait of 60 ms is shorter than the spread, so a very late packet is given up on first.

## Limits of this simulation
Uniform independent jitter on every packet is harsher than most real networks, where delay is correlated and comes in bursts; 100 ms is extreme. Three seeds, 500 packets each, one host. Packets kept is not recognition quality, and the added delay is only the design value. No real network, no carrier, no real audio. Self-consistency, not interoperability.

## Real sockets on loopback (reorder_loopback.py, 2026-12-08)
A UDP socket plays the remote and sends 500 hand-built packets with the same seeded delays to a real RtpMediaEndpoint on 127.0.0.1, which runs its own 20 ms step. Run: PYTHONPATH=packages/ragleap-phone/src python3 benchmarks/phone/reorder_loopback.py (about 45 s; the argument full adds cells and takes several minutes).

Result of one run, seed 1, no loss, percent of sent packets accepted (real / simulated):
- 40 ms jitter, depth 0: 88.6 / 88.6
- 40 ms jitter, depth 3: 100.0 / 100.0
- 100 ms jitter, depth 0: 58.6 / 58.6
- 100 ms jitter, depth 3: 99.0 / 98.6
rate_limited and socket errors were 0 in every cell.

Prediction, written before the run: every cell within 2.0 points of the simulation, counters 0. It held; the largest difference was 0.4 points, at 100 ms and depth 3. Not explained: a guess is that the release timing of the real 20 ms step differs slightly from the simulated poll; not tested.

Limits: four cells and one seed. The sender and the endpoint run in one process on one event loop, so a scheduling delay affects both and may hide a problem. Loopback has no real network path, no jitter from a router or carrier and no loss from a real link. This shows that the buffer, a real socket and the real step agree with the simulation; it is not a measurement on a network and not of recognition quality.

## Correlated delay and burst loss (reorder_sim_correlated.py, 2026-12-08)
The first simulation draws an independent delay for every packet, which is harsher than most real links. This one makes the delay drift: an AR(1) process with correlation 0.9 and spread sigma, so neighbouring packets resemble each other and a packet is only overtaken when the delay drops by more than 20 ms between two packets. Burst loss is a two-state model (good to bad with probability 0.02 per packet, back with 0.3). Same method as above: hand-built packets, a fake clock, three seeds of 500 packets, one 1 vCPU host. Run: PYTHONPATH=packages/ragleap-phone/src python3 benchmarks/phone/reorder_sim_correlated.py (about 40 s).

Percent of arrived packets that reached the audio path ("late" is the share of packets that arrived after a packet with a higher sequence number):

| Case | late | d=0 | d=1 | d=3 | d=10 | lost |
|---|---|---|---|---|---|---|
| sigma 10 ms, no loss | 0.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0.0 |
| sigma 10 ms, bursts | 0.0 | 100.0 | 100.0 | 100.0 | 100.0 | 3.7 |
| sigma 20 ms, no loss | 1.0 | 99.0 | 100.0 | 100.0 | 100.0 | 0.0 |
| sigma 20 ms, bursts | 1.8 | 98.2 | 99.9 | 100.0 | 100.0 | 7.2 |
| sigma 40 ms, no loss | 14.7 | 85.3 | 96.5 | 99.8 | 100.0 | 0.0 |
| sigma 40 ms, bursts | 13.8 | 86.2 | 96.4 | 99.6 | 99.9 | 5.4 |

Wait added by the buffer to each packet, from its arrival to its release, in milliseconds, all packets of three seeds, no loss (a packet that passes straight through waits 0):

| Case | depth | mean | p95 | max |
|---|---|---|---|---|
| sigma 10 ms | 1, 3, 10 | 0.0 | 0.0 | 0.0 |
| sigma 20 ms | 1, 3, 10 | 0.0 | 0.0 | 7.7 |
| sigma 40 ms | 1 | 0.9 | 7.5 | 30.1 |
| sigma 40 ms | 3 | 1.3 | 11.1 | 42.7 |
| sigma 40 ms | 10 | 1.4 | 11.1 | 43.3 |

Predictions, written before the runs. Kept table: all hit (late and kept within the stated ranges; the burst loss changed kept by 0.0, 0.8 and 0.9 points, under the predicted 1, two of them close to it). Wait table: sigma 10 ms, depth 10 mean and maximum, and the maxima at depth 1 and 3 hit; two misses, both on the favourable side: at sigma 40 ms and depth 3 the mean was predicted 3 to 8 ms and came out 1.3, and the 95th percentile was predicted 20 to 60 ms and came out 11.1. The model for the prediction overestimated how often a packet is held; a held packet waits only until the missing one arrives, which with drifting delay is usually a few milliseconds. Burst loss came out at 3.7 to 7.2 percent against 6.25 implied by the parameters; read as sampling noise (about 28 bursts per case), not tested.

What it shows: with slowly drifting delay, the receiver without the buffer loses 1.0 percent of arrived packets at sigma 20 ms and 14.7 percent at sigma 40 ms; depth 1 (at most 20 ms of wait) recovers all of the first and most of the second (96.5), depth 3 reaches 99.8 at a mean added wait of 1.3 ms, a 95th percentile of 11 ms and a worst case of 43 ms. The start-of-stream loss seen in the uniform model does not appear here (depth 10 reaches 100.0); a guess, not tested, is that the first packets of this model rarely swap.

Limits: the delay model is a simple AR(1), not a trace from a network. Synthetic, one host, three seeds of 500 packets. The wait is time in the buffer in the simulation's 20 ms poll steps, not the delay of a call end to end, and the real endpoint was not run for this table. Packets kept is not recognition quality. The default of the package stays reorder_depth 0; no recommendation of a depth is made.
