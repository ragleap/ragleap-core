# ragleap-video (planned)

**Status: planned. Research only.** No model is selected and there is no avatar code. Version 0.0.1 is a placeholder release of the name only. The name is reserved for a possible library in which a generated avatar speaks with the voice produced by ragleap-voice.

Unreleased: a fake frame generator (numbered dummy bytes, no image) and a controller that stops it when consent is withdrawn. They test point 4 of issue 2092 before any model exists, and are not exported. The measured stop times and their limits (simulated timing, one machine, no real model, no network) are in [docs/design/withdrawal-stop-time.md](https://github.com/ragleap/ragleap-core/blob/main/packages/ragleap-video/docs/design/withdrawal-stop-time.md).

Principles, the same as for ragleap-voice: MIT code; only allowlisted licences in the default path; code, weights and training data checked separately at their own sources; no paid hosted service in the default path; no claim of being better than any product without a reproducible benchmark; no real person's face or voice without that person's own consent, and never a public figure. Emergency calling is out of scope.

- Research and open questions: [issue 1229](https://github.com/ragleap/ragleap-core/issues/1229)
- Roadmap: [issue 733](https://github.com/ragleap/ragleap-core/issues/733)
- Consent design for voices and faces: [issue 763](https://github.com/ragleap/ragleap-core/issues/763)
- Boundary with ragleap-phone and the gaps found so far: [docs/design/phone-and-video-boundary.md](https://github.com/ragleap/ragleap-core/blob/main/packages/ragleap-video/docs/design/phone-and-video-boundary.md)
