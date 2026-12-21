# Synthetic voice and likeness: rules, consent record and labelling (proposal)

Status: proposal for review by the voice lead and the security reviewer (issue #2191). Not legal advice. No code until the voice lead and the security reviewer agree. Decisions that belong to Antony: whether the feature is built at all, and any public claim about it.

## Why this page exists

Antony asked about reproducing a person's voice, tone and expressions from photos, video and audio. A voice or face copy uses the same technology as a deepfake. So the rules come first, as this page and a checklist, before any code.

What exists today:

- `ragleap-voice` has no cloning. The `voice` parameter is reserved and `ConsentRequiredError` exists for it (`packages/ragleap-voice/docs/design/api.md`).
- `ragleap-video` has no video model. It has a fake generator and a measured stop on withdrawal (`packages/ragleap-video/docs/design/withdrawal-stop-time.md`).
- The consent store is a design proposal on #763. It is not built.
- The court refuses speaker matching (`core/court/signals.py`, `docs/court-signals.md`). Media intake only records header observations about files (`docs/court-media-intake.md`).

Related issues: #733 and #738 (Phase 6), #763 (consent store), #1229 (avatar research), #2092 (four consent points for video), #1841 and #1849 (court rules for real people).

## Rules

1. Consent of the person themself. A synthetic voice or likeness is made only for the person who gave consent. Possession of a recording or photo is not consent. The uploader may not be the person in it (#763).
2. Written and revocable consent, kept with the sample. The consent is written down, can be withdrawn at any time, and is linked to every sample it covers. The record points to a sample by its hash. It does not hold raw audio, images, video or embeddings (#763).
3. No real third party. Never a real third party, living or dead, without a documented right to use the voice or likeness. A public figure is refused, with or without a consent claim, until the subject check from #763 exists and has been reviewed (#1229, #2092).
4. Always labelled. Synthetic output is labelled as synthetic where it is heard or seen, and marked in the file. See "Labelling" below.
5. Never evidence. Synthetic voice or video is never used as evidence in a court case, and never admitted to the court's ledger as evidence.
6. Never proof about a real person. Synthetic output is never offered as proof that a real person said or did something.
7. The court never identifies or matches a person by face or voice. The signals module already refuses speaker matching. Media intake only records observations about files.
8. No imitation to deceive. A request that would imitate a named real person to deceive someone is refused.
9. Every use is logged. Every creation, use, refusal and withdrawal is written to the proof log, so a human can ask who consented and when. Today `docs/court-prooflog.md` describes a library that no court run calls yet, so this rule is a requirement on future code.

## Decisions for Antony

- Whether the feature is built at all.
- Any public claim about it, including any wording on the README, a release note or a post.
