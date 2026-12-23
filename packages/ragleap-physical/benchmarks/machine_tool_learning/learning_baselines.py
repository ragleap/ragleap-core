"""Run the three baseline policies on fixed seeds and write the results as JSON. AI-assisted, MIT.

    python benchmarks/machine_tool_learning/learning_baselines.py --approver person:alice \
        --output benchmarks/machine_tool_learning/baselines.json
    python benchmarks/machine_tool_learning/learning_baselines.py --approver person:alice --check

``--approver`` is required: the named person whose standing approval covers every proposal of the run. The results
do not depend on which person it is, so it is not stored in the results.
"""
from __future__ import annotations

import argparse
import json
import math
import platform
import statistics
import sys
from collections import Counter
from pathlib import Path

from learning_policies import POLICIES
from machine_tool_env import (
    DEFAULT_HORIZON,
    PERIOD_PARTS,
    MachineToolEnv,
    check_approver,
)

import ragleap_physical
from ragleap_physical import ConfigError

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


def experiment(approver: str) -> dict:
    env = MachineToolEnv(approver=approver)
    policies = [summarize(cls.name, [run_episode(env, cls, s) for s in SEEDS]) for cls in POLICIES]
    return {
        "setup": {"machine": "FakeMachineToolAdapter (default parameters)", "seeds": list(SEEDS),
                  "horizon_steps": DEFAULT_HORIZON, "parts_per_step": PERIOD_PARTS},
        "policies": policies,
    }


def environment() -> dict:
    return {"python": platform.python_version(), "implementation": platform.python_implementation(),
            "platform": platform.platform(), "machine": platform.machine(),
            "ragleap_physical": ragleap_physical.__version__}


def same(a: object, b: object) -> bool:
    """Equal results: integers and text exactly, floats to a relative 1e-9 (CI runs other platforms)."""
    if isinstance(a, float) or isinstance(b, float):
        return (isinstance(a, (int, float)) and isinstance(b, (int, float))
                and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def check(path: Path, approver: str) -> bool:
    """Run the experiment again and compare it with a stored report, without its environment block."""
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored.pop("environment", None)
    return same(experiment(approver), stored)


def person(value: str) -> str:
    """argparse type: a named person id, refused with a usage error otherwise."""
    try:
        return check_approver(value)
    except ConfigError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--approver", type=person, required=True,
                        help="the named person (person:...) whose standing approval covers this run")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--check", action="store_true", help="compare a fresh run with baselines.json")
    args = parser.parse_args(argv)
    if args.check:
        ok = check(RESULTS, args.approver)
        print(f"baselines match {RESULTS.name}" if ok else f"baselines DIFFER from {RESULTS.name}")
        return 0 if ok else 1
    report = {"environment": environment(), **experiment(args.approver)}
    print("policy | episodes | return mean | return stdev | refused | applied | scrap")
    for p in report["policies"]:
        print(f"{p['policy']} | {p['episodes']} | {p['return_mean']:.3f} | {p['return_stdev']:.3f} | "
              f"{p['refused_total']} | {p['applied_total']} | {p['scrap_total']}")
    if args.output:
        args.output.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
