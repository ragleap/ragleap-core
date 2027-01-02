# Voice channel and speech package boundary (decision proposal)

Status: **proposed**, for the maintainer and voice lead to review in
[#156](https://github.com/ragleap/ragleap-core/issues/156). This resolves no
implementation work. It records what is in the repository now and recommends
a dependency direction for future work. The decision remains open until the
maintainers agree. Checked against main `14a6252f`, 2027-01-02.

## What exists now

| Component | Responsibility today | Evidence |
|---|---|---|
| Layer 2: `channels/voice/` in the standalone app | Twilio Media Streams over WebSocket, call events, buffering and turn-taking, hosted speech-to-text (Whisper or Deepgram) and text-to-speech (OpenAI or ElevenLabs), RAG answers and app workflows. Deployment-scoped configuration; Twilio audio is 8 kHz mono G.711 mu-law. | [Router](../channels/voice/router.py), [audio](../channels/voice/audio.py), [config](../channels/voice/config.py), [server](../channels/voice/server.py) and the separate Compose [voice service](../docker-compose.yml). |
| Layer 3: `ragleap-voice` | Independent, local-first speech library (0.5.0, pre-alpha). Public `transcribe()` and `synthesize()` return typed results with engine, model, verification status and notes. It has a standard-library core, optional engine dependencies, model manifests, locks and cache checks. | [README](../packages/ragleap-voice/README.md), [package metadata](../packages/ragleap-voice/pyproject.toml), [API exports](../packages/ragleap-voice/src/ragleap_voice/__init__.py), [result types](../packages/ragleap-voice/src/ragleap_voice/results.py). |
| Separate Layer 3 package: `ragleap-phone` | Media library (0.4.0, pre-alpha) for call audio over RTP, with a provider interface and experimental Asterisk modules. No supported phone backend or real trunk call yet. The plan keeps speech in `ragleap-voice`, with a Twilio adapter in a later phase. | [README](../packages/ragleap-phone/README.md), [handover](../packages/ragleap-phone/docs/HANDOVER.md), [phone RFC #814](https://github.com/ragleap/ragleap-core/issues/814). |

The Layer 2 channel does not import either package today. Its hosted speech
functions accept deployment credentials and WAV/telephony bytes; the speech
package does not need app credentials, a database, the app's RAG engine or
a call session. The current Layer 2 audio helpers use `audioop`; replacing
that dependency and preserving the audio contract is separate work, not an
incidental change in this decision.

## Options

| Option | Why choose it | Cost/limitation |
|---|---|---|
| Extract or move the whole Layer 2 channel into `ragleap-voice` | Reuse the existing call implementation | Makes a speech-only install depend on app/provider and call concerns; conflicts with the separate-phone direction in #814. Large change to current behaviour. |
| Keep a wholly independent speech implementation per channel | No coupling to an evolving pre-alpha API | Duplicate local model loading, verification and result handling; risk of drift. |
| Keep the boundaries; use the speech package behind an explicit, optional app-owned adapter | Reuse the speech verification and engine API without making callers of either package install the standalone app or Twilio | Requires an agreed adapter, version compatibility and careful handling of audio conversion and engine failure. |

**Recommend the third option.** The app owns the call session, authentication,
configuration, application data, RAG/employee routing and its existing action
controls. `ragleap-voice` stays independently installable and owns speech
engines, local cache/model checks and typed speech results; it never imports
`channels/voice` or the app. `ragleap-phone` owns transport/media concerns
and is not a second speech implementation. This agrees with the direction of
the [speech API RFC #762](https://github.com/ragleap/ragleap-core/issues/762)
and #814 without choosing a phone backend or revising their decisions.

## Proposed integration seam (not built)

- Keep the existing hosted providers and configuration unchanged. When a local
  speech path is reviewed, the deployment operator would install and explicitly
  select it; no mandatory package/model downloads at app startup. Existing
  deployments would not need the package installed.
- Put the optional adapter under the app/host side, not in the package's
  transport-independent API. The adapter would call the public speech API and
  map typed results or typed failures back into the app's existing call
  lifecycle. Select a supported engine explicitly; missing dependencies,
  unavailable models, verification failures and unsupported languages must
  stop local speech rather than silently sending caller audio to a hosted
  service. Do not set `allow_unverified=True` by default or select unverified
  models on behalf of an operator. The current package marks Whisper
  large-v3 verified, but no model is a default and other models are
  unverified; in particular a working local TTS path is not guaranteed.
- On the current Twilio path, convert inbound 8 kHz mu-law to the engine's
  documented input format (the Whisper engine expects 16 kHz mono PCM WAV).
  Convert returned speech using its declared sample rate and validated WAV
  format before producing 8 kHz mono headerless mu-law. Keep resampling and
  provider framing out of model selection; do not silently reuse the wrong
  sample rate or attach a WAV header to Twilio media.
- Keep model/worker initialization, bounded input, timeouts, cancellation
  and cleanup explicit. The exported [stream adapters](../packages/ragleap-voice/docs/design/streaming.md)
  buffer transcription or chunk already-generated audio; this is not
  native incremental speech recognition/synthesis. A timeout or disconnect
  must prevent late audio delivery and further work for that call; it does not
  automatically interrupt a running model.
- The app retains existing authentication, approval controls and access
  restrictions; no relaxation for a speech adapter. Keep temporary audio
  scoped to its call, avoid raw audio/transcript/secret logging, avoid
  retaining recordings by default, and use only consented/synthetic test
  inputs. No emergency calling or voice-cloning feature is in scope.
  Review the [speech API design](../packages/ragleap-voice/docs/design/api.md),
  [security policy](../SECURITY.md) and [synthetic voice proposal](synthetic-voice-and-likeness.md)
  before implementation.

## Follow-up evidence gates

These are proposed acceptance checks for a separate, approved implementation,
not tests this document has run.

1. Unchanged hosted paths, including startup with no optional speech package,
   fake/mocked provider calls, existing authentication, call start/stop and
   mark events, codec framing and app routing. No live service or credentials
   are needed for these regression tests.
2. Fake local adapter and deterministic synthetic audio: correct input/output
   format and sample rate, result metadata, missing package/model,
   verification refusal, unsupported language, no speech/engine failure,
   output validation, bounded processing, timeout/disconnect cleanup, no
   implicit hosted fallback or extra action/authorization permissions.
3. An opt-in run with a reviewed, locally provisioned speech engine and
   synthetic or explicitly consented audio on a throwaway environment.
   Report versions, model verification, audio/codec path, hardware, quality
   and measured turn latency; no real-call or real-time claim from fake or
   batch-adapter tests.
4. Keep the independently tracked live hosted round trip
   ([#11](https://github.com/ragleap/ragleap-core/issues/11)) and
   the phone transport/real-call phases in #814 separate. They are not
   completed by accepting an architecture.

The requested decision for #156 is whether to accept this boundary: preserve
the current channel, keep the two packages independent of the standalone app
and implement any optional local speech integration through a reviewed
host-owned adapter. If accepted, record it explicitly before any code is
written and agree on the next implementation issue with the voice lead.
