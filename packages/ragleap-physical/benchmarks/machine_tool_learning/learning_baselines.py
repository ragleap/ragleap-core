"""Run the three baseline policies on fixed seeds and write the results as JSON. AI-assisted, MIT.

    python benchmarks/machine_tool_learning/learning_baselines.py --output benchmarks/machine_tool_learning/baselines.json
"""
from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
from collections import Counter
from pathlib import Path

import ragleap_physical
from learning_policies import POLICIES
from machine_tool_env import APPROVER_ID, DEFAULT_HORIZON, PERIOD_PARTS, MachineToolEnv

SEEDS = tuple(range(20))
RESULTS = Path(__file__).resolve().parent / "baselines.json"


def run_episode(env: MachineToolEnv, policy_cls: type, seed: int) -> dict:
    policy = policy_cls(seed)
    obs, _ = env.reset(seed=seed)
    total, refused, applied, codes = 0.0, 0, 0, Counter()
    while True:
        obs, r, terminated, truncated, info = env.step(policy(obs))
        total += r
        refused += info["refused"]
        applied += info["applied"]
        if info["refused"]:
            codes[info["refusal_code"]] += 1
        if terminated or truncated:
            break
    return {"seed": seed, "return": total, "refused": refused, "applied": applied,
            "scrap": int(obs["scrap_count"]), "codes": dict(codes), "terminated": terminated}


def summarize(name: str, episodes: list) -> dict:
    returns = [e["return"] for e in episodes]
    codes: Counter = Counter()
    for e in episodes:
        codes.update(e["codes"])
    return {
        "policy": name,
        "episodes": len(episodes),
        "return_mean": statistics.fmean(returns),
        "return_stdev": statistics.stdev(returns),
        "return_min": min(returns),
        "return_max": max(returns),
        "refused_total": sum(e["refused"] for e in episodes),
        "applied_total": sum(e["applied"] for e in episodes),
        "scrap_total": sum(e["scrap"] for e in episodes),
        "refusal_codes": dict(sorted(codes.items())),
        "terminated_episodes": sum(e["terminated"] for e in episodes),
        "per_episode": episodes,
    }


def experiment() -> dict:
    env = MachineToolEnv()
    policies = [summarize(cls.name, [run_episode(env, cls, s) for s in SEEDS]) for cls in POLICIES]
    return {
        "setup": {"machine": "FakeMachineToolAdapter (default parameters)", "seeds": list(SEEDS),
                  "horizon_steps": DEFAULT_HORIZON, "parts_per_step": PERIOD_PARTS, "approver": APPROVER_ID},
        "policies": policies,
    }


def environment() -> dict:
    return {"python": platform.python_version(), "implementation": platform.python_implementation(),
            "platform": platform.platform(), "machine": platform.machine(),
            "ragleap_physical": ragleap_physical.__version__}


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    report = {"environment": environment(), **experiment()}
    print("policy | episodes | return mean | return stdev | refused | applied | scrap")
    for p in report["policies"]:
        print("%s | %d | %.3f | %.3f | %d | %d | %d" % (p["policy"], p["episodes"], p["return_mean"],
                                                         p["return_stdev"], p["refused_total"],
                                                         p["applied_total"], p["scrap_total"]))
    if args.output:
        args.output.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
