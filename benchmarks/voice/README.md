# Voice benchmarks

Measurements for ragleap-voice and the script that produced them. Nothing here is a marketing claim.

## Whisper large-v3 baseline (first measurement, small sample)

| Language | Clips | WER | CER | RTF | Audio |
|---|---|---|---|---|---|
| English (en_us) | 20 | 4.8% | 2.2% | 0.09 | 189 s |
| Hindi (hi_in) | 20 | 25.4% | 7.3% | 0.24 | 235 s |
| Tamil (ta_in) | 20 | 43.9% | 11.2% | 0.20 | 277 s |
| All | 60 | 23.3% | 7.2% | 0.18 | 700 s |

## Method

- Every JSON result file records its normalizer version in `meta.normalizer_version`; files written before this field existed use version `1` (the default normalizer).
- Data: first 20 clips per language from the `test` split of `google/fleurs` (CC-BY-4.0). Audio is downloaded at run time and is not committed.
- Engine: faster-whisper 1.1.1, model `Systran/faster-whisper-large-v3` at revision `edaa852ec7` (MIT), fp16, beam 5, temperature 0, language given.
- Hardware: Tesla T4 (15 GB), Google Colab. Run on 2026-10-11. Harness commit on main: `6d9fbecd0c`.
- Metrics: corpus-level WER and CER (total errors over total reference units), one shared normalizer (`ragleap_voice.bench.metrics`, version `1`: the default, without the number step). CER counts Unicode code points. RTF is time spent divided by audio length (below 1 is faster than real time); the first call is a warm-up and is not timed.

## Limits (read before quoting any number)

- 20 clips per language is 3 to 5 minutes of audio. There are no confidence intervals. Treat the numbers as rough.
- Few systems, one run each. Two open systems are compared on Hindi and Tamil only (next section). Nothing here supports a claim about any commercial service.
- The normalizer used here (version `1`) does not unify digits and spelled-out numbers. Optional number normalization is available as `numbers=True` (English, version `1+numbers-en.1`) and `numbers="tr"` (Turkish cardinal and ordinal numbers, version `1+numbers-tr.2`); it also maps decimal digits of any script to ASCII. Neither option was used for a number in the tables on this page, and results measured with either option are not comparable with them. The Turkish mode covers cardinal numbers through katrilyon and standalone ordinal forms built from those components; dates, currency-specific handling, dialect and unrelated inflections are out of scope. Unsupported language strings raise ValueError rather than falling back to English; no third-party number-word data is used. WER on agglutinative languages such as Tamil is inflated by one wrong suffix. CER is the fairer figure for Indic scripts.
- GPU speed only. CPU speed and time to first partial result are not measured.
- Reference transcripts are used as given by FLEURS and were not re-checked.
- The per-clip raw results (CSV and JSON) are not committed yet. They are produced by the script below and will be added in a later change. Until then the table above comes from the printed run summary.

## IndicConformer-600M vs Whisper large-v3 (Hindi and Tamil only)

Second measurement on the same 40 clips (the first 20 Hindi and first 20 Tamil FLEURS test clips) with the same normalizer. IndicConformer has no English, so English is not part of this comparison. Whisper numbers are the ones above.

| 20 clips each | Whisper large-v3 | IndicConformer CTC | IndicConformer RNNT |
|---|---|---|---|
| Hindi WER | 25.4% | 9.5% | 8.2% |
| Hindi CER | 7.3% | 2.6% | 2.4% |
| Tamil WER | 43.9% | 29.8% | 26.0% |
| Tamil CER | 11.2% | 12.6% | 12.2% |
| Hindi RTF | 0.242 | 0.033 | 0.085 |
| Tamil RTF | 0.201 | 0.012 | 0.068 |

What it shows:

- Hindi: IndicConformer's word error rate is about a third of Whisper's, and its character error rate is lower too.
- Tamil: word error rate is lower, but character error rate is not lower than Whisper's (12.2% against 11.2% for RNNT). In one inspected clip the reference has the Latin letters "ph"; Whisper wrote Latin "pH" and IndicConformer spelled it phonetically in Tamil script. Latin-script tokens may affect Tamil CER, but only one clip was inspected, so this is a hypothesis, not a finding.
- RNNT decoding is slightly more accurate than CTC and several times slower.

Method:

- Model `ai4bharat/indic-conformer-600m-multilingual` at revision `2a77d305038dfc502fd9464e7d028b90381976cb` (MIT per the model card and the AI4Bharat GitHub page), CTC and RNNT decoding, language given.
- Packages: transformers 5.18.0, onnxruntime-gpu 1.31.0, onnx 1.20.1, torchaudio 2.11.0+cu130 (Colab preinstalled). These are much newer than the versions on the model card.
- Hardware: Tesla T4 (15 GB), Google Colab, 2026-10-11. The first call per decoding mode is a warm-up and is not timed.
- The repository is gated on Hugging Face (account and accepted conditions) and ships its own loader code (`trust_remote_code`), which runs inside the Colab session. The token lives in Colab Secrets and should be deleted afterwards.
- Workaround: onnxruntime 1.31 rejects weight files that resolve outside the model folder, and the Hugging Face cache uses symlinks. The script downloads the model into a normal local folder of real files and points the model's loader at it.

Limits specific to this comparison:

- The RTF column in this 20-clip table is not comparable across systems, and the device was not checked in this run. A later run (next section) measured that IndicConformer used the GPU. Read accuracy first.
- 20 clips per language, one run, no confidence intervals.
- Whether either model saw FLEURS-like data in training has not been checked.
- Two open models only. Nothing here compares against a commercial service.
- The remote loader code has not been independently audited, and the model is gated, so it is not eligible as a default model (see `packages/ragleap-voice/models.toml`).

## Five Indian languages, 60 clips each (Whisper large-v3 vs IndicConformer-600M)

Third measurement: the first 60 FLEURS test clips for each of Hindi, Tamil, Telugu, Malayalam and Kannada (300 clips), same normalizer and same packages as above. Intervals are 95% bootstrap intervals over clips (2000 resamples). Whisper was run with temperature 0, beam 5 and no context carry-over; IndicConformer with CTC and RNNT decoding.

| Language | System | WER (95% interval) | CER (95% interval) | RTF |
|---|---|---|---|---|
| Hindi | Whisper large-v3 | 26.8% [24.3, 29.4] | 8.6% [7.4, 10.0] | 0.219 |
| Hindi | IndicConformer CTC | 10.6% [8.4, 13.0] | 3.5% [2.4, 4.9] | 0.010 |
| Hindi | IndicConformer RNNT | 10.2% [7.9, 12.9] | 3.6% [2.4, 5.2] | 0.029 |
| Tamil | Whisper large-v3 | 49.3% [44.5, 54.3] | 13.1% [10.7, 16.4] | 0.196 |
| Tamil | IndicConformer CTC | 29.0% [24.1, 34.5] | 11.2% [7.6, 16.3] | 0.007 |
| Tamil | IndicConformer RNNT | 27.5% [23.0, 32.6] | 10.9% [7.2, 16.1] | 0.029 |
| Telugu | Whisper large-v3 | 73.9% [69.7, 77.9] | 33.1% [27.3, 38.6] | 0.351 |
| Telugu | IndicConformer CTC | 21.8% [16.8, 27.3] | 7.1% [4.6, 10.8] | 0.009 |
| Telugu | IndicConformer RNNT | 21.4% [16.4, 26.9] | 7.0% [4.5, 10.6] | 0.032 |
| Malayalam | Whisper large-v3 | 111.4% [107.4, 115.9] | 88.9% [86.1, 91.3] | 0.267 |
| Malayalam | IndicConformer CTC | 21.8% [18.0, 25.8] | 5.9% [4.2, 7.8] | 0.007 |
| Malayalam | IndicConformer RNNT | 20.8% [17.2, 24.5] | 5.7% [4.1, 7.6] | 0.029 |
| Kannada | Whisper large-v3 | 67.2% [62.9, 71.2] | 24.9% [20.3, 29.8] | 0.289 |
| Kannada | IndicConformer CTC | 16.1% [12.9, 19.4] | 4.0% [2.6, 5.7] | 0.007 |
| Kannada | IndicConformer RNNT | 16.5% [13.0, 19.8] | 3.9% [2.4, 5.6] | 0.029 |

Paired difference in word error rate (Whisper minus IndicConformer RNNT, 95% bootstrap interval over clips): Hindi [14.2, 18.9], Tamil [16.8, 26.8], Telugu [45.1, 58.8], Malayalam [84.9, 96.4], Kannada [46.1, 54.9] percentage points. No interval includes zero.

Whisper with library-default decoding (temperature fallback and context carry-over on), run on Telugu, Malayalam and Kannada to check that the settings above did not handicap it:

| Language | WER | CER | RTF |
|---|---|---|---|
| Telugu | 73.9% | 33.1% | 0.347 |
| Malayalam | 113.6% | 89.5% | 0.357 |
| Kannada | 67.5% | 25.3% | 0.296 |

What it shows:

- On this sample IndicConformer-600M is clearly more accurate than Whisper large-v3 in all five languages. The Whisper decoding settings made no material difference (within 2.2 points of WER).
- Whisper's Malayalam word error rate above 100% means it produced many wrong or extra words. In one inspected clip it wrote Telugu-script text for Malayalam audio even though the language was set to Malayalam. That is one clip, not a general finding.
- CTC and RNNT decoding are within about two points of each other in every language. In Tamil, character error rates overlap between all three systems.

Device and speed: GPU memory grew by 3,564 MiB when IndicConformer loaded and ran its first call, so it used the GPU (a memory heuristic, not a profiler). Both systems ran on the same Tesla T4, but the model sizes (about 1.5B parameters against about 0.6B) and runtimes (CTranslate2 fp16 against ONNX Runtime) differ, so RTF is indicative, not a like-for-like speed comparison.

Limits specific to this measurement:

- The 60 clips per language are the first consecutive clips of the test split, so speakers and sentences repeat. The bootstrap treats clips as independent, so the intervals are probably too narrow.
- FLEURS is read speech. Phone calls, noise and spontaneous speech may behave very differently. Whether either model saw FLEURS-like data in training has not been checked.
- Two open models only. Nothing here compares against a commercial service.
- IndicConformer has no English. The model is gated and loads its own repo code, which has not been independently audited, so it is not eligible as a default model.

## TTS round trip: Indic Parler-TTS, Kokoro-82M, Chatterbox (first measurement)

Intelligibility proxy for text-to-speech: 20 sentences per language (text of FLEURS test sentences, CC-BY-4.0; sentences with digits, and Latin letters inside Indic text, were skipped) are synthesized, transcribed back by a fixed recogniser, and compared with the original text using the same normalizer as above. The recogniser is IndicConformer-600M (RNNT) for Indian languages and Whisper large-v3 (beam 5) for English. Speed is generation time divided by audio length on a Tesla T4 (below 1 means faster than real time). Built-in voices only, no cloning, no emotion prompts.

| System | Language | Round-trip WER (95% interval) | CER | Speed |
|---|---|---|---|---|
| Kokoro-82M | Hindi | 7.9% [4.3, 11.8] | 1.5% | 0.03 |
| Kokoro-82M | English | 1.8% [0.5, 3.4] | 0.8% | 0.03 |
| Indic Parler-TTS | Hindi | 7.7% [4.5, 10.9] | 2.0% | 2.15 |
| Indic Parler-TTS | Tamil | 16.1% [10.4, 22.2] | 4.7% | 2.13 |
| Indic Parler-TTS | Telugu | 11.9% [6.5, 17.4] | 1.1% | 2.14 |
| Indic Parler-TTS | Malayalam | 22.0% [15.3, 28.7] | 4.2% | 2.14 |
| Indic Parler-TTS | Kannada | 16.7% [11.6, 22.0] | 3.1% | 2.14 |
| Indic Parler-TTS | English | 5.8% [2.8, 10.1] | 3.5% | 2.14 |
| Chatterbox Multilingual | Hindi | 18.9% [8.3, 36.6] | 11.4% | 1.21 |
| Chatterbox Multilingual | English | 3.2% [0.8, 6.5] | 2.0% | 1.26 |

Method:

- Date 2026-10-12, Tesla T4 (15 GB), Google Colab. Model revisions (prefixes): `hexgrad/Kokoro-82M` f3ff357179, `ai4bharat/indic-parler-tts` 660bc53c64, `ResembleAI/chatterbox` 5bb1f6ee58. Kokoro 0.9.4 with misaki 0.9.4, voices `hf_alpha` (Hindi) and `af_heart` (English). Chatterbox: chatterbox-tts 0.1.7, torch 2.6.0+cu124. Parler: parler-tts at GitHub commit d108732cd5, transformers 4.46.1. Kokoro and Parler ran with torch 2.14.1+cu130. Each system ran in its own Python 3.11 environment.
- Parler used one fixed voice description (female speaker, slightly expressive, moderate speed and pitch, very clear recording) for every sentence.
- Parler's repository is gated on Hugging Face (account and accepted conditions). Its numbers come from the printed output of the run; raw per-clip files for the TTS runs are not committed.

What it shows:

- All three systems produced intelligible speech in the languages tested. Kokoro was far faster than real time on the T4; Parler and Chatterbox were slower than real time at default settings with no optimisation.
- Chatterbox's Hindi point estimate is worse than Kokoro's and Parler's, but its interval is wide and overlaps Kokoro's, so 20 sentences do not establish a difference.
- Only Parler covers all five Indian languages tested here.

Limits specific to this measurement:

- Round-trip error includes the recogniser's own errors. The Indian-language recogniser and Parler both come from AI4Bharat and may share training data, which could flatter Parler. Compare systems with each other, not against any absolute number.
- The sentences are easier than real-world text (no digits, no Latin letters in Indic text).
- 20 sentences per language, one run, one voice per system. Differences between languages are partly noise.
- Naturalness, emotion quality and voice similarity were not measured. They need human listeners (naturalness, emotion) and consented reference recordings (voice similarity).
- A privacy-conscious, exploratory protocol for naturalness and target-emotion ratings is in [listening-panel-protocol.md](listening-panel-protocol.md), with a blank [CSV rating sheet](listening-panel-rating-sheet.csv). It reports no listening results and does not measure voice similarity.
- Speeds are not like-for-like: different libraries, different torch versions (Chatterbox) and no optimisation (Parler is slower than real time at defaults; its documentation describes faster inference modes that were not tested). GPU only; CPU speed and time to first audio were not measured.
- Kokoro's Hindi path uses the GPLv3 espeak-ng package according to its model card; it was installed from the OS package manager for this measurement only.
- `colab_tts_roundtrip.py` was assembled from three cells that were each run successfully. The combined script has not been run end to end as one piece.

## Marathi, 60 clips (Whisper large-v3 vs IndicConformer-600M)

Measurement: the first 60 FLEURS test clips for Marathi (`mr_in`), using the same normalizer. Whisper was run with temperature 0, beam 5 and no context carry-over; IndicConformer with CTC and RNNT decoding. Intervals are 95% bootstrap intervals over clips (2000 resamples).

| System | WER (95% interval) | CER (95% interval) | RTF |
|---|---|---|---|
| Whisper large-v3 | 78.1% [72.4, 83.8] | 26.9% [22.7, 31.2] | 0.199 |
| IndicConformer CTC | 19.8% [16.4, 23.6] | 5.9% [4.2, 8.0] | 0.259 |
| IndicConformer RNNT | 18.2% [15.0, 21.8] | 5.6% [3.9, 7.7] | 0.274 |

All three systems processed 60 clips with no failures. RTF is inference time divided by total audio duration; lower is faster.

What it shows:

- On this sample, IndicConformer had lower observed WER and CER than Whisper large-v3.
- RNNT had slightly lower observed WER and CER than CTC, but their confidence intervals overlap. This measurement does not establish a statistically significant difference between the two.
- Whisper had the lowest RTF in this run.

Device and reproducibility: all systems ran on a Tesla T4 GPU in Google Colab. Python 3.12.16, PyTorch 2.11.0+cu128, faster-whisper 1.1.1, transformers 5.18.0, ONNX Runtime GPU 1.31.0, ONNX 1.20.1, torchaudio 2.11.0, huggingface-hub 1.31.0 and datasets 3.6.0. Model and dataset revisions are pinned in the benchmark run.

Limits specific to this measurement:

- The 60 clips are the first consecutive clips of the FLEURS test split, so speakers and sentences may repeat. The bootstrap treats clips as independent, so intervals may be too narrow.
- FLEURS is read speech. Phone calls, noise and spontaneous speech may behave very differently. Whether either model saw FLEURS-like data in training has not been checked.
- This is one run on one GPU, comparing two open models. It does not compare against a commercial service.
- IndicConformer is gated and loads its own repository code using `trust_remote_code=True`. Its model metadata lists MIT, but the remote loader code and training-data provenance have not been independently audited. It is not eligible as a default model.

## TTS round trip: ZONOS3-Mini (first measurement, not a recommendation)

The same intelligibility proxy as the section above, on a smaller set: 5 sentences per language (the first five of the 20 used above; the two scripts apply the same filter in the same order, which was read in both and not compared line by line), synthesized by ZONOS3-Mini with its two stock voices (Ananya, Hindi, female; Sravya, Telugu, female), read back by IndicConformer-600m and compared with the text. Tamil, Malayalam and Kannada have no stock voice, so those sentences were spoken by the Hindi or the Telugu voice.

| Language | Voice | Round-trip WER | CER |
|---|---|---|---|
| Hindi | Ananya | 13.0% | 2.4% |
| Hindi | Sravya | 10.2% | 2.4% |
| Tamil | Ananya | 15.6% | 11.4% |
| Tamil | Sravya | 9.4% | 1.4% |
| Telugu | Ananya | 10.1% | 0.8% |
| Telugu | Sravya | 10.1% | 4.3% |
| Malayalam | Ananya | 10.4% | 1.2% |
| Malayalam | Sravya | 32.5% | 19.7% |
| Kannada | Ananya | 20.6% | 7.6% |
| Kannada | Sravya | 38.2% | 32.7% |

Method:

- Date 2026-11-17, Tesla T4 (15 GB), Google Colab, seed 1. Code revision 96d9e0ec1e (MIT) built as a CUDA server, weights revision d2d142a86b (Apache-2.0 per the model card). The first build took 3635 s; generation ran at a real-time factor of 0.13 to 0.23. Scripts: `colab_zonos3_smoke.py` (generation) and `colab_zonos3_judge.py` (read-back). Raw per-clip files are not committed.

What it shows:

- All 50 clips came out and none was silent. 40 of the 50 read back at under 5% character error.
- 8 clips were clearly wrong (over 15% character error): ml_Sravya_00 (1.3 s of audio for a long sentence; the judge read back about 2% of it), kn_Sravya_00, kn_Sravya_03, kn_Sravya_04, ta_Ananya_01, kn_Ananya_04, ml_Sravya_04 and te_Sravya_00. Seven of the eight are in the three languages without a stock voice. In most of those pairs the other voice reads the same sentence back at under 5%, which suggests the fault is in the audio and not in the judge. That is a hint and not proof; for kn_Sravya_04 and kn_Ananya_04 both voices failed on the same long sentence.
- A characters-per-second check on the audio length found only 2 of the 8; the judge's output length against the reference length finds cut or dropped speech better.

Limits specific to this measurement:

- 5 sentences per language, one run, one seed, two voices: no confidence interval, and differences between languages and voices are partly noise.
- The Parler table above covers 20 sentences with one voice description; the two tables are not like for like, and the first five sentences of the Parler run are not shown separately. On word error, Zonos was in the same range as Parler on Hindi, Telugu and Tamil, similar on Malayalam, and clearly worse on Kannada; read that as a hint only.
- The recogniser and Indic Parler-TTS come from the same organisation and may share training data (see the section above), which could favour Parler in any comparison; the recogniser is itself a model with errors on these languages and was not calibrated on this audio.
- Naturalness, accent, emotion and voice similarity were not measured. Human listeners are needed, in particular for the 8 clips above. The WAV files are not committed.
- Speeds are not like for like: a ggml CUDA server against a library run without optimisation.
- ZONOS3-Mini can take a speaker recording or embedding as input; any use of that needs the speaker's consent, and none was made here. The model is not in the default path and is not verified.

## ZONOS3-Mini on a laptop CPU (one run, no GPU)

The same model files (the SHA-256 of the three files matched the GPU run) and the same code revision (96d9e0ec1e) as the section above, with the server built for the CPU (the standard cmake build, no CUDA) and started with `--cpu` on 127.0.0.1. Machine: a laptop with an AMD Ryzen 5 7520U (4 cores, 8 threads), run inside WSL2 with 6.8 GB of memory visible to Linux; no GPU. Dates 2026-11-19 and 2026-11-20. Seed 1, the same stock voices, and the first 5 Hindi and the first 5 Telugu sentences of the GPU run (the same filter).

What was measured (generation seconds per second of audio, so below 1.0 is faster than real time):

- Over the 10 clips after the first request the pooled factor was 3.35 (Hindi 3.70, Telugu 2.97; single clips from 2.75 to 4.31). On the T4 the factor for these sentences was 0.13 to 0.16, so the pooled CPU figure is about 23 times higher.
- The first request after a start is slower: 47.0 s for 10.3 s of audio (about 4.6), and on a later fresh start 39.2 s for 5.0 s of audio (about 7.8, one short sentence). Those two figures are dominated by fixed costs and are not comparable with the pooled one.
- Start-up took 36 s on the first start, 62 s on a start with `--zac-threads 1`, and the start with the default settings did not answer within 120 s on a later try; the cause of the differences was not established.
- During generation the server used about 570 to 800 percent of one core out of a possible 800 (all eight threads busy), so a thread setting is unlikely to change the result much. Peak memory was 2.25 GB.

What it shows: on this CPU the model is slower than real time by about three times or more, so it cannot speak live on this machine. A GPU was about 23 times faster in these runs.

Limits specific to this measurement:

- One low-power machine, one run per setting, ten clips in two languages; the start-up times varied between runs, and a Windows power mode or heat limit could not be checked from inside WSL2. A bigger CPU was not tested.
- WSL2 adds an unknown overhead, and the thread settings of the backbone were not tuned.
- The audio length differed from the GPU run for the same sentence and seed: nine of the ten clips were longer (by 0.1 to 1.0 s) and one was shorter (by 0.4 s). The CPU audio was not listened to and was not read back by a recogniser, so nothing here says it is as good as the GPU audio.
- Nothing was measured for Tamil, Malayalam or Kannada on the CPU.

## Whisper large-v3 on 12 languages from several regions (pilot)

First non-Indian measurement for the language coverage matrix. Scripts: `colab_pilot12.py` (measurement) and `colab_pilot12_analysis.py` (intervals and diagnostics, same Colab session).

| Language (FLEURS config) | WER (95% interval) | CER (95% interval) |
|---|---|---|
| Spanish (es_419) | 3.0% (1.8 to 4.5) | 1.1% (0.5 to 1.9) |
| Portuguese (pt_br) | 4.2% (2.9 to 5.7) | 1.4% (0.9 to 2.1) |
| Russian (ru_ru) | 4.9% (3.5 to 6.8) | 1.2% (0.7 to 1.7) |
| Turkish (tr_tr) | 5.1% (3.5 to 6.9) | 1.3% (0.8 to 2.0) |
| Indonesian (id_id) | 5.6% (3.8 to 7.5) | 1.8% (1.1 to 2.5) |
| French (fr_fr) | 6.1% (4.4 to 8.1) | 2.1% (1.4 to 3.0) |
| Vietnamese (vi_vn) | 8.8% (6.8 to 10.7) | 3.9% (2.9 to 4.9) |
| Arabic (ar_eg) | 14.0% (10.6 to 17.6) | 3.5% (2.6 to 4.6) |
| Swahili (sw_ke) | 33.5% (29.7 to 37.2) | 7.7% (6.5 to 9.1) |
| Japanese (ja_jp) | 70.6% (61.5 to 79.0): not meaningful, no word spaces | 6.5% (4.9 to 8.3) |
| Yoruba (yo_ng) | 103.8% (99.4 to 108.9) | 48.0% (45.3 to 50.6) |
| Amharic (am_et) | 162.1% (147.0 to 178.7) | 110.1% (103.8 to 117.4) |

Setup: 60 clips per language (first 60 of the FLEURS `test` split, CC-BY-4.0), run on 2026-10-18 on a Tesla T4. Model: `Systran/faster-whisper-large-v3` at revision `edaa852ec7e145841d8ffdb056a99866b5f0a478` (MIT), pulled with `ragleap-voice models pull` (hash-checked, CTranslate2-tagged lock) and loaded from that folder; faster-whisper 1.1.1, fp16, beam 5, temperature 0, no conditioning on previous text, language given. Harness on main at `d441b746c8`; normalizer version `1` (no number step). Intervals: 2000 bootstrap resamples of clips, seed 1234.

Findings:
- Spanish, Portuguese, Russian, Turkish, Indonesian and French are between 3% and 6% WER. Their intervals overlap, so their order is not reliable.
- Swahili (33.5%) is a real recognition problem.
- Japanese: use CER. WER is not meaningful without word spaces.
- Yoruba: scoring again with diacritics removed from both sides gives WER 87.2% and CER 26.7%. A large part of the character error is missing tone marks and dot-below letters, but the output is still not usable text. The stripped figures still include Whisper's own romanisation (for example "ishe" for "ise"), so they do not separate spelling convention from mishearing.
- Amharic: with our settings 36 of 60 outputs collapsed into a repeated syllable or word. Library defaults gave WER 114.1% and CER 104.7%, and a repetition guard gave WER 102.5% and CER 101.5%. In none of the three settings did the outputs resemble the reference. These variants were diagnostics run on the test set, not tuning, and the pilot numbers above stay the reported result. We did not find a usable Whisper large-v3 setting for Amharic; this is not a statement about every possible setting.

Limits (read before quoting any number):
- Read speech only. No telephone or noisy audio, no accents or code-switching.
- Consecutive clips: speakers and sentences repeat, so the intervals are probably too narrow.
- Arabic uses the Egyptian dialect configuration, while Whisper's `ar` is standard Arabic, so part of that error may be dialect mismatch. Spanish is the Latin American configuration.
- One system. This shows where Whisper large-v3 is weak, not which open model is best for those languages.
- Numbers and digits are not unified (normalizer version 1), which slightly inflates WER where references contain digits.
- The per-clip raw CSV is not committed yet; the tables come from the printed run output.

## Fine-tuned candidates for Swahili, Yoruba and Amharic (first look, possibly contaminated)

Whisper large-v3 was weak or failed in these three languages (pilot above). Two open fine-tunes of Whisper large-v3 were measured on the same 60 FLEURS `test` clips per language. Scripts: `colab_african_candidates_download.py`, `colab_african_candidates_measure.py`, `colab_african_candidates_unicode_check.py`.

| Language | Whisper large-v3 (pilot) | NaijaVox-2.0 | SunflowerASR |
|---|---|---|---|
| Swahili (sw_ke), WER (95% interval) | 33.5% (29.7 to 37.2) | not a candidate | 8.9% (7.0 to 11.0) |
| Swahili, CER | 7.7% | | 2.4% (1.8 to 3.0) |
| Yoruba (yo_ng), WER | 103.8% (99.4 to 108.9) | 46.5% (40.5 to 53.1) | 41.8% (35.6 to 48.6) |
| Yoruba, CER | 48.0% | 16.6% (13.9 to 19.5) | 15.1% (12.5 to 17.9) |
| Yoruba, diacritics removed from both sides, WER / CER | 87.2% / 26.7% | 24.1% / 7.2% | 20.7% / 5.8% |
| Amharic (am_et), WER | 162.1% (147.0 to 178.7) | not a candidate | 28.8% (24.6 to 33.2) |
| Amharic, CER | 110.1% | | 14.0% (10.1 to 18.5) |

Models (downloaded with `huggingface_hub` at these revisions; **not** hash-checked by ragleap-voice, no lock exists yet):
- `Axiveri/NaijaVox-2.0` at `22b94de94e59419cc9d6e25e6eaeceb1f1c42d00`: Apache-2.0 per its card, Yoruba, Hausa, Igbo, Pidgin and Nigerian English, single safetensors file, no code files.
- `Sunbird/asr-whisper-51-african-languages` (the Hub now reports `Sunbird/SunflowerASR-51-african-languages`) at `4583c9dd251c422a4325fb0a0a509a3828097be2`: Apache-2.0 per its card, 51 African languages, gated (access mode auto), single safetensors file, no code files. Language tokens come from its card: `swa` 50318, `yor` 50325, `amh` 50334.

Read these first:
- **Possibly contaminated.** Both cards list google/fleurs among their training data (NaijaVox: the yo_ng, ha_ng and ig_ng configurations; SunflowerASR: FLEURS among its sources). Which splits they used is not stated. We scored on FLEURS test clips, so these numbers show that a large gap exists, not how well the models do on unseen audio. A clean test set is still needed (issue #758).
- **Licences are not cleared.** Apache-2.0 is the licence of the weights as stated on the card. Both cards say the training datasets keep their own licences, and we have not reviewed them. Neither model is in `models.toml`, and neither belongs in the default path until a person has reviewed the training-data licences.
- **Not like-for-like with the Whisper pilot.** Different engine (`transformers` instead of faster-whisper), greedy decoding instead of beam 5, fp16, batch of 8, `max_new_tokens` 220. Decoding settings were fixed before scoring. One difference from the run: the committed measure script calls `model.train(False)` where the run used the equivalent evaluation-mode call, because the CI scanner flags that call name as dynamic code; nothing else was changed. The `transformers` version was not recorded in this run.
- **Unexplained gap to a model card.** The NaijaVox card reports 22.3% WER on 50 FLEURS Yoruba test clips ("strict WER, no normalization"). We measure 46.5% with diacritics counted and 24.1% without them. We checked Unicode composition (references 0/60 and outputs 3/60 not in NFC; NFC on both sides changed WER by under 0.1 points), so that is not the cause. We do not know which clips, scorer or decoding the card used.
- **Yoruba.** About half of the word error comes from tone marks and dot-below letters. Both models produce real Yoruba text, which Whisper large-v3 did not.
- **Amharic.** SunflowerASR output resembles the reference where Whisper large-v3 produced repeated syllables.
- Same limits as the other sections: read speech only, consecutive clips (speakers and sentences repeat, so the intervals are probably too narrow), 60 clips, one GPU (Tesla T4), normalizer version 1 (no number step), per-clip raw results not committed.

## Noise, telephone audio and two denoisers in front of Whisper large-v3 (pilot)

Question: does an open denoiser in front of Whisper large-v3 lower the word error rate under noise and over a telephone-style channel? Scripts, to be run in this order in one Colab session: `colab_noise_pilot.py` (first run), `colab_noise_pilot_diagnostics.py`, `colab_noise_pilot_levelfixed.py` (the run reported below). The scripts are the cells as they ran; the diagnostics file joins two cells and has not been run as one piece.

Setup: FLEURS `test` clips (CC-BY-4.0) for English (en_us), Spanish (es_419) and Russian (ru_ru), the first 30 clips per language (a subset of the 12-language pilot clips), Whisper large-v3 as in the pilot above (pulled with `ragleap-voice models pull`, beam 5, language given), run on 2026-10-19 on a Tesla T4. Five conditions: clean; white noise at 10 dB SNR; babble at 10 dB (four other FLEURS speakers of the same language, clips 30 to 59, mixed at equal level); babble at 5 dB; telephone (babble at 10 dB, then 8 kHz mu-law, then back to 16 kHz). Every clip is scaled to -23 dBFS RMS (peak limit 0.95) before the denoisers, so all three variants see identical levels. Denoisers, default settings, no tuning: RNNoise v0.2 (commit `904a876dce1f9ab8860c0a5000ed151f9f6eef58`, model version `0b50c45`, built from source) and DeepFilterNet 0.5.6 (torch 2.0.1 on CPU, model DeepFilterNet3). Word error rate with a 95% bootstrap interval for no denoiser; for each denoiser the paired difference to no denoiser on the same clips (denoiser minus none, percentage points, 2000 resamples of clips, seed 1234). Harness on main at `ef018740b1`, normalizer version `1`.

| Language | Condition | No denoiser WER (interval) | RNNoise WER, difference | DeepFilterNet3 WER, difference |
|---|---|---|---|---|
| English | clean | 5.5% (4.0 to 7.4) | 6.7%, +1.2 [-0.8, +3.8] | 6.3%, +0.7 [-0.5, +2.2] |
| English | white noise 10 dB | 7.5% (5.2 to 10.3) | 13.0%, +5.5 [+2.6, +9.4] | 9.3%, +1.8 [-0.9, +4.4] |
| English | babble 10 dB | 7.5% (5.3 to 10.1) | 12.9%, +5.4 [+1.6, +10.5] | 11.7%, +4.2 [+1.1, +7.8] |
| English | babble 5 dB | 14.1% (8.2 to 22.3) | 23.7%, +9.6 [-1.0, +21.8] | 34.5%, +20.4 [+1.6, +45.0] |
| English | telephone | 9.7% (7.2 to 12.4) | 16.3%, +6.6 [+3.2, +10.7] | 18.6%, +8.8 [+4.3, +14.6] |
| Spanish | clean | 2.8% (0.9 to 5.3) | 2.5%, -0.3 [-1.2, +0.4] | 2.5%, -0.3 [-1.2, +0.4] |
| Spanish | white noise 10 dB | 5.2% (2.9 to 8.5) | 6.0%, +0.8 [-0.3, +1.8] | 7.7%, +2.5 [+0.9, +4.5] |
| Spanish | babble 10 dB | 3.9% (1.3 to 7.9) | 6.5%, +2.7 [+1.0, +4.8] | 5.7%, +1.9 [+0.5, +3.4] |
| Spanish | babble 5 dB | 9.5% (4.7 to 16.9) | 21.8%, +12.3 [+7.0, +18.3] | 19.6%, +10.1 [+6.2, +15.4] |
| Spanish | telephone | 4.9% (2.1 to 9.1) | 8.3%, +3.3 [+1.1, +6.1] | 9.3%, +4.4 [+2.2, +7.0] |
| Russian | clean | 5.2% (2.9 to 8.1) | 13.5%, +8.3 [+0.3, +22.3] | 5.5%, +0.3 [+0.0, +0.8] |
| Russian | white noise 10 dB | 10.4% (6.7 to 14.9) | 17.4%, +7.0 [+3.8, +11.0] | 15.6%, +5.2 [+2.6, +8.6] |
| Russian | babble 10 dB | 9.3% (5.8 to 13.2) | 12.3%, +3.1 [+0.7, +5.5] | 15.1%, +5.8 [+1.8, +11.1] |
| Russian | babble 5 dB | 18.2% (11.9 to 26.2) | 26.1%, +8.0 [+2.5, +13.7] | 46.6%, +28.4 [+11.4, +55.3] |
| Russian | telephone | 12.0% (8.1 to 16.4) | 17.9%, +5.8 [+3.0, +8.8] | 35.9%, +23.9 [+16.4, +32.5] |

What it shows:

- In none of the 30 comparisons (2 denoisers, 3 languages, 5 conditions) did a denoiser lower the word error rate: no interval lies below zero. In 22 of 30 the denoiser made it worse, with the interval entirely above zero; the other 8 show no clear difference. The telephone condition was worse with both denoisers in all three languages.
- This is a result for these conditions only: synthetic white noise and babble at 10 and 5 dB, default denoiser settings, one recogniser. It does not show that denoisers never help. Lower SNRs and real-world stationary noise were not tested. Babble is speech, which these denoisers are not built to separate.
- Level matters for denoisers. More than half of the English clips in this subset are recorded very quietly (17 of 30 at or below -55.9 dBFS RMS; one more, at -50.7 dBFS, came out at 0.11 of its input level). In the first run, DeepFilterNet3 returned silence for those clips and English clean WER rose to 65.2% (RNNoise did not). That first-run DeepFilterNet figure is an artefact and is not reported above. After scaling every clip to -23 dBFS, no output was silent (0 of 900) and English clean WER was 6.3%. Batch versus single-file calls made no difference.
- Whisper large-v3 wrote "Thank you." for silent audio. A telephone pipeline needs a voice-activity or silence gate in front of the recogniser.
- The level fix also moved some no-denoiser baselines (Russian white noise 17.5% to 10.4%, Russian babble 5 dB 24.5% to 18.2%, English babble 5 dB 12.0% to 14.1%). The intervals overlap, so with 30 clips the absolute numbers are loose; read the comparisons within one table.

Denoiser provenance and licences (both are candidates only, neither is in `models.toml`): RNNoise code is BSD-3-Clause according to GitHub and its licence file; its model data is fetched by a script that checks a SHA-256, and the licence of that data was not checked. DeepFilterNet code is MIT or Apache-2.0 according to its README; the pretrained model was fetched to the local cache at first use (DeepFilterNet3 checkpoint SHA-256 `23b92884f63ccf54bb026014604625ab231657b6480df65db4095c4c171e6003`) and no separate weights licence is stated. Neither was hash-checked by ragleap-voice.

Limits (read before quoting any number):

- One recogniser (Whisper large-v3), three languages, 30 clips per language: intervals are wide, and the Russian clean RNNoise cell shows how a few clips move a result.
- Read speech with synthetic noise. Babble speakers come from the same corpus and may repeat the test speakers. The telephone path is a simulation (8 kHz mu-law), not a real call.
- Default denoiser settings, no tuning. DeepFilterNet is designed for 48 kHz audio and received 16 kHz speech upsampled to 48 kHz.
- Not measured in this section: other engines under noise (two are measured without a denoiser in the next section), spontaneous speech, real recordings, latency of the denoisers inside a call.
- The per-clip results are in the Colab session only (`noise_pilot_levelfixed_clips.csv`) and are not committed.

## Two engines under noise without a denoiser: SunflowerASR and IndicConformer (first run)

Question: how much does each engine lose under noise and over a simulated telephone channel, with no denoiser in front? Scripts: `colab_noise_engines_download.py` and `colab_noise_engines_measure.py`, run in that order on 2026-10-21 on a Tesla T4. Each file has a header docstring that was added after the run; the code is otherwise as run.

Setup: the same clips, five conditions, level fix and scoring as the noise pilot above: FLEURS `test` (CC-BY-4.0), the first 30 clips per language (Swahili sw_ke, Amharic am_et, Hindi hi_in, Tamil ta_in), babble from clips 30 to 59 of the same language, every clip scaled to -23 dBFS RMS, normalizer version `1`, 95% bootstrap intervals (2000 resamples of clips, seed 1234). Differences are condition minus clean on the same clips. SunflowerASR (revision `4583c9dd251c422a4325fb0a0a509a3828097be2`, Apache-2.0 per its card) was pulled with `ragleap-voice models pull` and verified before use, and loaded from that folder with `local_files_only=True` and no token in the environment; `HF_HUB_OFFLINE` was not set. Greedy decoding with the language token forced from the card (`swa` 50318, `amh` 50334), fp16, batch of 8, `max_new_tokens` 220. IndicConformer-600M (revision `2a77d305038dfc502fd9464e7d028b90381976cb`, MIT per its card) was downloaded at the pinned revision (not locked), RNNT decoding, 25 s chunks; it runs its own repository code, which ran in a session with no token. `transformers` 5.18.0, `torch` 2.11.0+cu130, harness on main at `dd1849d97f`.

| Engine, language | Clean WER (interval) | White noise 10 dB | Babble 10 dB | Babble 5 dB | Telephone |
|---|---|---|---|---|---|
| SunflowerASR, Swahili | 8.9% (6.9 to 11.2) | 20.7%, +11.8 [+6.6, +18.2] | 21.6%, +12.6 [+5.6, +21.6] | 49.3%, +40.4 [+24.9, +57.9] | 28.5%, +19.6 [+9.4, +31.5] |
| SunflowerASR, Amharic | 32.9% (25.9 to 39.8) | 39.0%, +6.1 [+3.9, +8.3] | 42.5%, +9.6 [+3.9, +16.5] | 48.9%, +16.0 [+9.8, +23.6] | 47.8%, +14.9 [+8.5, +22.4] |
| IndicConformer, Hindi | 10.0% (6.9 to 13.8) | 13.3%, +3.3 [+1.4, +5.4] | 15.8%, +5.8 [+1.3, +13.6] | 33.3%, +23.3 [+12.9, +36.8] | 16.3%, +6.3 [+3.1, +10.1] |
| IndicConformer, Tamil | 25.6% (19.4 to 33.2) | 28.1%, +2.5 [-3.3, +7.1] | 29.6%, +4.0 [-4.3, +10.9] | 46.9%, +21.4 [+11.2, +33.6] | 35.1%, +9.5 [+2.9, +17.1] |

What it shows:

- No engine was immune. In all four engine and language pairs, babble at 5 dB and the telephone path raised the word error rate with the interval entirely above zero (+16 to +40 points at 5 dB, +6 to +20 points over the telephone path). Two Tamil cells (white noise and babble at 10 dB) are inconclusive: their intervals include zero.
- The engines fail differently. IndicConformer returned an empty output for 7 of its 300 decodes (4 in Hindi and 3 in Tamil, all under noise). SunflowerASR returned no empty output in 300. Neither produced any of the filler phrases the script looks for ("thank you", "thanks for watching", "you", "."), a short list that does not detect other kinds of invented text.
- The engines ran on different languages, so these numbers do not rank them. Each engine is compared with its own clean baseline only. The Whisper results above are not comparable: different languages, a different library and different decoding.
- The SunflowerASR model card says it was trained with added noise and 8 kHz augmentation. These results neither confirm nor refute that: Swahili still lost 40 points at 5 dB, from the lowest clean baseline in the table.

Limits (read before quoting any number):

- 30 clips per language: wide intervals. FLEURS is read speech with synthetic noise; babble speakers come from the same corpus and may repeat the test speakers; the telephone path is a simulation (8 kHz mu-law), not a call. Consecutive clips repeat speakers and sentences, so the intervals are probably too narrow.
- SunflowerASR's card lists FLEURS among its training data (see the section on fine-tuned candidates): possibly contaminated, especially the clean baseline. Whether IndicConformer saw FLEURS-like data has not been checked.
- No denoiser was tested with these engines. The finding that two denoisers did not help Whisper large-v3 says nothing about them.
- Default clean figures here (30 clips, level-fixed) differ slightly from the earlier 60-clip tables (for example SunflowerASR Amharic 32.9% here against 28.8% there): different clip counts and a level fix.
- The per-clip results are in the Colab session only (`noise_engines_clips.csv`) and are not committed.

## Energy gate: false drops and invented text (first measurement)

Script: `colab_gate_benchmark.py` (Colab T4, no token; ragleap-voice installed from main, faster-whisper 1.2.1, Whisper large-v3 revision `edaa852ec7e1`). Run on 2026-10-27, one run, one seed. The file was assembled from the notebook cell afterwards, so it may differ from it in whitespace or comments.

**A. Real speech, as recorded (no level fix), 30 FLEURS test clips per language: how many pass the gate** (Wilson 95% interval).

| Rule (floor, 30 dB relative) | en | es | ru |
|---|---|---|---|
| default, -46.8 dBFS | 14/30 (30.2-63.9%) | 30/30 | 29/30 |
| -60 dBFS | 30/30 | 30/30 | 30/30 |
| -70 dBFS | 30/30 | 30/30 | 30/30 |
| -80 dBFS | 30/30 | 30/30 | 30/30 |

English clip RMS: min -66.6, median -57.4, max -19.7 dBFS; 16 of 30 at or below -55.9. Spanish median -25.5, Russian median -39.2.

**B. Whisper large-v3 (language en, CUDA) on synthetic non-speech, 10 s clips.** Digital silence: 5 clips. White noise: 30 clips per level.

| Input | Clips with text | Text | Stopped by default / -60 / -70 / -80 |
|---|---|---|---|
| silence | 5/5 | "Thank you." | 5 / 5 / 5 / 5 |
| white -70 dBFS | 30/30 | "Thank you." | 30 / 30 / 0 / 0 |
| white -60 dBFS | 30/30 | "Thank you." | 30 / 0 / 0 / 0 |
| white -50 dBFS | 30/30 | "Thank you." | 30 / 0 / 0 / 0 |
| white -40 dBFS | 30/30 | "Thank you." | 0 / 0 / 0 / 0 |
| white -20 dBFS | 30/30 | "Thank you." (28), "Thanks for watching!" (2) | 0 / 0 / 0 / 0 |

- Whisper wrote a filler phrase for every silent or noisy clip, with the engine's own decoding settings (not the pilot's).
- Levels of quiet real speech and of noise overlap. The default floor drops 16 of 30 English clips; a floor low enough to keep them (-60) lets noise at -60 dBFS and above through to the recogniser. A level gate cannot separate them, so the gate stays off by default and no protection is claimed beyond digital silence and very quiet noise.
- Limits: synthetic white noise only; part B in English only; small samples; one seed; no real room or telephone noise; three languages in part A.

## StreamGate on noise (first measurement, gate only)

Script: `colab_gate_noise_benchmark.py` (Colab, CPU is enough, no token; ragleap-voice 0.3.2). Run on 2026-11-02, one run, seed 1. 30 public FLEURS English test clips for speech; white noise, 50 Hz hum and digital silence are generated in the script. No speech model was run: this measures the gate only. A trigger is a `speech_start` event; intervals are Wilson 95%.

**Noise only (a trigger is a false accept; lower is better):**

| input | default floor -46.8 | floor -60 |
|---|---|---|
| digital silence | 0/30 [0.00-0.11] | 0/30 [0.00-0.11] |
| white noise -60 dBFS | 0/30 [0.00-0.11] | 29/30 [0.83-0.99] |
| white noise -50 dBFS | 0/30 [0.00-0.11] | 30/30 [0.89-1.00] |
| white noise -40, -30, -20 dBFS | 30/30 [0.89-1.00] | 30/30 [0.89-1.00] |
| 50 Hz hum -40, -30 dBFS | 30/30 [0.89-1.00] | 30/30 [0.89-1.00] |

**Speech plus white noise (a trigger is a detection):** clean speech and SNR 20, 10 and 0 dB gave the same result, 13/30 [0.27-0.61] at the default floor and 29/30 [0.83-0.99] at floor -60. Noise alone also triggers, so this does not show that speech is separated from noise: the outcome follows the level of the speech clip itself.

- The default floor drops 17 of 30 quiet FLEURS English clips; floor -60 keeps 29 of 30 but passes noise at -60 dBFS and louder.
- Steady noise at -40 dBFS and louder passes with either floor. A level gate cannot separate it from speech, so `gate` stays off by default and no protection is claimed beyond digital silence and very quiet noise.
- `StreamGate` needs 5 consecutive speech-like frames to start; the batch gate measured above counts speech-like frames in total. The 13/30 and 14/30 pass counts are close but are not the same test.
- Not measured: real room or phone noise, music, babble, other languages, 8 kHz telephone audio, a model-based detector (its licence is unverified).

## Silero VAD (ONNX) on the same noise inputs (first measurement)

Script: `colab_silero_vad_benchmark.py` (Colab, CPU, no token). Run on 2026-11-03, one run, seed 1, same 30 FLEURS English clips, noise generator and seed as the StreamGate benchmark above. Model file: `silero_vad_16k_op15.onnx` from `snakers4/silero-vad` at commit `066409f3d9db45a30d21dfcbf9147826ffdd7052`, 1,289,603 bytes, SHA-256 `7ed98ddbad84ccac4cd0aeb3099049280713df825c610a8ed34543318f1b2c49`. Read with the `onnx` package: opset 15, standard `ai.onnx` operators only, no custom domains, no external data. A trigger is 3 consecutive 32 ms frames with probability at least 0.5; both numbers are unmeasured starting points. Intervals are Wilson 95%.

| input | StreamGate default floor / floor -60 | Silero ONNX |
|---|---|---|
| digital silence | 0/30 / 0/30 | 0/30 [0.00-0.11] |
| white noise -60 to -20 dBFS | 0/30 up to 30/30 (see above) | 0/30 at every level |
| 50 Hz hum -40, -30 dBFS | 30/30 | 0/30 |
| clean speech (detected) | 13/30 / 29/30 | 30/30 [0.89-1.00] |
| speech + noise, SNR 20, 10, 0 dB (detected) | 13/30 / 29/30 | 30/30 |

The sanity check passed first (maximum probability 1.00 on speech, 0.01 on silence).

- On these inputs Silero separates speech from steady synthetic noise, which a level gate cannot do.
- Limits: the noise is synthetic (white noise and a 50 Hz hum), which is the easy case; the speech is clean read English; 16 kHz only, 8 kHz telephone audio is not tested; one run. Speech plus noise at 30/30 shows speech is still detected, not that it is separated at every SNR.
- Not established: training-data provenance; the weights' licence beyond the repository's MIT licence and a README statement that it is published under a permissive licence (MIT); behaviour on real room noise, music, babble or phone-line artefacts.
- Silero is not in `models.toml`, not an extra and not a default. Adding it would need a manifest entry and lock file, which need the maintainer's review.

## Silero VAD (ONNX) vs StreamGate: more synthetic noise and a 16k to 8k to 16k path (second measurement)

Script: `colab_silero_vad_benchmark2.py` (Colab, CPU, no token). Run on 2026-11-03, one run, seed 1, same pinned Silero file as above, 30 trials per row, Wilson 95% intervals.

| input (5 s, trigger = false accept) | gate default | gate floor -60 | Silero |
|---|---|---|---|
| pink -50 dBFS | 10/30 | 30/30 | 0/30 |
| band-limited 300-3400 Hz, clipped white -50 dBFS | 0/30 | 30/30 | 0/30 |
| pink, band-limited, clipped white at -35 and -20 dBFS | 30/30 | 30/30 | 0/30 |
| same inputs after 16k to 8k to 16k (pink, band-limited at -35, -20) | 30/30 | 30/30 | 0/30 |
| clean speech, detected: 16 kHz and after the 8 kHz path | 13/30 | 29/30 | 30/30 |
| babble of 3 speakers at -30 dBFS (speech, so a trigger is correct) | 30/30 | 30/30 | 30/30 |

- Silero stayed at 0/30 on every non-speech noise and kept all clean speech after the resample path; the level gate did not.
- The babble row is one fixed input repeated 30 times, not 30 independent inputs. It also shows Silero cannot tell the target speaker from background talkers.
- Limits: all noise is synthetic; the 8 kHz path is a resample with `Down2Stream` and `Up2Stream`, not a G.711 codec or a real phone line; thresholds (probability 0.5, 3 frames) are unmeasured; one run.
- Still not established: training-data provenance, the weights' licence beyond the repository's MIT licence and a README statement, behaviour on real recorded noise, and onnxruntime behaviour on a malformed file.
- Silero is still not in `models.toml`, not an extra and not a default.

## Audio helpers in pure Python: speed on 20 ms frames (prototype)

Question: can the standard-library-only core do the audio conversions the phone contract needs (mu-law, level, gain, 8 to 16 kHz and back) in real time, now that `audioop` is gone from Python 3.13? Script: `audio_helpers_speed.py` (a prototype for `docs/design/audio-helpers.md`, not package code). Run on 2026-10-22 on the project VPS: Python 3.10.12, x86_64, 1 CPU, load average 0.14, `nice -n 19`, best of 3 rounds of 150 repetitions per helper. `audioop` (present on 3.10) is timed alongside for reference.

| One 20 ms frame | Pure Python | audioop |
|---|---|---|
| mu-law decode, 160 samples | 16.0 us | 0.2 us |
| mu-law encode, 160 samples | 11.9 us | 1.3 us |
| RMS, 160 samples | 8.1 us | 0.6 us |
| gain, 160 samples | 67.5 us | 1.1 us |
| resample 16 to 8 kHz, 320 samples in | 325.1 us | 4.9 us |
| resample 8 to 16 kHz, 160 samples in | 860.8 us | 4.0 us |

Chains: inbound (decode, resample up, RMS, gain) 952 us per frame; outbound (resample down, encode) 337 us per frame. One call in both directions: 1289 us of CPU per 20000 us of audio, 6.4% of one core, so at most about 15 simultaneous calls on one core if nothing else ran.

What it shows:

- A pure-Python default is workable for a few simultaneous calls and not for many. The figure of about 15 is an upper bound for these helpers alone: it leaves out the network handling, speech recognition, speech synthesis and the rest of the application on the same core.
- The 8 to 16 kHz resampler is about two thirds of the per-call cost: it filters a zero-stuffed signal, so half its multiplications are by zero. A polyphase version should be cheaper; this was not measured.
- Mu-law decoding is identical to `audioop` for all 256 codes. The mu-law encoder differs from `audioop` on 381 of 65536 input samples (0.6%). All 381 are negative inputs; in the ten cases printed, `audioop` returns the code of the next larger magnitude, and in every one of the 381 cases the prototype's code decodes closer to the original sample. Which of the two matches a reference G.711 encoder was not checked, and `audioop`'s source was not read.

Limits (read before quoting any number):

- One machine, one Python version (3.10). Not run on 3.12 or 3.13, nor on other CPUs.
- The resampler is a naive 31-tap windowed-sinc filter with zero history at frame edges. This script does not test its audio quality or its effect on recognition accuracy, and `audioop`'s sample-rate conversion is a different filter, so only the speed column is comparable.
- Timings of sub-microsecond calls are near the timer's resolution.
- Single-threaded; a multi-call server would share one core and the interpreter lock.

## Reproduce

Open Google Colab, choose a T4 GPU runtime, paste `colab_whisper_baseline.py` into one cell and run it. It stops if the dataset or model licence differs from the expected one.

For the IndicConformer comparison, first accept the model conditions on Hugging Face and store a read token in Colab Secrets as `HF_TOKEN`, then paste `colab_indic_conformer.py` into one cell. It rebuilds the test set and Whisper results itself if the runtime has none. Delete the token afterwards.

For the five-language comparison, use the same Hugging Face token setup and paste `colab_multilang_comparison.py` into one cell (about 25 minutes). It is self-contained and also runs the device check and the default-decoding Whisper check.

For the TTS round trip, accept the conditions on `ai4bharat/indic-parler-tts` and `ai4bharat/indic-conformer-600m-multilingual` with the same Hugging Face account, store the token as `HF_TOKEN`, keep the Colab tab in the foreground at the start, and paste `colab_tts_roundtrip.py` into one cell (about 60 minutes; not yet run as one piece).

## Attribution

FLEURS: Conneau et al., 2022 (CC-BY-4.0). See `packages/ragleap-voice/THIRD_PARTY_NOTICES.md`.

## Per-call timing of transcribe() and Transcriber (one run)

Script: `colab_transcribe_timing.py`. Setup: Tesla T4, Google Colab, 2026-11-07, Python 3.13.16, ragleap-voice 0.3.5, Whisper large-v3 (`Systran/faster-whisper-large-v3`), one clip (first `google/fleurs` en_us test clip, 10.56 s), `device="auto"`, CUDA 12 libraries preloaded with ctypes. One run, in this order.

| Mode | Call | Seconds | RTF |
|---|---|---|---|
| `transcribe()` default | 1 | 13.519 | 1.280 |
| `transcribe()` default | 2 | 3.362 | 0.318 |
| `transcribe()` default | 3 | 3.352 | 0.317 |
| `transcribe()` default | 4 | 3.851 | 0.365 |
| `transcribe()` with `RAGLEAP_VOICE_VERIFY=always` | 1 | 12.222 | 1.157 |
| `transcribe()` with `RAGLEAP_VOICE_VERIFY=always` | 2 | 12.391 | 1.173 |
| `Transcriber` | 1 | 3.623 | 0.343 |
| `Transcriber` | 2 | 0.704 | 0.067 |
| `Transcriber` | 3 | 0.700 | 0.066 |
| `Transcriber` | 4 | 0.694 | 0.066 |

What it shows: the first default call includes the one-time full hash of the model folder and the model open; later default calls skip the hash but still open the model on every call; with `RAGLEAP_VOICE_VERIFY=always` every call hashes the folder again; a `Transcriber` keeps the model open, so calls after its first took about 0.7 s here. All ten calls returned text of the same length (103 characters), which is not an accuracy check.

Limits: one clip, one run, one machine; batch decoding only, not streaming latency; the script does not confirm that the GPU was used (the device option was `auto`); call-to-call differences of a few tenths of a second (for example default call 4) are within what one run cannot separate from noise; the operating system file cache was warm for the later modes. No comparison with any other system is made.

GPU check (`colab_gpu_check.py`, same setup: Tesla T4, Google Colab, 2026-11-07, ragleap-voice 0.3.5, one clip, one run). A `Transcriber` was run with `device` set to `cpu`, `cuda` and `auto`, and `nvidia-smi` was sampled every 0.1 s during three warm calls.

| Device option | GPU memory before, after load (MiB) | Mean and max GPU utilisation | 3 warm calls |
|---|---|---|---|
| `cpu` (control) | 109, 109 | 0% and 0% | 101.83 s |
| `cuda` | 109, 3223 | 92.5% and 100% | 2.13 s |
| `auto` | 109, 3223 | 87.7% and 98% | 2.26 s |

`auto` behaved like `cuda` here (same memory growth, same peak of 3479 MiB, high utilisation), so the timing table above was measured on the GPU, and `cpu` showed no GPU use. GPU memory returned to 109 MiB after the `Transcriber` closed. Limits: one run, 17 samples for each GPU run, memory and utilisation are `nvidia-smi` samples and not a profiler, and `auto` picking the GPU is observed on this setup only.

## Phone-line codec benchmark (one run)

Question: does ragleap's own 8 kHz path (`down2`, mu-law or A-law encode and decode, `up2`) change Whisper large-v3 word error on clean speech, and does it differ from ffmpeg's mu-law? Script: `colab_phone_line_benchmark.py`. Setup: Tesla T4, Google Colab, 2026-11-07, Python 3.13.16, ragleap-voice 0.3.5, Whisper large-v3 (`Systran/faster-whisper-large-v3`), `device="auto"`. Data: the first 30 `google/fleurs` test clips (CC-BY-4.0) for English (en_us), Spanish (es_419) and Russian (ru_ru). Conditions: clean; ffmpeg 8 kHz mu-law and back (as in the noise pilot); ragleap mu-law; ragleap A-law. No added noise and no level normalisation. Intervals are 95% bootstrap intervals over clips (2000 resamples, one seed), and the changes are paired on the same clips. Before any transcription the script checked that both codecs round-trip (SNR 31.8 dB for mu-law and 28.1 dB for A-law on the 8 kHz signal).

| Language | Condition | WER % (95% interval) | Change vs clean (points) | Change vs ffmpeg mu-law (points) |
|---|---|---|---|---|
| English | clean | 5.5 (3.9 to 7.6) | | -0.9 [-2.3, +0.4] |
| English | ffmpeg mu-law | 6.4 (4.5 to 8.8) | +0.9 [-0.4, +2.3] | |
| English | ragleap mu-law | 6.3 (4.3 to 8.8) | +0.7 [-0.6, +2.4] | -0.1 [-1.0, +0.6] |
| English | ragleap A-law | 6.9 (4.9 to 9.3) | +1.3 [-0.3, +3.5] | +0.4 [-0.6, +1.5] |
| Spanish | clean | 2.5 (0.9 to 5.1) | | -0.5 [-1.3, 0.0] |
| Spanish | ffmpeg mu-law | 3.1 (1.3 to 5.7) | +0.5 [0.0, +1.3] | |
| Spanish | ragleap mu-law | 2.8 (1.1 to 5.4) | +0.3 [0.0, +0.7] | -0.3 [-0.9, 0.0] |
| Spanish | ragleap A-law | 3.1 (1.0 to 6.5) | +0.5 [0.0, +1.4] | 0.0 [-1.1, +1.1] |
| Russian | clean | 5.7 (3.5 to 8.6) | | -7.3 [-20.6, +0.4] |
| Russian | ffmpeg mu-law | 13.0 (4.4 to 25.9) | +7.3 [-0.4, +20.6] | |
| Russian | ragleap mu-law | 13.5 (4.5 to 26.5) | +7.8 [-0.2, +21.2] | +0.5 [0.0, +1.6] |
| Russian | ragleap A-law | 13.1 (4.6 to 25.9) | +7.5 [-0.5, +20.9] | +0.2 [-0.5, +1.0] |

What it shows: in all three languages the ragleap mu-law and A-law paths differ from ffmpeg mu-law by -0.3 to +0.5 points, and every interval includes zero or touches it at the edge, so no difference between the ragleap path and ffmpeg's was found at this sample size. Against clean, the telephone-style paths raised word error by 0.3 to 1.3 points in English and Spanish and by 7.3 to 7.8 points in Russian; the English and Russian intervals include zero and the Spanish ones start at zero, so no effect is established with 30 clips. The Russian intervals are very wide; per-clip errors were saved by the script and have not been analysed here.

Limits: a resample plus a codec is not a real phone network (no packet loss, jitter, carrier processing or handset noise); read speech only; 30 clips per language, one run, one seed, wide intervals; word error only; the absolute numbers are not comparable with the noise pilot above, which used a level fix; the speakers and sentences of consecutive clips may repeat. No comparison with any other system is made.

## Gate and Silero false accepts on real recorded noise (one run)

Question: how often do StreamGate and Silero VAD report speech on real recorded noise that contains no speech mixed in? Script: `colab_gate_real_noise_benchmark.py`. Setup: Google Colab (CPU), 2026-11-08, Python 3.13.16, ragleap-voice 0.3.5, Silero `silero_vad_16k_op15.onnx` at `snakers4/silero-vad` commit `066409f3d9db45a30d21dfcbf9147826ffdd7052` (SHA-256 checked by the script), StreamGate at its default floor and at -60 dBFS. Data: the `free-sound` folder of MUSAN (Snyder, Chen and Povey, 2015; listed as CC BY 4.0 on openslr.org/17; the folder's LICENSE file states that all selected recordings are marked Public Domain on Free Sound). The `sound-bible` folder (listed as Attribution 3.0) was not used. 843 files, all 16 kHz mono; 47 files shorter than 1 s were skipped, leaving 796; each file was cut to its first 10 s. A trigger is a `speech_start` event (StreamGate) or three consecutive Silero windows with probability at least 0.5, and on noise-only input a trigger is a false accept. Intervals are 95% Wilson intervals.

| Condition | Detector | Files | False accepts | Rate (95% interval) |
|---|---|---|---|---|
| as recorded | StreamGate default | 796 | 788 | 99.0% (98.0 to 99.5) |
| as recorded | StreamGate floor -60 | 796 | 792 | 99.5% (98.7 to 99.8) |
| as recorded | Silero | 796 | 43 | 5.4% (4.0 to 7.2) |
| scaled to -23 dBFS | StreamGate default | 796 | 792 | 99.5% (98.7 to 99.8) |
| scaled to -23 dBFS | StreamGate floor -60 | 796 | 793 | 99.6% (98.9 to 99.9) |
| scaled to -23 dBFS | Silero | 796 | 35 | 4.4% (3.2 to 6.1) |
| phone path, -23 dBFS | StreamGate default | 195 | 194 | 99.5% (97.2 to 99.9) |
| phone path, -23 dBFS | StreamGate floor -60 | 195 | 194 | 99.5% (97.2 to 99.9) |
| phone path, -23 dBFS | Silero | 195 | 10 | 5.1% (2.8 to 9.2) |

The phone path is ragleap's own 16 to 8 kHz resample, mu-law encode and decode, and 8 to 16 kHz resample, applied to every fourth file.

What it shows: StreamGate reported speech on almost every recording at both floors and at both levels, so on these files it does not separate noise from speech, which agrees with the synthetic-noise result above. Silero reported speech on 4.4% to 5.4% of the files, more than the 0 of 30 it gave on synthetic noise, and its rate through the phone path (5.1%) is close to its rate before it (4.4%) on a smaller subset. The 35 files Silero accepted at -23 dBFS (for example `noise-free-sound-0001`, `0026`, `0062`) have not been listened to, so it is not known whether they contain voice-like sound; the script lists all of them.

Limits: sound-library recordings, not noise recorded in a room or on a phone line; no speech mixed in, so nothing is said about detecting speech; one run, the first 10 s of each file; the thresholds (StreamGate floors, Silero 0.5 and three windows) are untuned; the accepted files were not reviewed by a person; the phone path is a resample plus a codec, not a real network. MUSAN should be acknowledged in anything that publishes these results.

## Parler description option: acoustic measurements (one run)

Question (issue 991): does the `description` option of the `parler` engine change anything beyond speaking pace, in English and Hindi? Script: `colab_parler_style_measurements.py`. This is not a listening test and says nothing about whether any clip sounds like the emotion asked for. Setup: Google Colab (T4), 2026-11-09, `ragleap-voice` 0.3.6 on a Python 3.13 host, Indic Parler-TTS in a Python 3.11 worker environment built as in issue 990 with `parler-tts` at the commit named there. In that environment the worker first failed at the tokenizer with `ImportError: cannot import name 'runtime_version' from 'google.protobuf'` (`protobuf` 4.25.9, `sentencepiece` 0.2.3, `torch` 2.15.0, `transformers` 4.46.1); installing `sentencepiece==0.2.0` into it fixed that import and `uv pip check` then reported all 117 packages compatible. That was tried once, on one install. One sentence per language (the author's own text; the Hindi one has not been reviewed by a fluent speaker), five descriptions (neutral, happy, sad, angry, calm; the author's own wording, so the lengths are not comparable with those quoted in issue 991), two takes each, no seed. Duration is from the WAV header, RMS is over the whole clip, and F0 is the median of a plain autocorrelation estimate over voiced 40 ms frames (137 to 250 voiced frames per clip), which is rough.

| Language | Style | Seconds (take 1, 2) | Median F0 in Hz (take 1, 2) | RMS in dBFS (take 1, 2) |
|---|---|---|---|---|
| en | neutral | 2.69, 2.50 | 175, 193 | -23.9, -22.3 |
| en | happy | 2.80, 2.39 | 220, 200 | -21.4, -19.6 |
| en | sad | 2.39, 2.60 | 110, 102 | -23.2, -24.3 |
| en | angry | 2.00, 1.80 | 196, 170 | -20.8, -23.0 |
| en | calm | 2.79, 2.90 | 165, 212 | -24.5, -20.0 |
| hi | neutral | 2.81, 2.81 | 207, 199 | -26.2, -22.2 |
| hi | happy | 3.09, 2.71 | 283, 272 | -20.3, -26.1 |
| hi | sad | 2.50, 2.69 | 96, 98 | -23.9, -22.2 |
| hi | angry | 1.80, 2.00 | 248, 240 | -21.6, -25.7 |
| hi | calm | 3.20, 4.60 | 217, 189 | -22.5, -26.9 |

What it shows: sad has the lowest pitch in both languages in both takes (the gap to neutral is much larger than the difference between takes); happy is higher in both, clearly in Hindi and only just clear of neutral in English; angry is the shortest in both languages and higher in pitch in Hindi but not in English; calm cannot be told from neutral in pitch (the two English takes differ by 47 Hz) and its two Hindi takes differ by 1.4 s. Sad was not slower than neutral in English although the description asked for a slow speed. RMS level shows no pattern: the two takes of one style differ by up to about 6 dB.

Limits: one run, one sentence per language, two takes, no seed, so a style effect cannot be separated from the model's sampling randomness; a rough pitch estimate; one voice description ("a female speaker"); only `en` and `hi` were run, not `ta`, `te`, `ml` or `kn`. Pitch moving in the expected direction is consistent with the label, not evidence for it: judging emotion needs listeners (issue 756).

## SileroGate hangover: utterances per clip (one run)

Question: how does the `hangover_windows` option of `SileroGate` change the number of utterances reported for one read sentence? Script: `colab_silero_hangover.py`. Setup: Google Colab (CPU), 2026-11-09, `ragleap-voice` 0.3.6 with the `vad` extra, Silero `silero_vad_16k_op15.onnx` at `snakers4/silero-vad` commit `066409f3d9db45a30d21dfcbf9147826ffdd7052` (SHA-256 checked by `SileroGate`), probability 0.5 and three windows (unchanged), one window is 32 ms. Data: the first 30 `google/fleurs` test clips (CC-BY-4.0) for English (en_us) and Hindi (hi_in), clean read speech, no noise. The default is 12 windows (about 0.38 s).

| Language | Hangover (windows) | Seconds | Mean utterances | Median | Clips with one utterance | Coverage |
|---|---|---|---|---|---|---|
| en | 6 | 0.19 | 2.07 | 1.5 | 15 of 30 | 76% |
| en | 12 | 0.38 | 1.27 | 1.0 | 24 of 30 | 79% |
| en | 25 | 0.80 | 1.07 | 1.0 | 28 of 30 | 82% |
| en | 50 | 1.60 | 1.00 | 1.0 | 30 of 30 | 87% |
| en | 100 | 3.20 | 1.00 | 1.0 | 30 of 30 | 89% |
| hi | 6 | 0.19 | 2.90 | 2.0 | 9 of 30 | 78% |
| hi | 12 | 0.38 | 2.00 | 2.0 | 13 of 30 | 80% |
| hi | 25 | 0.80 | 1.20 | 1.0 | 26 of 30 | 87% |
| hi | 50 | 1.60 | 1.00 | 1.0 | 30 of 30 | 91% |
| hi | 100 | 3.20 | 1.00 | 1.0 | 30 of 30 | 91% |

What it shows: at the default the Hindi clips were split into more utterances than the English ones (2.00 against 1.27 per clip); with a hangover of 25 windows (about 0.8 s) 28 of 30 English and 26 of 30 Hindi clips gave one utterance, and with 50 windows (about 1.6 s) all 60 did. The end of an utterance can only be reported after the hangover has passed, so a longer hangover delays that event by at least that long (this follows from the code, it was not timed).

Coverage is the share of each clip's duration between a `speech_start` and its `speech_end`. A segment ends at its last speech window, so the hangover itself is not counted, but a segment still open when the stream ends is closed at the end of the stream, so at long hangovers trailing silence is counted: coverage is not a measure of speech kept.

Limits: 30 clean read-speech clips per language, one run; it counts utterances only and assumes that one read sentence should be one utterance, which was not checked (a merged pause may have been a real break); no noise, no real calls, and no other languages; untuned probability and window count. No default is recommended: what suits real speech and real calls has not been measured.

## 3:1 resampling round trip: word error on FLEURS (one run)

Question: does the 3:1 low-pass in `down3` and `up3` (63 taps, cutoff 0.14 cycles per input sample) change Whisper large-v3 word error? Script: `colab_resample3_benchmark.py`. It needs ragleap-voice from the main branch, because `down3` and `up3` are not in a PyPI release.

Setup (2026-11-11): the first 30 FLEURS `test` clips (CC-BY-4.0) each of en_us, es_419 and ru_ru; Whisper large-v3 through `Transcriber`, device auto, Tesla T4 on Colab, Python 3.13.16; ragleap-voice installed from main at commit bf53076a2f3e8bc7fa846f68228489bbe5a4b471 (version string 0.3.6). Conditions: `clean`; `round_48k` is `up3` (16 to 48 kHz) then `down3` (48 to 16 kHz); `round_8k` is `down2` then `up2` with no codec, as a reference for the 2:1 pair. Intervals are 95% bootstrap intervals over clips (2000 resamples). Self-check on the first English clip: SNR against the clean clip 39.0 dB (48 kHz round trip) and 30.0 dB (8 kHz round trip).

| Language | Clean WER (interval) | 48 kHz round trip, change vs clean | 8 kHz round trip, change vs clean |
|---|---|---|---|
| English | 5.5% (3.9 to 7.6) | 5.2% (3.6 to 7.3), -0.3 [-1.1, +0.3] | 6.4% (4.6 to 8.8), +0.9 [-0.1, +2.4] |
| Spanish | 2.5% (0.9 to 5.1) | 2.8% (1.0 to 5.5), +0.3 [+0.0, +0.9] | 2.8% (1.0 to 5.6), +0.3 [+0.0, +0.6] |
| Russian | 5.7% (3.5 to 8.6) | 5.8% (3.4 to 9.0), +0.2 [-0.4, +0.7] | 12.8% (4.4 to 25.6), +7.1 [-0.7, +20.5] |

What it shows:

- The 48 kHz round trip changed word error by 0.3 points or less in each language, and every interval includes zero or touches it. No effect of the 3:1 filter was measurable here.
- The filter is about 10 dB down at 7 kHz and about 50 dB down at 8 kHz for a 48 kHz input (computed from the taps, not measured on audio), so it removes the top of the band. On these clips that did not change the word error measurably.
- The 8 kHz reference shows small changes in English and Spanish. The Russian change (+7.1, interval -0.7 to +20.5) comes from one clip: clip 29 went from 0 errors clean to 45 errors on 52 words at 8 kHz, and the only other positive change among the 30 clips is one error in clip 27 (4 of 30 clips changed at all). What the recogniser wrote for clip 29 was not read and the audio was not listened to, so the cause is unknown. Whether the Russian jump in the phone-line section above has the same source was not checked.
- The clean numbers equal those of the phone-line section above (English 5.5, Spanish 2.5, Russian 5.7).

Limits (read before quoting any number):

- One run, one recogniser (Whisper large-v3), three languages, 30 clips per language: intervals are wide, and the Russian 8 kHz cell shows how one clip moves a result.
- Read speech, clean recordings. The round trips are filters applied by our own pure-Python code to 16 kHz clips: no Opus, no codec, no packet loss, not real LiveKit audio. No noise was added.
- Word error only. No latency, no listening test. The per-clip CSV and the JSON summary are kept by the maintainer and are not in the repository.
- No comparison with any other system.

## Parler description option in Tamil, Telugu, Malayalam and Kannada: acoustic measurements (one run)

Question: does the Parler worker produce audio in the four declared languages that had not been run (ta, te, ml, kn), and do the patterns of the English and Hindi section above appear again? Script: `colab_parler_style_measurements.py` with `STYLE_LANGS=ta,te,ml,kn` (added in PR 1349). Not a listening test.

Setup (2026-11-11): Colab GPU (nvidia-smi showed 3771 MiB in use; the GPU model name and the installed ragleap-voice version were not printed in this run, and 0.3.6 was the latest release); the script from main after PR 1349; worker environment on Python 3.11.18 built with uv: parler-tts 0.2.2 at commit d108732cd57788ec86bc857d99a6cabd66663d68, torch 2.15.0, transformers 4.46.1, protobuf 4.25.9, and sentencepiece 0.2.0 (0.2.3 was resolved first and replaced by the pin, as in issue 990; `uv pip check` reported 117 packages compatible). 5 styles, 2 takes each, 4 languages, 40 clips, no seed, one sentence per language: the author's own translation of "The meeting has been moved to tomorrow morning." None of the four sentences has been reviewed by a fluent speaker. The descriptions are the same as in the section above.

Per clip, take 1 / take 2:

| Language | Style | Seconds | RMS dBFS | F0 median Hz |
|---|---|---|---|---|
| Tamil | neutral | 2.80 / 2.69 | -25.0 / -25.1 | 190 / 184 |
| Tamil | happy | 2.89 / 2.79 | -19.9 / -21.1 | 232 / 232 |
| Tamil | sad | 2.60 / 2.50 | -23.6 / -23.2 | 105 / 105 |
| Tamil | angry | 1.82 / 1.80 | -23.2 / -18.4 | 200 / 224 |
| Tamil | calm | 2.69 / 3.76 | -22.8 / -23.0 | 178 / 209 |
| Telugu | neutral | 2.89 / 3.09 | -24.6 / -24.3 | 177 / 189 |
| Telugu | happy | 3.29 / 2.79 | -20.7 / -22.9 | 233 / 195 |
| Telugu | sad | 3.29 / 3.27 | -23.9 / -25.0 | 126 / 115 |
| Telugu | angry | 2.50 / 2.69 | -20.9 / -18.7 | 197 / 258 |
| Telugu | calm | 3.29 / 3.96 | -21.6 / -23.0 | 213 / 203 |
| Malayalam | neutral | 3.34 / 3.08 | -23.0 / -22.2 | 204 / 216 |
| Malayalam | happy | 2.67 / 3.33 | -20.4 / -18.9 | 241 / 242 |
| Malayalam | sad | 3.59 / 3.75 | -24.8 / -37.9 | 171 / 148 |
| Malayalam | angry | 2.00 / 2.19 | -22.6 / -22.6 | 246 / 249 |
| Malayalam | calm | 3.63 / 2.94 | -19.3 / -24.0 | 203 / 206 |
| Kannada | neutral | 2.90 / 3.59 | -22.1 / -20.6 | 205 / 199 |
| Kannada | happy | 3.09 / 2.89 | -22.7 / -23.9 | 236 / 236 |
| Kannada | sad | 3.30 / 3.19 | -24.5 / -24.6 | 152 / 131 |
| Kannada | angry | 2.09 / 2.02 | -21.1 / -24.6 | 240 / 191 |
| Kannada | calm | 3.49 / 3.20 | -21.1 / -22.7 | 194 / 191 |

What it shows:

- All 40 clips were produced without an error, between 1.8 s and 3.96 s long. Whether they are intelligible, or in the right language, was not checked.
- Sad has the lowest median pitch in each language: both takes are below every take of every other style.
- Angry is the shortest in each language: both takes are shorter than every take of every other style.
- Happy has a higher median pitch than neutral in each language, both takes. It is clear in Tamil, Malayalam and Kannada; in Telugu the margin is small (take 2 is 195 Hz, the highest neutral take 189 Hz).
- Angry has a higher median pitch than neutral in Tamil, Telugu and Malayalam, but not in Kannada (240 and 191 Hz against 205 and 199 Hz).
- Calm shows no consistent pattern: in Telugu it is higher in pitch and longer than neutral, in Kannada lower in pitch, in Tamil and Malayalam it overlaps neutral.
- Sad was not slower in every language: in Tamil it is shorter than neutral (2.60 and 2.50 s against 2.80 and 2.69 s), although the description asks for a slow speed.
- For sad (lowest pitch), angry (shortest) and calm (not separable) the pattern is the same as in the English and Hindi section above.
- One clip stands out in level: Malayalam sad take 2 at -37.9 dBFS, while the other 39 clips lie between -25.1 and -18.4 dBFS. It was not examined.
- Pitch is a plain autocorrelation estimate. Its spread within a clip ranges from 8 to 109 Hz (not shown in the table), and octave errors were not checked.

Limits (read before quoting any number):

- One run, two takes per style, no seed, one sentence per language: this separates nothing from the model's sampling randomness.
- The four sentences are unreviewed translations. Duration, level and a rough pitch are all that was measured: nothing about intelligibility, naturalness or whether a clip sounds like the emotion asked for. That needs listeners (issue 756).
- Generation time per clip was not recorded; counting finished clips over one 90 s window gave about 30 s per clip, including the script's own analysis.
- The WAV files and measurements.json are kept by the maintainer and are not in the repository.

## Whisper large-v3 sweep over 65 more FLEURS languages (one run per language)

Scripts: `colab_whisper_sweep.py` (measurement, batches A to E and R) and `colab_whisper_sweep_analysis.py` (intervals and the recomputed character error rate). The rows are in `packages/ragleap-voice/coverage/stt.csv`. This is where Whisper large-v3 is strong or weak on read speech, not a claim that any language is supported: the engine's declared languages are unchanged.

Setup: first 60 clips of the FLEURS `test` split per language (CC-BY-4.0; Icelandic gave 46, all the script got), Colab Tesla T4, 2026-11-24, `Systran/faster-whisper-large-v3` at revision `edaa852ec7e145841d8ffdb056a99866b5f0a478` (MIT per its card) pulled with `ragleap-voice models pull`, faster-whisper 1.2.1 (the pilot used 1.1.1), float16, beam 5, temperature 0, language given, no voice-activity gate. The harness commits printed by the batches were `aae4f29c27` (A), `a3f93af30a` (B), `e2b791d77f` (C and R) and `6d4afd252b` (D and E); no commit between the first and the last touched the bench package, the Whisper engine, the lock or the manifest [checked with git log]. Intervals are 95% bootstrap intervals over clips (2000 resamples, seed 1234, as in the pilot). The English row (60 clips) and the Japanese row (recomputed) replace the pilot rows.

Word error rate, spaced languages (sorted by value):

| Language (code) | WER (95% interval) | clips |
|---|---|---|
| Italian (it) | 2.3% (1.4 to 3.3) | 60 |
| German (de) | 3.7% (2.3 to 5.3) | 60 |
| English (en) | 4.6% (3.3 to 6.0) | 60 |
| Catalan (ca) | 5.1% (3.7 to 6.5) | 60 |
| Polish (pl) | 5.8% (4.1 to 7.8) | 60 |
| Ukrainian (uk) | 6.2% (4.2 to 8.4) | 60 |
| Dutch (nl) | 6.5% (4.8 to 8.5) | 60 |
| Finnish (fi) | 6.6% (5.0 to 8.3) | 60 |
| Malay (ms) | 6.8% (5.0 to 8.7) | 60 |
| Swedish (sv) | 8.5% (6.4 to 11.1) | 60 |
| Romanian (ro) | 9.2% (6.9 to 11.7) | 60 |
| Bulgarian (bg) | 9.9% (8.2 to 11.9) | 60 |
| Norwegian (no) | 10.0% (7.8 to 12.3) | 60 |
| Czech (cs) | 10.2% (7.9 to 12.5) | 60 |
| Greek (el) | 10.2% (8.4 to 12.2) | 60 |
| Slovak (sk) | 10.4% (8.2 to 12.7) | 60 |
| Bosnian (bs) | 11.3% (9.2 to 13.5) | 60 |
| Croatian (hr) | 11.3% (9.5 to 13.3) | 60 |
| Tagalog (tl) | 12.1% (10.0 to 14.4) | 60 |
| Galician (gl) | 12.4% (10.3 to 14.8) | 60 |
| Danish (da) | 12.6% (9.8 to 16.0) | 60 |
| Hungarian (hu) | 14.2% (11.8 to 16.7) | 60 |
| Korean (ko) | 17.2% (13.3 to 21.4) | 60 |
| Macedonian (mk) | 17.3% (12.0 to 24.7) | 60 |
| Estonian (et) | 17.4% (14.2 to 21.1) | 60 |
| Azerbaijani (az) | 18.8% (16.1 to 21.5) | 60 |
| Latvian (lv) | 19.2% (16.0 to 22.4) | 60 |
| Urdu (ur) | 20.8% (18.0 to 23.4) | 60 |
| Slovenian (sl) | 22.1% (17.1 to 27.8) | 60 |
| Serbian (sr) | 23.1% (15.1 to 32.5) | 60 |
| Lithuanian (lt) | 25.4% (22.3 to 28.5) | 60 |
| Hebrew (he) | 26.2% (21.0 to 31.8) | 60 |
| Welsh (cy) | 28.2% (24.5 to 32.5) | 60 |
| Persian (fa) | 29.5% (26.1 to 32.8) | 60 |
| Afrikaans (af) | 30.3% (26.9 to 33.8) | 60 |
| Icelandic (is) | 31.1% (26.9 to 35.3) | 46 |
| Kazakh (kk) | 33.0% (28.2 to 38.9) | 60 |
| Armenian (hy) | 40.8% (36.0 to 45.4) | 60 |
| Belarusian (be) | 42.1% (37.9 to 46.3) | 60 |
| Gujarati (gu) | 64.1% (58.7 to 69.5) | 60 |
| Lingala (ln) | 68.2% (63.4 to 73.3) | 60 |
| Maltese (mt) | 69.9% (65.1 to 74.0) | 60 |
| Occitan (oc) | 70.7% (67.4 to 74.0) | 60 |
| Bengali (bn) | 73.8% (70.2 to 77.2) | 60 |
| Georgian (ka) | 77.2% (73.3 to 80.6) | 60 |
| Marathi (mr) | 78.1% (72.5 to 83.6) | 60 |
| Punjabi (pa) | 78.5% (75.5 to 81.8) | 60 |
| Tajik (tg) | 81.5% (75.7 to 89.2) | 60 |
| Mongolian (mn) | 85.2% (82.2 to 88.4) | 60 |
| Hausa (ha) | 86.0% (82.2 to 90.5) | 60 |
| Luxembourgish (lb) | 87.1% (83.9 to 90.1) | 60 |
| Somali (so) | 89.0% (85.1 to 93.6) | 60 |
| Nepali (ne) | 89.8% (84.7 to 94.9) | 60 |
| Uzbek (uz) | 92.5% (82.4 to 108.4) | 60 |
| Pashto (ps) | 95.3% (89.6 to 103.8) | 60 |
| Sindhi (sd) | 104.8% (102.8 to 107.0) | 60 |
| Shona (sn) | 114.4% (107.8 to 120.7) | 60 |
| Assamese (as) | 131.8% (110.3 to 171.1) | 60 |

Languages without word spaces: character error rate after Unicode NFKC, lower case, and removing spaces and punctuation from both sides (our own normalisation, not the harness's normalizer version 1):

| Language (code) | CER (95% interval) | CER printed by the harness | clips whose reference has Latin words |
|---|---|---|---|
| Japanese (ja) | 4.6% (3.0 to 6.1) | 6.5% | 5 of 60 |
| Mandarin (zh) | 7.5% (4.0 to 11.9) | 48.4% | 7 of 60 |
| Cantonese (yue) | 8.1% (6.0 to 10.5) | 50.8% | 5 of 60 |
| Thai (th) | 10.2% (7.4 to 13.6) | 11.1% | 9 of 60 |
| Khmer (km) | 87.8% (85.1 to 90.9) | 87.3% | 20 of 60 |
| Burmese (my) | 100.5% (99.7 to 101.5) | 100.8% | 6 of 60 |
| Lao (lo) | 104.9% (99.2 to 117.9) | 107.0% | 25 of 60 |

Findings:
- The FLEURS Chinese references have a space between every character and the harness counts those spaces as characters: Mandarin printed 48.4% and Cantonese 50.8%, against 7.5% and 8.1% after removing spaces and punctuation. Japanese changes from 6.5% to 4.6% and Thai from 11.1% to 10.2%, so the pilot's Japanese figure overstated the error. The CER printed by the sweep script for these languages should not be quoted; use the analysis script.
- Latin words in a reference that the model leaves out still count as errors, so the recomputed figures are somewhat too high for the languages in the second table (the last column counts the clips).
- Khmer, Lao and Burmese are unusable here (CER about 88 to 105%). The two worst clips of each show text in another script (Thai letters for Lao audio, Khmer characters for Burmese audio) and long runs of one repeated character; this was read in those clips only and not counted over all clips.
- One Thai clip (th_23) has an output twice as long as the reference and counts as 100% for that clip.
- Serbian (WER 23.1%, harness CER 14.2%) and Persian (WER 29.5%, CER 7.5%) have a character error far below the word error; the reason was not investigated.
- Speed on the T4: real-time factor 0.07 to 0.19 for the European languages and 0.19 to 0.45 for several Indic and Southeast Asian scripts (not investigated).

Limits (read before quoting any number):
- Read speech only: no telephone or noisy audio, no accents or code-switching. 60 consecutive clips per language, so speakers and sentences repeat and the intervals are probably too narrow.
- One system and one run per language. Whether the model saw FLEURS test data in training was not assessed.
- WER uses normalizer version 1, which does not unify numbers and digits. The recomputed CER uses the normalisation above. Language configurations are those of FLEURS (for example `cmn_hans_cn` for Mandarin, `nb_no` for Norwegian, `fil_ph` for Tagalog).
- Not a comparison with any other model: only the Indian languages were also measured with another model (see above).

## TTS round trip: ZONOS3-Mini in eight world languages (first measurement, with a control)

The same idea as the sections above (the text of a FLEURS sentence is synthesized and read back by a recogniser), now for the languages in the ZONOS3-Mini stock voices that the earlier runs did not cover, and with a control: the real FLEURS recording of each sentence is read back by the same recogniser, so its own error on human speech sits next to its error on synthetic speech. Scripts: `colab_zonos3_smoke.py` with `Z_WORLD=1` (eight languages, one stock voice each speaking its own language) and `colab_zonos3_world_judge.py`. The rows are in `packages/ragleap-voice/coverage/tts.csv` at tier 1.

| Language (server code) | Voice | Round-trip error, synthetic | Same recogniser on real speech (same sentences) |
|---|---|---|---|
| English (en_us) | Savannah | 2.2% WER | 5.5% |
| French (fr_fr) | Gaspard (male; the only French voice) | 5.0% WER | 11.7% |
| German (de) | Liesel | 3.0% WER | 2.0% |
| Spanish (es) | Ximena | 1.0% WER | 2.4% |
| Italian (it) | Ginevra | 1.5% WER | 2.5% |
| Portuguese (pt_br) | Leonor | 1.0% WER | 4.1% |
| Mandarin (cmn) | Meilin | 0.7% CER* | 1.8% |
| Korean (ko) | Seoyeon | 13.8% WER | 10.1% |

Note on CER*: character error rate after Unicode NFKC, lower case, and removing spaces and punctuation from both sides (the harness CER counts the spaces FLEURS puts between Chinese characters; see the sweep section).

Method: Colab Tesla T4, seed 1, 10 sentences per language (the first 10 of the FLEURS `test` split that pass a language-aware filter: no digits; 6 to 30 words, for Mandarin 10 to 80 characters; no Latin letters for Mandarin and Korean). Code revision 96d9e0ec1e (MIT) built as a CUDA server (restored from the saved build of the earlier run: the first use of that restore, which worked), weights revision d2d142a86b (Apache-2.0 per the model card). Language codes are those of the server's `registries/languages.json`. The recogniser is Whisper large-v3 (`Systran/faster-whisper-large-v3` at `edaa852ec7`, pulled with `models pull`, float16, beam 5, temperature 0, language given; harness commit on main `bed399721c`).

What it shows:
- All 80 clips came out and none was silent. Generation ran at a real-time factor of 0.13 to 0.17 per clip (median 0.13 to 0.14 per language) on the T4 with the GPU build.
- Read back, six languages are between 1% and 5% word error and Mandarin is 0.7% character error; Korean is 13.8%. Only German (3.0 against 2.0) and Korean (13.8 against 10.1) are above their control, by a few points on 10 sentences, which cannot be told from noise.
- A synthetic figure below the control does not mean the synthetic speech is better than human speech: clean, evenly paced speech is easier for a recogniser than varied real recordings. It says the clips were intelligible to this recogniser.
- Some counted errors are scoring artifacts: a number written as a word and read back as digits (English), a proper name (Spanish). In the worst Korean clip the recogniser wrote a different word (a weekday) where the reference has a verb form; whether the voice or the recogniser is at fault was not established.
- Loudness differs by voice (RMS per clip: English -29 to -34 dBFS, French -26 to -31, Mandarin -20 to -27, the other five -16 to -24); the cause was not investigated. A phone use would need level normalisation.

Limits specific to this measurement:
- 10 sentences per language, one run, one seed, one stock voice per language: no interval, and differences between languages are partly noise.
- A strong recogniser can read a mispronounced word back correctly, so a low error is not proof of correct pronunciation. Naturalness, accent, emotion and voice similarity were not measured and nobody listened. The WAV files are not committed.
- The origin, licence and consent of the stock voice recordings are not stated in the files read (see docs/zonos3-mini-licence-notes.md). The model is not verified and not in the default path.
- Not comparable with the Indic sections: different recogniser, different sentence filter, a control that those runs lacked.


## ZONOS3-Mini through the engine on a Colab T4 (one run)

Tesla T4, one Colab session, `Synthesizer(load_options={"device": "cuda"})` and then `"cpu"`, seed 1, one short Hindi and one short Telugu sentence, two calls each (details: packages/ragleap-voice/docs/design/zonos3-engine.md section 11). The server log reported the CUDA backend for the first run and the CPU for the second. Warm real-time factor on the T4: 0.17 to 0.20; the first call, which includes loading, 5.32. On the CPU of that Colab machine: 3.88 to 4.73 warm, 20.86 on the first call. The same seed gave the same SHA-256 on each device; cuda and cpu clips differ in SHA-256 and in length. Limits: one run, two sentences, one GPU, nobody has listened to the clips, one reading of 22 percent GPU utilisation during the first cpu call is unexplained.


## IndicConformer int8 sherpa-onnx packaging on five Indian languages (one run)

Script: colab_indic_sherpa.py. Packaging: Docglasses-AI/indic-conformer-600m-sherpa-onnx-int8 at revision 9fa6d9a76a863c4449935086f56155d3bc3994c1 (int8, one file per language, CTC decoding, `sherpa_onnx` loader; a conversion of the upstream model by third parties, see packages/ragleap-voice/docs/design/indian-asr-audit.md). Test set and scoring as in the Whisper large-v3 comparison above: the first 60 FLEURS test clips per language, same normaliser and helpers, 95% bootstrap intervals over clips. Colab CPU, 2 threads, one run, 2026-11-30.

| Language | Word error (95% interval) | Character error | Original model, CTC (above) | Whisper large-v3 (above) |
|---|---|---|---|---|
| Hindi | 12.9% [10.0, 16.4] | 5.3% | 10.6% | 26.8% |
| Tamil | 30.1% [25.1, 36.0] | 12.0% | 29.0% | 49.3% |
| Telugu | 23.6% [18.5, 29.4] | 7.6% | 21.8% | 73.9% |
| Malayalam | 24.3% [21.2, 27.9] | 6.6% | 21.8% | 111.4% |
| Kannada | 16.1% [12.9, 19.4] | 4.2% | 16.1% | 67.2% |

300 of 300 clips decoded without an error. Real-time factor 0.58 to 0.59 on 2 CPU threads (one machine). On these clips the word error is 0 to 2.5 points above the original model's CTC figures, inside the intervals, so one run cannot tell the two apart; it is lower than Whisper large-v3 in all five languages.

SHA-256 of the files used (sizes match the repository listing): indicconformer-tokens.txt 68,875 bytes d4130fcac3d8300b5c225070b01a23487087835465b6898ea5ebf7023e7e55b4; hi 658,569,148 e7d10ea05377022004fb548c3d59bc0c114bd62276f0190410c0da64e16d4930; ta 658,569,148 89773ffd03c20f150ec28406d8fb7e21a6a2017fa7d994eec03521dda85c65a7; te 658,569,148 c5e8e2bb70419fb5575b126480953661f9245b2b0c82924621c0e60c77e81958; ml 658,569,148 5f4961492d8110ebf05b081fd1d8dc6980c8162661dd7a0f81ef416e990792cd; kn 658,569,148 cd402a375b7af0f64e3e3cb38d451535dfc1f9c053c67bc39232210e01f9e649.

Limits: one run, 60 consecutive clips per language, read speech only; no noise, telephone audio, long recordings or accents; the `sherpa-onnx` package version was not pinned (the installed version is recorded in the summary file the script writes); the original model may have seen FLEURS in training (not known), so the figures could be optimistic; nobody has listened to anything; other languages of the packaging are not measured; the origin and licence of the intermediate conversion repository are not read (audit notes section 6).


## IndicConformer int8 through the sherpa-onnx engine and worker on a laptop CPU (one run)

Script: laptop_sherpa_worker_run.py. The engine and worker of packages/ragleap-voice (sherpa_engine.py, sherpa_worker.py; not registered, not exported) with the sherpa-onnx package 2.0.3 in a separate environment, the five int8 files pulled with `models pull indic-conformer-sherpa-int8 --allow-unverified` (6 files verified, about 11.5 minutes) and the same 300 clips as the Colab section above (the first 60 FLEURS test clips for each of hi, ta, te, ml, kn). Laptop CPU (Ryzen 5 7520U, up to 4 threads), one run, 2026-12-01.

| Language | Word error (95% interval) | Character error | Colab run (above) | Warm real-time factor | Worker peak memory after the language |
|---|---|---|---|---|---|
| Hindi | 12.9% [10.0, 16.4] | 5.3% | 12.9% | 0.19 | 977 MiB |
| Tamil | 30.1% [25.1, 36.0] | 12.0% | 30.1% | 0.20 | 983 MiB |
| Telugu | 23.6% [18.5, 29.4] | 7.6% | 23.6% | 0.19 | 1029 MiB |
| Malayalam | 24.3% [21.2, 27.9] | 6.6% | 24.3% | 0.18 | 1128 MiB |
| Kannada | 16.1% [12.9, 19.4] | 4.2% | 16.1% | 0.19 | 1128 MiB |

Every word error, interval and character error equals the Colab figure. 300 of 300 clips decoded; none was refused. The first call of each language, which loads the 628 MiB file, took 6.0 to 7.1 s; starting the worker took 0.1 s. No worker process was left after close(). The Colab run did not record its sherpa-onnx version, so the two runs are not known to use the same version. The worker passes the samples as a plain list of floats built with the standard array module, and the result equals the Colab run that passed a numpy array.

Limits: one run, 60 consecutive read-speech clips per language, one machine; no noise, telephone audio, long recordings or accents (the longest clip was 32.8 s, below the worker's 35 s limit, so the limit and the reported loss of words on speech longer than about 18 s were not tested); the figures could be optimistic if FLEURS was in the training data (not known); nobody has listened; the origin of the model files is not verified, so the entry stays unverified.


## Clips over 18 s in the sherpa-onnx laptop run (computed from the saved texts)

Script: laptop_sherpa_length_split.py. No new decoding: it splits the 300 clips of the laptop run above by length and compares word error (plain word edit distance on the raw reference text, so the figures differ a little from the table of that run). One third party reported lost words on continuous speech longer than about 18 s.

| Language | Up to 18 s: clips, word error | Over 18 s: clips, word error |
|---|---|---|
| Hindi | 52, 13.8% | 8, 13.7% |
| Tamil | 51, 29.7% | 9, 40.0% |
| Telugu | 56, 25.1% | 4, 24.2% |
| Malayalam | 46, 29.1% | 14, 20.5% |
| Kannada | 46, 14.7% | 14, 20.8% |
| All five | 251, 21.6% | 49, 22.6% |

Pooled, the two groups are close, and a loss of words on long speech is not visible in this data. Per language the difference goes both ways, with 4 to 14 long clips each, which is within what chance gives, so none of it is a finding. Limits: the long clips are different sentences, not the same ones cut differently, so length is not separated from content; the longest clip was 32.8 s, so the worker's 35 s limit and anything longer were not tested; only total word error was looked at, not the number of dropped words; one run.


## IndicConformer int8 (sherpa-onnx) under noise and over a simulated telephone path (one run)

Script: colab_indic_sherpa_noise.py. The int8 sherpa-onnx packaging (revision 9fa6d9a76a863c4449935086f56155d3bc3994c1; the files were checked against the lock of the manifest entry) with sherpa-onnx 2.0.3, greedy CTC decoding, on a Colab CPU, one run, 2026-12-01. The clips, babble pool, mixing, level fix (-23 dBFS RMS), seeds and the 8 kHz mu-law path are copied from colab_noise_engines_measure.py: the first 30 FLEURS test clips for Hindi and Tamil, babble from clips 30 to 59, normalizer version 1. The edit distance and the bootstrap (2000 resamples of clips, seed 1234) are reconstructions. The "original" columns are the figures of the original model in the section "Two engines under noise without a denoiser" above (a Tesla T4, 2026-10-21, a different library). I took the telephone column of that table to be the condition phone_babble10 (babble at 10 dB, then 8 kHz mu-law); I did not check that they are the same.

| Condition | Hindi int8 | Hindi original | Tamil int8 | Tamil original |
|---|---|---|---|---|
| clean | 11.3% [8.5, 14.8] | 10.0% | 30.0% [23.3, 38.4] | 25.6% |
| white noise 10 dB | 16.5% [12.9, 21.0] | 13.3% | 36.8% [30.0, 45.4] | 28.1% |
| babble 10 dB | 17.8% [12.9, 24.5] | 15.8% | 41.0% [32.1, 51.0] | 29.6% |
| babble 5 dB | 35.4% [26.9, 45.8] | 33.3% | 54.8% [43.2, 66.1] | 46.9% |
| telephone (babble 10 dB, then 8 kHz mu-law) | 26.5% [21.0, 33.0] | 16.3% | 46.4% [35.9, 57.4] | 35.1% |

Increase over the clean figure, int8 against original: Hindi white +5.3 / +3.3, babble 10 +6.5 / +5.8, babble 5 +24.2 / +23.3, telephone +15.3 / +6.3; Tamil white +6.9 / +2.5, babble 10 +11.1 / +4.0, babble 5 +24.8 / +21.4, telephone +16.4 / +9.5. Every noisy condition raised the error over clean, with the interval of the difference above zero in all eight cells. No decode was empty and no filler phrase of the script's short list appeared (0 of 300 decodes).

What it shows: under noise the int8 files lose about as much as the original at 10 and 5 dB; over the simulated telephone path they lose about 9 points (Hindi) and 7 points (Tamil) more than the original did, and the original's Hindi telephone figure (16.3%) lies below the int8 interval. Where this packaging is weakest in our data is simulated 8 kHz audio: 26.5% word error in Hindi and 46.4% in Tamil.

Limits: not like for like (a Tesla T4 and a different library for the original, a CPU, int8 weights and CTC-only decoding here, so a gap can come from the quantisation, the decoding or the harness; the original's CTC and RNNT results are not separated); 30 consecutive read-speech clips per language, so the intervals are wide and probably too narrow; synthetic noise and a simulated telephone path, not a call; babble speakers come from the same corpus; two languages only; one run; nobody has listened. The clean baseline gap for Tamil (4.4 points) was above the 4 points I had written down in advance as worth noting.


## IndicConformer int8 (sherpa-onnx): the telephone codec and the resampler separated from the noise (one run)

Script: colab_indic_sherpa_phone.py. Same packaging, revision, sherpa-onnx 2.0.3, clips (the first 30 FLEURS test clips for Hindi and Tamil), babble recipe and level fix as the noise section above; Colab CPU, one run, 2026-12-01. The earlier telephone condition stacks babble at 10 dB and an 8 kHz mu-law path. Here the parts are separated: clean clips through the ffmpeg path (phone_clean), and the same paths built with the voice package's own helpers (down2, ulaw_encode, ulaw_decode, up2; ragleap_voice.audio) instead of ffmpeg.

| Condition | Hindi | Tamil |
|---|---|---|
| clean (control; equals the earlier run) | 11.3% [8.5, 14.8] | 30.0% [23.3, 38.4] |
| babble 10 dB, then ffmpeg telephone path (control; equals the earlier run) | 26.5% [21.0, 33.0] | 46.4% [35.9, 57.4] |
| clean, then ffmpeg telephone path | 10.8% [7.9, 13.9] | 30.2% [24.0, 37.7] |
| clean, then our own path | 11.3% [8.2, 14.7] | 30.7% [24.7, 38.0] |
| babble 10 dB, then our own path | 25.4% [20.4, 31.5] | 47.3% [36.4, 58.3] |

Paired differences (95% bootstrap interval over clips, seed 1234): ffmpeg path minus clean: -0.5 [-2.4, +1.2] (Hindi), +0.2 [-2.3, +2.5] (Tamil). Our path minus ffmpeg path on clean input: +0.5 [-1.1, +2.3], +0.6 [-1.6, +2.9]. On babble input: -1.1 [-3.7, +1.2], +1.0 [-1.3, +3.4]. Every interval includes zero. No decode was empty.

What it shows: the controls reproduced the earlier run exactly; clean audio through 8 kHz mu-law and back cost no measurable accuracy, so the extra loss of the earlier telephone condition comes from the noise together with the narrow band, not from the codec; the voice package's own resampler and mu-law code gave results within about 1 point of ffmpeg's, which is the first measurement of those helpers on recognition (their docstring said it had not been done).

Limits: 30 consecutive read-speech clips per language, so a difference under about 3 points cannot be told from zero; a simulated path, not a call (no packet loss, jitter, carrier codecs or real microphones); two languages; one run; nobody has listened; our float to 16-bit conversion (round(x * 32767)) may differ by one level from the one used by the ffmpeg path; our mu-law encoder differs from ffmpeg's on 851 of 65,536 inputs by one code (module docstring); the original model was not run on the new conditions, so whether the extra loss under noisy telephone audio comes from the int8 files is not separated.


## CPU-only faster-whisper int8 and Kokoro (one run, 2026-12-14)

This adds measurements for the CPU paths still missing from issue #755.
IndicConformer int8 already has CPU results earlier in this file. These
measurements are throughput checks, not a speech-quality comparison.

The hardware was an Intel Xeon Platinum 8581C at 2.30 GHz, with four logical
CPUs available and an 8,192 MiB cgroup memory limit, on Linux x86_64. Each
engine used four CPU threads and ran once. CUDA was hidden and both engines
were explicitly configured for CPU inference. The script records exact
hardware, package versions, model revisions and timing rows in the linked
JSON files.

| Engine and pinned model | FLEURS examples; audio duration | Pooled RTF | Pooled RTF excluding first example | Inference time | Model load | Peak process RSS | Time to first audio |
|---|---:|---:|---:|---:|---:|---:|---:|
| faster-whisper small, int8 | 20; 188.60 s input | 0.69673 | 0.70057 | 131.4031 s | 10.4811 s | 2,920.8 MiB | — |
| faster-whisper medium, int8 | 20; 188.60 s input | 1.49241 | 1.48893 | 281.4692 s | 36.5238 s | 4,110.9 MiB | — |
| Kokoro 82M, `af_heart` | 20; 153.75 s generated | 0.48238 | 0.47561 | 74.1663 s | 14.0340 s | 4,347.0 MiB | 18.4289 s |

RTF is total inference seconds divided by input audio duration for
transcription, or generated audio duration for synthesis. Below 1.0 means
the measured work ran faster than real time on this machine. The medium
Whisper result was slower than real time; the small model and Kokoro were
faster than real time in this single run. “Excluding first example” removes
the first clip or prompt from the pooled calculation; it is a secondary
warm-run view, not a separate run. Peak RSS is this process's high-water
resident memory, not total host memory.

Whisper used the first 20 examples from the pinned FLEURS `en_us` test split.
Kokoro used the first 20 unique English FLEURS test prompts that contain no
digits and have 6–30 words. The output files contain opaque example IDs,
durations, timings, and character counts only. They do not contain audio,
prompt text, or transcripts:

- [faster-whisper small int8 timing rows](cpu_whisper_small_int8_results.json)
- [faster-whisper medium int8 timing rows](cpu_whisper_medium_int8_results.json)
- [Kokoro CPU timing rows](cpu_kokoro_results.json)

The Kokoro time-to-first-audio timer starts after Python imports, dataset
preparation, and model snapshot retrieval. It includes Kokoro model/voice
initialization and synthesis through the first non-empty audio chunk. Model
snapshot retrieval and dataset loading are recorded separately and are not
included in RTF or time-to-first-audio. The model snapshots were already in
the Hugging Face cache for these measured runs.

The pinned model revisions are faster-whisper small
`536b0662742c02347bc0e980a01041f333bce120`, faster-whisper medium
`08e178d48790749d25932bbc082711ddcfdfbc4f`, and Kokoro
`f3ff3571791e39611d31c381e3a41a3af07b4987`. All runs used FLEURS
revision `70bb2e84b976b7e960aa89f1c648e09c59f894dd`. The JSON records
every package version. Whisper used Python 3.11.17, faster-whisper 1.1.1,
CTranslate2 4.9.3, datasets 3.6.0, huggingface-hub 2.7.0, NumPy 2.4.6,
soundfile 0.14.0 and AV 18.1.1. Kokoro used Python 3.11.17, Kokoro 0.9.4,
Misaki 0.9.4, PyTorch 2.15.0, spaCy 3.8.21 and `en_core_web_sm` 3.8.0,
along with the same datasets, hub, NumPy and soundfile versions.

### Reproduction

Run from the repository root with Python 3.11 and `uv`. The script verifies
the FLEURS and model-card license fields at the pinned revisions before
running. Outputs can be directed to `/tmp` instead of the repository.

```sh
uv run --no-project --python 3.11 \
  --with faster-whisper==1.1.1 --with ctranslate2==4.9.3 \
  --with datasets==3.6.0 --with numpy==2.4.6 --with soundfile==0.14.0 \
  --with huggingface-hub==2.7.0 \
  benchmarks/voice/cpu_speech_benchmark.py --engine whisper \
  --model-size small --limit 20 --threads 4 \
  --output benchmarks/voice/cpu_whisper_small_int8_results.json

uv run --no-project --python 3.11 \
  --with faster-whisper==1.1.1 --with ctranslate2==4.9.3 \
  --with datasets==3.6.0 --with numpy==2.4.6 --with soundfile==0.14.0 \
  --with huggingface-hub==2.7.0 \
  benchmarks/voice/cpu_speech_benchmark.py --engine whisper \
  --model-size medium --limit 20 --threads 4 \
  --output benchmarks/voice/cpu_whisper_medium_int8_results.json

UV_TORCH_BACKEND=cpu CUDA_VISIBLE_DEVICES='' \
uv run --no-project --python 3.11 \
  --with kokoro==0.9.4 --with misaki==0.9.4 --with torch==2.15.0 \
  --with https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl \
  --with datasets==3.6.0 --with numpy==2.4.6 --with soundfile==0.14.0 \
  --with huggingface-hub==2.7.0 \
  benchmarks/voice/cpu_speech_benchmark.py --engine kokoro \
  --limit 20 --threads 4 \
  --output benchmarks/voice/cpu_kokoro_results.json
```

### Sources, license checks and limits

- The [faster-whisper implementation](https://github.com/SYSTRAN/faster-whisper)
  and [CTranslate2](https://github.com/OpenNMT/CTranslate2) declare MIT
  licenses. The pinned
  [small](https://huggingface.co/Systran/faster-whisper-small/blob/536b0662742c02347bc0e980a01041f333bce120/README.md)
  and
  [medium](https://huggingface.co/Systran/faster-whisper-medium/blob/08e178d48790749d25932bbc082711ddcfdfbc4f/README.md)
  converted-model cards declare MIT for the weights. They point to
  [OpenAI Whisper](https://huggingface.co/openai/whisper-small) and
  [Whisper medium](https://huggingface.co/openai/whisper-medium), whose
  cards describe training data but do not state a blanket license for it.
- The [Kokoro code](https://github.com/hexgrad/kokoro) and pinned
  [Kokoro-82M card](https://huggingface.co/hexgrad/Kokoro-82M/blob/f3ff3571791e39611d31c381e3a41a3af07b4987/README.md)
  declare Apache-2.0. The card cites permissive or CC-BY sources but does
  not provide one comprehensive license for every training item. The
  English `en_core_web_sm` 3.8.0 package is MIT per its installed
  distribution metadata and comes from the
  [official spaCy model release](https://github.com/explosion/spacy-models/releases/tag/en_core_web_sm-3.8.0).
- The [Google FLEURS dataset card](https://huggingface.co/datasets/google/fleurs)
  declares CC-BY-4.0; the script attributes the dataset and pins its
  revision.

These are benchmark-only measurements. The training-data rights were not
independently cleared, so this change does not add Whisper or Kokoro to a
default engine or model manifest. No accuracy, WER, naturalness, accent,
speaker similarity, or listening assessment was run. FLEURS test-data
overlap with model training was not established. An attempted
faster-whisper large-v3 load in the same 8-GiB environment was terminated
with exit code 137 before inference; it has no reported measurement. No
human audio or model weights are committed.


## Sherpa worker: time from the end of the audio to the text (Hindi, Apple M5 Pro CPU)

Script: sherpa_worker_latency.py. It times one `engine.run()` call on the sherpa-onnx engine and worker of packages/ragleap-voice (sherpa_engine.py, sherpa_worker.py; not registered, not exported). The engine is batch only, so the whole clip goes in when the audio ends and the timed span is the end of the audio to the returned text: the WAV file write, the JSON round trip, the worker's WAV read and the decode. End-of-speech detection is not part of it. Issue #2089; the estimate it replaces is in packages/ragleap-voice/docs/design/worker-streaming.md.

Design: Hindi only, clip lengths 3, 6, 10, 20 and 30 s. FLEURS has no natural 3 s or 30 s Hindi test clips (the first 80 run from 4.1 to 24.5 s), so the script joins the first 40 `hi_in` test clips in order in memory and cuts 5 consecutive pieces of each exact length. First call: a fresh worker for each row, 3 rows per length (the model file is built on the first `run`, not at `load`). Warm: one worker, one warm-up call, then the 25 inputs 3 times each in a seeded random order (75 calls). The worker uses 4 threads (`THREADS = 4` in sherpa_worker.py), CPU only.

Machine: Apple M5 Pro, 18 cores, 48 GB RAM, macOS 26.6.2. Worker environment: Python 3.11.15, sherpa-onnx 2.0.3 (the version of the earlier laptop run). The model files were pulled with `models pull indic-conformer-sherpa-int8 --allow-unverified` and checked against the lock (6 files). The worker checks all five language files at load, so the pull fetches about 3.3 GB, not only the Hindi file (628 MiB).

### Predictions (written and committed before the run)

Two predictions per cell. (a) is the arithmetic of the design note: warm real-time factor 0.18 to 0.20 and a first call of 6.0 to 7.1 s, both from a Ryzen 5 7520U. (b) is my own estimate for this machine.

Reasoning for (b): the same int8 files and the same 4 threads, on newer and faster cores. I expect the arm64 int8 kernels of onnxruntime on the M5 Pro to decode about 2 to 3 times faster than the Zen 2 laptop at 4 threads, so a warm real-time factor of about 0.08 (0.06 to 0.11). On top of the decode, each call writes a file, sends JSON and builds a Python list of floats in the worker: about 0.01 s plus 0.002 s per second of audio. The first call adds building the 628 MiB model from the page cache (the pull has just read every file). On the Ryzen that took roughly 4 to 5 s (6.0 to 7.1 s minus the decode of a typical clip). I expect about half here, 2.2 s (1.3 to 3.3), plus a first decode about 20% slower than a warm one.

| Clip length | Warm, (a) design note | Warm, (b) mine: median (range) | First call, (a) design note | First call, (b) mine: median (range) |
|---|---|---|---|---|
| 3 s | 0.54 to 0.60 s | 0.26 s (0.18 to 0.38) | 6.0 to 7.1 s | 2.5 s (1.5 to 3.8) |
| 6 s | 1.08 to 1.20 s | 0.50 s (0.36 to 0.71) | 6.0 to 7.1 s | 2.8 s (1.7 to 4.2) |
| 10 s | 1.8 to 2.0 s | 0.83 s (0.60 to 1.15) | 6.0 to 7.1 s | 3.2 s (1.9 to 4.7) |
| 20 s | 3.6 to 4.0 s | 1.65 s (1.20 to 2.25) | 6.0 to 7.1 s | 4.2 s (2.5 to 6.0) |
| 30 s | 5.4 to 6.0 s | 2.47 s (1.80 to 3.35) | 6.0 to 7.1 s | 5.2 s (3.1 to 7.3) |

Further predictions (b):
- Warm time grows about linearly with length. The time per second of audio at 30 s is at most 15% above that at 10 s.
- First call minus the warm median (the model build) is about the same at every length, within 0.5 s.
- Worker start and the `load` op (no model file read yet) take under 0.3 s.
- For 6 s and longer, the slowest warm call of a length is at most 1.25 times its fastest, if the load average stays low. 3 s calls are noisier.
- (a) will miss every warm cell by a factor of 2 or more, because it comes from a slower CPU.

A miss is a measured median outside the stated range.

### Results (one run, 2026-12-19)

Results file: sherpa_worker_latency_hi_results.json (timings, character counts and FLEURS ids only; no audio, no text). Code at commit d3100eeb. Worker threads 4 (read from the worker's notes). Load average (1, 5, 15 min): 4.14, 3.61, 3.44 before; 4.50, 3.73, 3.48 between the phases; 6.58, 4.42, 3.75 after. No heavy job was started during the run, but the machine was not idle.

| Clip length | Warm median (min to max), 15 calls | Warm s per s of audio | First call median (min to max), 3 calls | First call minus warm median |
|---|---|---|---|---|
| 3 s | 0.139 s (0.089 to 0.303) | 0.046 | 1.03 s (0.99 to 1.23) | 0.90 s |
| 6 s | 0.270 s (0.184 to 0.323) | 0.045 | 1.12 s (0.97 to 1.14) | 0.85 s |
| 10 s | 0.433 s (0.399 to 0.564) | 0.043 | 1.19 s (1.07 to 1.35) | 0.75 s |
| 20 s | 0.854 s (0.760 to 1.310) | 0.043 | 1.56 s (1.53 to 1.68) | 0.70 s |
| 30 s | 1.248 s (1.180 to 1.639) | 0.042 | 1.93 s (1.80 to 1.98) | 0.68 s |

Worker start and the `load` op took 0.03 to 0.06 s. The first call of the warm worker (a 10 s input) took 1.30 s. Every decode returned text. No worker process was left after close(). The largest resident set of any finished worker was 1526 MiB (macOS `getrusage` of child processes; not comparable with the Linux `VmHWM` figure of the laptop run).

### Predictions against the result

| Prediction | Result | Hit or miss |
|---|---|---|
| Warm, (b): 3 s 0.18 to 0.38 | 0.139 | miss, faster |
| Warm, (b): 6 s 0.36 to 0.71 | 0.270 | miss, faster |
| Warm, (b): 10 s 0.60 to 1.15 | 0.433 | miss, faster |
| Warm, (b): 20 s 1.20 to 2.25 | 0.854 | miss, faster |
| Warm, (b): 30 s 1.80 to 3.35 | 1.248 | miss, faster |
| First call, (b): 3 s 1.5 to 3.8 | 1.03 | miss, faster |
| First call, (b): 6 s 1.7 to 4.2 | 1.12 | miss, faster |
| First call, (b): 10 s 1.9 to 4.7 | 1.19 | miss, faster |
| First call, (b): 20 s 2.5 to 6.0 | 1.56 | miss, faster |
| First call, (b): 30 s 3.1 to 7.3 | 1.93 | miss, faster |
| Warm, (a) design note, misses every cell by a factor of 2 or more | measured warm time is 0.22 to 0.24 of (a) | hit |
| First call, (a) 6.0 to 7.1 s | 1.03 to 1.93 | (a) misses, as expected |
| Per-second cost at 30 s at most 15% above that at 10 s | 0.042 against 0.043 (lower) | hit |
| Model build about the same at every length, within 0.5 s | 0.68 to 0.90 s | hit |
| Worker start and `load` under 0.3 s | 0.03 to 0.06 s | hit |
| Slowest warm call at most 1.25 times the fastest, 6 s and longer | 1.39 to 1.76 (3.4 at 3 s) | miss |

What the misses say:
- All ten latency cells of my own prediction missed on the fast side. The warm cost was about 0.042 to 0.046 s per second of audio, against the 0.06 to 0.11 I expected: about 4.3 times faster than the Ryzen figure, not 2 to 3 times. A straight line through the warm medians gives about 0.041 s per second of audio plus about 0.016 s per call, so the fixed overhead was close to what I guessed and the decode was the part I overestimated.
- The model build was 0.7 to 0.9 s, against my 2.2 s. The files were in the page cache, so this is building the onnxruntime session, not reading the disk.
- The spread miss: warm calls varied more than I expected (1.39 to 1.76 times between fastest and slowest from 6 s up). The load average rose from about 4 to 6.6 during the warm phase, and the slow calls are spread through the run, so other activity on the machine is a likely cause; this run cannot separate it.
- The design note's arithmetic (0.18 to 0.20 real-time factor) is a Ryzen 5 7520U figure and does not carry over to this machine. On this machine a 10 s utterance came back about 0.43 s after it ended when the worker was warm, and about 1.2 s when the call also built the model.

Limits: one run, one machine, one language (Hindi), 5 inputs per length cut from the first 40 FLEURS test clips (read speech; cuts and joins fall mid-sentence, so the inputs are not natural utterances), 3 first-call rows per length. No real traffic, no concurrent requests, no end-of-speech detection, no accuracy scoring. The first calls ran with the model files in the page cache; a cold disk read was not measured. The worker uses 4 of the 18 cores. The model packaging is third party and its provenance is not verified (packages/ragleap-voice/docs/design/indian-asr-audit.md; the entry stays unverified), so these numbers are not a product claim. No comparison with any hosted service.

Reproduction (from the repository root; the cache folder is outside the repository and nothing in it is committed):

```sh
export RAGLEAP_VOICE_HOME=~/.cache/ragleap-2089/voice-home
PYTHONPATH=packages/ragleap-voice/src uv run --no-project --python 3.11 \
  python -m ragleap_voice models pull indic-conformer-sherpa-int8 --allow-unverified
uv venv --python 3.11 ~/.cache/ragleap-2089/sherpa_env
uv pip install --python ~/.cache/ragleap-2089/sherpa_env/bin/python sherpa-onnx==2.0.3
PYTHONPATH=packages/ragleap-voice/src uv run --no-project --python 3.11 \
  --with datasets==3.6.0 --with numpy==2.4.6 --with soundfile==0.14.0 \
  --with huggingface-hub==2.7.0 \
  benchmarks/voice/sherpa_worker_latency.py --language hi \
  --worker-python ~/.cache/ragleap-2089/sherpa_env/bin/python \
  --work-dir ~/.cache/ragleap-2089/work \
  --output benchmarks/voice/sherpa_worker_latency_hi_results.json
```

FLEURS (Google, CC-BY-4.0) is read at revision 70bb2e84b976b7e960aa89f1c648e09c59f894dd; the script checks the licence field of the dataset card at that revision before it runs.
