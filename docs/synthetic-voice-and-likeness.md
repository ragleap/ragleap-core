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
3. No real third party. Never a real third party, living or dead, without a documented right to use the voice or likeness. Until open question 4 is answered, that path stays closed: the consent record has no field for a documented right, and only `self` may give consent. A public figure is refused, with or without a consent claim. The rule stays "never"; any exception is a maintainer decision, and none is open until the subject check from #763 exists and has been reviewed (#1229, #2092, open question 3).
4. Always labelled. Synthetic output is labelled as synthetic where it is heard or seen, and marked in the file. See "Labelling" below.
5. Never evidence. Synthetic voice or video is never used as evidence in a court case, and never admitted to the court's ledger as evidence.
6. Never proof about a real person. Synthetic output is never offered as proof that a real person said or did something.
7. The court never identifies or matches a person by face or voice. The signals module already refuses speaker matching. Media intake only records observations about files.
8. No imitation to deceive. A request that would imitate a named real person to deceive someone is refused.
9. Every use is logged. Every creation, use, refusal and withdrawal is written to the proof log, so a human can ask who consented and when. Today `docs/court-prooflog.md` describes a library that no court run calls yet, so this rule is a requirement on future code.

## Consent record

One record per subject and consent. It answers five questions: who, what sample, what use, until when, and how to revoke. It refers to samples by hash and holds no raw audio, images, video or embeddings, as the proposal on #763 asks.

| Field | Answers | Meaning |
|---|---|---|
| `subject_id` | who | A stable id for the person whose voice or likeness it is. Not their name. |
| `consent_given_by` | who | Who gave the consent. Only `self` is allowed under rule 1. |
| `verification` | who | How the system checked that the person giving consent is the person in the samples: the method, the outcome, who checked and when. The method is open on #763. |
| `samples` | what sample | Each sample covered: an id, the kind (`voice` or `face`) and its SHA-256 hash. |
| `allowed_uses` | what use | The uses consented to, one purpose each. A use not listed is refused. |
| `valid_from` | until when | When the consent starts (UTC). |
| `valid_until` | until when | When the consent ends (UTC). No open-ended consent. |
| `revocation_method` | how to revoke | How the person withdraws, in words they were shown. |
| `revocation_contact` | how to revoke | Where to send a withdrawal. |
| `revoked_at` | how to revoke | When the withdrawal reached the consent store (UTC), or `null`. |
| `notice_version` | what use | The version of the notice the person read before consenting. |
| `record_version` | record | Starts at 1 and goes up by one for each new version. |
| `supersedes` | record | The `record_sha256` of the version this one replaces, or `null` for version 1. |
| `record_sha256` | record | SHA-256 of the record in canonical JSON (sorted keys, no spaces) with every field except `record_sha256` itself. |

Example with invented values. The hashes are placeholders, not computed.

```json
{
  "subject_id": "subj-7f3a91",
  "consent_given_by": "self",
  "verification": {
    "method": "live video call with the subject reading a phrase chosen by the reviewer",
    "outcome": "passed",
    "checked_by": "reviewer-02",
    "checked_at": "2027-01-10T09:30:00Z"
  },
  "samples": [
    {
      "sample_id": "smp-0001",
      "kind": "voice",
      "sha256": "1111111111111111111111111111111111111111111111111111111111111111"
    }
  ],
  "allowed_uses": ["speak answers of the subject's own assistant on the subject's own calls"],
  "valid_from": "2027-01-10T00:00:00Z",
  "valid_until": "2027-07-10T00:00:00Z",
  "revocation_method": "say or write 'withdraw my voice consent' to the contact below",
  "revocation_contact": "privacy@example.org",
  "revoked_at": null,
  "notice_version": "voice-notice-v1",
  "record_version": 1,
  "supersedes": null,
  "record_sha256": "2222222222222222222222222222222222222222222222222222222222222222"
}
```

## Revocation

- Withdrawal is as easy as giving consent (GDPR Art. 7(3), see References). The person uses the method and contact in their record.
- A withdrawal writes a new version of the record with `revoked_at` set and `supersedes` pointing to the old version. The old version is kept. History is never rewritten (#763).
- Every use checks the newest version at the point of use. Missing, withdrawn, expired or unclear consent fails closed (#763).
- A withdrawal during a live call stops delivery first, then compute. `packages/ragleap-video/docs/design/withdrawal-stop-time.md` shows how, with a fake generator on one laptop: a delivery gate closed within 0.2 ms in every run, and a cooperative generator stopped at its next chunk boundary. No real model was run, and that page names no maximum time. The maximum is an open question below.
- Withdrawal stops new use. Deleting samples, derived data and outputs already sent is a separate step, and nothing may report it as done unless it was checked (#763).

## Labelling

Synthetic output is labelled for the person who hears or sees it, not only for the operator. An operator-only notice misses the person who is exposed (#2092).

Visible or spoken label, proposed wording:

- Video, inside the frame, for the whole time it is shown: "AI-generated video. This is not a real recording."
- Voice on a call, spoken before the first synthetic speech and again to anyone who joins later: "This voice is AI-generated."
- Text next to a saved clip or export: "AI-generated. This is not a real recording of the person."

Where it must appear:

- To the person on the call or watching the video, at the latest at the first moment they hear or see the output. EU AI Act Art. 50(5) asks for the information "at the latest at the time of the first interaction or exposure" (see References).
- In the frame itself for video, so a screen share or screenshot keeps it.
- In every saved file and export, as a machine-readable mark.

Machine-readable mark for files:

- `ragleap-voice` already plans `synthetic=True` on every `Speech` and a `watermarked` flag from the engine (`packages/ragleap-voice/docs/design/api.md`). That flag is metadata in our own objects. It does not travel with a file.
- One option for files is a C2PA manifest. The C2PA 2.2 specification shows generated video with a `c2pa.created` action whose `digitalSourceType` is `http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia`. Our #2092 comment found nothing in C2PA 2.2 about a live call stream, so on a call the in-frame or spoken label is the control and C2PA covers what gets saved.
- An inaudible or invisible watermark is a separate question. None is chosen.

Removal: a label is never removed as an ordinary option. No setting, flag or API parameter turns it off. Whether any exception should exist at all is an open question below; if one does, it needs a recorded reason and a named approver, and it is written to the proof log.

## Pull request checklist

For any pull request that adds or changes voice or video generation, cloning, avatars, or media of real people. Each item is answered yes or no in the pull request description. A "no" needs a reason and a reviewer's agreement.

- [ ] Have the voice lead and the security reviewer agreed to this page before this code?
- [ ] Does every path that makes a synthetic voice or likeness check a consent record at the point of use?
- [ ] Does it fail closed when consent is missing, withdrawn, expired or unclear, or when the consent store cannot be reached?
- [ ] Is consent from anyone other than the subject (`consent_given_by` other than `self`) refused?
- [ ] Are public figures refused, with or without a consent claim?
- [ ] Is every requested use checked against `allowed_uses`, with anything not listed refused?
- [ ] Is a request to imitate a named real person to deceive refused, with a test?
- [ ] Is every output labelled where it is heard or seen, for the person on the call and not only the operator?
- [ ] Does every saved file or export carry a machine-readable mark?
- [ ] Is there no setting, flag or parameter that removes the label?
- [ ] Is every creation, use, refusal and withdrawal written to the proof log?
- [ ] Is the withdrawal path tested, including a withdrawal during a live call?
- [ ] Is synthetic output kept out of the court's evidence and ledger?
- [ ] Does the change add no speaker or face identification or matching to the court?
- [ ] Are there no recordings, photos or videos of real people, and no model weights, in git?
- [ ] Do logs contain no audio, images, video or transcripts by default?
- [ ] Is every model licence (code, weights, training data) on the allowlist and checked at its source, with the place where it was read stated (#763, #1229)?
- [ ] Does the description make no public claim about the feature that Antony has not approved?

## Open questions for the reviewers

For the voice lead and the security reviewer. None of these is decided here.

1. Subject check: how does the system confirm that the person giving consent is the person in the samples? #763 leaves the method open. Rule 1 cannot be enforced without it.
2. "Stored with the sample": does a hash link from the record to each sample meet the rule, or must the record travel with every copy of the sample and every derived profile?
3. Public figures: should a verified consent from a public figure themself ever be an exception to "never"? Our #2092 comment raised it; Antony said the rule stays "never" until the subject check exists and is reviewed. Who keeps the deny list, and how is it reviewed?
4. Dead persons and documented rights: what counts as a documented right for a third party, living or dead (an estate, a licence, a contract), and who checks it?
5. Minors and delegated authority: refuse outright, or allow with a guardian's consent and the minor's own say? #763 lists both as open.
6. Label exceptions: should any exception to the label exist (for example accessibility tools for the person themself), or none at all?
7. Label wording and languages: is the proposed wording right, and in which languages must it be shown or spoken?
8. Machine-readable mark: C2PA manifests, a watermark in the signal, both, or something else? Who signs a C2PA manifest, with which key?
9. Time to stop after withdrawal: what maximum, measured from the consent store's withdrawal event, and on which real model and hardware? The measurement in `withdrawal-stop-time.md` starts its clocks at the controller and names no number.
10. Proof log: which log holds these events? `docs/court-prooflog.md` is the court's log; voice and video may need their own, with the same append-only rule.
11. Avatars that depict no real person: is the path from #2092 (asset licence, origin, a "not modelled on a real person" statement, the same label) enough?
12. Retention: how long are samples, derived profiles, outputs and consent records kept after withdrawal or expiry?

## Decisions for Antony

- Whether the feature is built at all.
- Any public claim about it, including any wording on the README, a release note or a post.

## References

Read on 2026-12-21. None of this is legal advice, and no lawyer has reviewed this page.

- EU AI Act, Article 50, consolidated text on the European Commission's AI Act Service Desk: https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-50. Art. 50(2): providers of systems generating synthetic audio, image or video "shall ensure that the outputs of the AI system are marked in a machine-readable format". Art. 50(4): deployers of a system that makes a deep fake "shall disclose that the content has been artificially generated or manipulated". Art. 50(5): the information goes "to the natural persons concerned" "at the latest at the time of the first interaction or exposure".
- GDPR Article 7(3), unofficial copy at https://gdpr-info.eu/art-7-gdpr/: "The data subject shall have the right to withdraw his or her consent at any time." and "It shall be as easy to withdraw as to give consent." It names no time limit.
- C2PA Technical Specification 2.2: https://spec.c2pa.org/specifications/specifications/2.2/specs/C2PA_Specification.html. Its example for a generative model's video uses a `c2pa.created` action with `digitalSourceType` `http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia`.

In this repository:

- [phone-and-video-boundary.md](../packages/ragleap-video/docs/design/phone-and-video-boundary.md): the gaps in the consent design for video.
- [withdrawal-stop-time.md](../packages/ragleap-video/docs/design/withdrawal-stop-time.md): stopping generation on withdrawal, with a fake generator.
- [ragleap-voice API design](../packages/ragleap-voice/docs/design/api.md): reserved `voice` parameter, `ConsentRequiredError`, `synthetic` and `watermarked`.
- [ragleap-voice mission and security model](../packages/ragleap-voice/docs/mission-and-security.md): the threat "cloning someone's voice without consent".
- [court-signals.md](court-signals.md): the court does not identify speakers or match voices.
- [court-media-intake.md](court-media-intake.md): header observations only.
- [court-prooflog.md](court-prooflog.md): the proof log.
- Issues: #733, #738, #763, #1229, #1841, #1849, #2092, #2191.
