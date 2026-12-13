"""Reproducible synthetic-only comparison; no hardware or network (MIT)."""
import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import platform
from typing import Sequence

from bearing_log import Evaluation, SCENARIOS, generate
from predictors import FORECAST_STEPS, WINDOW, scores

DEVELOPMENT = tuple(range(10))
HELD_OUT = tuple(range(100, 130))
# Fixed before the held-out run; 0.0030 to 0.0160 m/s inclusive.
THRESHOLDS = tuple(i / 1_000_000 for i in range(3000, 16001, 250))
MODELS = ("fixed", "trend")


@dataclass(frozen=True)
class Counts:
    tp: int = 0
    fp: int = 0
    tn: int = 0
    fn: int = 0
    unknown: int = 0

    def __add__(self, other: "Counts") -> "Counts":
        return Counts(self.tp + other.tp, self.fp + other.fp, self.tn + other.tn,
                      self.fn + other.fn, self.unknown + other.unknown)

    def metrics(self) -> dict:
        def ratio(a, b):
            return a / b if b else None
        return {**asdict(self), "precision": ratio(self.tp, self.tp + self.fp),
                "recall": ratio(self.tp, self.tp + self.fn),
                "f1": ratio(2 * self.tp, 2 * self.tp + self.fp + self.fn),
                "false_positive_rate": ratio(self.fp, self.fp + self.tn)}


def count(scored: Sequence[tuple[int, float]], truth: Sequence[Evaluation], threshold: float) -> Counts:
    """Compare only aligned records; unknown tail is not a negative label."""
    if len(scored) != len(truth):
        raise ValueError("prediction and evaluation lengths differ")
    tp = fp = tn = fn = unknown = 0
    for (time, score), label in zip(scored, truth):
        if time != label.t_s:
            raise ValueError("prediction and evaluation times differ")
        if label.positive is None:
            unknown += 1
            continue
        alarm = score >= threshold
        if alarm and label.positive:
            tp += 1
        elif alarm:
            fp += 1
        elif label.positive:
            fn += 1
        else:
            tn += 1
    return Counts(tp, fp, tn, fn, unknown)


def runs(seeds: Sequence[int]):
    """Prediction finishes on telemetry only, then evaluator attaches truth."""
    for seed in seeds:
        for scenario in SCENARIOS:
            samples, truth = generate(seed, scenario)
            scored = {name: tuple(scores(samples, trend=name == "trend")) for name in MODELS}
            yield seed, scenario, scored, truth


def fit(development):
    """Choose threshold per model by development micro-F1, ties higher cutoff."""
    result = {}
    for name in MODELS:
        candidates = []
        for threshold in THRESHOLDS:
            total = Counts()
            for _, _, scored, truth in development:
                total += count(scored[name], truth, threshold)
            candidates.append({"threshold_m_s": threshold, **total.metrics()})
        best = max(candidates, key=lambda c: (c["f1"] or 0.0, c["threshold_m_s"]))
        result[name] = {"selected_threshold_m_s": best["threshold_m_s"], "grid": candidates}
    return result


def experiment() -> dict:
    if set(DEVELOPMENT) & set(HELD_OUT):
        raise ValueError("development and held-out seeds overlap")
    tuning = fit(tuple(runs(DEVELOPMENT)))
    totals = {name: Counts() for name in MODELS}
    grouped = {scenario: {name: Counts() for name in MODELS} for scenario in SCENARIOS}
    per_run = []
    for seed, scenario, scored, truth in runs(HELD_OUT):
        entry = {"seed": seed, "scenario": scenario, "models": {}}
        for name in MODELS:
            c = count(scored[name], truth, tuning[name]["selected_threshold_m_s"])
            totals[name] += c
            grouped[scenario][name] += c
            entry["models"][name] = c.metrics()
        per_run.append(entry)
    return {"simulation_only": True, "generator_version": "OSC-05D",
            "generator_commit": "0aba4cfe8ffc0d4c67eb9d2b38db9ae755bc60e9",
            "python": platform.python_version(), "platform": platform.platform(),
            "development_seeds": list(DEVELOPMENT), "held_out_seeds": list(HELD_OUT),
            "development_runs": len(DEVELOPMENT) * len(SCENARIOS), "held_out_runs": len(per_run),
            "trend_window": WINDOW, "forecast_steps": FORECAST_STEPS,
            "tuning": tuning, "aggregate": {name: c.metrics() for name, c in totals.items()},
            "by_scenario": {s: {n: c.metrics() for n, c in g.items()} for s, g in grouped.items()},
            "runs": per_run}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = experiment()
    # Never overwrite an earlier run's evidence.
    with args.output.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(report, handle, indent=2, sort_keys=True, allow_nan=False)
        handle.write("\n")


if __name__ == "__main__":
    main()
