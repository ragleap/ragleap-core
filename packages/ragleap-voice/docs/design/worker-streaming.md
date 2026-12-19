# Worker-side streaming (plan, not scheduled)

> **Update, 2026-12-19:** the wait estimate below (about 1.8 to 2.0 s after a 10 s utterance, from a real-time factor of 0.18 to 0.20 on a Ryzen 5 7520U) was arithmetic from batch timings and does not hold for every machine. A measurement of the worker (one run, Hindi only, one Apple M5 Pro, CPU only, 4 worker threads) is in `benchmarks/voice/README.md`, section "Sherpa worker: time from the end of the audio to the text": about 0.43 s from the end of a 10 s clip to the text when the worker is warm, and about 1.2 s when the call also builds the model. That is one run on one machine; the estimate for other hardware is still open.

Status: plan only. Nothing here is implemented or scheduled; the only numbers are batch figures from earlier runs, listed below as an estimate. No latency claim is made.

## Why

`transcribe_stream` and `synthesize_stream` are adapters around batch calls (see `streaming.md`). The isolated worker answers one request with one result, so an engine that runs in the worker cannot emit partial output. This note records what a worker-side stream would need.

## What the worker does today

- Messages are single JSON lines. The parent sends `{"id", "op", ...}`; the worker answers `{"id", "ok", "result" or "error"}`. [verified: `worker_runtime.py`]
- The worker redirects file descriptor 1 to stderr at start and answers through a saved copy of the real stdout, so library prints cannot corrupt the protocol. [verified: `os.dup2(2, 1)` in `worker_runtime.py`]
- The parent sends the ops `load`, `run` and `close`; an unknown op gets an error answer. [verified: `worker.py`, `worker_runtime.py`]
- Audio goes in as a file path (`audio_path`) and comes back as a file path (`wav_path`) inside a private `io/` folder. [verified: `worker.py`]
- Defaults: `load_timeout` 900 s, `run_timeout` 300 s. A request that is not answered in time kills the worker. [verified: `worker.py`]
- The Parler, ZONOS3-Mini and sherpa engines run in the worker (modules parler_engine.py, zonos3_engine.py and sherpa_engine.py with their worker scripts; the ZONOS3-Mini and sherpa engines are unverified, not exported and not registered by default); Whisper runs in-process. [read: module list on main; the project records]
- The worker is process isolation, not a security sandbox. [unverified]

## What would have to change

1. Several messages per request. Today one request gets one answer. A stream needs events that share the request `id`, plus a final message that closes the request.
2. New ops (names are a proposal): `stream_open`, `stream_feed`, `stream_close`, and a cancel path that does not kill the process.
3. A timeout rule per event, not per request, so a long stream is not killed while it is making progress.
4. A bound on buffered audio in the parent and in the worker, as `max_bytes` does for `transcribe_stream`.
5. Audio chunks as files in `io/`, or a framed binary channel. File-per-chunk is simple but adds disk work for every chunk; this has not been measured.

## Open questions

- Whether the engines in use can emit partial output at all. Whisper runs in-process and is batch only. Parler's streaming support is not established. Our runs decode the pinned int8 packaging of the Indian-language speech recognizer greedily over a whole clip (at most 35 s); whether those files support chunked decoding is unverified.
- Whether event ordering needs a sequence number inside the worker protocol, as the public `StreamEvent` has.
- How a cancelled stream releases GPU memory.

## What the measured numbers imply for latency (an estimate from one run, not a claim)

- Batch recognition answers after the clip ends, so the wait after the last word grows with the clip. The sherpa worker ran at a warm real-time factor of 0.18 to 0.20 on a laptop CPU (Ryzen 5 7520U, up to 4 threads) on read speech from the FLEURS test set (first 60 clips per language, five languages, one run). At that factor a 10 s utterance would take about 1.8 to 2.0 s after it ends, plus request overhead that was not measured. This is arithmetic on one machine, not a measurement of a call. [measured: our run, recorded in benchmarks/voice]
- The first call per language took 6.0 to 7.1 s in the same run (model load). A worker started for every call would pay that every time; one that stays up pays it once per language. Worker peak memory was 977 MiB after one language and 1128 MiB after five. [measured: same run]
- Text to speech with ZONOS3-Mini on a T4 ran at a warm real-time factor of 0.17 to 0.20, against 3.9 to 4.7 on a Colab CPU (one session). [measured]
- No streaming latency was measured and no time to first result exists.

## First step that needs no decision (not scheduled)

Measure the time from the end of the audio to the text, by clip length, with the existing sherpa worker on a laptop: a script under benchmarks/voice, one run, limits stated (read speech, one machine, no real calls), with predictions written first. It would replace the arithmetic above with a measurement before any protocol is designed.

## Out of scope

Latency or quality claims, new engines, changes to the public API, and any claim that the worker is a security boundary.
