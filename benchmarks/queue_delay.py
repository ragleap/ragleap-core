#!/usr/bin/env python3
"""Report queue delay from an explicitly enumerated, disposable RQ batch."""

import argparse
from datetime import datetime
import json
import math
from pathlib import Path


TERMINAL = {"finished", "failed", "stopped", "canceled"}
UNFINISHED = {"queued", "started", "deferred", "scheduled"}


def timestamp(value):
    """Parse an ISO 8601 timestamp with an explicit UTC offset."""
    if not isinstance(value, str):
        raise ValueError("timestamps must be ISO 8601 strings with offsets")
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("invalid ISO 8601 timestamp") from exc
    if moment.utcoffset() is None:
        raise ValueError("timestamps must include a UTC offset")
    return moment


def summarize(batch):
    """Count each submitted job once and calculate nearest-rank delay percentiles."""
    if not isinstance(batch, dict):
        raise ValueError("batch must be an object")
    submitted = batch.get("submitted_job_ids")
    records = batch.get("jobs")
    if (
        not isinstance(submitted, list) or not submitted
        or any(not isinstance(job, str) or not job for job in submitted)
        or len(set(submitted)) != len(submitted)
        or not isinstance(records, list)
    ):
        raise ValueError("expected unique, nonempty submitted job IDs and a jobs list")

    expected = set(submitted)
    seen = set()
    counts = {status: 0 for status in sorted(TERMINAL | UNFINISHED)}
    delays = []
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("job records must be objects")
        job = record.get("id")
        status = record.get("status")
        if not isinstance(job, str) or job not in expected or job in seen:
            raise ValueError("duplicate or unexpected job ID")
        if not isinstance(status, str) or status not in counts:
            raise ValueError("invalid job status")
        seen.add(job)
        counts[status] += 1
        enqueued = timestamp(record.get("enqueued_at"))
        started = record.get("started_at")
        if started is None:
            if status in {"started", "finished"}:
                raise ValueError("started or finished jobs require started_at")
            continue
        delay = (timestamp(started) - enqueued).total_seconds()
        if delay < 0:
            raise ValueError("started_at precedes enqueued_at")
        if status in {"queued", "deferred", "scheduled"}:
            raise ValueError("pending job has a started_at; use single-attempt records")
        delays.append(delay)

    delays.sort()

    def percentile(p):
        return round(delays[math.ceil(p * len(delays)) - 1], 6) if delays else None

    return {
        "submitted": len(submitted),
        "observed": len(seen),
        "missing": len(expected - seen),
        "started": len(delays),
        "finished": counts["finished"],
        "failed": counts["failed"],
        "unfinished": sum(counts[s] for s in UNFINISHED),
        "stopped": counts["stopped"],
        "canceled": counts["canceled"],
        "queue_delay_seconds": {"p50": percentile(0.5), "p95": percentile(0.95)},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path, help="JSON export, with explicit submitted_job_ids and jobs")
    parser.add_argument("--revision", required=True, help="server git revision")
    parser.add_argument("--setup", required=True, help="CPU/RAM, Redis/RQ versions, workers, queue depth; no secrets")
    args = parser.parse_args(argv)
    try:
        result = summarize(json.loads(args.batch.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    result.update(revision=args.revision, server_setup=args.setup)
    print(json.dumps(result, indent=2))
    return 1 if any(result[key] for key in ("missing", "failed", "unfinished", "stopped", "canceled")) else 0


if __name__ == "__main__":
    raise SystemExit(main())
