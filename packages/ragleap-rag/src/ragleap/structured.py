"""
Structured output support for ragleap-rag - validates model responses
against a user-supplied JSON schema. Uses the `jsonschema` library if
the [structured] extra is installed for real schema validation;
otherwise falls back to a basic top-level type check only, and flags
that limitation explicitly rather than pretending full validation ran.
"""
import json
import logging
import math
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

try:
    import jsonschema
    HAS_JSONSCHEMA = True
except ImportError:
    HAS_JSONSCHEMA = False


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON number: {value}")


def _contains_nonfinite_number(value: Any) -> bool:
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, float) and not math.isfinite(current):
            return True
        if isinstance(current, dict):
            pending.extend(current.values())
        elif isinstance(current, (list, tuple)):
            pending.extend(current)
    return False


def _basic_type_matches(value: Any, expected_type: Any) -> bool:
    if expected_type == "number":
        return (
            not isinstance(value, bool)
            and isinstance(value, (int, float))
            and (not isinstance(value, float) or math.isfinite(value))
        )
    type_map = {"object": dict, "array": list, "string": str, "boolean": bool}
    return isinstance(value, type_map[expected_type]) if expected_type in type_map else True


def parse_and_validate(raw_text: str, schema: Dict) -> Tuple[Optional[Any], bool, str]:
    """
    Parse raw_text as JSON and validate against schema. Never raises -
    a malformed response results in (None, False, method).

    Returns (parsed_object_or_None, is_valid, validation_method), where
    validation_method is "jsonschema" (real validation ran) or
    "basic_type_check_only" (jsonschema not installed - only the
    top-level type was checked, nested structure was NOT verified).
    """
    try:
        parsed = json.loads(raw_text, parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, TypeError, ValueError):
        return None, False, ("jsonschema" if HAS_JSONSCHEMA else "basic_type_check_only")

    if HAS_JSONSCHEMA:
        try:
            jsonschema.validate(instance=parsed, schema=schema)
            return parsed, True, "jsonschema"
        except jsonschema.ValidationError as e:
            logger.warning(f"Structured output failed schema validation: {e.message}")
            return parsed, False, "jsonschema"
        except jsonschema.SchemaError as e:
            logger.error(f"Invalid JSON schema passed to response_format=: {e.message}")
            return parsed, False, "jsonschema"
    else:
        expected_type = schema.get("type")
        is_valid = _basic_type_matches(parsed, expected_type)
        return parsed, is_valid, "basic_type_check_only"


def parse_and_validate_object(obj: Any, schema: Dict) -> Tuple[Any, bool, str]:
    """
    Same as parse_and_validate(), but for providers (Anthropic tool-use)
    that hand back an already-parsed object instead of a raw JSON string.
    """
    method = "jsonschema" if HAS_JSONSCHEMA else "basic_type_check_only"
    if _contains_nonfinite_number(obj):
        return obj, False, method
    if HAS_JSONSCHEMA:
        try:
            jsonschema.validate(instance=obj, schema=schema)
            return obj, True, "jsonschema"
        except jsonschema.ValidationError as e:
            logger.warning(f"Structured output failed schema validation: {e.message}")
            return obj, False, "jsonschema"
        except jsonschema.SchemaError as e:
            logger.error(f"Invalid JSON schema passed to response_format=: {e.message}")
            return obj, False, "jsonschema"
    else:
        expected_type = schema.get("type")
        is_valid = _basic_type_matches(obj, expected_type)
        return obj, is_valid, "basic_type_check_only"
