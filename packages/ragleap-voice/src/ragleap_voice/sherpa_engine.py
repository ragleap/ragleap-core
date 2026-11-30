"""The sherpa-onnx packaging of IndicConformer as an isolated worker engine (docs/design/indian-asr-worker.md). Standard library only.

The engine runs sherpa_worker.py in the Python environment named by RAGLEAP_VOICE_SHERPA_PYTHON. The core never installs that
environment (it needs the sherpa-onnx package, which no lock file covers). The model folder is verified before the worker sees it.
Not registered by importing this module and not exported: build it with make_sherpa_engine() and register it yourself. It must not
be registered by default: engine="auto" would pick it for hi, ta, te, ml and kn and then refuse the unverified model.
Hindi, Tamil, Telugu, Malayalam and Kannada only, a language is required, text only, CPU only (only a CPU was measured).
"""
import pathlib

from .engine import Capabilities
from .errors import UnsupportedFeatureError
from .worker import WorkerEngine

MODEL = "indic-conformer-sherpa-int8"
LANGUAGES = frozenset({"hi", "ta", "te", "ml", "kn"})
INTERPRETER_ENV = "RAGLEAP_VOICE_SHERPA_PYTHON"
SCRIPT = pathlib.Path(__file__).with_name("sherpa_worker.py")


class SherpaEngine(WorkerEngine):
    # Checked here before a worker is started. The worker script checks the same things (a test compares the languages).
    def run(self, request):
        if request.language not in LANGUAGES:
            raise UnsupportedFeatureError("the sherpa-onnx engine needs language hi, ta, te, ml or kn.",
                                          hint="pass language= with one of: hi, kn, ml, ta, te.")
        if request.timestamps:
            raise UnsupportedFeatureError("the sherpa-onnx engine returns text only; timestamps are not supported.")
        if request.options:
            raise UnsupportedFeatureError("the sherpa-onnx engine has no options.")
        return super().run(request)


def make_sherpa_engine(**kw):
    caps = Capabilities(kind="stt", languages=LANGUAGES, hardware=frozenset({"cpu"}), isolated=True)
    kw.setdefault("interpreter_env", INTERPRETER_ENV)
    return SherpaEngine("sherpa", (MODEL,), caps, str(SCRIPT), **kw)
