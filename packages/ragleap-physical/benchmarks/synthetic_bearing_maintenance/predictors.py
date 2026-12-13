"""Causal scores on invented telemetry only (AI-assisted, MIT)."""
from collections import deque
from typing import Iterable, Iterator

from bearing_log import Sample

WINDOW = 8
FORECAST_STEPS = 5


def scores(samples: Iterable[Sample], *, trend: bool) -> Iterator[tuple[int, float]]:
    """Yield one score per input, before asking for the next sample.

    The fixed score is current vibration. The trend score projects current
    vibration forward using a least-squares slope over at most eight observed
    samples (regular 60-second benchmark cadence). Negative slopes do not
    increase the score. No labels, seed, scenario or maintenance flag enter.
    """
    history: deque[float] = deque(maxlen=WINDOW)
    for row in samples:
        if type(row) is not Sample:
            raise ValueError("predictor accepts telemetry Sample only")
        history.append(row.vibration_m_s)
        score = row.vibration_m_s
        if trend and len(history) >= 2:
            n = len(history)
            center = (n - 1) / 2
            slope = sum((i - center) * v for i, v in enumerate(history)) / sum(
                (i - center) ** 2 for i in range(n)
            )
            score += FORECAST_STEPS * max(0.0, slope)
        yield row.t_s, score
