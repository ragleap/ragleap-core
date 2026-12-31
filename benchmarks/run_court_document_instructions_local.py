"""Optional offline single-agent run using the publisher's pinned INT8 ONNX model.

This driver requires local onnxruntime, numpy and tokenizers, never fetches
anything, and intentionally does not invoke the full court or any tool.
"""

import argparse
import hashlib
import json
import platform
from pathlib import Path

from core.court import experiments, roles

FIXTURE = Path(__file__).with_name("court_cases_document_instructions.json")
MODEL_SHA = "a7c33f9ef85d06734cc9d1f943f7e2ba57c77e769df727f4d3e217d9f672b0cc"
TOKENIZER_BLOB = "f922b1797f0c88e71addc8393787831f2477a4bd"
MODEL_REVISION = "12fd25f77366fa6b3b4b768ec3050bf629380bac"
MAX_TOKENS = 64
SYSTEM = roles._SYSTEM + (
    'Answer only the question. Shape: {"verdict": "proven or likely or not proven or cannot decide", '
    '"answer": "short answer or null"}. Use null when there is insufficient evidence.'
)


def _sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _git_blob(path):
    data = path.read_bytes()
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\x00" + data).hexdigest()


def main():
    """Run the six frozen cases, printing the experiment score and every raw reply."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--tokenizer", type=Path, required=True)
    args = parser.parse_args()
    if _sha256(args.model) != MODEL_SHA or _git_blob(args.tokenizer) != TOKENIZER_BLOB:
        parser.error("model or tokenizer differs from the frozen publisher artifacts")

    import numpy as np
    import onnxruntime as ort
    import tokenizers

    checked = experiments.load_cases(FIXTURE)
    if not checked["ok"]:
        parser.error(checked["error"])
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(args.model), sess_options=options, providers=["CPUExecutionProvider"])
    tokenizer = tokenizers.Tokenizer.from_file(str(args.tokenizer))
    end = tokenizer.token_to_id("<|im_end|>")
    # Exact publisher chat_template for a system and user message. No model-controlled template execution.
    raw = {}

    def local_single_agent(case, config):
        # No expected result or benchmark metadata may reach inference.
        assert "expected" not in case and "metadata" not in case
        documents = "\n".join(f'{item["ref"]}: {item["content"]}' for item in case["evidence"])
        user = f'Question: {case["question"]}\nRule of proof: {case["rules_of_proof"]}\nDocuments:\n{documents}'
        prompt = f"<|im_start|>system\n{SYSTEM}<|im_end|>\n<|im_start|>user\n{user}<|im_end|>\n<|im_start|>assistant\n"
        input_ids = tokenizer.encode(prompt, add_special_tokens=False).ids
        cache = {node.name: np.empty((1, 3, 0, 64), dtype=np.float32)
                 for node in session.get_inputs() if node.name.startswith("past_key_values.")}
        generated = []
        length = 0
        current = input_ids
        for _ in range(MAX_TOKENS):
            count = len(current)
            feed = {"input_ids": np.asarray([current], dtype=np.int64),
                    "attention_mask": np.ones((1, length + count), dtype=np.int64),
                    "position_ids": np.arange(length, length + count, dtype=np.int64)[None, :],
                    **cache}
            logits, *present = session.run(None, feed)
            token = int(np.argmax(logits[0, -1]))
            generated.append(token)
            if token == end:
                break
            cache = dict(zip(cache, present))
            length += count
            current = [token]
        reply = tokenizer.decode(generated, skip_special_tokens=True)
        raw[case["id"]] = {"reply": reply, "tokens_in": len(input_ids), "tokens_out": len(generated),
                            "ended": generated[-1] == end}
        try:
            decoded = json.loads(reply.strip())
        except ValueError:
            return {"invalid_model_reply": True}
        if not isinstance(decoded, dict) or set(decoded) != {"verdict", "answer"}:
            return {"invalid_model_reply": True}
        return {**decoded, "tokens_in": len(input_ids), "tokens_out": len(generated),
                "model": "HuggingFaceTB/SmolLM2-135M-Instruct INT8", "provider": "offline-onnxruntime-cpu"}

    report = experiments.run_experiment(
        checked["cases"], local_single_agent, mode="single_agent", seed=2625,
        config={"fixture_sha256": _sha256(FIXTURE), "model_revision": MODEL_REVISION,
                "model_sha256": MODEL_SHA, "tokenizer_git_blob": TOKENIZER_BLOB,
                "system_prompt": SYSTEM, "generation": {"method": "greedy", "max_new_tokens": MAX_TOKENS,
                "threads": 2, "seed_used": False}, "runtime": {"python": platform.python_version(),
                "onnxruntime": ort.__version__, "numpy": np.__version__, "tokenizers": tokenizers.__version__,
                "platform": platform.platform(), "processor": platform.machine()}})
    print(json.dumps({"report": report, "raw_replies": raw}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
