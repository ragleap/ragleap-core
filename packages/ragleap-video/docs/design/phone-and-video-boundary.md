# ragleap-video: the boundary with ragleap-phone and the gaps found so far (proposal, 2026-12-04)

Status: notes, not a decision. No code. Evidence tags: [read] read at its source on the date given; [plan] an intention; [unread] not read; [3rd] a third party's statement.

## 1. What exists

[read, 2026-12-04] Issue 1229 holds research notes from 2026-11-10 and no outside reply. Issue 763 holds one long consent proposal that already covers voices and faces: purpose-specific consent, a check that the uploader is the person represented, grant and withdrawal events, fail-closed behaviour, retention and audit, and a list of deliverables before any implementation. It states that it is not legal advice and that nothing described is implemented. The repository has no avatar code. (ragleap-rag has video ingestion code, which is a different subject.)

## 2. Candidate notes from 2026-12-04 (historical, not a current licence review)

- LongCat-Video-Avatar: the original model card states MIT for the weights, excluding the publisher's trademarks and patents; the 1.5 card lists mit and names a base model; a 1.6 release was announced on 2026-11-15 [3rd]; the base model's licence was read on a mirror of the project README only; training-data rights unread.
- TalkingAvatar (TA2.0): Apache-2.0 in its source repository; its card says the runtime has no identity verification, consent management, watermarking or content moderation; its animation dataset is synthetic, with audio from four public corpora whose per-corpus terms are unread.
- LAM A2E, AVTR-1 and MuseTalk: not re-read since 2026-11-10.
Both read candidates were large models that need a GPU. Nothing was run and no model was selected.

## 2a. Supplemental source review on 2026-12-24

[read, 2026-12-24] A further documents-only review records newer LongCat report and use statements, the nine TA2.0 speech corpora, and the remaining Kim Vocal 2, FLAME, HDTF, and MuseTalk source questions. See [the supplemental licence evidence](avatar-candidate-license-evidence-2026-12.md). It does not select a model, provide legal advice, or authorize use. No model weights or recordings were downloaded or run.

## 3. Who owns what [plan]

ragleap-phone owns call media over RTP (audio; it exists as a media layer, version 0.1.0). ragleap-voice owns speech. ragleap-video would own avatar rendering and the generated video frames. How frames would reach a call (WebRTC or another route), and whether any of that belongs in ragleap-phone, is open and unread. Nothing in the first release of ragleap-phone handles video.

## 4. Gaps in the consent design for video (to be answered in issue 763 before any code)

1. A rule for disclosing generated video: a visible label on output, and whether an embedded mark is also wanted. The candidate above states its runtime has no watermarking.
2. A ban on public figures, stated in issue 1229 but not in the consent proposal.
3. A path for avatars that depict no real person (a stock or synthetic face): it avoids face consent but needs its own asset licence and a record of origin.
4. Live withdrawal during a call: the proposal says in-flight behaviour must be defined; a real-time call needs a stated time within which the video stops.

## 5. Decisions for the owner

Whether to keep the name as a skeleton only (this change), when a first release would be truthful, and whether any model is evaluated before the consent design is agreed. A GPU for any evaluation is spending and waits for the owner's go.
