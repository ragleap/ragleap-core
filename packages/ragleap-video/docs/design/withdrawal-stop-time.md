# ragleap-video: stopping generation when consent is withdrawn, with a fake generator (2026-12-19)

Status: a test harness, not a decision. Refs issues 763, 1229, 2092 (point 4) and 2093. No video model exists in this package, so a fake generator stands in for one. Nothing here says what the maximum time to stop should be; it shows how such a time can be enforced and measured.

## What was built

- `fake_generator.py`: numbered dummy frames. Each frame is plain bytes: `b"RLVF"`, the frame number (unsigned 64-bit, big-endian), then zero bytes. No image, no face. Settings: rate (frames per second), frame size (bytes), simulated delay (production time per frame) and the number of chunks that delay is split into. A cooperative generator checks the stop signal before each frame and between chunks, so a withdrawal can land while a frame is half made. A chunk cannot be cut short, as a step of a real model could not be. A generator built with `honours_stop=False` ignores the signal.
- `withdrawal.py`: `WithdrawalController` runs the generator on one thread and passes each frame to a sink. `withdraw()` is the withdrawal signal. It sets the stop event, closes a delivery gate under the lock every delivery holds, then waits up to `stop_bound` seconds for the generator to end.
- `stop_result.py`: `StopResult`, a frozen record of one stop.
- `benchmarks/video/withdrawal_stop.py` in the repository root: the script that produced the tables below.

None of these are exported from `ragleap_video` yet.

## Terms

- `withdrawn_at`: when the withdrawal reached the controller (the start of `withdraw()`). Point 4 of issue 2092 starts the clock when the withdrawal "reaches the system"; this is that moment.
- `gate_closed_at`: when the gate closed. After it no frame reaches the sink, ever. A frame the generator finishes later is dropped and counted. It is later than `withdrawn_at` only by a sink call that was already running.
- Stop time (`stop_seconds`): from `withdrawn_at` to the stop.
  - clean: the generator thread ended by itself by the bound, judged by the time it ended (not by when the controller's wait returned); the stop is when it ended.
  - forced: it had not ended when the bound ran out; the stop is when the controller gave up waiting. The gate is closed, so nothing more is delivered, but Python cannot kill a thread. The generator may still be computing, and anything it finishes is dropped.
- Last frame emitted after signal: the time from `withdrawn_at` to the last frame the generator finished after the withdrawal (it is dropped, never delivered). 0.0 means no frame was finished after the withdrawal. For a forced stop it is read at the stop; a frame finished later is dropped too.
- Frames cut or dropped: frames that were in progress at the withdrawal and never delivered (abandoned between chunks, or finished and dropped at the gate).

If the generator or the sink raises, the gate closes and the error type is kept in the result (fail closed, the term used in issue 763). `start()` after a withdrawal is refused.

## How to run

From the repository root:

```bash
PYTHONPATH=packages/ragleap-video/src python3 benchmarks/video/withdrawal_stop.py 20
```

The tests (`packages/ragleap-video/tests`) assert the same cases with slack: outcome, no delivery after the gate closed, and stop time at most the bound plus 0.5 s.

## Measured stop times

One host: Apple M5 Pro laptop, macOS, arm64, 2026-12-19, 20 runs per case, seed 2093. The withdrawal was sent at a seeded random point after the first frame was delivered, except in "half frame" and "ignores stop", where it was sent when half the chunks of frame 1 were done.

### Python 3.12

- Python 3.12.13, Darwin arm64, 20 runs per case, seed 2093
- time.sleep(0.010) overshoot on this host: median 63.6 ms, max 80.0 ms
- time.sleep(0.025) overshoot on this host: median 128.3 ms, max 150.0 ms

| Case | Rate | Frame size | Simulated delay per frame | Bound | Outcomes | Gate closed, max | Last frame emitted after signal, max | Stop, median | Stop, max | Frames cut or dropped |
|---|---|---|---|---|---|---|---|---|---|---|
| fast | 30 fps | 64 KiB | 10 ms in 1 chunk(s) | 500 ms | 20 clean, 0 forced | 0.05 ms | 88.1 ms | 24.5 ms | 88.1 ms | 15 |
| slow, 1 chunk | 2 fps | 64 KiB | 400 ms in 1 chunk(s) | 1000 ms | 20 clean, 0 forced | 0.04 ms | 518.6 ms | 209.0 ms | 518.6 ms | 18 |
| slow, 8 chunks | 2 fps | 64 KiB | 400 ms in 8 chunk(s) | 1000 ms | 20 clean, 0 forced | 0.04 ms | 0.0 ms | 117.7 ms | 178.8 ms | 20 |
| half frame | 5 fps | 64 KiB | 200 ms in 8 chunk(s) | 500 ms | 20 clean, 0 forced | 0.02 ms | 0.0 ms | 164.4 ms | 175.0 ms | 20 |
| large frame | 25 fps | 1024 KiB | 40 ms in 4 chunk(s) | 500 ms | 20 clean, 0 forced | 0.04 ms | 0.4 ms | 30.2 ms | 82.4 ms | 20 |
| ignores stop | 2 fps | 64 KiB | 1000 ms in 4 chunk(s) | 200 ms | 0 clean, 20 forced | 0.02 ms | 0.0 ms | 340.1 ms | 350.1 ms | 20 |

### Python 3.10

- Python 3.10.20, Darwin arm64, 20 runs per case, seed 2093
- time.sleep(0.010) overshoot on this host: median 63.9 ms, max 80.0 ms
- time.sleep(0.025) overshoot on this host: median 129.9 ms, max 148.3 ms

| Case | Rate | Frame size | Simulated delay per frame | Bound | Outcomes | Gate closed, max | Last frame emitted after signal, max | Stop, median | Stop, max | Frames cut or dropped |
|---|---|---|---|---|---|---|---|---|---|---|
| fast | 30 fps | 64 KiB | 10 ms in 1 chunk(s) | 500 ms | 20 clean, 0 forced | 0.04 ms | 83.1 ms | 27.1 ms | 83.1 ms | 16 |
| slow, 1 chunk | 2 fps | 64 KiB | 400 ms in 1 chunk(s) | 1000 ms | 20 clean, 0 forced | 0.06 ms | 500.1 ms | 209.8 ms | 500.1 ms | 18 |
| slow, 8 chunks | 2 fps | 64 KiB | 400 ms in 8 chunk(s) | 1000 ms | 20 clean, 0 forced | 0.06 ms | 0.0 ms | 40.0 ms | 156.9 ms | 20 |
| half frame | 5 fps | 64 KiB | 200 ms in 8 chunk(s) | 500 ms | 20 clean, 0 forced | 0.02 ms | 0.0 ms | 162.1 ms | 175.1 ms | 20 |
| large frame | 25 fps | 1024 KiB | 40 ms in 4 chunk(s) | 500 ms | 20 clean, 0 forced | 0.06 ms | 72.4 ms | 52.9 ms | 76.3 ms | 20 |
| ignores stop | 2 fps | 64 KiB | 1000 ms in 4 chunk(s) | 200 ms | 0 clean, 20 forced | 0.02 ms | 0.0 ms | 326.2 ms | 350.1 ms | 20 |

## What the numbers show

- The gate closed within 0.2 ms of the withdrawal in every run. From then on no frame reached the sink. The tests check this for every run.
- A cooperative generator stops at its next chunk boundary. With one chunk of 400 ms the worst stop was about 0.52 s, and that frame was finished and dropped; with the same 400 ms in 8 chunks it was below 0.18 s and the frame was cut before it was finished. So the stop time depends on how often a real model could check the signal, not on the frame rate.
- In "half frame" each chunk is 25 ms, yet the stop took about 160 ms. On this host a 25 ms sleep took about 150 ms (see the overshoot lines above each table), so most of that time is the host's timer, not the design.
- A generator that ignores the signal was reported as forced in every run, with the gate already closed.
- The controller waits for the bound with `threading.Event.wait`. On this host that wait ran about 120 to 150 ms past the bound, so the forced stops came at about 330 to 350 ms for a 200 ms bound. A stated bound needs room for the host's timer behaviour.

## Limits

- Simulated timing. The fake generator sleeps; it does no work. The numbers measure this controller and this host's scheduler, not any model.
- One machine: an Apple arm64 laptop on macOS, run while other programs were running. On this host `time.sleep(0.010)` overran by about 60 ms and `time.sleep(0.025)` by about 130 ms (see the lines above each table), so every time here is inflated by timer coalescing. A Linux host would likely show smaller numbers; that was not run.
- No real model, no GPU, no network, no call. Nothing here is a claim about any real system.
- A stop can only happen between chunks. A real model may have longer steps than any case here.
- Python cannot stop a thread from outside. A forced stop leaves the generator thread running until it returns; only the gate keeps its frames from the sink. Stopping real compute (a GPU kernel, a separate process) needs its own design.
- A sink call that blocks delays the gate, and so the withdrawal. The sink must return promptly. `withdraw()` must be called from another thread than the generator's.
