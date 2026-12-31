"""Typed, non-sensitive preflight refusals understood by the court experiment kit."""


class QuestionTooLong(ValueError):
    """An executor cannot accept the full question within its input limit."""
