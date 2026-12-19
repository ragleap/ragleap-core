#!/usr/bin/env python3
"""Time from the end of the audio to the returned text, isolated sherpa worker, CPU.

Measures the wall time of one engine.run() call on the sherpa-onnx engine of
packages/ragleap-voice (sherpa_engine.py, sherpa_worker.py), by clip length,
for the first call of a fresh worker and for warm calls. One language per run.
The engine is batch only: the whole clip is handed over when the audio ends,
so the timed span is the end of the audio to the text. It covers the WAV file
write, the JSON round trip, the worker's WAV read and the decode. It does not
include any end-of-speech detection.

Inputs: FLEURS test clips (CC-BY-4.0) read from google/fleurs at the revision
pinned in cpu_speech_benchmark.py, joined in order in memory and cut to exact
lengths. Nothing is written to the repository except the timing JSON, which
holds opaque FLEURS ids, timings and character counts only: no audio, no text.

Needs, outside the repository:
  - the model pulled and verified:
      RAGLEAP_VOICE_HOME=<cache> PYTHONPATH=packages/ragleap-voice/src \\
        python -m ragleap_voice models pull indic-conformer-sherpa-int8 --allow-unverified
    (all five language files, about 3.3 GB: the worker checks all five at load)
  - a worker environment with sherpa-onnx, named by --worker-python or
    RAGLEAP_VOICE_SHERPA_PYTHON.

Run from the repository root (see benchmarks/voice/README.md for the exact
command of the recorded run):

  RAGLEAP_VOICE_HOME=<cache> PYTHONPATH=packages/ragleap-voice/src \\
  uv run --no-project --python 3.11 \\
    --with datasets==3.6.0 --with numpy==2.4.6 --with soundfile==0.14.0 \\
    --with huggingface-hub==2.7.0 \\
    benchmarks/voice/sherpa_worker_latency.py --language hi \\
    --worker-python <env>/bin/python --work-dir <cache>/work \\
    --output benchmarks/voice/sherpa_worker_latency_hi_results.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import os
import pathlib
import platform
import random
import re
import statistics
import subprocess
import sys
import time
import wave
from typing import Any

try:
    from benchmarks.voice.cpu_speech_benchmark import (
        FLEURS_LICENSE,
        FLEURS_REPO,
        FLEURS_REVISION,
        FLEURS_SPLIT,
        SAMPLE_RATE,
        _audio_examples,
        _license_values,
        _package_versions,
    )
except ImportError:  # run as a script: benchmarks/voice is on sys.path
    from cpu_speech_benchmark import (
        FLEURS_LICENSE,
        FLEURS_REPO,
        FLEURS_REVISION,
        FLEURS_SPLIT,
        SAMPLE_RATE,
        _audio_examples,
        _license_values,
        _package_versions,
    )

FLEURS_CONFIGS = {
    "hi": "hi_in",
    "ta": "ta_in",
    "te": "te_in",
    "ml": "ml_in",
    "kn": "kn_in",
}
LENGTHS_S = (3, 6, 10, 20, 30)
INPUTS_PER_LENGTH = 5
FIRST_CALL_REPEATS = 3
WARM_REPEATS = 3
SEED = 2089
SOURCE_CLIPS = 40
REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
LOCK_PATH = (
    REPO_ROOT
    / "packages"
    / "ragleap-voice"
    / "locks"
    / "indic-conformer-sherpa-int8.json"
)
THREADS_NOTE = re.compile(r"(\d+) thread\(s\)")


def plan_cuts(
    total_samples: int, lengths_s, per_length: int, rate: int
) -> list[dict[str, int]]:
    """Consecutive, non-overlapping cuts: input k of every length, then input k + 1."""
    cuts, start = [], 0
    for index in range(per_length):
        for length in lengths_s:
            end = start + int(length * rate)
            if end > total_samples:
                raise ValueError("not enough audio: need more source clips")
            cuts.append(
                {"length_s": length, "index": index, "start": start, "end": end}
            )
            start = end
    return cuts


def summarize(rows: list[dict[str, Any]]) -> dict[str, dict[str, float | int]]:
    """Median, min and max seconds per clip length."""
    by_length: dict[int, list[float]] = {}
    for row in rows:
        seconds = float(row["seconds"])
        if not seconds >= 0:
            raise ValueError("seconds must be a non-negative number")
        by_length.setdefault(int(row["length_s"]), []).append(seconds)
    if not by_length:
        raise ValueError("at least one row is required")
    return {
        str(length): {
            "n": len(values),
            "median_s": round(statistics.median(values), 4),
            "min_s": round(min(values), 4),
            "max_s": round(max(values), 4),
            "median_per_audio_second": round(statistics.median(values) / length, 4),
        }
        for length, values in sorted(by_length.items())
    }


def validate_report(report: dict[str, Any]) -> None:
    """Fail before writing an incomplete measurement."""
    required = {
        "schema_version",
        "status",
        "hardware",
        "software",
        "dataset",
        "model",
        "load_average",
        "results",
    }
    missing = required - report.keys()
    if missing:
        raise ValueError("report missing required keys: " + ", ".join(sorted(missing)))
    if report["schema_version"] != 1 or report["status"] != "completed":
        raise ValueError("unsupported report schema or incomplete benchmark")
    results = report["results"]
    for key in ("first_call", "warm"):
        rows = results.get(key)
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"report must contain {key} rows")
        if any(int(row.get("text_characters", 0)) < 1 for row in rows):
            raise ValueError("an empty decode is not a valid measurement")


def wav_bytes(samples) -> bytes:
    import numpy as np

    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm)
    return buf.getvalue()


def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, timeout=30, check=True
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return f"unavailable ({type(exc).__name__})"


def _sysctl(name: str) -> str:
    return _run(["sysctl", "-n", name])


def machine_info() -> dict[str, Any]:
    info: dict[str, Any] = {
        "platform": platform.platform(),
        "logical_cpus": os.cpu_count(),
    }
    if sys.platform == "darwin":
        memsize = _sysctl("hw.memsize")
        info.update(
            cpu_model=_sysctl("machdep.cpu.brand_string"),
            performance_cores=_sysctl("hw.perflevel0.physicalcpu"),
            efficiency_cores=_sysctl("hw.perflevel1.physicalcpu"),
            memory_gib=round(int(memsize) / 2**30, 1) if memsize.isdigit() else memsize,
            os_version=_sysctl("kern.osproductversion"),
        )
    else:
        info["cpu_model"] = platform.processor() or platform.machine()
    return info


def load_snapshot(label: str) -> dict[str, Any]:
    one, five, fifteen = os.getloadavg()
    return {
        "at": label,
        "one_min": round(one, 2),
        "five_min": round(five, 2),
        "fifteen_min": round(fifteen, 2),
        "uptime": _run(["uptime"]),
    }


def worker_software(python: str) -> dict[str, str]:
    code = (
        "import platform, importlib.metadata as m; "
        "print(platform.python_version()); print(m.version('sherpa-onnx'))"
    )
    out = _run([python, "-I", "-c", code]).splitlines()
    if len(out) != 2:
        raise RuntimeError(f"cannot read the worker environment: {out}")
    return {"python": out[0], "sherpa-onnx": out[1]}


def verified_model_dir() -> tuple[pathlib.Path, str]:
    from ragleap_voice.cache import model_dir
    from ragleap_voice.locks import load_lock, lock_digest, validate_lock, verify_dir
    from ragleap_voice.sherpa_engine import MODEL

    lock = load_lock(LOCK_PATH)
    problems = validate_lock(lock, name=MODEL)
    folder = model_dir(MODEL, lock["revision"])
    problems = problems or verify_dir(lock, folder)
    if problems:
        raise RuntimeError(f"model folder does not match its lock: {problems[:3]}")
    return folder, lock_digest(lock)


def check_dataset_license() -> list[str]:
    from huggingface_hub import HfApi

    card = (
        HfApi()
        .dataset_info(FLEURS_REPO, revision=FLEURS_REVISION, token=False)
        .card_data
    )
    licenses = _license_values(card)
    if FLEURS_LICENSE not in licenses:
        raise RuntimeError(f"FLEURS license changed or missing: {licenses}")
    return licenses


def build_inputs(language: str) -> tuple[list[dict[str, Any]], list[str], float]:
    import numpy as np

    clips, load_seconds = _audio_examples(SOURCE_CLIPS, config=FLEURS_CONFIGS[language])
    joined = np.concatenate([clip["audio"] for clip in clips])
    cuts = plan_cuts(len(joined), LENGTHS_S, INPUTS_PER_LENGTH, SAMPLE_RATE)
    inputs = [
        dict(cut, wav=wav_bytes(joined[cut["start"] : cut["end"]])) for cut in cuts
    ]
    return inputs, [clip["clip_id"] for clip in clips], load_seconds


def timed_run(
    engine, language: str, item: dict[str, Any]
) -> tuple[float, int, int | None]:
    from ragleap_voice import Request

    request = Request(kind="stt", language=language, audio=item["wav"])
    started = time.perf_counter()
    result = engine.run(request)
    seconds = time.perf_counter() - started
    text = result.text or ""
    if not text.strip():
        raise RuntimeError(
            f"empty decode for a {item['length_s']} s input (index {item['index']})"
        )
    threads = next(
        (int(m.group(1)) for n in result.notes if (m := THREADS_NOTE.search(n))), None
    )
    return seconds, len(text), threads


def _assert_gone(pid: int) -> None:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return
    raise RuntimeError(f"worker process {pid} is still running after close()")


def fresh_engine(python: str, work_dir: pathlib.Path, folder: pathlib.Path):
    from ragleap_voice.sherpa_engine import MODEL, make_sherpa_engine

    engine = make_sherpa_engine(interpreter=python, base_dir=str(work_dir))
    started = time.perf_counter()
    engine.load({MODEL: folder})
    return engine, time.perf_counter() - started, engine._worker._proc.pid


def first_call_phase(args, folder, inputs) -> tuple[list[dict[str, Any]], set[int]]:
    by_key = {(i["length_s"], i["index"]): i for i in inputs}
    rows, threads = [], set()
    for repeat in range(FIRST_CALL_REPEATS):
        for length in LENGTHS_S:
            item = by_key[(length, repeat)]
            engine, load_s, pid = fresh_engine(
                args.worker_python, args.work_dir, folder
            )
            try:
                seconds, chars, used = timed_run(engine, args.language, item)
            finally:
                engine.close()
            _assert_gone(pid)
            threads.add(used)
            rows.append(
                {
                    "order": len(rows),
                    "length_s": length,
                    "input_index": repeat,
                    "worker_start_and_load_s": round(load_s, 4),
                    "seconds": round(seconds, 4),
                    "text_characters": chars,
                }
            )
            print(
                f"first call {length:2d} s: {seconds:.3f} s (worker start and load {load_s:.3f} s)"
            )
    return rows, threads


def warm_phase(
    args, folder, inputs
) -> tuple[list[dict[str, Any]], dict[str, Any], set[int]]:
    engine, load_s, pid = fresh_engine(args.worker_python, args.work_dir, folder)
    order = [(item, r) for r in range(WARM_REPEATS) for item in inputs]
    random.Random(SEED).shuffle(order)
    rows, threads = [], set()
    try:
        warmup_item = next(i for i in inputs if i["length_s"] == 10 and i["index"] == 0)
        seconds, chars, used = timed_run(engine, args.language, warmup_item)
        warmup = {
            "length_s": 10,
            "input_index": 0,
            "seconds": round(seconds, 4),
            "text_characters": chars,
            "worker_start_and_load_s": round(load_s, 4),
            "note": "first call of the warm worker, not in the warm rows",
        }
        threads.add(used)
        for item, repeat in order:
            seconds, chars, used = timed_run(engine, args.language, item)
            threads.add(used)
            rows.append(
                {
                    "order": len(rows),
                    "length_s": item["length_s"],
                    "input_index": item["index"],
                    "repeat": repeat,
                    "seconds": round(seconds, 4),
                    "text_characters": chars,
                }
            )
    finally:
        engine.close()
    _assert_gone(pid)
    print("warm calls:", len(rows))
    return rows, warmup, threads


def _children_max_rss_mib() -> float:
    import resource

    value = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return round(value / (1024 * 1024 if sys.platform == "darwin" else 1024), 1)


def _repo_commit() -> str:
    return _run(["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"])


def build_report(args, measured: dict[str, Any]) -> dict[str, Any]:
    from ragleap_voice.sherpa_engine import MODEL

    lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    threads = measured["threads"]
    return {
        "schema_version": 1,
        "benchmark": "sherpa_worker_latency",
        "status": "completed",
        "measured_at_utc": measured["started_at"],
        "hardware": machine_info(),
        "load_average": measured["load"],
        "software": {
            "python": platform.python_version(),
            "packages": _package_versions(
                ("datasets", "huggingface-hub", "numpy", "soundfile")
            ),
            "worker": measured["worker_software"],
            "repo_commit": _repo_commit(),
        },
        "dataset": {
            "repo": FLEURS_REPO,
            "revision": FLEURS_REVISION,
            "config": FLEURS_CONFIGS[args.language],
            "split": FLEURS_SPLIT,
            "license": measured["licenses"],
            "attribution": "Google FLEURS, CC-BY-4.0; cite the dataset card.",
            "source_clip_ids": measured["clip_ids"],
            "load_seconds": round(measured["dataset_load_s"], 4),
            "inputs": "the source clips joined in order, cut into consecutive non-overlapping pieces of exact length; "
            "cuts and joins fall mid-sentence, so the inputs are not natural utterances",
        },
        "model": {
            "name": MODEL,
            "source_url": lock["source_url"],
            "revision": lock["revision"],
            "lock_digest": measured["lock_digest"],
            "status": "unverified",
            "language": args.language,
            "device": "cpu",
            "decoding": "greedy CTC",
            "worker_threads": min(threads)
            if len(threads) == 1
            else sorted(threads, key=str),
        },
        "design": {
            "lengths_s": list(LENGTHS_S),
            "inputs_per_length": INPUTS_PER_LENGTH,
            "first_call_repeats": FIRST_CALL_REPEATS,
            "warm_repeats": WARM_REPEATS,
            "seed": SEED,
            "timed_span": "engine.run() wall time: WAV file write, JSON round trip, worker WAV read and decode",
            "first_call": "a fresh worker per row; the model file is built on the first run (page cache warm)",
        },
        "results": measured["results"],
    }


def measure(args) -> dict[str, Any]:
    started_at = dt.datetime.now(dt.timezone.utc).isoformat()
    folder, digest = verified_model_dir()
    licenses = check_dataset_license()
    inputs, clip_ids, dataset_load_s = build_inputs(args.language)
    software = worker_software(args.worker_python)
    load = [load_snapshot("before")]
    first_rows, first_threads = first_call_phase(args, folder, inputs)
    load.append(load_snapshot("between phases"))
    warm_rows, warmup, warm_threads = warm_phase(args, folder, inputs)
    load.append(load_snapshot("after"))
    results = {
        "first_call": first_rows,
        "first_call_summary": summarize(first_rows),
        "warm_worker_first_call": warmup,
        "warm": warm_rows,
        "warm_summary": summarize(warm_rows),
        "children_max_rss_mib": _children_max_rss_mib(),
        "children_max_rss_note": "largest resident set of any finished child process (the workers); macOS getrusage",
    }
    return {
        "started_at": started_at,
        "lock_digest": digest,
        "licenses": licenses,
        "clip_ids": clip_ids,
        "dataset_load_s": dataset_load_s,
        "worker_software": software,
        "load": load,
        "threads": first_threads | warm_threads,
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--language", choices=sorted(FLEURS_CONFIGS), required=True)
    parser.add_argument(
        "--worker-python", default=os.environ.get("RAGLEAP_VOICE_SHERPA_PYTHON")
    )
    parser.add_argument(
        "--work-dir",
        type=pathlib.Path,
        required=True,
        help="folder for worker scratch files",
    )
    parser.add_argument("--output", type=pathlib.Path, required=True)
    args = parser.parse_args()
    if not args.worker_python:
        parser.error("--worker-python or RAGLEAP_VOICE_SHERPA_PYTHON is required")
    args.work_dir.mkdir(parents=True, exist_ok=True)
    os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
    report = build_report(args, measure(args))
    validate_report(report)
    args.output.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "first_call": report["results"]["first_call_summary"],
                "warm": report["results"]["warm_summary"],
            },
            indent=2,
        )
    )
    print("Saved timing-only report to", args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
