"""Offline validation for proposed court specialist cards.

No dispatch, permission checks, model calls, or evidence admission live here.
An accepted card is only well-formed data for review.
"""

from dataclasses import dataclass
import re

_ID = re.compile(r"[a-z][a-z0-9_-]{0,47}", re.ASCII)
_MAX_REFERENCES = 24
_FIELDS = frozenset({
    "card_id", "version", "name", "field", "checker_ids", "tool_ids",
    "model_tier", "token_cap", "must_cite", "leader_id",
})


def _identifier(value: object) -> bool:
    return type(value) is str and len(value) <= 48 and bool(_ID.fullmatch(value))


def _references(values: object, allowed: frozenset[str]) -> bool:
    return (
        type(values) is list
        and len(values) <= _MAX_REFERENCES
        and all(_identifier(value) and value in allowed for value in values)
        and len(set(values)) == len(values)
    )


@dataclass(frozen=True, slots=True)
class SpecialistCard:
    card_id: str
    version: int
    name: str
    field: str
    checker_ids: tuple[str, ...]
    tool_ids: tuple[str, ...]
    model_tier: str
    token_cap: int
    must_cite: bool
    leader_id: str


def validate_card(
    record: object,
    *,
    fields: frozenset[str],
    checkers: frozenset[str],
    tools: frozenset[str],
    leaders: frozenset[str],
    max_tokens: int,
) -> SpecialistCard | None:
    """Validate against caller-supplied catalogue IDs, never granting capabilities."""
    if type(record) is not dict or record.keys() != _FIELDS:
        return None
    if not all(_identifier(record[k]) for k in ("card_id", "field", "leader_id")):
        return None
    if (
        record["field"] not in fields or record["leader_id"] not in leaders
        or record["card_id"] == record["leader_id"]
    ):
        return None
    if (
        type(record["version"]) is not int or not 1 <= record["version"] <= 65535
        or type(record["name"]) is not str or not 1 <= len(record["name"]) <= 80
        or not record["name"].strip() or not record["name"].isprintable()
        or type(record["model_tier"]) is not str or record["model_tier"] != "small"
        or type(max_tokens) is not int or not 1 <= max_tokens <= 1_000_000
        or type(record["token_cap"]) is not int or not 1 <= record["token_cap"] <= max_tokens
        or record["must_cite"] is not True
    ):
        return None
    if not _references(record["checker_ids"], checkers) or not _references(record["tool_ids"], tools):
        return None
    return SpecialistCard(
        **{**record, "checker_ids": tuple(record["checker_ids"]), "tool_ids": tuple(record["tool_ids"])}
    )


def describe_capability(
    *,
    cited: bool,
    checked: bool,
    check_failed: bool,
    versioned_references: bool,
    needs_missing_data: bool,
    conflicted: bool,
) -> dict:
    """Describe supplied evidence quality; never admit a claim or issue a verdict."""
    if any(type(flag) is not bool for flag in (
        cited, checked, check_failed, versioned_references, needs_missing_data, conflicted
    )):
        return {"level": None, "ceiling": "cannot decide", "reason": "invalid_state"}
    if not cited:
        return {"level": None, "ceiling": "cannot decide", "reason": "missing_citation"}
    if checked and check_failed:
        return {"level": None, "ceiling": "cannot decide", "reason": "invalid_state"}
    if conflicted or check_failed:
        reason = "conflicting_evidence" if conflicted else "check_failed"
        return {"level": None, "ceiling": "cannot decide", "reason": reason}
    if needs_missing_data:
        return {"level": "C", "ceiling": "cannot decide", "reason": "missing_required_data"}
    if checked and versioned_references:
        return {"level": "A", "ceiling": None, "reason": "checked_calculation_only"}
    return {"level": "B", "ceiling": "likely", "reason": "source_based_not_independently_checked"}
