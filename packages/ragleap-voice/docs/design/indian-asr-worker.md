# Indian-language speech recognition: an isolated worker for the sherpa-onnx packaging (proposal, 2026-11-30)

Status: proposal. Nothing is built; no code, manifest or coverage change. Evidence tags: [read] read in a file or page, named; [measured] our own measurement; [3rd] a third party's statement; [unread] not read; [plan] an intention.

## 1. What the worker contract already gives

[read: parts of worker.py, worker_runtime.py, engine.py and parler_engine.py; the full body of _result and parler_worker.py were not read]
- A WorkerEngine runs a script in an interpreter environment the user builds. load sends the verified model folders; run writes the request audio to a file in the worker's private folder and sends its path with the language, timestamps and options; the worker answers one JSON line.
- The result reader accepts text (a string) and segments, as well as a wav path for speech output. A speech-to-text worker therefore needs no extension of the contract for plain text.
- A speech-to-text request carries audio bytes. isolated=True is required of the capabilities. Parler is the pattern: an environment variable naming the interpreter, a script path, a tuple of manifest names and a set of languages.

## 2. Proposal

- Files (names are proposals): sherpa_engine.py and sherpa_worker.py in the voice package, next to the Parler and ZONOS3-Mini ones; an interpreter environment variable, for example RAGLEAP_VOICE_SHERPA_PYTHON. The core stays standard library only; the sherpa_onnx package lives only in the environment the user builds, and the lock does not cover it.
- Manifest entry: indic-conformer-sherpa-int8 (unverified, not a default). Languages hi, ta, te, ml, kn (the measured ones). Capabilities: kind stt, hardware cpu only (only a CPU was measured), detects_language False: the language is required, and a request without one is refused.
- Loading: the worker loads one language file at a time (about 630 MiB each) and keeps it until another language is asked for [plan]. Memory with all five loaded and the cost of switching are unmeasured.
- Decoding: the loader call the card shows is OfflineRecognizer.from_nemo_ctc with model, tokens, num_threads and greedy_search, and it takes float32 mono audio at 16 kHz [read: the packaging card]. The worker checks the WAV format and refuses anything else rather than converting it; how the core converts other formats is [unread].
- Result: text only. timestamps=True and any option other than the ones checked in the worker are refused. The notes say: CTC decoding, int8 files, the origin of the files is not verified, no gate was run, other audio can behave differently.

## 3. Limits to state and enforce

- Audio length: measured clips were up to 32.8 s, decoded without an error [measured, one run]; a third party reports dropped words on continuous speech longer than about 18 s [3rd]; the effect of length was not separated in our run. Proposal: a stated maximum duration as a starting value (not a finding) until it is measured; cutting longer audio belongs with the voice-activity gate and is not designed here.
- Never chosen by engine=auto: auto considers the built-in engines that declare the language, ordered by name, and checks verification after the pick (PR 1570, tests/test_auto_routing.py). Whisper declares no Indian language, so registering this engine by default would make auto pick it for hi, ta, te, ml and kn and then raise ModelNotVerifiedError. It stays unregistered and unexported, like the ZONOS3-Mini engine, and is used by name with allow_unverified until the entry is verified.
- The entry cannot be verified until the intermediate repository named on the card (not found) and the original LICENSE are settled (docs/design/indian-asr-audit.md).
- Claims: no statement that it is better than any other product; the figures are in benchmarks/voice/README.md with their limits.

## 4. Open questions (not guessed)

1. How parler_worker.py structures load and run, so the new script matches it [unread].
2. Whether sherpa_onnx works under the worker's stripped environment (a private HOME, PATH, LD_LIBRARY_PATH and a few others) [unmeasured].
3. How a test can give the worker a stub sherpa_onnx: the stripped environment has no PYTHONPATH, so the stub must sit where the worker script looks [unread].
4. Audio formats: what transcribe() accepts and converts for the Whisper engine, and whether the worker should share that code [unread].
5. Peak memory, per-language load time and real-time factor through the worker on a laptop CPU, against the Colab figure (0.58 to 0.59, 2 threads, one run).
6. Pinning of the sherpa_onnx version (the measured run did not pin it; the installed version is in the summary file of that run).
7. Long audio, noise and telephone audio: unmeasured.

## 5. Order of work [plan]

Read parler_worker.py and the audio code; build the engine and worker with a fake worker test; run it for real on a laptop CPU and compare the text with the Colab run on the same clips; record peak memory and load time; only then consider the Silero gate, long audio and the other languages of the packaging.


## 6. First code (2026-11-30)

Built, not registered and not exported (like the ZONOS3-Mini engine): sherpa_engine.py (make_sherpa_engine, languages hi, ta, te, ml, kn, a language required, text only, CPU only, no options, no timestamps) and sherpa_worker.py (the sherpa_onnx package imported inside load, the model file of one language in memory at a time, greedy CTC decoding as on the packaging card; the audio must be mono 16-bit PCM at 16 kHz and at most 35 s, a starting value just above the longest clip of the one measured run). Tests (tests/test_sherpa_engine.py) use a fake sherpa_onnx injected into the loaded worker script, the same way as the Parler test, and one real subprocess test of the missing-environment message. [tested with fakes only]

Answers to section 4: the Parler test pattern settles question 3 (fakes injected into sys.modules before the worker script is loaded by path); the worker script needs no code from the package beyond worker_runtime.py (question 1); the core does not check the sample rate or channels of a WAV, so the worker does (question 4). Still open: that the real package accepts a plain list of floats in accept_waveform (the measured run passed a numpy array; a conversion in the worker is the fallback), peak memory, load time and speed through the worker, the package version, and the questions about long audio and noise. Not run against the real model through the worker yet.


## 7. First real run through the worker (2026-12-01)

[measured, one run] benchmarks/voice/README.md has the table (script laptop_sherpa_worker_run.py): the engine and worker ran against the real files on a laptop CPU with sherpa-onnx 2.0.3 in a separate environment, on the 300 clips of the Colab measurement. Word and character error and the intervals equal the Colab figures for all five languages; 0 of 300 clips failed; warm real-time factor 0.18 to 0.20; worker peak memory 977 MiB after Hindi and 1128 MiB after all five languages (one language file held at a time); first call per language 6.0 to 7.1 s; no process left after close().

Answers to section 4: question 2 (the stripped environment): sherpa_onnx started and decoded under it. Question 5: the figures above, one run, one machine. Question 6: the version used was 2.0.3 (the Colab run's version was not recorded). The worker's plain list of floats gave the same text scores as a numpy array on Colab (the question of section 6).

Still open: question 7 (long audio, noise, telephone audio), including the reported loss of words after about 18 s and the 35 s limit, which no clip came close to; the intermediate repository and the original LICENSE (the entry stays unverified); registering the engine, which stays off for the reason in section 3.


## 8. Clips over 18 s (2026-12-01)

[measured, from the saved texts of the laptop run, no new decoding] benchmarks/voice/README.md has the table (script laptop_sherpa_length_split.py). Of the 300 clips, 49 are longer than 18 s. Pooled word error was 22.6% on those and 21.6% on the 251 shorter ones, so the reported loss of words on speech longer than about 18 s is not visible. Per language the difference goes both ways (Tamil and Kannada higher, Malayalam lower, Hindi and Telugu flat) with 4 to 14 long clips each, which is within chance.

Not settled: question 7 of section 4 for long audio. Length is not separated from content, the longest clip was 32.8 s, so the 35 s limit stays an untested starting value. A cleaner test would cut the same recordings into pieces, or use continuous recordings. Noise and telephone audio are still unmeasured.


## 9. Noise and the simulated telephone path (2026-12-01)

[measured, one Colab CPU run, sherpa-onnx 2.0.3] benchmarks/voice/README.md has the table (script colab_indic_sherpa_noise.py), with the noise recipe of colab_noise_engines_measure.py, Hindi and Tamil, 30 clips each. Under white noise and babble the engine loses about as much as the original model did; over the simulated 8 kHz mu-law path it lost 26.5% (Hindi) and 46.4% (Tamil) word error, about 9 and 7 points more than the original model's recorded figures. No empty output in 300 decodes.

Answers to section 4, question 7, in part: noise and a simulated telephone path are measured once, for two languages; a real call, other languages, accents and long recordings are not. Not decided: whether a front end (the Silero gate, a denoiser, 8 kHz-aware handling) helps; nothing was tested with it. The telephone weakness matters for the phone package, which is meant for this kind of audio.


## 10. The telephone path split into its parts (2026-12-01)

[measured, one Colab CPU run, sherpa-onnx 2.0.3] benchmarks/voice/README.md has the table (script colab_indic_sherpa_phone.py). This corrects the reading of section 9: clean audio through the 8 kHz mu-law path costs no measurable accuracy (Hindi -0.5, Tamil +0.2 points against clean, intervals include zero), so the extra loss of the noisy telephone condition (babble at 10 dB, then the path) is about the noise together with the narrow band, not the codec. The voice package's own helpers (down2, ulaw_encode, ulaw_decode, up2) gave results within about 1 point of ffmpeg's in all four paired comparisons.

Not settled: whether the larger loss than the original model's under noisy telephone audio is an effect of the int8 files (the original was not run on these conditions); real calls; other languages; whether a front end helps (nothing was tested with one).
