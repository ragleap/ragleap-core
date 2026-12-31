"""Shared argument validation for vector-store backends."""


def validate_top_k(value: object) -> int:
    """Require a positive integer result count, excluding booleans."""
    if type(value) is not int or value < 1:
        raise ValueError("top_k must be a positive integer")
    return value
