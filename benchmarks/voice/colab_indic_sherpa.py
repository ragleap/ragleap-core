"""IndicConformer int8 sherpa-onnx packaging on five Indian languages (60 FLEURS clips each, CTC, CPU).

Reproduces the measurement in benchmarks/voice/README.md (section on the sherpa-onnx packaging). Run in Google Colab, pasted
into one cell; a CPU runtime is enough. No Hugging Face token is needed (the repository is public) and the script refuses to
start if a token variable exists. Downloads about 3.3 GiB, pinned to one repository revision, and prints the SHA-256 of every file.
The sherpa-onnx package is NOT pinned: its installed version is recorded in the summary file (meta.sherpa_onnx).
Same clip selection and scoring helpers as colab_multilang_comparison.py, so the figures are comparable with that script.
Results go to Google Drive (indic_sherpa/indic_sherpa_summary.json).
"""
import os, sys, subprocess, hashlib, csv, wave, pathlib, random, json, importlib.metadata as md
bad = [k for k in os.environ if "TOKEN" in k.upper() and k != "COLAB_JUPYTER_TOKEN"]
assert not bad, "token variable present: %s (delete it)" % bad
from google.colab import drive
drive.mount("/content/drive")
OUT = pathlib.Path("/content/drive/MyDrive/indic_sherpa"); OUT.mkdir(exist_ok=True)

def pip(*pk):
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pk], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-800:]
pip("sherpa-onnx", "datasets==3.6.0", "soundfile", "numpy",
    "git+https://github.com/ragleap/ragleap-core.git#subdirectory=packages/ragleap-voice")
import numpy as np, sherpa_onnx
from huggingface_hub import hf_hub_download, HfApi

REPO = "Docglasses-AI/indic-conformer-600m-sherpa-onnx-int8"
REV = "9fa6d9a76a863c4449935086f56155d3bc3994c1"
N = 60
LANGS = {"hi": "hi_in", "ta": "ta_in", "te": "te_in", "ml": "ml_in", "kn": "kn_in"}
ORIG_CTC = {"hi": 10.6, "ta": 29.0, "te": 21.8, "ml": 21.8, "kn": 16.1}   # original model, CTC, same 60 clips (README)
info = HfApi().model_info(REPO, revision=REV, files_metadata=True)
assert info.sha == REV
sizes = {s.rfilename: s.size for s in info.siblings}

mdir = pathlib.Path("/content/ic_sherpa"); mdir.mkdir(exist_ok=True)
files = ["indicconformer-tokens.txt"] + ["indicconformer-%s.int8.onnx" % l for l in LANGS]
hashes = {}
for f in files:
    p = hf_hub_download(REPO, f, revision=REV, local_dir=str(mdir))
    assert os.path.getsize(p) == sizes[f], (f, os.path.getsize(p), sizes[f])
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for c in iter(lambda: fh.read(1 << 22), b""): h.update(c)
    hashes[f] = {"bytes": os.path.getsize(p), "sha256": h.hexdigest()}
    print("%-34s %11d  %s" % (f, hashes[f]["bytes"], h.hexdigest()))

from datasets import load_dataset
root = pathlib.Path("/content/fleurs_multi"); root.mkdir(exist_ok=True)
rows = []
for code, cfg in LANGS.items():
    ds = load_dataset("google/fleurs", cfg, split="test", streaming=True, trust_remote_code=True)
    for i, ex in enumerate(ds):
        if i >= N: break
        a = ex["audio"]; assert a["sampling_rate"] == 16000
        name = "%s_%03d.wav" % (code, i)
        with wave.open(str(root / name), "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(16000)
            wf.writeframes((np.clip(a["array"], -1, 1) * 32767).astype("<i2").tobytes())
        rows.append(["%s_%03d" % (code, i), name, ex["transcription"], code, "CC-BY-4.0", "google/fleurs test, config " + cfg])
with open(root / "manifest.csv", "w", encoding="utf-8", newline="") as f:
    cw = csv.writer(f); cw.writerow(["id", "path", "reference", "language", "license", "source"]); cw.writerows(rows)
from ragleap_voice.bench import load_manifest, run_stt, summarize
items, problems = load_manifest(root / "manifest.csv"); assert not problems, problems
print("clips:", len(items))

def load_wav(path):
    with wave.open(path, "rb") as wf:
        assert wf.getframerate() == 16000 and wf.getnchannels() == 1 and wf.getsampwidth() == 2
        return np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2").astype("float32") / 32768.0

def ci(vals, B=2000, seed=0):
    rnd = random.Random(seed); n = len(vals); out = []
    for _ in range(B):
        smp = [vals[rnd.randrange(n)] for _ in range(n)]
        out.append(sum(e for e, _ in smp) / sum(m for _, m in smp))
    out.sort(); return out[int(0.025 * B)], out[int(0.975 * B)]

threads = os.cpu_count() or 2
summary = {}
for lang in LANGS:
    rec = sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
        model=str(mdir / ("indicconformer-%s.int8.onnx" % lang)), tokens=str(mdir / "indicconformer-tokens.txt"),
        num_threads=threads, decoding_method="greedy_search")
    def eng(path, l):
        s = rec.create_stream(); s.accept_waveform(16000, load_wav(path)); rec.decode_stream(s)
        return s.result.text.strip()
    its = [i for i in items if i.language == lang]
    eng(its[0].path, lang)  # warm-up
    rr = run_stt(eng, its)
    ok = [r for r in rr if not r["error"]]
    w = [(r["word_errors"], r["ref_words"]) for r in ok]; c = [(r["char_errors"], r["ref_chars"]) for r in ok]
    wl, wh = ci(w)
    wer = 100 * sum(e for e, _ in w) / sum(m for _, m in w)
    cer = 100 * sum(e for e, _ in c) / sum(m for _, m in c)
    durs = [wave.open(i.path).getnframes() / 16000 for i in its]
    try: rtf = summarize(rr)[lang]["rtf"]
    except Exception: rtf = None
    summary[lang] = dict(clips=len(ok), errors=len(rr) - len(ok), wer=round(wer, 1), wer_ci=[round(100 * wl, 1), round(100 * wh, 1)],
                         cer=round(cer, 1), orig_ctc_wer=ORIG_CTC[lang], max_clip_s=round(max(durs), 1), rtf=rtf, threads=threads)
    print(lang, json.dumps(summary[lang]))
    del rec

meta = dict(repo=REPO, revision=REV, sherpa_onnx=md.version("sherpa-onnx"), files=hashes, n=N, cpu=os.cpu_count(),
            dataset="google/fleurs test, first %d per language" % N)
(OUT / "indic_sherpa_summary.json").write_text(json.dumps(dict(meta=meta, summary=summary), indent=1))
print("saved to", OUT)
