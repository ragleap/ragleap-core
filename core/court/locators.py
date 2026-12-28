"""Validate citation positions against trusted, already-admitted artifact bounds."""
import json
import re
from typing import Literal, TypedDict


class TimeRange(TypedDict):
    kind: Literal["video", "audio"]
    start_ms: int
    end_ms: int


class ImageRegion(TypedDict):
    kind: Literal["image"]
    x: int
    y: int
    w: int
    h: int


class PdfLine(TypedDict):
    kind: Literal["pdf"]
    page: int
    line: int


class ImageMember(TypedDict):
    kind: Literal["disk_image"]
    path: str


class TableCell(TypedDict):
    kind: Literal["table"]
    row: int
    column: int


Locator = TimeRange | ImageRegion | PdfLine | ImageMember | TableCell
_FIELDS = {
    "video": ("start_ms", "end_ms"),
    "audio": ("start_ms", "end_ms"),
    "image": ("x", "y", "w", "h"),
    "pdf": ("page", "line"),
    "disk_image": ("path",),
    "table": ("row", "column"),
    "text": ("line",),
}
_MAX_NUMBER = 2**53 - 1
_MAX_BOUNDS_ITEMS = 10000
_MAX_BOUNDS_BYTES = 100000
_PATH_PART = re.compile(r"[A-Za-z0-9._ -]+")


def _number(value: object) -> bool:
    return type(value) is int and 0 <= value <= _MAX_NUMBER


def _path(value: object) -> bool:
    if type(value) is not str or not 1 <= len(value) <= 512:
        return False
    return all(
        part not in (".", "..") and _PATH_PART.fullmatch(part) and part == part.strip()
        for part in value.split("/")
    )


def normalize_bounds(bounds: object) -> dict:
    """Return JSON-safe, bounded geometry or a stable refusal."""
    if type(bounds) is not dict:
        return {"ok": False, "error": "bad_locator_bounds"}
    kind = bounds.get("kind")
    fields = {
        "audio": ("duration_ms",),
        "video": ("duration_ms",),
        "image": ("width", "height"),
        "pdf": ("lines_per_page",),
        "table": ("columns_per_row",),
        "disk_image": ("members",),
    }
    if type(kind) is not str or kind not in fields or bounds.keys() != {"kind", *fields[kind]}:
        return {"ok": False, "error": "bad_locator_bounds"}
    normalized = {"kind": kind}
    for field in fields[kind]:
        value = bounds[field]
        if field in ("duration_ms", "width", "height"):
            if not _number(value):
                return {"ok": False, "error": "bad_locator_bounds"}
            normalized[field] = value
        elif field in ("lines_per_page", "columns_per_row"):
            if (type(value) not in (list, tuple) or len(value) > _MAX_BOUNDS_ITEMS
                    or not all(_number(item) for item in value)):
                return {"ok": False, "error": "bad_locator_bounds"}
            normalized[field] = list(value)
        else:
            if (type(value) not in (list, tuple, frozenset) or len(value) > _MAX_BOUNDS_ITEMS
                    or not all(_path(item) for item in value)):
                return {"ok": False, "error": "bad_locator_bounds"}
            normalized[field] = sorted(set(value))
            if len(normalized[field]) != len(value):
                return {"ok": False, "error": "bad_locator_bounds"}
    try:
        if len(json.dumps(normalized, ensure_ascii=True, separators=(",", ":"))) > _MAX_BOUNDS_BYTES:
            return {"ok": False, "error": "bad_locator_bounds"}
    except (TypeError, ValueError):
        return {"ok": False, "error": "bad_locator_bounds"}
    return {"ok": True, "bounds": normalized}


def validate_locator(locator: object, bounds: object) -> dict:
    """Return a detached locator or a stable error; do not open or parse any file."""
    if type(locator) is not dict or len(locator) > 5:
        return {"ok": False, "error": "bad_locator"}
    kind = locator.get("kind")
    if type(kind) is not str or kind not in _FIELDS:
        return {"ok": False, "error": "bad_locator"}
    fields = _FIELDS[kind]
    if set(locator) != {"kind", *fields}:
        return {"ok": False, "error": "bad_locator"}
    validator = _path if kind == "disk_image" else _number
    if not all(validator(locator[field]) for field in fields):
        return {"ok": False, "error": "bad_locator"}
    if kind == "pdf" and not (locator["page"] and locator["line"]):
        return {"ok": False, "error": "bad_locator"}
    if kind == "table" and not (locator["row"] and locator["column"]):
        return {"ok": False, "error": "bad_locator"}
    if kind in ("video", "audio") and locator["start_ms"] >= locator["end_ms"]:
        return {"ok": False, "error": "bad_locator"}
    if kind == "image" and not (locator["w"] and locator["h"]):
        return {"ok": False, "error": "bad_locator"}

    if kind == "text" and not locator["line"]:
        return {"ok": False, "error": "bad_locator"}

    if type(bounds) is not dict or bounds.get("kind") != kind:
        return {"ok": False, "error": "locator_bounds_unavailable"}
    if kind == "text":
        lines = bounds.get("lines")
        if not _number(lines):
            return {"ok": False, "error": "locator_bounds_unavailable"}
        inside = locator["line"] <= lines
    elif kind in ("video", "audio"):
        duration = bounds.get("duration_ms")
        if not _number(duration):
            return {"ok": False, "error": "locator_bounds_unavailable"}
        inside = locator["end_ms"] <= duration
    elif kind == "image":
        width, height = bounds.get("width"), bounds.get("height")
        if not (_number(width) and _number(height)):
            return {"ok": False, "error": "locator_bounds_unavailable"}
        inside = locator["x"] + locator["w"] <= width and locator["y"] + locator["h"] <= height
    elif kind in ("pdf", "table"):
        counts = bounds.get("lines_per_page" if kind == "pdf" else "columns_per_row")
        if type(counts) not in (list, tuple):
            return {"ok": False, "error": "locator_bounds_unavailable"}
        index, subindex = (locator[field] for field in fields)
        if index > len(counts):
            inside = False
        elif not _number(counts[index - 1]):
            return {"ok": False, "error": "locator_bounds_unavailable"}
        else:
            inside = subindex <= counts[index - 1]
    else:
        members = bounds.get("members")
        if type(members) not in (frozenset, list, tuple) or not all(type(member) is str for member in members):
            return {"ok": False, "error": "locator_bounds_unavailable"}
        inside = locator["path"] in members
    if not inside:
        return {"ok": False, "error": "locator_out_of_bounds"}
    return {"ok": True, "locator": dict(locator)}
