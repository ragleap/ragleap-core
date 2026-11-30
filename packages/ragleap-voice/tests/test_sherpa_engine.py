import importlib.util
import pathlib
import struct
import sys
import types
import wave

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ragleap_voice import EngineError, EngineNotInstalledError, Request, UnsupportedFeatureError, engines  # noqa: E402
from ragleap_voice.sherpa_engine import INTERPRETER_ENV, LANGUAGES, MODEL, SCRIPT, make_sherpa_engine  # noqa: E402

LANG_LIST = ("hi", "ta", "te", "ml", "kn")
CALLS = []
LAST = {}


class FakeStream:
    def __init__(self):
        self.result = types.SimpleNamespace(text="")

    def accept_waveform(self, rate, samples):
        self.rate, self.samples = rate, samples


class FakeRec:
    def create_stream(self):
        return FakeStream()

    def decode_stream(self, s):
        LAST["rate"], LAST["samples"] = s.rate, s.samples
        s.result.text = " heard %d samples " % len(s.samples)


class FakeOffline:
    @classmethod
    def from_nemo_ctc(cls, **kw):
        CALLS.append(kw)
        return FakeRec()


@pytest.fixture
def worker(monkeypatch):
    del CALLS[:]
    LAST.clear()
    monkeypatch.setitem(sys.modules, "sherpa_onnx", types.SimpleNamespace(OfflineRecognizer=FakeOffline))
    spec = importlib.util.spec_from_file_location("sherpa_worker_under_test", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "model"
    d.mkdir()
    for n in ["indicconformer-tokens.txt"] + ["indicconformer-%s.int8.onnx" % l for l in LANG_LIST]:
        (d / n).write_bytes(b"x")
    return d


def write_wav(path, frames=16000, rate=16000, channels=1, width=2, values=None):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        if values is not None:
            w.writeframes(struct.pack("<%dh" % len(values), *values))
        else:
            w.writeframes(bytes(frames * channels * width))
    return path


def msg(tmp_path, wav, language="hi", **extra):
    req = {"kind": "stt", "language": language, "audio_path": str(wav), "options": {}, "timestamps": False}
    req.update(extra)
    return {"work_dir": str(tmp_path), "request": req}


def loaded(mod, folder):
    mod.load({"model_dirs": {MODEL: str(folder)}})
    return mod


def test_capabilities_and_not_registered():
    eng = make_sherpa_engine()
    caps = eng.capabilities
    assert eng.name == "sherpa" and eng.manifest_entries == (MODEL,)
    assert caps.kind == "stt" and caps.languages == LANGUAGES == set(LANG_LIST)
    assert caps.isolated is True and caps.hardware == frozenset({"cpu"}) and caps.detects_language is False
    assert all(i.name != "sherpa" for i in engines("stt"))


def test_unsupported_requests_are_refused_before_any_worker_starts():
    eng = make_sherpa_engine()
    for lang in ("en", None, "bn"):
        with pytest.raises(UnsupportedFeatureError):
            eng.run(Request(kind="stt", language=lang, audio=b"x"))
    with pytest.raises(UnsupportedFeatureError):
        eng.run(Request(kind="stt", language="hi", audio=b"x", timestamps=True))
    with pytest.raises(UnsupportedFeatureError):
        eng.run(Request(kind="stt", language="hi", audio=b"x", options={"beam": 5}))
    with pytest.raises(EngineError):
        eng.run(Request(kind="stt", language="hi", audio=b"x"))


def test_no_interpreter_set(monkeypatch):
    monkeypatch.delenv(INTERPRETER_ENV, raising=False)
    with pytest.raises(EngineNotInstalledError) as info:
        make_sherpa_engine().load({})
    assert INTERPRETER_ENV in str(info.value)


def test_engine_and_worker_agree_on_languages(worker):
    assert set(worker.LANGS) == set(LANGUAGES)
    assert worker.MODEL == MODEL and worker.ENV_NAME == INTERPRETER_ENV


def test_load_errors(worker, folder, monkeypatch):
    with pytest.raises(RuntimeError):
        worker.load({"model_dirs": {}})
    (folder / "indicconformer-ta.int8.onnx").unlink()
    with pytest.raises(RuntimeError) as info:
        loaded(worker, folder)
    assert "indicconformer-ta.int8.onnx" in str(info.value)
    monkeypatch.setitem(sys.modules, "sherpa_onnx", None)
    with pytest.raises(RuntimeError) as info:
        loaded(worker, folder)
    assert INTERPRETER_ENV in str(info.value)


def test_run_decodes_with_the_right_files(worker, folder, tmp_path):
    loaded(worker, folder)
    res = worker.run(msg(tmp_path, write_wav(tmp_path / "a.wav")))
    assert res["text"] == "heard 16000 samples" and res["language"] == "hi" and res["duration_s"] == 1.0
    assert any("CTC" in n for n in res["notes"])
    kw = CALLS[0]
    assert kw["model"] == str(folder / "indicconformer-hi.int8.onnx") and kw["tokens"] == str(folder / "indicconformer-tokens.txt")
    assert kw["decoding_method"] == "greedy_search" and 1 <= kw["num_threads"] <= 4
    assert LAST["rate"] == 16000


def test_one_language_model_at_a_time(worker, folder, tmp_path):
    loaded(worker, folder)
    wav = write_wav(tmp_path / "a.wav")
    for lang in ("hi", "hi", "ta", "hi"):
        worker.run(msg(tmp_path, wav, language=lang))
    assert [c["model"].rsplit("-", 1)[-1] for c in CALLS] == ["hi.int8.onnx", "ta.int8.onnx", "hi.int8.onnx"]


def test_worker_refusals(worker, folder, tmp_path):
    loaded(worker, folder)
    good = write_wav(tmp_path / "good.wav")
    bad = [msg(tmp_path, good, language="en"), msg(tmp_path, good, language=None), msg(tmp_path, good, options={"beam": 5}),
           msg(tmp_path, good, timestamps=True), msg(tmp_path, tmp_path / "missing.wav"),
           msg(tmp_path, write_wav(tmp_path / "stereo.wav", channels=2)),
           msg(tmp_path, write_wav(tmp_path / "rate.wav", rate=8000)),
           msg(tmp_path, write_wav(tmp_path / "w8.wav", width=1)),
           msg(tmp_path, write_wav(tmp_path / "long.wav", frames=int((worker.MAX_SECONDS + 1) * 16000))),
           msg(tmp_path, write_wav(tmp_path / "empty.wav", frames=0))]
    junk = tmp_path / "junk.wav"
    junk.write_bytes(b"not a wav file")
    bad.append(msg(tmp_path, junk))
    bad.append({"work_dir": str(tmp_path), "request": {"kind": "stt", "language": "hi", "options": {}}})
    for b in bad:
        with pytest.raises(ValueError):
            worker.run(b)
    assert CALLS == []


def test_run_before_load_and_after_close(worker, folder, tmp_path):
    wav = write_wav(tmp_path / "a.wav")
    with pytest.raises(RuntimeError):
        worker.run(msg(tmp_path, wav))
    loaded(worker, folder)
    worker.run(msg(tmp_path, wav))
    worker.close({})
    with pytest.raises(RuntimeError):
        worker.run(msg(tmp_path, wav))


def test_samples_are_scaled_to_floats(worker, folder, tmp_path):
    loaded(worker, folder)
    worker.run(msg(tmp_path, write_wav(tmp_path / "s.wav", values=[0, 16384, -32768])))
    assert list(LAST["samples"]) == [0.0, 0.5, -1.0]


def test_real_script_reports_a_missing_environment(tmp_path):
    if importlib.util.find_spec("sherpa_onnx") is not None:
        pytest.skip("sherpa_onnx is installed here")
    eng = make_sherpa_engine(interpreter=sys.executable, base_dir=str(tmp_path))
    with pytest.raises(EngineError) as info:
        eng.load({MODEL: tmp_path})
    assert INTERPRETER_ENV in str(info.value)
