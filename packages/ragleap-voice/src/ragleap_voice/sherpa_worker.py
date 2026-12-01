"""Worker script of the sherpa-onnx IndicConformer engine (docs/design/indian-asr-worker.md). Run by the user's own Python environment.

That environment needs the sherpa-onnx package (not covered by the lock files; its version is not pinned by us). The script reads
only the verified model folder it is given and holds the model file of one language in memory at a time. Standard library only apart from
that package, which is imported inside load.
"""
import importlib.util
import os
import sys
import wave
from array import array

MODEL = "indic-conformer-sherpa-int8"
ENV_NAME = "RAGLEAP_VOICE_SHERPA_PYTHON"
LANGS = ("hi", "ta", "te", "ml", "kn")
TOKENS = "indicconformer-tokens.txt"
RATE = 16000
MAX_SECONDS = 35.0  # a starting value just above the longest clip decoded in the one measured run (32.8 s); not a finding
THREADS = 4
_state = {}


def _file(lang):
    return "indicconformer-%s.int8.onnx" % lang


def load(msg):
    try:
        import sherpa_onnx
    except ImportError as exc:
        raise RuntimeError("the worker environment lacks the sherpa-onnx package (%s). Install it into the environment "
                           "named by %s." % (exc, ENV_NAME))
    root = (msg.get("model_dirs") or {}).get(MODEL)
    if not root:
        raise RuntimeError("the folder of %s is needed." % MODEL)
    missing = [n for n in [TOKENS] + [_file(l) for l in LANGS] if not os.path.isfile(os.path.join(root, n))]
    if missing:
        raise RuntimeError("the model folder lacks: %s." % ", ".join(missing))
    _state.clear()
    _state.update(mod=sherpa_onnx, root=root, threads=max(1, min(THREADS, os.cpu_count() or 1)))
    return {}


def _recognizer(lang):
    if _state.get("lang") != lang:
        _state.pop("rec", None)  # drop the old model file first: one at a time
        _state.pop("lang", None)
        root = _state["root"]
        _state["rec"] = _state["mod"].OfflineRecognizer.from_nemo_ctc(
            model=os.path.join(root, _file(lang)), tokens=os.path.join(root, TOKENS),
            num_threads=_state["threads"], decoding_method="greedy_search")
        _state["lang"] = lang
    return _state["rec"]


def _read(path):
    if not isinstance(path, str) or not path:
        raise ValueError("the request has no audio file")
    try:
        with wave.open(path, "rb") as w:
            channels, width, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            if (channels, width, rate) != (1, 2, RATE):
                raise ValueError("the audio must be mono 16-bit PCM at %d Hz; got %d channel(s), %d-bit, %d Hz"
                                 % (RATE, channels, width * 8, rate))
            if frames == 0:
                raise ValueError("the audio has no frames")
            seconds = frames / float(rate)
            if seconds > MAX_SECONDS:
                raise ValueError("the audio is %.1f s long; the limit is %g s (not measured beyond 32.8 s)" % (seconds, MAX_SECONDS))
            raw = w.readframes(frames)
    except (wave.Error, EOFError, OSError) as exc:
        raise ValueError("cannot read the audio file (%s)" % exc)
    a = array("h")
    a.frombytes(raw)
    if sys.byteorder == "big":
        a.byteswap()
    return [v / 32768.0 for v in a], seconds


def run(msg):
    if not _state:
        raise RuntimeError("the model is not loaded.")
    req = msg["request"]
    lang = req.get("language")
    if lang not in LANGS:
        raise ValueError("language must be one of: %s" % ", ".join(sorted(LANGS)))
    options = req.get("options") or {}
    if options:
        raise ValueError("unsupported option(s): %s (this engine has none)" % ", ".join(sorted(options)))
    if req.get("timestamps"):
        raise ValueError("timestamps are not supported")
    samples, seconds = _read(req.get("audio_path"))
    rec = _recognizer(lang)
    stream = rec.create_stream()
    stream.accept_waveform(RATE, samples)
    rec.decode_stream(stream)
    text = str(stream.result.text).strip()
    return {"text": text, "language": lang, "duration_s": seconds,
            "notes": ["CTC decoding with int8 files; one run on 60 read-speech clips per language is all that was measured.",
                      "the origin of the model files is not verified (docs/design/indian-asr-audit.md); no voice-activity gate was run.",
                      "other audio (noise, telephone, long recordings) can behave differently; %d thread(s)." % _state["threads"]]}


def close(msg):
    _state.clear()


def _runtime():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worker_runtime.py")
    spec = importlib.util.spec_from_file_location("worker_runtime", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


if __name__ == "__main__":
    # the package folder holds modules (api, cache, coverage, ...) that could shadow libraries in this environment
    _here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or os.getcwd()) != _here]
    _runtime().serve({"load": load, "run": run, "close": close})
