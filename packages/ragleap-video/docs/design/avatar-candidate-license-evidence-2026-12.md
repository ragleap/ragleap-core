# Avatar candidate licence evidence (supplement)

Reviewed 2026-12-24. This supplements the source review and follow-up on [issue #2091](https://github.com/ragleap/ragleap-core/issues/2091). Repository and Hugging Face files are pinned to the revisions named below. Web pages without revision history were checked on 2026-12-24.

This is a document-only review. No model weights or recordings were downloaded or run. No model is selected. This is not legal advice. “Allowlisted” below means only that the named licence appears in issue #2091's list: MIT, Apache-2.0, BSD-2, BSD-3, ISC, or CC-BY-4.0 with attribution.

## Summary

- **LongCat-Video-Avatar:** the original report says its data sources are CC BY 4.0 but does not name them. The 1.5 and 1.6 reports describe source types but do not state their data licences. The original and 1.6 official project pages say generated content is for academic use only, while the 1.6 card says MIT for weights. The weights repo's linked `LICENSE` file is absent at the pinned revision; the official clarification issue remains open.
- **TalkingAvatar TA2.0:** the model card says Apache-2.0 and delegates full terms to the source repository. The dataset card says its videos are Apache-2.0 but embedded speech remains under source licences. Its nine-corpus attribution has unresolved People's Speech subset and YODAS-version questions.
- **Kim Vocal 2:** the model card says MIT, and the model author explicitly says MIT applies to Kim Vocal 2 and permits redistribution. No separate `LICENSE` file was present in the pinned model repo.
- **LAM A2E / FLAME:** the source code repository is Apache-2.0. The documented FLAME edition is unspecified; standard FLAME editions are non-commercial, while FLAME 2023 Open has a separate CC BY 4.0 grant with additional restrictions.
- **MuseTalk / HDTF:** the weights have an MIT `LICENSE.txt`, but MuseTalk's own README says commercial use of the weights needs confirmation with the HDTF maintainers. The HDTF repository states CC BY 4.0; MuseTalk's separate private training data is not identified.

## LongCat-Video-Avatar

### Pinned files and data statements

- Code and report PDFs: [`meituan-longcat/LongCat-Video` at `58eb336edc5c8c63389838727e40b8c18434e54e`](https://github.com/meituan-longcat/LongCat-Video/tree/58eb336edc5c8c63389838727e40b8c18434e54e).
- Original weights card: [`meituan-longcat/LongCat-Video-Avatar` at `e25e0323d9956e1b03f033828314e7a9214d8fcb`](https://huggingface.co/meituan-longcat/LongCat-Video-Avatar/tree/e25e0323d9956e1b03f033828314e7a9214d8fcb).
- 1.5 weights card: [`meituan-longcat/LongCat-Video-Avatar-1.5` at `92016c71d5d318d0f5d84e4db30015a571484ab6`](https://huggingface.co/meituan-longcat/LongCat-Video-Avatar-1.5/tree/92016c71d5d318d0f5d84e4db30015a571484ab6).
- 1.6 weights card: [`meituan-longcat/LongCat-Video-Avatar-1.6` at `acfc628244201fc53fb6fe8a8903c5bac9bdf68f`](https://huggingface.co/meituan-longcat/LongCat-Video-Avatar-1.6/tree/acfc628244201fc53fb6fe8a8903c5bac9bdf68f).

The original report says: “all data sources are released under the CC BY 4.0 International license” ([pinned report PDF, p. 10](https://github.com/meituan-longcat/LongCat-Video/blob/58eb336edc5c8c63389838727e40b8c18434e54e/assets/LongCat-Video-Avatar-Tech-Report.pdf)). It describes a collected 2,000-hour video dataset and 200,000 additional clips, but does not identify the sources or provide a source-by-source attribution list. This is a report statement, not independent verification of the underlying rights.

The [1.5 report, p. 5](https://github.com/meituan-longcat/LongCat-Video/blob/58eb336edc5c8c63389838727e40b8c18434e54e/assets/LongCat-Video-Avatar-1.5-Tech-Report.pdf) (“Data Source Design”) describes close-up face, interview, acted-performance, interaction, music, and stylized video sources. The [1.6 report, p. 8](https://github.com/meituan-longcat/LongCat-Video/blob/58eb336edc5c8c63389838727e40b8c18434e/assets/LongCat-Video-Avatar-1.6-Tech-Report.pdf) (“Data”) says it reuses the 1.5 data resources, lists similar source types, and describes real speaking-person videos for self-distillation. Neither report states a licence for those datasets in the reviewed data sections.

### 1.6 licence and output-use mismatch

The pinned 1.6 card says:

- `README.md:232`: “The model weights are released under the MIT License.”
- `README.md:234`: “This license does not grant any rights to use Meituan trademarks or patents.”
- `README.md:236`: “See the [LICENSE](LICENSE) file for the full license text.”
- `README.md:245`: “Nothing in this Model Card should be interpreted as altering or restricting the terms of the MIT License under which the model is released.”

At the pinned Hugging Face revision, the linked `LICENSE` path returns “Entry not found.” The code repository has a separate MIT `LICENSE`, but the weights card does not establish whether that file is intended to cover the 1.6 weights.

The official [original project page](https://meigen-ai.github.io/LongCat-Video-Avatar/), checked 2026-12-24, says at `:139`: “The generated content is for academic use only and commercial use is not permitted.” The official [1.6 project page](https://meigen-ai.github.io/LongCat-Video-Avatar-1.6-Page/), checked the same day, repeats that statement at `:122`. The 1.6 card does not reconcile the project-page wording. [Upstream issue #165](https://github.com/meituan-longcat/LongCat-Video/issues/165) asks whether the 1.6 statement applies to outputs made with the weights; it remained open without a maintainer answer on 2026-12-24. The review does not interpret which statement controls.

## TalkingAvatar TA2.0 and its speech sources

### Model, code, and dataset files

- Weights card: [`neosapience/TA2.0` at `7bdff8af5404471afe8838dc933b060adbcd6539`](https://huggingface.co/neosapience/TA2.0/tree/7bdff8af5404471afe8838dc933b060adbcd6539). `README.md:2` says `license: apache-2.0`; `README.md:111-112` says Apache License 2.0 and points to the source repository for full terms. There is no `LICENSE` file in this weights repository at that revision.
- Code repository: [`neosapience/TA2.0` at `fa8d447218c3f735f23b10819b627f6964aec3c3`](https://github.com/neosapience/TA2.0/tree/fa8d447218c3f735f23b10819b627f6964aec3c3). `MODEL_CARD.md:17` names Apache-2.0; `MODEL_CARD.md:74-75` points to `LICENSE` and `NOTICE`. `NOTICE:4-7` identifies software adapted from Wan2.2 and its Apache-2.0 notice.
- Dataset: [`TA2.0_animation_dataset` at `d1e554cede78d0830349e1fbfb19f7e2a011460b`](https://huggingface.co/datasets/neosapience/TA2.0_animation_dataset/tree/d1e554cede78d0830349e1fbfb19f7e2a011460b). `README.md:79` names nine speech corpora; `README.md:103` says the dataset is Apache-2.0; `README.md:107` says embedded speech “remains subject to its original licenses.” The pinned [`ATTRIBUTION.md`](https://huggingface.co/datasets/neosapience/TA2.0_animation_dataset/blob/d1e554cede78d0830349e1fbfb19f7e2a011460b/ATTRIBUTION.md#L3) says CC BY sources require attribution; `:14-17` lists four named in issue #2091, and `:9-17` lists all nine.

The Apache-2.0 dataset declaration does not replace the original speech terms, according to the dataset card itself. The dataset card also says the video clips were made with LongCat-Video-Avatar (`README.md:71`) and claims the MIT weights place no restrictions on generated outputs (`:105`). The original LongCat project page says generated content is for academic use only. Those statements are not reconciled here. The table records publishers' statements, not an independent rights determination.

### All nine corpora listed by TA2.0

| Corpus | TA2.0 `ATTRIBUTION.md` claim | Source checked | Result and open question |
|---|---|---|---|
| Multilingual LibriSpeech (MLS) | CC BY 4.0 (`:9`) | [OpenSLR 94](https://www.openslr.org/94/), checked 2026-12-24, `:19` | CC BY 4.0; on the allowlist. |
| The People's Speech | CC BY 2.0–4.0 (`:10`) | [`MLCommons/peoples_speech` at `f10597c5d3d3a63f8b6827701297c3afdf178272`](https://huggingface.co/datasets/MLCommons/peoples_speech/blob/f10597c5d3d3a63f8b6827701297c3afdf178272/README.md#L10) | The card's metadata lists CC BY 2.0/2.5/3.0/4.0 and CC BY-SA 3.0/4.0 (`:10-16`); `:299` names separate `cc-by-*` and `cc-by-sa-*` configurations. TA2.0 `ATTRIBUTION.md:21` says it used only the CC BY subset, but does not name a configuration or map the 3,521 clips to it. |
| VoxPopuli | CC0 1.0 (`:11`) | [`facebook/voxpopuli` at `42f01879c780b4a2e90ec0b4f616c2ece526e4f1`](https://huggingface.co/datasets/facebook/voxpopuli/blob/42f01879c780b4a2e90ec0b4f616c2ece526e4f1/README.md#L21) | Card metadata says CC0 1.0 (`:21-22`); `:1354` points to the [European Parliament legal notice](https://www.europarl.europa.eu/legal-notice/en/), checked 2026-12-24. That notice's `:27` generally permits reuse with source acknowledgement but says particular items can have different conditions. The TA2.0 attribution does not map individual clips to those source-item conditions. CC0 is not in issue #2091's allowlist. |
| LibriSpeech | CC BY 4.0 (`:12`) | [OpenSLR 12](https://www.openslr.org/12/), checked 2026-12-24, `:19` | CC BY 4.0; on the allowlist. |
| Zeroth-Korean | CC BY 4.0 (`:13`) | [OpenSLR 40](https://www.openslr.org/40/), checked 2026-12-24, `:19` and `:30` | CC BY 4.0; on the allowlist. |
| FLEURS | CC BY 4.0 (`:14`) | [`google/fleurs` at `70bb2e84b976b7e960aa89f1c648e09c59f894dd`](https://huggingface.co/datasets/google/fleurs/blob/70bb2e84b976b7e960aa89f1c648e09c59f894dd/README.md#L112) | Card metadata says CC BY 4.0 (`:112-113`); on the allowlist. |
| YODAS | CC BY 3.0 (`:15`, `:22`) | [`espnet/yodas` at `83736300c8c808580bbd989b778c9a847f32e128`](https://huggingface.co/datasets/espnet/yodas/blob/83736300c8c808580bbd989b778c9a847f32e128/README.md#L2) | The card front matter says CC BY 4.0 (`:2`), while `:14` says the original YouTube content was released under CC BY 3.0. TA2.0 says CC BY 3.0. The card does not identify which YODAS release/configuration TA2.0 used or provide per-clip terms. CC BY 3.0 is not in the issue allowlist. |
| AMI Meeting Corpus (IHM) | CC BY 4.0 (`:16`) | [AMI corpus page](https://groups.inf.ed.ac.uk/ami/corpus/), checked 2026-12-24, `:27` | The page states CC BY 4.0; on the allowlist. |
| MInDS-14 | CC BY 4.0 (`:17`) | [`PolyAI/minds14` at `40ce77cb32a384e4d50a568e1ec39ac804019d33`](https://huggingface.co/datasets/PolyAI/minds14/blob/40ce77cb32a384e4d50a568e1ec39ac804019d33/README.md#L22) | Card metadata says CC BY 4.0 (`:22-23`); its licensing section says CC-BY (`:1029`); on the allowlist as the metadata states. |

**Result:** the TA2.0 dataset publisher asserts that the selected People's Speech material excludes CC BY-SA, but the exact subset is not identified. The YODAS source card and TA2.0's attribution disagree on the version. These are unresolved source-selection questions; this review does not mark every embedded audio clip as cleared.

## Kim Vocal 2 separator

At the pinned LongCat 1.6 card revision above, `vocal_separator/download_checks.json:54` maps `MDX-Net Model: Kim Vocal 2` to `Kim_Vocal_2.onnx`. The model author's [`KimberleyJSN/melbandroformer` card at `ac9b0614ab3cd7f77219e18ba494dfd93956c348`](https://huggingface.co/KimberleyJSN/melbandroformer/blob/ac9b0614ab3cd7f77219e18ba494dfd93956c348/README.md#L2) says `license: mit`; no separate `LICENSE` file was present at that revision. In [issue #18](https://github.com/KimberleyJensen/Mel-Band-Roformer-Vocal-Model/issues/18#issuecomment-4296256618), the model author wrote on 2026-04-22: “that can apply to the Kim_Vocal_2 too, you are free to use these models and redistribute them in any way you like.” MIT is on the allowlist as stated by the card and confirmed by the author.

## LAM A2E and FLAME

The [`aigc3d/LAM_Audio2Expression` source at `02a703c3ea7d8e360eb43098eca85ee98a083529`](https://github.com/aigc3d/LAM_Audio2Expression/tree/02a703c3ea7d8e360eb43098eca85ee98a083529) has an Apache-2.0 `LICENSE`. Its `README.md:9` says its blendshapes were adapted to FLAME's facial topology; it does not name the FLAME edition.

The official [FLAME model licence page](https://flame.is.tue.mpg.de/modellicense.html), checked 2026-12-24, says:

- `:3` applies the academic model licence to FLAME 2017, 2019, 2020, 2023 and the 2020 Blender add-on; `:18-20` limits those editions to non-commercial scientific research, education, or art and prohibits other commercial use.
- `:75` says only FLAME 2023 Open has the separate Open Model License. `:87` identifies CC BY 4.0 and permits commercial use with conditions; `:92` lists additional use restrictions.

Because the LAM source does not identify which FLAME edition, its dependency terms cannot be determined from the reviewed files. This does not change the separate source-code licence or establish a licence for the external weight archive.

## MuseTalk and HDTF

- The weights repository [`TMElyralab/MuseTalk` at `b32b9e5e6dcb70f4c9206ca35d094a6e9eec5975`](https://huggingface.co/TMElyralab/MuseTalk/tree/b32b9e5e6dcb70f4c9206ca35d094a6e9eec5975) contains `LICENSE.txt`, whose first substantive line is MIT. Its pinned `README.md:259` says the trained model is available for commercial use.
- The code repository [`TMElyralab/MuseTalk` at `69963839c0cdb66f63a6530c98a329dc3015138b`](https://github.com/TMElyralab/MuseTalk/tree/69963839c0cdb66f63a6530c98a329dc3015138b) says its weights were trained on HDTF and a private dataset (`README.md:558`). It says the private set adds no separate permission requirement (`:560`), but `:561-563` says to confirm HDTF permissions and that commercial use of the weights needs confirmation with HDTF. `NOTICE:4` repeats the HDTF caveat.
- The [HDTF repository at `bbde889bbab954c9a9ebcabe9962885c29f2165e`](https://github.com/MRzzm/HDTF/tree/bbde889bbab954c9a9ebcabe9962885c29f2165e) states at `README.md:50` that the dataset is available under CC BY 4.0.

The HDTF repository's licence statement and MuseTalk's explicit request for confirmation are both recorded here; no legal conclusion is drawn from them. The private training dataset is not named in the reviewed MuseTalk files.

## Conclusion

Licence labels for code or weights do not resolve every data-source, output-use, or bundled-dependency question. No candidate is selected or declared ready for a product decision.
