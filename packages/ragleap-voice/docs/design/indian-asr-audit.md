# Indian-language speech recognition: audit of the IndicConformer routes (2026-11-29)

Status: notes, not a decision. Nothing here changes the manifest, the locks or the coverage data. Evidence tags: [read] read in a page or file, named; [measured] our own measurement (benchmarks/voice/README.md); [3rd] a third party's statement; [unread] not read.

## 1. Why

The Whisper engine declares no Indian language (hi 26.8, ta 49.3, te 73.9, kn 67.2, ml 111.4 word error on 60 read-speech clips, one run). indic-conformer-600m-multilingual measured far lower on the same clips (RNNT: hi 10.2, ta 27.5, te 21.4, ml 20.8, kn 16.5; CTC: hi 10.6, ta 29.0, te 21.8, ml 21.8, kn 16.1) [measured, one run]. It is not eligible as a default today. This note records why, and which route might be.

## 2. The original repository (ai4bharat/indic-conformer-600m-multilingual, pinned revision 2a77d305038dfc502fd9464e7d028b90381976cb)

- Gated: the file list and sizes are readable without an account (404 files, about 2.4 GiB); file contents are not [read].
- Formats [read: names only]: ONNX files and raw tensor files under assets/, plus assets/preprocessor.ts (a TorchScript file, which uses pickle internally, so it counts as pickle-capable under the manifest rules). No .pt, .bin or .ckpt file.
- Three Python files (model_onnx.py, model_onnx_1b_batched_rnnt.py, model_ts.py) are what trust_remote_code runs. [unread]: what they import, whether they download anything, where the preprocessing lives.
- Licence: the public README header says mit and the upstream organisation's GitHub page says MIT [read]. The repository's own LICENSE file and the gated card are [unread]. Training-data rights are not stated in anything read.
- Conclusion: not eligible as a default (remote code, gated, no lock, a pickle-capable file). The manifest comment already says so.

## 3. The sherpa-onnx packaging (Docglasses-AI/indic-conformer-600m-sherpa-onnx-int8, revision 9fa6d9a76a863c4449935086f56155d3bc3994c1)

[read: file list, card] 22 languages, one int8 .onnx file per language (658,569,148 or 658,569,149 bytes each, about 14 GiB in all) and one shared indicconformer-tokens.txt. Only .onnx and .txt files: no Python and no pickle-capable file. CTC decoding only. The card says: encoder and CTC head merged into one graph, a constant mask that sets every token outside the chosen language to minus infinity, the metadata the sherpa-onnx loader expects, int8 weights taken from abid1010/indic-conformer-600m-onnx. Usage on the card is through the sherpa_onnx package.

Provenance chain: original, then abid1010/indic-conformer-600m-onnx ([unread]), then the packaging above, then copies (nikh360pro/capsbro-indic-conformer, revision 5829e01c64bd3f660d0a08d9e3a65c62327356b6, 8 languages, no Hindi, files copied unchanged per its card). No step names a revision of the original. Two conversions sit between the original and the files that would be pinned.

Licence [read]: the copy's LICENSE file is the standard MIT text with the upstream organisation as copyright holder; the cards and API tags say mit. These are third-party copies of the text, not the original repository's file.

## 4. What is not known

- Accuracy of the int8, CTC-only, per-language-masked graphs: never measured by us. The figures in section 1 are for the original.
- Whether the graphs include the log-mel front end or the caller must supply it (sherpa_onnx does; our own onnxruntime path would need to).
- The content and licence of abid1010/indic-conformer-600m-onnx; the original LICENSE; training-data rights.
- Behaviour on audio longer than about 15 to 18 s: one third party reports dropped words on continuous speech longer than about 18 s [3rd]. Not measured by us.
- A newer model from another organisation (bodhan-ai/indic-transcribe-core) is described on the original README as better and covering 25 languages. That is the model owner's claim; its licence and files are [unread].

## 5. Possible next steps (plan, not done)

1. Measure the per-language int8 CTC files for hi, ta, te, ml and kn on the same 60 FLEURS clips per language, same normaliser, and compare with the figures in section 1.
2. If acceptable: a manifest entry and lock (protected files), a read of the abid1010 repository and its licence, and a worker design (the sherpa_onnx package as an optional extra or an isolated worker; the core stays standard library only).
3. Read bodhan-ai/indic-transcribe-core the same way.
4. Until then the Whisper engine keeps declaring no Indian language, and no claim is made that any route here is better than another product.


## 6. Measurement of the sherpa-onnx packaging (2026-11-30)

[measured, one run] benchmarks/voice/README.md has the figures (script colab_indic_sherpa.py): on the first 60 FLEURS test clips per language, word error hi 12.9, ta 30.1, te 23.6, ml 24.3, kn 16.1, against 10.6, 29.0, 21.8, 21.8, 16.1 for the original model with CTC decoding and 26.8 to 111.4 for Whisper large-v3. The int8 files used are listed there with their SHA-256 and sizes (a lock still has to be made). Still [unread]: the intermediate conversion repository (the card names two similar repository names), the original LICENSE file, training-data rights. Still [unmeasured]: noise, telephone audio, long recordings, the other 17 languages. Not decided: the worker design, and whether the sherpa_onnx package is an extra or lives only in an isolated worker environment.
