"""Decodes 300 FLEURS clips (60 each for hi, ta, te, ml, kn) through the sherpa-onnx engine and worker on a laptop CPU.

Reproduces the section "IndicConformer int8 through the sherpa-onnx engine and worker on a laptop CPU" of benchmarks/voice/README.md.
Not a Colab script. Needs: ragleap-voice from main on the path (PYTHONPATH=packages/ragleap-voice/src), the environment variable
RAGLEAP_VOICE_HOME pointing at a cache into which `models pull indic-conformer-sherpa-int8 --allow-unverified` has put the model,
a second Python environment with the sherpa-onnx package (the run recorded used version 2.0.3) at ~/rvt/sherpa_env, and the clips
and manifest.csv in ~/rvt/fleurs_sherpa (the same first 60 FLEURS test clips per language as colab_indic_sherpa.py builds).
The paths are the ones of the machine of the recorded run; change them for another machine.
Writes ~/rvt/sherpa_run/results.json, including the text of every clip.
"""
import os, sys, time, json, random, wave, pathlib, subprocess
from ragleap_voice import Request
from ragleap_voice.bench import load_manifest, run_stt
from ragleap_voice.sherpa_engine import make_sherpa_engine, MODEL

HOME = pathlib.Path(os.environ["RAGLEAP_VOICE_HOME"])
REV = "9fa6d9a76a863c4449935086f56155d3bc3994c1"
folder = HOME / "models" / MODEL / REV
SPY = os.path.expanduser("~/rvt/sherpa_env/bin/python")
WORK = pathlib.Path(os.path.expanduser("~/rvt/sherpa_run")); WORK.mkdir(exist_ok=True)
COLAB = {"hi": 12.9, "ta": 30.1, "te": 23.6, "ml": 24.3, "kn": 16.1}
ver = subprocess.run([SPY, "-c", "import importlib.metadata as m; print(m.version('sherpa-onnx'))"], capture_output=True, text=True).stdout.strip()
print("sherpa-onnx in the worker environment:", ver)
items, problems = load_manifest(pathlib.Path(os.path.expanduser("~/rvt/fleurs_sherpa/manifest.csv")))
assert not problems, problems
print("clips:", len(items))

eng = make_sherpa_engine(interpreter=SPY, base_dir=str(WORK))
t0 = time.perf_counter()
eng.load({MODEL: folder})
print("worker start (no model file loaded yet): %.1f s" % (time.perf_counter() - t0))
pid = eng._worker._proc.pid

def peak_mib():
    try:
        for line in open("/proc/%d/status" % pid):
            if line.startswith("VmHWM"):
                return round(int(line.split()[1]) / 1024)
    except OSError:
        return None

def ci(vals, B=2000, seed=0):
    rnd = random.Random(seed); n = len(vals); out = []
    for _ in range(B):
        smp = [vals[rnd.randrange(n)] for _ in range(n)]
        out.append(sum(e for e, _ in smp) / sum(m for _, m in smp))
    out.sort(); return out[int(0.025 * B)], out[int(0.975 * B)]

hyps, summary = {}, {}
for lang in ("hi", "ta", "te", "ml", "kn"):
    its = [i for i in items if i.language == lang]
    times = []
    def fn(path, l):
        data = open(path, "rb").read()
        t = time.perf_counter()
        res = eng.run(Request(kind="stt", language=l, audio=data))
        times.append(time.perf_counter() - t)
        hyps[os.path.basename(path)] = res.text
        return res.text or ""
    rr = run_stt(fn, its)
    ok = [r for r in rr if not r["error"]]
    errs = [r["error"] for r in rr if r["error"]]
    w = [(r["word_errors"], r["ref_words"]) for r in ok]; c = [(r["char_errors"], r["ref_chars"]) for r in ok]
    wl, wh = ci(w)
    wer = 100 * sum(e for e, _ in w) / sum(m for _, m in w)
    cer = 100 * sum(e for e, _ in c) / sum(m for _, m in c)
    durs = [wave.open(i.path).getnframes() / 16000 for i in its]
    n = min(len(times), len(durs))
    rtf_warm = sum(times[1:n]) / sum(durs[1:n]) if n > 1 else None
    summary[lang] = dict(clips=len(ok), errors=len(errs), first_error=(str(errs[0])[:160] if errs else None),
                         wer=round(wer, 1), wer_ci=[round(100 * wl, 1), round(100 * wh, 1)], cer=round(cer, 1),
                         colab_wer=COLAB[lang], first_call_s=round(times[0], 1) if times else None,
                         rtf_warm=round(rtf_warm, 2) if rtf_warm else None, worker_peak_mib=peak_mib())
    print(lang, json.dumps(summary[lang]))
eng.close()
meta = dict(sherpa_onnx=ver, revision=REV, cpu_threads=os.cpu_count(), n=60)
(WORK / "results.json").write_text(json.dumps(dict(meta=meta, summary=summary, hypotheses=hyps), ensure_ascii=False, indent=1))
print("saved", WORK / "results.json")
