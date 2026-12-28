"""Build a bounded support bundle from explicitly allow-listed diagnostics."""

from datetime import datetime, timezone
from importlib import metadata
import os

from core import http_client, setup_status

MAX_COMPONENTS = 64
MAX_COUNTER_GROUPS = 1000
MAX_COUNT = 2**31 - 1
SAFE_STATES = {"ok", "todo", "warn", "info"}
VERSION_DISTRIBUTIONS = (
    ("ragleap-rag", "ragleap-rag"),
    ("ragleap-vectorstores", "ragleap-vectorstores"),
    ("ragleap-agents", "ragleap-agents"),
    ("ragleap-voice", "ragleap-voice"),
)


def enabled() -> bool:
    """Diagnostics require an explicit deployment opt-in."""
    return os.environ.get("DIAGNOSTICS_ENABLED", "").strip().lower() == "true"


def _safe_versions(core_version: str) -> dict:
    versions = {"ragleap-core": str(core_version)[:80]}
    for label, distribution in VERSION_DISTRIBUTIONS:
        try:
            value = metadata.version(distribution)
        except metadata.PackageNotFoundError:
            continue
        except Exception:
            versions[label] = "unavailable"
            continue
        versions[label] = str(value)[:80]
    return versions


def _safe_setup(api_key_set: bool) -> dict:
    try:
        data = setup_status.build(api_key_set=api_key_set)
    except Exception:
        return {"available": False, "ready": False, "components": []}

    components = []
    for item in data.get("items", [])[:MAX_COMPONENTS]:
        if not isinstance(item, dict):
            continue
        component_id = item.get("id")
        if not isinstance(component_id, str):
            continue
        state = item.get("state")
        components.append({
            "id": component_id[:48],
            "state": state if isinstance(state, str) and state in SAFE_STATES else "unknown",
            "required": bool(item.get("required")),
        })
    return {
        "available": True,
        "ready": bool(data.get("ready")),
        "components": components,
    }


def _safe_http_counters() -> dict:
    try:
        rows = http_client.counters()
    except Exception:
        return {"available": False, "groups": 0, "events": 0}

    groups = len(rows)
    events = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            count = int(row.get("count", 0))
        except (TypeError, ValueError):
            continue
        events = min(MAX_COUNT, events + max(0, count))
    return {
        "available": True,
        "groups": min(MAX_COUNTER_GROUPS, groups),
        "events": events,
    }


def build(core_version: str, api_key_set: bool) -> dict:
    """Return a small bundle with statuses and counts, never raw configuration."""
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "health": {"status": "ok"},
        "versions": _safe_versions(core_version),
        "setup": _safe_setup(api_key_set),
        "http_client": _safe_http_counters(),
    }
