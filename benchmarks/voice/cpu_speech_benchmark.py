#!/usr/bin/env python3
"""CPU-only timing for faster-whisper int8 and Kokoro.

The script downloads public, revision-pinned model files and the CC-BY-4.0
FLEURS English test examples into the normal Hugging Face cache. It never
writes audio or transcripts. Run it in an isolated Python 3.11 environment:

  uv run --no-project --python 3.11 \
    --with faster-whisper==1.1.1 --with ctranslate2==4.9.3 \
    --with datasets==3.6.0 --with numpy==2.4.6 --with soundfile==0.14.0 \
    --with huggingface-hub==2.7.0 \
    benchmarks/voice/cpu_speech_benchmark.py --engine whisper \
    --output /tmp/whisper-cpu.json

  uv run --no-project --python 3.11 \
    --with kokoro==0.9.4 --with misaki==0.9.4 --with torch==2.15.0 \
    --with https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl \
    --with datasets==3.6.0 --with numpy==2.4.6 --with soundfile==0.14.0 \
    --with huggingface-hub==2.7.0 \
    benchmarks/voice/cpu_speech_benchmark.py --engine kokoro \
    --output /tmp/kokoro-cpu.json

Set CPU thread count explicitly with --threads. JSON contains only timings,
opaque FLEURS example IDs, and system metadata; it contains no audio or text.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.metadata
import io
import json
import math
import os
import platform
import re
import sys
import time
from pathlib import Path
from typing import Any


FLEURS_REPO = "google/fleurs"
FLEURS_REVISION = "70bb2e84b976b7e960aa89f1c648e09c59f894dd"
FLEURS_CONFIG = "en_us"
FLEURS_SPLIT = "test"
FLEURS_LICENSE = "cc-by-4.0"
WHISPER_MODELS = {
    "small": {
        "repo": "Systran/faster-whisper-small",
        "revision": "536b0662742c02347bc0e980a01041f333bce120",
        "weights_license": "mit",
    },
    "medium": {
        "repo": "Systran/faster-whisper-medium",
        "revision": "08e178d48790749d25932bbc082711ddcfdfbc4f",
        "weights_license": "mit",
    },
}
KOKORO_REPO = "hexgrad/Kokoro-82M"
KOKORO_REVISION = "f3ff3571791e39611d31c381e3a41a3af07b4987"
KOKORO_WEIGHTS_LICENSE = "apache-2.0"
SAMPLE_RATE = 16_000
KOKORO_SAMPLE_RATE = 24_000

SOURCE_NOTES = {
    "kokoro": {
        "implementation_license": "Apache-2.0",
        "implementation_license_source": "https://github.com/hexgrad/kokoro",
        "weights_license": KOKORO_WEIGHTS_LICENSE,
        "weights_license_source": (
            f"https://huggingface.co/{KOKORO_REPO}/blob/{KOKORO_REVISION}/README.md"
        ),
        "training_data_license": (
            "The pinned model card describes permissive/non-copyrighted audio "
            "and cites CC-BY sources, but does not provide a single blanket "
            "license for every training item; this is not a complete source-data audit."
        ),
        "training_data_source": (
            f"https://huggingface.co/{KOKORO_REPO}/blob/{KOKORO_REVISION}/README.md"
        ),
    },
}


def aggregate_rows(rows: list[dict[str, Any]]) -> dict[str, float | int | None]:
    """Return duration-weighted RTF values without averaging per-clip RTFs."""
    if not rows:
        raise ValueError("at least one completed clip is required")
    for row in rows:
        seconds = float(row["inference_seconds"])
        audio_seconds = float(row["audio_seconds"])
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("inference_seconds must be finite and non-negative")
        if not math.isfinite(audio_seconds) or audio_seconds <= 0:
            raise ValueError("audio_seconds must be finite and positive")

    def totals(items: list[dict[str, Any]]) -> tuple[float, float]:
        return (
            sum(float(row["inference_seconds"]) for row in items),
            sum(float(row["audio_seconds"]) for row in items),
        )

    inference, audio = totals(rows)
    steady_inference, steady_audio = totals(rows[1:]) if len(rows) > 1 else (0.0, 0.0)
    return {
        "clips": len(rows),
        "total_inference_seconds": round(inference, 4),
        "total_audio_seconds": round(audio, 4),
        "pooled_rtf": round(inference / audio, 5),
        "pooled_rtf_excluding_first_clip": (
            round(steady_inference / steady_audio, 5) if steady_audio else None
        ),
    }


def validate_report(report: dict[str, Any]) -> None:
    """Fail before writing an incomplete or structurally invalid measurement."""
    required = {"schema_version", "engine", "status", "hardware", "software", "dataset", "model", "results"}
    missing = required - report.keys()
    if missing:
        raise ValueError(f"report missing required keys: {', '.join(sorted(missing))}")
    if report["schema_version"] != 1 or report["status"] != "completed":
        raise ValueError("unsupported report schema or incomplete benchmark")
    if report["engine"] not in {"whisper", "kokoro"}:
        raise ValueError("engine must be whisper or kokoro")
    results = report["results"]
    if not isinstance(results.get("clips"), list) or not results["clips"]:
        raise ValueError("report must contain completed clip rows")
    aggregate_rows(results["clips"])
    if report["engine"] == "kokoro" and results.get("time_to_first_audio_seconds") is None:
        raise ValueError("Kokoro report must include time to first audio")


def _cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def _memory_limit_mib() -> float | None:
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            raw = Path(path).read_text(encoding="ascii").strip()
            if raw == "max":
                return None
            value = int(raw)
            if value > 0:
                return round(value / (1024 * 1024), 1)
        except (OSError, ValueError):
            continue
    return None


def _peak_rss_mib() -> float | None:
    try:
        import resource

        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # Linux reports KiB; macOS reports bytes.
        return round(value / (1024 if sys.platform.startswith("linux") else 1024 * 1024), 1)
    except (ImportError, OSError, ValueError):
        return None


def _package_versions(names: tuple[str, ...]) -> dict[str, str]:
    versions = {}
    for name in names:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = "not-installed"
    return versions


def _hardware(threads: int) -> dict[str, Any]:
    try:
        available = len(os.sched_getaffinity(0))
    except AttributeError:
        available = os.cpu_count() or 1
    return {
        "cpu_model": _cpu_model(),
        "logical_cpus_available": available,
        "threads_used": threads,
        "memory_limit_mib": _memory_limit_mib(),
        "platform": platform.platform(),
    }


def _verify_hub_licenses(engine: str, model_size: str | None = None) -> dict[str, Any]:
    from huggingface_hub import HfApi

    api = HfApi()
    dataset = api.dataset_info(FLEURS_REPO, revision=FLEURS_REVISION, token=False)
    dataset_licenses = _license_values(dataset.card_data)
    if FLEURS_LICENSE not in dataset_licenses:
        raise RuntimeError(f"FLEURS license changed or missing: {dataset_licenses}")

    if engine == "whisper":
        model_spec = WHISPER_MODELS[model_size or "small"]
        model_repo = model_spec["repo"]
        revision = model_spec["revision"]
        expected = model_spec["weights_license"]
    else:
        model_repo, revision, expected = KOKORO_REPO, KOKORO_REVISION, KOKORO_WEIGHTS_LICENSE
    model = api.model_info(model_repo, revision=revision, token=False)
    model_licenses = _license_values(model.card_data)
    if expected not in model_licenses:
        raise RuntimeError(f"{model_repo} license changed or missing: {model_licenses}")
    return {
        "dataset_license": dataset_licenses,
        "model_weights_license": model_licenses,
    }


def _license_values(card_data: Any) -> list[str]:
    value = getattr(card_data, "license", None) if card_data else None
    if isinstance(value, str):
        return [value.lower()]
    if isinstance(value, (list, tuple)):
        return [str(item).lower() for item in value]
    return []


def _dataset(stream_audio: bool, config: str = FLEURS_CONFIG):
    from datasets import Audio, load_dataset

    dataset = load_dataset(
        FLEURS_REPO,
        config,
        split=FLEURS_SPLIT,
        streaming=True,
        revision=FLEURS_REVISION,
        trust_remote_code=True,
        token=False,
    )
    # Cast before dropping the column. IterableDataset can otherwise eagerly
    # decode Audio while formatting rows, even when the column is removed later.
    dataset = dataset.cast_column("audio", Audio(decode=False))
    return dataset if stream_audio else dataset.remove_columns(["audio"])


def _audio_examples(
    limit: int, config: str = FLEURS_CONFIG
) -> tuple[list[dict[str, Any]], float]:
    import numpy as np
    import soundfile as sf

    started = time.perf_counter()
    dataset = _dataset(stream_audio=True, config=config)
    rows = []
    for row in dataset:
        audio_ref = row["audio"]
        payload = audio_ref.get("bytes")
        if payload is None and audio_ref.get("path"):
            payload = Path(audio_ref["path"]).read_bytes()
        if not payload:
            raise RuntimeError(f"FLEURS audio is missing for example {row.get('id')}")
        audio, sample_rate = sf.read(io.BytesIO(payload), dtype="float32")
        if audio.ndim == 2:
            audio = audio.mean(axis=1, dtype=np.float32)
        if sample_rate != SAMPLE_RATE:
            raise RuntimeError(
                f"expected {SAMPLE_RATE} Hz FLEURS audio, got {sample_rate} Hz"
            )
        audio = np.asarray(audio, dtype=np.float32)
        if audio.size == 0:
            raise RuntimeError(f"FLEURS audio is empty for example {row.get('id')}")
        rows.append(
            {
                "clip_id": str(row["id"]),
                "audio": audio,
                "audio_seconds": len(audio) / SAMPLE_RATE,
            }
        )
        if len(rows) >= limit:
            break
    if len(rows) != limit:
        raise RuntimeError(f"requested {limit} FLEURS clips, found {len(rows)}")
    return rows, time.perf_counter() - started


def _text_examples(limit: int) -> tuple[list[dict[str, str]], float]:
    started = time.perf_counter()
    dataset = _dataset(stream_audio=False)
    rows = []
    seen = set()
    for row in dataset:
        text = str(row["raw_transcription"]).strip()
        if re.search(r"\d", text) or not 6 <= len(text.split()) <= 30 or text in seen:
            continue
        seen.add(text)
        rows.append({"clip_id": str(row["id"]), "text": text})
        if len(rows) >= limit:
            break
    if len(rows) != limit:
        raise RuntimeError(f"requested {limit} eligible FLEURS prompts, found {len(rows)}")
    return rows, time.perf_counter() - started


def _snapshot(repo: str, revision: str, patterns: list[str] | None = None) -> tuple[Path, float]:
    from huggingface_hub import snapshot_download

    started = time.perf_counter()
    local = snapshot_download(
        repo_id=repo,
        revision=revision,
        allow_patterns=patterns,
        token=False,
    )
    return Path(local), time.perf_counter() - started


def _base_report(
    engine: str,
    threads: int,
    dataset_load_seconds: float,
    licenses: dict[str, Any],
):
    packages = (
        "datasets",
        "huggingface-hub",
        "numpy",
        "soundfile",
        "faster-whisper" if engine == "whisper" else "kokoro",
        "ctranslate2" if engine == "whisper" else "misaki",
        "torch" if engine == "kokoro" else "av",
    )
    if engine == "kokoro":
        packages += ("en-core-web-sm", "spacy")
    return {
        "schema_version": 1,
        "engine": engine,
        "status": "completed",
        "measured_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "hardware": _hardware(threads),
        "software": {
            "python": platform.python_version(),
            "packages": _package_versions(packages),
        },
        "dataset": {
            "repo": FLEURS_REPO,
            "revision": FLEURS_REVISION,
            "config": FLEURS_CONFIG,
            "split": FLEURS_SPLIT,
            "license": licenses["dataset_license"],
            "attribution": "Google FLEURS, CC-BY-4.0; cite the dataset card.",
            "load_seconds": round(dataset_load_seconds, 4),
        },
    }


def run_whisper(limit: int, threads: int, model_size: str) -> dict[str, Any]:
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    os.environ["OMP_NUM_THREADS"] = str(threads)
    os.environ["MKL_NUM_THREADS"] = str(threads)
    os.environ["OPENBLAS_NUM_THREADS"] = str(threads)

    model_spec = WHISPER_MODELS[model_size]
    model_repo = model_spec["repo"]
    model_revision = model_spec["revision"]
    licenses = _verify_hub_licenses("whisper", model_size)
    clips, dataset_load_seconds = _audio_examples(limit)
    local_model, model_download_seconds = _snapshot(
        model_repo,
        model_revision,
        [
            "config.json",
            "model.bin",
            "tokenizer.json",
            "vocabulary.txt",
            "preprocessor_config.json",
        ],
    )
    from faster_whisper import WhisperModel

    load_started = time.perf_counter()
    model = WhisperModel(
        str(local_model),
        device="cpu",
        compute_type="int8",
        cpu_threads=threads,
        num_workers=1,
    )
    model_load_seconds = time.perf_counter() - load_started

    rows = []
    for clip in clips:
        started = time.perf_counter()
        segments, _info = model.transcribe(
            clip["audio"],
            language="en",
            beam_size=5,
            temperature=0,
            condition_on_previous_text=False,
        )
        character_count = sum(len(segment.text) for segment in segments)
        inference_seconds = time.perf_counter() - started
        rows.append(
            {
                "clip_id": clip["clip_id"],
                "audio_seconds": round(clip["audio_seconds"], 4),
                "inference_seconds": round(inference_seconds, 4),
                "rtf": round(inference_seconds / clip["audio_seconds"], 5),
                "transcript_characters": character_count,
            }
        )
    report = _base_report("whisper", threads, dataset_load_seconds, licenses)
    report["model"] = {
        "size": model_size,
        "repo": model_repo,
        "revision": model_revision,
        "weights_license": licenses["model_weights_license"],
        "source_notes": {
            "implementation_license": "MIT",
            "implementation_license_source": "https://github.com/SYSTRAN/faster-whisper",
            "inference_engine_license": "MIT",
            "inference_engine_license_source": "https://github.com/OpenNMT/CTranslate2",
            "weights_license_source": f"https://huggingface.co/{model_repo}",
            "training_data_license": (
                "The converted-model card refers to OpenAI Whisper; neither it nor "
                "the original model card states a blanket training-data license."
            ),
            "training_data_source": "https://huggingface.co/openai/whisper-" + model_size,
        },
        "device": "cpu",
        "compute_type": "int8",
        "cpu_threads": threads,
        "beam_size": 5,
        "language": "en",
        "model_download_seconds": round(model_download_seconds, 4),
        "model_load_seconds": round(model_load_seconds, 4),
    }
    report["results"] = {
        "clips": rows,
        "summary": aggregate_rows(rows),
        "peak_process_rss_mib": _peak_rss_mib(),
    }
    validate_report(report)
    return report


def run_kokoro(limit: int, threads: int) -> dict[str, Any]:
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    os.environ["OMP_NUM_THREADS"] = str(threads)
    os.environ["MKL_NUM_THREADS"] = str(threads)
    os.environ["OPENBLAS_NUM_THREADS"] = str(threads)

    licenses = _verify_hub_licenses("kokoro")
    prompts, dataset_load_seconds = _text_examples(limit)
    model_dir, model_download_seconds = _snapshot(
        KOKORO_REPO,
        KOKORO_REVISION,
        ["config.json", "kokoro-v1_0.pth", "voices/af_heart.pt"],
    )
    import numpy as np
    import torch
    from kokoro import KModel, KPipeline

    torch.set_num_threads(threads)
    torch.set_num_interop_threads(1)
    first_audio_started = time.perf_counter()
    load_started = time.perf_counter()
    model = KModel(
        repo_id=KOKORO_REPO,
        config=str(model_dir / "config.json"),
        model=str(model_dir / "kokoro-v1_0.pth"),
    ).to("cpu").eval()
    pipeline = KPipeline(
        lang_code="a",
        repo_id=KOKORO_REPO,
        model=model,
        device="cpu",
    )
    voice = torch.load(
        model_dir / "voices" / "af_heart.pt",
        map_location="cpu",
        weights_only=True,
    )
    model_load_seconds = time.perf_counter() - load_started

    rows = []
    time_to_first_audio_seconds = None
    for prompt in prompts:
        started = time.perf_counter()
        audio_parts = []
        first_chunk_seconds = None
        for _graphemes, _phonemes, audio in pipeline(prompt["text"], voice=voice, speed=1):
            if audio is None:
                continue
            part = audio.detach().cpu().numpy() if hasattr(audio, "detach") else np.asarray(audio)
            part = np.asarray(part, dtype=np.float32).reshape(-1)
            if part.size:
                audio_parts.append(part)
                if first_chunk_seconds is None:
                    first_chunk_seconds = time.perf_counter() - started
                if time_to_first_audio_seconds is None:
                    time_to_first_audio_seconds = time.perf_counter() - first_audio_started
        inference_seconds = time.perf_counter() - started
        if not audio_parts:
            raise RuntimeError(f"Kokoro returned no audio for FLEURS prompt {prompt['clip_id']}")
        audio_samples = sum(part.size for part in audio_parts)
        audio_seconds = audio_samples / KOKORO_SAMPLE_RATE
        rows.append(
            {
                "clip_id": prompt["clip_id"],
                "text_characters": len(prompt["text"]),
                "audio_seconds": round(audio_seconds, 4),
                "inference_seconds": round(inference_seconds, 4),
                "rtf": round(inference_seconds / audio_seconds, 5),
                "first_chunk_seconds": round(first_chunk_seconds, 4) if len(rows) == 0 else None,
            }
        )
    if time_to_first_audio_seconds is None:
        raise RuntimeError("Kokoro did not produce a first audio chunk")

    report = _base_report("kokoro", threads, dataset_load_seconds, licenses)
    report["model"] = {
        "repo": KOKORO_REPO,
        "revision": KOKORO_REVISION,
        "weights_license": licenses["model_weights_license"],
        "source_notes": SOURCE_NOTES["kokoro"],
        "device": "cpu",
        "voice": "af_heart",
        "language": "en",
        "model_download_seconds": round(model_download_seconds, 4),
        "model_load_seconds": round(model_load_seconds, 4),
    }
    report["results"] = {
        "clips": rows,
        "summary": aggregate_rows(rows),
        "time_to_first_audio_seconds": round(time_to_first_audio_seconds, 4),
        "peak_process_rss_mib": _peak_rss_mib(),
    }
    validate_report(report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("whisper", "kokoro"), required=True)
    parser.add_argument("--model-size", choices=tuple(WHISPER_MODELS), default="small")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.limit < 1 or args.threads < 1:
        parser.error("--limit and --threads must be positive")

    os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
    report = (
        run_whisper(args.limit, args.threads, args.model_size)
        if args.engine == "whisper"
        else run_kokoro(args.limit, args.threads)
    )
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print(f"Saved timing-only report to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
