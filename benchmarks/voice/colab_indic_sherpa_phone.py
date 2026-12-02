"""IndicConformer int8 (sherpa-onnx packaging): the simulated telephone path split into its parts, Hindi and Tamil, 30 FLEURS clips each, CPU.

Reproduces the section "IndicConformer int8 (sherpa-onnx): the telephone codec and the resampler separated from the noise" of
benchmarks/voice/README.md. Run in Google Colab (a CPU runtime is enough; ffmpeg must be present), pasted into one cell. No Hugging Face
token is needed and the script refuses to start if a token variable exists. Pins sherpa-onnx 2.0.3 and one repository revision, and
checks the SHA-256 of the three files it downloads against the lock of the manifest entry. Clip selection, babble, mixing, level fix and
the ffmpeg telephone path are as in colab_indic_sherpa_noise.py. Conditions: clean and phone_babble10 (controls: they must reproduce the
earlier run), phone_clean (clean clips through the ffmpeg path), and phone_clean_ours and phone_babble10_ours (the same paths built with
the voice package's own down2, ulaw_encode, ulaw_decode and up2 instead of ffmpeg). Our float to 16-bit conversion is round(x * 32767).
Results go to Google Drive (indic_sherpa_phone/phone_clips.csv and phone_summary.json).
"""
import os, sys, subprocess, hashlib, csv, json, random, pathlib, array, importlib.metadata as md
bad = [k for k in os.environ if "TOKEN" in k.upper() and k != "COLAB_JUPYTER_TOKEN"]
assert not bad, "token variable present: %s (delete it)" % bad
from google.colab import drive
drive.mount("/content/drive")
OUT = pathlib.Path("/content/drive/MyDrive/indic_sherpa_phone"); OUT.mkdir(exist_ok=True)

def sh(cmd):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True); return r.returncode, r.stdout + r.stderr
rc, o = sh("ffmpeg -version | head -1"); assert rc == 0, "ffmpeg missing"; print(o.strip())
def pip(*pk):
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pk], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-800:]
pip("sherpa-onnx==2.0.3", "datasets==3.6.0", "soundfile", "librosa", "numpy",
    "git+https://github.com/ragleap/ragleap-core.git#subdirectory=packages/ragleap-voice")
import numpy as np, soundfile as sf, sherpa_onnx
from huggingface_hub import hf_hub_download
from ragleap_voice.bench.metrics import normalize
from ragleap_voice.audio import down2, up2, ulaw_encode, ulaw_decode

REPO = "Docglasses-AI/indic-conformer-600m-sherpa-onnx-int8"
REV = "9fa6d9a76a863c4449935086f56155d3bc3994c1"
LOCK = {"indicconformer-tokens.txt": "d4130fcac3d8300b5c225070b01a23487087835465b6898ea5ebf7023e7e55b4",
        "indicconformer-hi.int8.onnx": "e7d10ea05377022004fb548c3d59bc0c114bd62276f0190410c0da64e16d4930",
        "indicconformer-ta.int8.onnx": "89773ffd03c20f150ec28406d8fb7e21a6a2017fa7d994eec03521dda85c65a7"}
mdir = pathlib.Path("/content/ic_sherpa"); mdir.mkdir(exist_ok=True)
for f, want in LOCK.items():
    p = hf_hub_download(REPO, f, revision=REV, local_dir=str(mdir))
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for c in iter(lambda: fh.read(1 << 22), b""): h.update(c)
    assert h.hexdigest() == want, ("HASH MISMATCH", f)
    print("ok", f)

from datasets import load_dataset
LANGS = {"hi": "hi_in", "ta": "ta_in"}
N, NB = 30, 30
clips, pool = {}, {}
for code, cfg in LANGS.items():
    ds = load_dataset("google/fleurs", cfg, split="test", streaming=True, trust_remote_code=True); arr = []
    for i, ex in enumerate(ds):
        if i >= N + NB: break
        assert ex["audio"]["sampling_rate"] == 16000
        arr.append((np.asarray(ex["audio"]["array"], dtype="float32"), ex["transcription"]))
    clips[code], pool[code] = arr[:N], [a for a, _ in arr[N:]]
def rms(x): return float(np.sqrt(np.mean(x ** 2)) + 1e-12)
def crop(x, n, rng):
    if len(x) < n: x = np.tile(x, int(np.ceil(n / len(x))))
    s = int(rng.integers(0, len(x) - n + 1)); return x[s:s + n]
def babble(n, lang, rng): return sum(crop(pool[lang][int(rng.integers(0, len(pool[lang])))], n, rng) / rms(pool[lang][0]) for _ in range(4)).astype("float32")
def mix(sig, noise, snr_db): return np.clip(sig + noise * (rms(sig) / rms(noise) / (10 ** (snr_db / 20))), -1, 1).astype("float32")
def telephone(x):  # ffmpeg path, unchanged
    os.makedirs("/tmp/ph", exist_ok=True); sf.write("/tmp/ph/a.wav", x, 16000, subtype="PCM_16")
    for cmd in ("ffmpeg -y -loglevel error -i /tmp/ph/a.wav -ar 8000 -ac 1 -c:a pcm_mulaw /tmp/ph/b.wav", "ffmpeg -y -loglevel error -i /tmp/ph/b.wav -ar 16000 -ac 1 -c:a pcm_s16le /tmp/ph/c.wav"):
        rc, o = sh(cmd); assert rc == 0, "ffmpeg failed: " + o[-200:]
    return sf.read("/tmp/ph/c.wav", dtype="float32")[0]
def telephone_ours(x):  # the voice package's own helpers: down2, mu-law encode and decode, up2
    pcm = array.array("h", np.clip(np.round(np.asarray(x) * 32767), -32768, 32767).astype("<i2").tolist())
    out = up2(ulaw_decode(ulaw_encode(down2(pcm))))
    return (np.asarray(out, dtype="float32") / 32768.0)[:len(x)]
def level(x): return np.clip(x * min((10 ** (-23 / 20)) / rms(x), 0.95 / max(float(np.abs(x).max()), 1e-9)), -1, 1).astype("float32")
COND = ["clean", "phone_babble10", "phone_clean", "phone_clean_ours", "phone_babble10_ours"]
def make(lang, cond, i, a):
    rng = np.random.default_rng(1234 + i)
    if cond == "clean": x = a
    elif cond == "phone_babble10": x = telephone(mix(a, babble(len(a), lang, rng), 10))
    elif cond == "phone_clean": x = telephone(a)
    elif cond == "phone_clean_ours": x = telephone_ours(a)
    else: x = telephone_ours(mix(a, babble(len(a), lang, rng), 10))
    return level(x)
def prep(x):
    n = normalize(x); return " ".join(n) if isinstance(n, (list, tuple)) else n
def ed(a, b):
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1): cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]
def rate(pc, idx): return sum(pc[i][0] for i in idx) / max(1, sum(pc[i][1] for i in idx))
def boot(a, b=None, B=2000):
    rnd = random.Random(1234); n = len(a); out = []
    for _ in range(B):
        idx = [rnd.randrange(n) for _ in range(n)]
        out.append(rate(a, idx) - (rate(b, idx) if b else 0))
    out.sort(); return out[int(0.025 * B)], out[int(0.975 * B)]

PREV = {("hi", "clean"): 11.3, ("hi", "phone_babble10"): 26.5, ("ta", "clean"): 30.0, ("ta", "phone_babble10"): 46.4}  # the earlier run
rows, summary = [], {}
threads = os.cpu_count() or 2
for lang in LANGS:
    rec = sherpa_onnx.OfflineRecognizer.from_nemo_ctc(model=str(mdir / ("indicconformer-%s.int8.onnx" % lang)),
        tokens=str(mdir / "indicconformer-tokens.txt"), num_threads=threads, decoding_method="greedy_search")
    per = {}
    for cond in COND:
        pc, empty = [], 0
        for i, (a, ref) in enumerate(clips[lang]):
            x = make(lang, cond, i, a)
            s = rec.create_stream(); s.accept_waveform(16000, x); rec.decode_stream(s)
            hyp = s.result.text.strip(); r, h = prep(ref), prep(hyp)
            pc.append((ed(r.split(), h.split()), len(r.split()))); empty += (not hyp)
            rows.append([lang, cond, i, ref, hyp, pc[-1][0], pc[-1][1]])
        per[cond] = pc
        w = 100 * rate(pc, range(len(pc))); lo, hi = boot(pc)
        extra = " | earlier run %.1f" % PREV[(lang, cond)] if (lang, cond) in PREV else ""
        print("%s %-20s WER %5.1f [%5.1f, %5.1f] | empty %d%s" % (lang, cond, w, 100 * lo, 100 * hi, empty, extra))
        summary["%s_%s" % (lang, cond)] = dict(wer=round(w, 1), ci=[round(100 * lo, 1), round(100 * hi, 1)], empty=empty)
    for a_, b_ in (("phone_clean", "clean"), ("phone_clean_ours", "phone_clean"), ("phone_babble10_ours", "phone_babble10")):
        d = 100 * (rate(per[a_], range(30)) - rate(per[b_], range(30))); lo, hi = boot(per[a_], per[b_])
        print("%s  %s minus %s: %+.1f [%+.1f, %+.1f]" % (lang, a_, b_, d, 100 * lo, 100 * hi))
    del rec
with open(OUT / "phone_clips.csv", "w", encoding="utf-8", newline="") as f:
    cw = csv.writer(f, lineterminator="\n"); cw.writerow(["lang", "cond", "clip", "ref", "hyp", "we", "wn"]); cw.writerows(rows)
(OUT / "phone_summary.json").write_text(json.dumps(dict(sherpa_onnx=md.version("sherpa-onnx"), revision=REV, threads=threads, summary=summary), indent=1))
print("saved to", OUT)
