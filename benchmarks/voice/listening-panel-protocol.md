# Human listening protocol: TTS naturalness and emotion

**Status:** protocol and blank template only. No listening study has been run, no participant responses have been collected, and this document reports no listening results.

**Protocol version:** 1.0

This is a small exploratory pilot protocol for issue [#756](https://github.com/ragleap/ragleap-core/issues/756). It adapts established subjective-testing guidance; it is not a claim of full conformity with an ITU-T recommendation. The requested minimum of 10 raters is a project floor, not evidence of statistical power or broad representativeness.

## Scope

The first comparison set is **Indic Parler-TTS, Kokoro, and Chatterbox**. Compare only the languages and target-emotion conditions that the systems can produce with the same source sentence and comparable instructions. Do not substitute a different sentence, language, or emotion for a system that cannot support a condition. Mark that condition as unsupported and omit it from that comparison.

For each eligible pair:

- Use the same sentence, language, and target emotion for both systems. Keep a fixed prompt and generation settings for each system and record them in a stimulus manifest.
- Use only text that the project is permitted to use. Before making stimuli, verify the current code, model-weight, and source-data licenses against the repository's benchmark policy; record the source and revision. This protocol does not certify any model or license.
- Prefer built-in voices. Do not use a rater's voice, a participant recording, or a cloned/reference voice without the speaker's specific documented consent for this use. If that permission is unavailable, omit the voice-cloning condition rather than substituting an unconsented recording.
- Include an emotion-match rating only when the intended non-neutral target emotion is explicit and identical for the pair. For a neutral target, record emotion match as not applicable; do not infer an emotion target after hearing the output.
- Keep a blind mapping from opaque clip IDs to systems outside the rating sheet until ratings and exclusions are locked. Remove model names, filenames, and other identifying metadata from participant-facing playback.

Naturalness is rated for every eligible pair. Emotion match is a separate measure, not a proxy for naturalness. Results from unsupported or unmatched conditions must not be combined with supported comparisons.

## Panel and consent

- Recruit at least **10 distinct raters overall** and include speakers of at least **two languages**. This is an exploratory minimum, not a per-language sample-size guarantee. Report the number of eligible raters and votes for each language and condition; do not make population-level claims from a small or uneven panel.
- A rater may score a language only after confirming they can comfortably understand it. Record the language code and eligibility response, not a name, email, address, demographic profile, or language biography.
- Before the task, explain its purpose, expected duration, voluntary nature, the right to stop, what responses are retained, and how to request deletion before aggregate results are published. Obtain affirmative consent before showing rating trials.
- Do not request microphone or camera access, record participant audio/video, or collect names, contact details, IP addresses, or device identifiers. Use a collection method that can meet these limits. Keep only a random participant code with responses; do not keep an identity-to-code key.
- Check before recruiting whether institutional or local human-participant review is required. Complete any required review before collecting responses.

Suggested participant-facing consent text:

> I understand that this voluntary task asks me to rate synthetic speech. I can stop at any time. No audio or video of me will be recorded, and the rating sheet will not ask for my name or contact details. My ratings will be summarized without identifying me. I can request deletion of my coded responses before aggregate results are published. I consent to take part.

Do not use this wording as a substitute for any review or consent language required by an institution or jurisdiction.

## Listening setup and stimulus preparation

1. Give each participant the same short instructions and practice example before collecting scored trials. Ask them to use headphones in a quiet environment and confirm that audio plays clearly. A participant who cannot hear or understand a trial should mark it not judgeable rather than guess.
2. Use the same playback controls and audio format for all systems. Randomize both which system is labelled A/B and the order in which A and B play. Balance the order across raters and prompts. Randomize trial order per rater; do not reveal system names or model details until scoring is locked.
3. Match playback level before the study so one system is not favored merely for being louder. For mono speech, measure active speech level using the ITU-T P.56 method (the ITU-T P.800 Supplement 29 points to `sv56demo` for mono level measurement). Choose and record one target level before rating, apply the same gain procedure to all clips, and check the final files for clipping. P.56 defines a measurement method; the experiment must document its chosen target and normalization procedure.
4. Apply any required resampling or file conversion consistently before measuring the final playback files. Do not selectively denoise, compress, speed up, pitch-shift, or otherwise enhance one system's output.
5. Use a balanced block design when a participant cannot rate every prompt/system combination. Balance assignment so each eligible prompt and system pair receives ratings from multiple eligible raters; record actual vote counts rather than implying equal coverage.
6. Add an attention check that does not depend on a subjective quality opinion. ITU-T P.808 discusses gold-standard and trapping questions for crowdsourced testing; a subjective naturalness rating has no single objectively correct answer, so do not use an expected quality score as a trap. Define a simple attention check and any exclusion rule before collecting responses. Report the number of checks and exclusions. Never discard a rater just because their quality opinions differ from the majority.

## Rating procedure

Each scored trial contains two blind clips of the same sentence, language, and target emotion. Let participants replay clips using the same rule for every trial. Collect:

### 1. Naturalness (each clip, 1–5)

Ask: **“How natural does this speech sound?”**

| Score | Anchor |
|---:|---|
| 1 | Very unnatural |
| 2 | Unnatural |
| 3 | Neither natural nor unnatural |
| 4 | Natural |
| 5 | Very natural |

This is a project-defined five-point, MOS-style naturalness question. Its wording is intentionally specific to naturalness; it must not be described as the standardized ITU-T P.800 transmission-quality scale.

### 2. Match to intended emotion (each clip, 1–5 or N/A)

Ask: **“How well does the speech express the stated target emotion?”**

| Score | Anchor |
|---:|---|
| 1 | Does not match |
| 2 | Matches slightly |
| 3 | Matches partly |
| 4 | Matches mostly |
| 5 | Matches very clearly |
| N/A | No target emotion was specified, or the target is neutral |

Show the same target label for both clips before playback. Do not score N/A as zero or include it in emotion-match averages.

### 3. Pair preference

Ask which clip the participant prefers overall: **A**, **no preference**, **B**, or **cannot judge**. This is a preference response, not a replacement for either rating scale.

The blank, tool-independent template is [`listening-panel-rating-sheet.csv`](listening-panel-rating-sheet.csv). It has one row per paired trial, no example participant data, and no model names. Use integer values 1–5 for scored ratings; use `NA` only for neutral or absent emotion targets. Use `A`, `no_preference`, `B`, or `cannot_judge` for preference; `A_then_B` or `B_then_A` for presentation order; and `yes`, `no`, or `not_applicable` for the attention-check field. Do not add names or free-text participant details.

## Analysis and reporting

Lock the blind mapping and apply the predeclared eligibility and attention-check rules before revealing system identities. Keep each exclusion reason and report excluded and retained counts.

For each system, language, and rating dimension, report the exact question and scale anchors, number of votes, mean, and standard deviation. Also report language and condition coverage, prompt/sample duration, presentation level, playback method, audio channel count, and how the clips were prepared. These details follow the minimum reporting principles in ITU-T P.800.2.

For paired comparisons, preserve the participant and prompt pairing. Report A/no-preference/B counts and paired score differences with uncertainty intervals if the data support them; identify the interval method. With the 10-rater floor, treat estimates as descriptive and exploratory, not as proof that one system is superior. Do not compare raw MOS-style values across separately run panels unless their designs were explicitly made comparable. Do not merge ratings across languages to hide uneven coverage.

Do not publish raw participant rows by default. Publish aggregate results and the non-personal stimulus manifest only after checking participant consent and applicable review conditions. The manifest should retain prompt IDs, language and target emotion, blind clip IDs, system and revision, generation settings, license source, audio format, measured level, applied gain, and the analysis protocol version.

## Primary references

1. ITU-T Recommendation P.800 (08/1996), *Methods for subjective determination of transmission quality*. Official text: <https://www.itu.int/rec/dologin_pub.asp?id=T-REC-P.800-199608-I!!PDF-E&lang=e&type=items>. Used for the distinction between absolute and comparative subjective ratings.
2. ITU-T Recommendation P.800.2 (07/2016), *Mean opinion score interpretation and reporting*. <https://www.itu.int/epublications/en/publication/itu-t-p-800-2-2016-07-mean-opinion-score-interpretation-and-reporting>. Used for reporting vote counts, means, standard deviations, method details, presentation conditions, and the limits on comparing scores across experiments.
3. ITU-T Recommendation P.808 (06/2021), *Subjective evaluation of speech quality with a crowdsourcing approach*. <https://www.itu.int/epublications/en/publication/itu-t-p-808-2021-06-subjective-evaluation-of-speech-quality-with-a-crowdsourcing-approach/en>. Used for participant instructions, listening-environment checks, randomized stimulus assignment, and attention/quality checks.
4. ITU-T Recommendation P.56 (12/2011), *Objective measurement of active speech level*. <https://www.itu.int/epublications/en/publication/itu-t-p-56-2011-12-objective-measurement-of-active-speech-level/en>. Used as the active-speech-level measurement method; it does not prescribe this pilot's normalization target.
5. ITU-T P-series Supplement 29 (01/2023), *ITU-T P.800 – Use cases*. <https://www.itu.int/epublications/en/publication/itu-t-p-suppl-29-2023-01-itu-t-p-800-use-cases/en>. Used for level-normalization guidance, mono speech-level measurement, and avoiding clipping.

References checked on 2026-12-14. This pilot borrows selected methods and reporting practices; it does not claim standards compliance.
